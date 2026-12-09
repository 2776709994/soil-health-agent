import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from server import main as bridge
from server.providers import _valid_endpoint


@pytest.mark.parametrize("event_type", ["response.completed", "response.output_text.done"])
def test_spark_home_analysis_reads_completed_response(monkeypatch, event_type):
    from server import home_analysis
    from server.providers import SPARK

    notes = {"preferred_route": "C", "routes": dict.fromkeys("ABCD", "条件性建议"), "next_steps": "补测"}
    event = {"type": "response.completed", "response": {"output": [
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps(notes)}]},
    ]}}
    if event_type == "response.output_text.done":
        event = {"type": event_type, "text": json.dumps(notes)}

    def open_response(request, timeout):
        payload = json.loads(request.data)
        assert payload["stream"] is True
        assert payload["reasoning"]["effort"] == "none"
        delta = {"type": "response.output_text.delta", "delta": '{"preferred_route":'}
        return BytesIO(b"".join(b"data: " + json.dumps(item).encode() + b"\n\n" for item in (delta, event)))

    monkeypatch.setattr(home_analysis, "open_url", open_response)
    deltas = []
    result = home_analysis._model_answer(SPARK, "test", "{}", ["C"], deltas.append)
    assert deltas == [{"type": "text_delta", "text": '{"preferred_route":'}]
    assert result.model_dump() == notes


def test_demo_home_analysis_calls_model_and_isolates_records(tmp_path, monkeypatch):
    from engine import demo_scope, group_workbench as group
    from server import home_analysis
    from server.tunnel_access import TunnelAccess

    host = "soil.example.com"
    monkeypatch.setattr(bridge.app.state, "demo_accesses", {host: TunnelAccess(host)}, raising=False)
    monkeypatch.setattr(demo_scope, "PUBLIC_DATA", str(tmp_path))
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(home_analysis, "active_provider", lambda: ({"id": "spark", "model": "spark-x2.6"}, "test"))
    calls = []

    def model_answer(*args):
        calls.append(args)
        args[-1]({"type": "text_delta", "text": '模型输出'})
        if len(calls) == 1:
            raise home_analysis.IncompleteModelResponse("stream_closed")
        return home_analysis.ModelNotes(
            preferred_route="C", routes={key: "模型路线解读" for key in group.ROUTES}, next_steps="补测",
        )

    monkeypatch.setattr(home_analysis, "_model_answer", model_answer)
    client = TestClient(bridge.app, base_url=f"https://{host}", client=("127.0.0.1", 50000))
    stranger = TestClient(bridge.app, base_url=f"https://{host}", client=("127.0.0.1", 50001))
    baseline = client.get("/api/home-analysis/baseline")
    assert baseline.status_code == 200
    assert baseline.json()["sections"]["basis"]
    assert set(baseline.json()["plots"]) == {"S01", "S02", "S03", "S04", "S05"}
    assert not calls
    snapshot = group.baseline_snapshot().model_dump()
    response = client.post("/api/home-analysis/stream", json=snapshot)
    assert response.status_code == 200, response.text
    assert response.text.startswith(": analyzing\n\n")
    assert len(calls) == 2
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert [event["type"] for event in events] == ["text_delta", "retry", "text_delta", "result"]
    result = events[-1]["answer"]
    assert result["provenance"]["model"] == "spark-x2.6"
    identifier = result["record_id"]
    assert client.get(f"/api/diagnosis-records/{identifier}").status_code == 200
    assert stranger.get(f"/api/diagnosis-records/{identifier}").status_code == 404
    report = client.post("/api/group-report", json={"record_id": identifier, "snapshot": snapshot})
    assert report.status_code == 200
    assert "模型路线解读" in report.json()["content"]


def test_workbench_api_limits_access_to_local_client():
    async def check_external_client():
        transport = httpx.ASGITransport(app=bridge.app, client=("192.0.2.8", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8180") as external:
            assert (await external.get("/api/agent/sessions")).status_code == 403

    asyncio.run(check_external_client())
    local = TestClient(bridge.app, base_url="http://127.0.0.1:8180")
    assert local.get("/api/group-scenario/baseline", headers={"Origin": "https://example.com"}).status_code == 403


def test_sessions_validate_size_and_keep_concurrent_updates(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(bridge, "HISTORY_FILE", tmp_path / "history.json")
    client = TestClient(bridge.app)
    assert client.post("/api/agent/sessions", json={"id": "oversized", "messages": [{"text": "a" * 49_000}]}).status_code == 422
    assert client.post("/api/agent/sessions", content=b"x" * 513_000).status_code == 413

    def save(index):
        return client.post("/api/agent/sessions", json={"id": str(index)}).status_code

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(save, range(16))) == [200] * 16
    assert len(client.get("/api/agent/sessions").json()["sessions"]) == 16


@pytest.mark.parametrize(("script", "expected"), [
    ('print(\'{"type":"final","text":"ok"}\', flush=True)', '"type": "final"'),
    ('print("x" * 1_100_000, flush=True)', "单条输出过长"),
    ('import time; time.sleep(10)', "已停止"),
])
def test_stream_emits_terminal_events(monkeypatch, script, expected):
    monkeypatch.setattr(bridge, "_workbench_context", lambda *_: ("", None))
    monkeypatch.setattr(bridge, "AGENT_TIMEOUT", 2)
    monkeypatch.setattr(bridge, "_agent_command", lambda *_args, **_kwargs: (
        [sys.executable, "-u", "-c", "import sys; sys.stdin.read(); " + script], {}
    ))
    response = TestClient(bridge.app).post("/api/agent/stream", json={"message": "本机测试", "task_id": "stub"})
    assert response.status_code == 200
    assert '"type": "task"' in response.text and expected in response.text
    assert "stub" not in bridge.ACTIVE_TASKS


def test_cancel_releases_stream_task(monkeypatch):
    monkeypatch.setattr(bridge, "_workbench_context", lambda *_: ("", None))
    monkeypatch.setattr(bridge, "_agent_command", lambda *_args, **_kwargs: (
        [sys.executable, "-u", "-c", "import time; time.sleep(30)"], {}
    ))

    async def run_and_cancel():
        response = await bridge.agent_stream(bridge.AgentRequest(message="本机测试", task_id="cancel-stub"))
        events = response.body_iterator
        assert '"type": "task"' in await anext(events)
        assert (await bridge.cancel_agent("cancel-stub"))["ok"]
        remaining = [event async for event in events]
        assert any('"type": "cancelled"' in event for event in remaining)
        assert "cancel-stub" not in bridge.ACTIVE_TASKS

    asyncio.run(run_and_cancel())


def test_provider_and_artifact_boundaries(tmp_path, monkeypatch):
    assert _valid_endpoint("https://api.example.com/v1")
    assert _valid_endpoint("http://127.0.0.1:11434/v1")
    assert not _valid_endpoint("https://192.168.0.2/v1")
    assert not _valid_endpoint("http://api.example.com/v1")
    monkeypatch.setattr(bridge, "OUTPUTS", tmp_path / "outputs")
    (tmp_path / "outside.md").write_text("private")
    assert TestClient(bridge.app).get("/api/agent/artifact", params={"path": "../outside.md"}).status_code == 404
