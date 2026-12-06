import json
import subprocess
from types import SimpleNamespace

from fastapi.testclient import TestClient

from engine import group_workbench as group
from engine.mcp_server import soil_analyze_case, soil_compare_routes, soil_write_report
from server import home_analysis
from server.main import app


def test_single_plot_quality_failure_keeps_other_results():
    script = """
const { baselineSnapshot } = require('./engine/group-calculator.js');
const snapshot = baselineSnapshot('base', draft => { draft.plots[0].pH = 12; });
console.log(JSON.stringify(snapshot));
"""
    result = subprocess.run(["node", "-e", script], cwd=group.BASE, capture_output=True, check=True, timeout=10)
    snapshot = group.HomeSnapshot.model_validate_json(result.stdout)

    assert snapshot.qc[0]["plotId"] == "S01" and snapshot.qc[0]["field"] == "pH"
    assert snapshot.plots[0]["qcBlocked"] and snapshot.plots[0]["ece2"] is None
    assert all(not plot["qcBlocked"] and plot["ece2"] is not None for plot in snapshot.plots[1:])
    assert snapshot.totals["designReached"] is None and not snapshot.halted["input"]
    assert not group.eligible_routes(snapshot)
    report = group.render_group_report(snapshot, "two_year_plan")
    assert "S01 pH" in report and "S05 预计两年后 ECe 3.50" in report


def test_partial_record_can_be_listed_and_model_input_keeps_known_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    raw = group.baseline_snapshot().model_dump()
    raw["halted"]["partial"] = True
    raw["params"].pop("waterCap")
    raw["params"]["custom_text"] = "client annotation"
    raw["plots"][0]["main"].append("client annotation")
    snapshot = group.HomeSnapshot.model_validate(raw)
    group.save_analysis(snapshot, group.HomeAnalysis(summary="质控", routes={}, next_steps="补录供水上限"))
    records = TestClient(app).get("/api/diagnosis-records").json()["records"]
    assert records[0]["params"]["waterCap"] is None
    assert "client annotation" not in json.dumps(snapshot.model_data())
    assert "client annotation" not in snapshot.for_agent_tools().as_json()


def test_baseline_routes_and_area_based_investments():
    baseline = group.baseline_snapshot()
    actual = {route["key"]: round(route["water"], 2) for route in baseline.schemes}
    assert actual == {"A": 15107.29, "B": 15107.29, "C": 14507.32, "D": 14507.32}
    assert round(baseline.totals["costTotal"], 2) == 383046.92
    script = """
const calculator = require('./engine/group-calculator.js');
const snapshot = calculator.baselineSnapshot('base', draft => { draft.plots[4].area = 60; });
console.log(JSON.stringify(snapshot));
"""
    result = subprocess.run(["node", "-e", script], cwd=group.BASE, capture_output=True, check=True, timeout=10)
    changed = group.HomeSnapshot.model_validate_json(result.stdout)
    items = {line["name"]: line for line in changed.totals["costLines"]}
    assert (items["暗管排水"]["quantity"], items["暗管排水"]["amount"]) == (100, 120000)
    assert items["耐盐品种"]["quantity"] == 220
    assert "| 暗管排水 | 100.0 亩 |" in group.render_group_report(changed, "two_year_plan")


