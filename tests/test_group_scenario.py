from types import SimpleNamespace

from fastapi.testclient import TestClient

from engine import group_workbench as group
from engine.mcp_server import soil_compare_routes, soil_write_report
from server import home_analysis
from server.main import app


def test_analysis_records_and_exports_use_submitted_scenario(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(group, "GROUP_OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(home_analysis, "active_provider", lambda: ({}, "configured"))

    def analyze_model(_provider, _key, content, eligible):
        assert group.HomeSnapshot.model_validate_json(content).params["waterCap"] == 30
        assert not eligible
        return home_analysis.ModelNotes(
            preferred_route=None,
            routes={key: "条件性建议" for key in group.ROUTES},
            next_steps="补测",
        )

    monkeypatch.setattr(home_analysis, "_model_answer", analyze_model)
    snapshot = group.baseline_snapshot("reduced")
    client = TestClient(app)
    result = client.post("/api/home-analysis", json=snapshot.model_dump())
    assert result.status_code == 200, result.text
    identifier = result.json()["record_id"]
    records = client.get("/api/diagnosis-records").json()["records"]
    assert records[0]["id"] == identifier
    detail = client.get(f"/api/diagnosis-records/{identifier}").json()
    assert detail["snapshot"] == snapshot.model_dump()
    assert detail["answer"]["next_steps"] == "补测"

    result = client.post("/api/group-report", json={"record_id": identifier, "snapshot": snapshot.model_dump()})
    assert result.status_code == 200, result.text
    report = result.json()
    assert "30 m³/(亩·年)" in report["content"]
    assert all(route in report["content"] for route in group.ROUTES.values())
    assert "本次 Agent 路线说明" in report["content"]
    assert (group.GROUP_OUTPUT_DIR / report["filename"]).read_text(encoding="utf-8") == report["content"]
    assert client.post("/api/group-report", json={
        "record_id": identifier, "snapshot": group.baseline_snapshot().model_dump(),
    }).status_code == 409


def test_bound_mcp_tools_take_precedence_over_legacy_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(group, "GROUP_OUTPUT_DIR", tmp_path / "outputs")
    snapshot = group.baseline_snapshot("reduced")
    identifier = group.save_snapshot(snapshot)
    request = SimpleNamespace(headers={group.SCENARIO_HEADER: identifier})
    context = SimpleNamespace(request_context=SimpleNamespace(request=request))

    comparison = soil_compare_routes(scenario="base", inputs={}, ctx=context)
    assert comparison["params"]["waterCap"] == 30
    assert [item["key"] for item in comparison["routes"]] == list(group.ROUTES)
    report = soil_write_report(inputs={}, ctx=context)
    assert "30 m³/(亩·年)" in (group.GROUP_OUTPUT_DIR / report["filename"]).read_text(encoding="utf-8")
    assert soil_compare_routes()["params"]["waterCap"] == 40
