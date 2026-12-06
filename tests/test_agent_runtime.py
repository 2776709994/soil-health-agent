import asyncio
from concurrent.futures import ThreadPoolExecutor
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from server import main as bridge
from server.providers import _valid_endpoint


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
