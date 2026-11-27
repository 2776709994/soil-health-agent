from fastapi.testclient import TestClient

from engine.mcp_server import soil_analyze_case
from engine.report import build_two_year_plan
from server.analysis import AnalysisRequest, agent_context
from server.main import app

client = TestClient(app)


def analyze(**body):
    response = client.post("/api/analysis", json=body)
    assert response.status_code == 200
    return response.json()


def test_teacher_defaults_are_separate_from_editable_scenario():
    defaults = client.get("/api/analysis/defaults").json()
    assert [p["ece"] for p in defaults["plots"]] == [2.1, 3.2, 4.0, 5.0, 5.8]
    assert analyze()["plots"][3]["calculation"]["mass_t"] == 8213.33
    defaults["plots"][3]["bd"] = 1.50
    assert analyze(**defaults)["plots"][3]["calculation"]["mass_t"] == 8000.0
    assert client.get("/api/analysis/defaults").json()["plots"][3]["bd"] == 1.54


def test_equal_ece_with_different_drainage_changes_route():
    defaults = client.get("/api/analysis/defaults").json()
    assert analyze(**defaults)["plots"][2]["recommendation"] == "B+淋洗"
    defaults["plots"][2]["drainage"] = "较差"
    plot = analyze(**defaults)["plots"][2]
    assert plot["ece"] == 4.0
    assert plot["recommendation"] == "先排水"
    assert plot["drainage_key"] == "poor"


def test_method_missing_blocks_salinity_and_invalid_input_blocks_analysis():
    blocked = analyze(ec_method=None)
    assert blocked["status"] == "conditional"
    assert blocked["plots"][2]["salt_class"] == "不可评价"
    assert blocked["plots"][2]["yield_potential"] is None
    assert "盐分" not in blocked["plots"][2]["limits"]
    assert all(row["route"] == "HOLD" for row in blocked["portfolio"]["rows"])
    assert analyze(plots=[])["status"] == "invalid"
    assert analyze(units={"ece": "mS/m"})["status"] == "invalid"


def test_plan_changes_only_when_water_crosses_capacity():
    base = analyze()
    reduced = analyze(scenario="reduced")
    assert (base["water_cap"], reduced["water_cap"]) == (40, 30)
    assert base["plots"][2]["recommendation"] == "B+淋洗"
    assert reduced["plots"][2]["recommendation"] == "A+覆盖/耐盐"
    assert base["portfolio"]["water_m3_by_year"] == [1360, 1360]
    assert reduced["portfolio"]["water_m3_by_year"] == [0, 0]
    assert base["portfolio"]["total_cny"] != reduced["portfolio"]["total_cny"]
    under_cap = analyze(scenario="reduced", planned_water_m3_mu_year=27)
    assert under_cap["plots"][2]["recommendation"] == "B+淋洗"
    assert under_cap["portfolio"]["water_m3_by_year"] == [1080, 1080]


def test_shortage_budget_and_calculated_water_use_live_inputs():
    constrained = analyze(straw_supply_t=10, budget_cny=100_000)
    assert constrained["status"] == "conditional"
    # 两个 A 地块两年共需 32 t 干秸秆，S03 还需 8/0.30≈26.6667 t，供应 10 t。
    assert constrained["portfolio"]["resources"]["straw"]["shortage_dry_t"] == 48.6667
    assert not constrained["portfolio"]["within_budget"]
    computed = analyze(net_crop_water_m3_mu_year=400, normal_irrigation_m3_mu_year=350)
    assert computed["water"]["extra_m3_per_mu_year"] == 79.4
    assert computed["water"]["within_cap"] is False
    assert computed["plots"][2]["recommendation"] == "A+覆盖/耐盐"


def test_report_and_agent_reuse_the_same_case():
    inputs = {"scenario": "reduced", "straw_supply_t": 18.0, "planned_water_m3_mu_year": 24.0}
    web = analyze(**inputs)
    assert web["decision"] == soil_analyze_case(inputs)["decision"]
    assert web["portfolio"] == soil_analyze_case(inputs)["portfolio"]
    assert web["report_markdown"] == build_two_year_plan(inputs=inputs)
    context = agent_context(AnalysisRequest(**inputs))
    assert '"straw_supply_t":18.0' in context
    assert f"{web['portfolio']['total_cny']:,.2f}" in context


def test_non_finite_submission_returns_a_validation_response():
    response = client.post("/api/analysis", content=b'{"planned_water_m3_mu_year":NaN}',
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    defaults = client.get("/api/analysis/defaults").json()
    defaults["plots"][2]["esp"] = 120
    invalid = analyze(**defaults)
    assert invalid["status"] == "invalid"
    assert any(error["plot_id"] == "S03" and error["field"] == "esp" for error in invalid["qc"]["errors"])