def test_analysis_records_and_exports_use_submitted_scenario(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(group, "GROUP_OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(home_analysis, "active_provider", lambda: ({}, "configured"))

    def analyze_model(_provider, _key, content, eligible):
        assert json.loads(content)["params"]["waterCap"] == 30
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
    assert detail["answer"]["sections"] == group.analysis_sections(snapshot).model_dump()

    result = client.post("/api/group-report", json={"record_id": identifier, "snapshot": snapshot.model_dump()})
    assert result.status_code == 200, result.text
    report = result.json()
    assert "30 m³/(亩·年)" in report["content"]
    assert all(route in report["content"] for route in group.ROUTES.values())
    assert "本次 Agent 路线说明" in report["content"]
    assert all(f"## {title}\n" in report["content"] for title in ("依据", "计算", "限制", "下一步"))
    assert report["conditional"] is True
    assert "条件性诊断与调整建议" in report["content"]
    for table in ("土壤限制因素表", "路线比较表", "投入产出与费用表", "两年计划与监测表"):
        assert f"### {table}\n" in report["content"]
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


def test_required_water_and_salt_model_results_remain_distinct(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    snapshot = group.baseline_snapshot("reduced")
    identifier = group.save_snapshot(snapshot)
    request = SimpleNamespace(headers={group.SCENARIO_HEADER: identifier})
    context = SimpleNamespace(request_context=SimpleNamespace(request=request))

    analysis = soil_analyze_case(ctx=context)
    assert [step["id"] for step in analysis["workflow"]] == list(group.WORKFLOW_STAGES)
    scheme = next(route for route in analysis["routes"] if route["key"] == "D")
    assert "1/5" in scheme["ece_target_result"]
    assert "0/5" in scheme["water_requirement_result"]
    assert scheme["designReached"] == 0 and "0/5" in scheme["design_target_result"]
    assert analysis["checkpoints"]["d3"]["status"] == "blocked"
    assert all(plot["waterMeetsNeed"] is False for plot in analysis["plots"])
    assert not analysis["eligible_routes"]
    assert any("供水约束下需调整" in text for text in analysis["sections"]["limitations"])


def test_archived_snapshot_without_workflow_can_still_be_exported(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(group, "GROUP_OUTPUT_DIR", tmp_path / "outputs")
    legacy = group.baseline_snapshot().model_dump(exclude={"workflow", "checkpoints", "monitoring"})
    for plot in legacy["plots"]:
        plot.pop("waterNeeded", None)
        plot.pop("waterMeetsNeed", None)
        plot.pop("designReached", None)
        plot.pop("ruleIds", None)
    for scheme in legacy["schemes"]:
        scheme.pop("waterSatisfied", None)
        scheme.pop("designReached", None)
    legacy["totals"].pop("waterSatisfied", None)
    legacy["totals"].pop("designReached", None)
    snapshot = group.HomeSnapshot.model_validate(legacy)
    answer = group.HomeAnalysis(summary="历史分析", routes={}, next_steps="核查排水")
    record = group.save_analysis(snapshot, answer)
    _, stored, old_answer = group.read_analysis(record["id"])
    assert stored.workflow is None and stored.checkpoints is None and old_answer.sections is None
    assert stored.as_json() == snapshot.as_json()
    report = group.write_group_report(stored, answer=old_answer)
    assert "存档未记录需水核对" in report["content"]
    assert "历史分析" in report["content"]


def test_missing_input_reports_quality_block_at_normal_entrypoints():
    snapshot = group.baseline_snapshot().model_dump()
    snapshot["params"]["waterCap"] = None
    snapshot["halted"]["input"] = True
    client = TestClient(app)
    for endpoint, payload in (
        ("/api/home-analysis", snapshot),
        ("/api/group-report", {"snapshot": snapshot}),
        ("/api/chat/stream", {"message": "请按当前情景分析", "home_scenario": snapshot}),
        ("/api/agent/stream", {"message": "请按当前情景分析", "home_scenario": snapshot}),
    ):
        response = client.post(endpoint, json=payload)
        assert response.status_code == 422
        assert "未通过质控" in response.json()["detail"]


def test_quality_gate_saves_a_sampling_report_without_contacting_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(group, "GROUP_DB", tmp_path / "scenarios.sqlite3")
    monkeypatch.setattr(group, "GROUP_OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(home_analysis, "active_provider", lambda: ({}, ""))
    snapshot = group.baseline_snapshot().model_dump()
    snapshot["params"]["ecMethod"] = "unknown"
    snapshot["halted"].update(diagnosis=True, salinity=True, water=True, gypsum=True, cost=True)
    for point in snapshot["checkpoints"].values():
        point.update(status="blocked", detail="EC 测定方法待确认。")
    client = TestClient(app)
    result = client.post("/api/home-analysis", json=snapshot)
    assert result.status_code == 200, result.text
    record_id = result.json()["record_id"]
    report = client.post("/api/group-report", json={"record_id": record_id}).json()["content"]
    assert "质控记录与补测建议" in report
    assert "待确认" in report
    assert "路线比较表" not in report


def test_strict_monitoring_record_stores_a_result_without_a_target():
    snapshot = group.baseline_snapshot().model_dump()
    snapshot["mode"] = "strict"
    snapshot["params"]["ET"] = None
    snapshot["halted"].update(water=True, gypsum=True, cost=True)
    snapshot["monitoring"] = {"plotId": "S05", "ece": 5.1, "target": None, "reached": None}
    parsed = group.HomeSnapshot.model_validate(snapshot)
    restored = group.HomeSnapshot.model_validate_json(parsed.as_json())
    assert restored.monitoring == group.MonitoringResult(plotId="S05", ece=5.1)
    assert any("监测目标待核定" in line for line in group.analysis_sections(restored).limitations)
