import math
from pathlib import Path

from engine.calc import (
    soil_mass,
    material_need,
    leaching,
    gypsum_requirement,
    resource_balance,
    budget_check,
)
from engine.rules import diagnose_all, qc, normalize_plot
from engine.routes import route_compare
from engine.report import write_report


def _plot(**overrides):
    base = {
        "id": "X01", "ph": 8.0, "ece": 3.0, "om": 12, "bd": 1.4,
        "emergence": 70, "drainage": "一般", "area_mu": 40,
    }
    base.update(overrides)
    return base


# ---------- 诊断基线 ----------

def test_base_diagnosis():
    data = diagnose_all()
    assert len(data["plots"]) == 5
    s04 = next(p for p in data["plots"] if p["id"] == "S04")
    assert s04["salt_class"] == "中度"
    assert s04["recommendation"] == "先排水"
    assert "ESP" in s04["missing"]
    assert "R05" in s04["not_evaluable_rule_ids"]


def test_ec_method_blocks_salinity_and_yield():
    data = diagnose_all({"S04": {"ec_method": "EC1:5"}})
    s04 = next(p for p in data["plots"] if p["id"] == "S04")
    statuses = {r["rule_id"]: r["status"] for r in s04["rule_results"]}
    assert statuses["R01"] == "not_evaluable"
    assert statuses["R02"] == "not_evaluable"
    assert statuses["R03"] == "not_evaluable"
    assert s04["salt_class"] == "不可评价"
    assert s04["yield_potential"] is None
    assert s04["ec_method_ok"] is False
    assert s04["blocked"] is True
    assert s04["recommendation"] == "补测 ECe"


def test_ec_method_missing_also_blocks():
    data = diagnose_all({"S03": {"ec_method": None}})
    s03 = next(p for p in data["plots"] if p["id"] == "S03")
    statuses = {r["rule_id"]: r["status"] for r in s03["rule_results"]}
    assert statuses["R02"] == "not_evaluable"
    assert statuses["R03"] == "not_evaluable"
    assert s03["yield_potential"] is None


def test_same_ece_different_drainage():
    base = diagnose_all()
    altered = diagnose_all({"S02": {"drainage": "较差", "drainage_key": "poor"}})
    s02_base = next(p for p in base["plots"] if p["id"] == "S02")
    s02_alt = next(p for p in altered["plots"] if p["id"] == "S02")
    assert s02_alt["ece"] == s02_base["ece"]
    assert s02_base["recommendation"] == "A/B"
    assert s02_alt["recommendation"] == "先排水"


def test_drainage_label_only_is_normalized():
    data = diagnose_all({"S02": {"drainage": "较差"}})
    s02 = next(p for p in data["plots"] if p["id"] == "S02")
    assert s02["drainage_key"] == "poor"
    assert s02["drainage"] == "较差"
    assert s02["recommendation"] == "先排水"


# ---------- QC ----------

def test_qc_accepts_valid_custom_plot_and_normalizes_drainage():
    result = qc([_plot(drainage="较差")])
    assert result["passed"] is True
    assert result["normalized_plots"][0]["drainage_key"] == "poor"
    assert result["normalized_plots"][0]["drainage"] == "较差"


def test_qc_rejects_non_finite_negative_and_out_of_range():
    plots = [
        _plot(id="X10", ece=float("nan")),
        _plot(id="X11", ph=12.5, area_mu=-1),
        _plot(id="X12", bd=2.4, emergence=180),
    ]
    result = qc(plots)
    issues = {(e["plot_id"], e["field"], e["issue"]) for e in result["errors"]}
    assert ("X10", "ece", "non_finite") in issues
    assert ("X11", "ph", "out_of_range") in issues
    assert ("X11", "area_mu", "negative") in issues
    assert ("X12", "bd", "out_of_range") in issues
    assert ("X12", "emergence", "out_of_range") in issues
    assert result["passed"] is False


def test_qc_rejects_missing_and_bad_enum():
    broken = _plot()
    del broken["om"]
    result = qc([broken, _plot(id="X02", drainage="积水")])
    issues = {(e["plot_id"], e["field"], e["issue"]) for e in result["errors"]}
    assert ("X01", "om", "missing") in issues
    assert ("X02", "drainage", "enum_invalid") in issues


def test_qc_detects_enum_conflict_and_unit_mismatch():
    conflict = normalize_plot(_plot(drainage="较差", drainage_key="good"))[1]
    assert conflict[0]["issue"] == "enum_conflict"

    result = qc([_plot()], units={"ece": "uS/cm"})
    assert any(e["issue"] == "unit_mismatch" for e in result["errors"])


def test_qc_method_error():
    result = qc([_plot()], ec_method="EC1:5")
    assert any(e["field"] == "ec_method" and e["issue"] == "method_not_ECe" for e in result["errors"])


# ---------- 淋洗 ----------

def test_lr_is_irrigation_ratio_not_volume():
    water = leaching("S03")
    assert abs(water["LR"] - 0.0684) < 1e-4
    assert "per_mu_m3_year" not in water
    assert "root_depth_m" not in water
    assert "比例" in water["lr_basis"]
    assert water["needs_net_demand"] is True
    assert water["extra_m3_per_mu_year"] is None


def test_additional_water_formula_when_net_demand_given():
    water = leaching("S03", net_demand_m3_per_mu=200, applied_m3_per_mu=200)
    assert water["status"] == "budgeted"
    assert abs(water["extra_m3_per_mu_year"] - 14.7) < 0.05
    assert water["total_m3_per_mu_year"] == 214.7
    assert water["needs_net_demand"] is False


def test_no_extra_water_when_applied_already_enough():
    water = leaching("S03", net_demand_m3_per_mu=150, applied_m3_per_mu=300)
    assert water["extra_m3_per_mu_year"] == 0.0


def test_planned_water_vs_cap_base_and_reduced():
    base = leaching("S03")
    assert base["cap_m3_per_mu_year"] == 40
    assert base["planned_m3_per_mu_year"] == 34
    assert base["planned_within_cap"] is True

    reduced = leaching("S03", scenario="reduced")
    assert reduced["cap_m3_per_mu_year"] == 30
    assert reduced["planned_within_cap"] is False
    assert reduced["planned_gap_m3_per_mu_year"] == 4.0


def test_invalid_lr_inputs():
    assert leaching("S03", target_ece=0.1)["status"] == "invalid"
    assert leaching("S03", net_demand_m3_per_mu=200)["status"] == "invalid"


def test_cap_propagates_into_rules():
    def r09(data, plot_id):
        plot = next(p for p in data["plots"] if p["id"] == plot_id)
        return next(r for r in plot["rule_results"] if r["rule_id"] == "R09")

    base = diagnose_all()
    reduced = diagnose_all(scenario="reduced")
    assert reduced["cap_m3_per_mu_year"] == 30
    assert r09(base, "S03")["status"] == "not_triggered"
    assert r09(reduced, "S03")["status"] == "triggered"
    assert "30" in r09(reduced, "S03")["conclusion"]


# ---------- 路线与摘要一致性 ----------

def test_s03_route_matches_decision_in_both_scenarios():
    for scenario in ("base", "reduced"):
        compare = route_compare(scenario)
        s03 = next(p for p in compare["plot_plan"] if p["plot_id"] == "S03")
        assert s03["route"] in compare["decision"]
        assert compare["summary"] == compare["decision"]
        assert compare["water"]["cap_m3_per_mu_year"] == compare["cap_m3_per_mu_year"]
        assert all(p["route"] in compare["decision"] for p in compare["plot_plan"])


def test_reduced_scenario_changes_s03_route():
    base = route_compare("base")
    reduced = route_compare("reduced")
    base_s03 = next(p for p in base["plot_plan"] if p["plot_id"] == "S03")
    red_s03 = next(p for p in reduced["plot_plan"] if p["plot_id"] == "S03")
    assert base_s03["route"].startswith("B")
    assert red_s03["route"].startswith("A")
    assert "30" in red_s03["route"]


def test_preconditions_keep_drainage_requirement():
    data = diagnose_all()
    s01 = next(p for p in data["plots"] if p["id"] == "S01")
    assert any("排水去向" in item for item in s01["preconditions"])

    confirmed = diagnose_all({"S01": {"drainage_destination": "排入干沟（学生模拟）"}})
    s01b = next(p for p in confirmed["plots"] if p["id"] == "S01")
    assert not any("排水去向" in item for item in s01b["preconditions"])
    assert s01b["preconditions"]


# ---------- 石膏 ----------

def test_sodicity_missing_and_gypsum_refused():
    data = diagnose_all()
    s05 = next(p for p in data["plots"] if p["id"] == "S05")
    r05 = next(r for r in s05["rule_results"] if r["rule_id"] == "R05")
    assert r05["status"] == "not_evaluable"
    result = gypsum_requirement(cec_cmol_kg=None, esp_percent=None)
    assert result["status"] == "refused"
    assert "SAR" in result["missing"]


def test_gypsum_formula_example():
    result = gypsum_requirement(cec_cmol_kg=20, esp_percent=20, target_esp_percent=5)
    assert result["status"] == "conditional"
    assert abs(result["GR_kg_ha"] - 7946.4) < 0.2
    assert abs(result["pure_gypsum_t_ha"] - 7.946) < 0.005
    assert result["product_t_ha"] is None
    assert "0.86" in result["formula"]


def test_gypsum_uses_plot_bulk_density():
    result = gypsum_requirement(plot_id="S03", cec_cmol_kg=20, esp_percent=20)
    assert result["rho_b_g_cm3"] == 1.48
    assert abs(result["pure_gypsum_t_ha"] - 7.637) < 0.005


def test_gypsum_separates_pure_and_product():
    result = gypsum_requirement(cec_cmol_kg=20, esp_percent=20, product_purity=0.9)
    assert abs(result["pure_gypsum_t_ha"] - 7.946) < 0.005
    assert abs(result["product_t_ha"] - 8.829) < 0.005


def test_gypsum_rejects_invalid_inputs():
    assert gypsum_requirement(cec_cmol_kg=-1, esp_percent=20)["status"] == "invalid"
    assert gypsum_requirement(cec_cmol_kg=20, esp_percent=20, product_purity=1.5)["status"] == "invalid"


# ---------- 材料换算 ----------

def test_s04_mass_and_per_mu():
    mass = soil_mass("S04")
    assert mass["M_t"] == 8213.3
    assert mass["per_mu_t"] == 205.3


def test_material_conversion():
    need = material_need("S03", rate_t_per_ha=3.0, raw_to_product_yield=0.3)
    assert need["status"] == "ok"
    assert need["product_t"] == 8.0
    assert abs(need["raw_material_t"] - 26.67) < 0.02


def test_material_dry_wet_basis():
    need = material_need("S03", rate_t_per_ha=3.0, raw_to_product_yield=0.3,
                         moisture_fraction=0.2)
    assert need["product_t"] == 8.0
    assert need["product_wet_t"] == 10.0
    assert abs(need["raw_material_wet_t"] - 33.33) < 0.02


def test_material_validation():
    assert material_need("S03", rate_t_per_ha=3.0, raw_to_product_yield=1.5)["status"] == "invalid"
    assert material_need("S03", rate_t_per_ha=3.0, raw_to_product_yield=0)["status"] == "invalid"
    assert material_need("S03", rate_t_per_ha=3.0, moisture_fraction=1.0)["status"] == "invalid"
    assert material_need("S03", rate_t_per_ha=-1)["status"] == "invalid"
    assert material_need("S03", rate_t_per_ha=3.0, rate_fraction=0.1)["status"] == "invalid"
    assert material_need("S03")["status"] == "need_rate"


def test_material_fraction_basis():
    need = material_need("S04", rate_fraction=0.001, raw_to_product_yield=0.3)
    assert need["status"] == "ok"
    assert abs(need["product_t"] - 8.21) < 0.02
    assert abs(need["raw_material_t"] - 27.38) < 0.05


# ---------- 资源与预算 ----------

def test_resources_base_and_reduced():
    base = resource_balance("base")
    assert base["biochar_t"] == 24.0
    assert base["plots_covered_by_biochar"] == 3.0
    assert base["plots_covered_by_manure"] == 5.0
    assert base["resource_gap"]["biochar"] == "不足"
    assert base["planned_exceeds_cap"] is False
    reduced = resource_balance("reduced")
    assert reduced["water_cap_m3_per_mu_year"] == 30
    assert reduced["resource_gap"]["water"] == "受限"
    assert reduced["planned_exceeds_cap"] is True


def test_routes_and_budget():
    base = route_compare("base")
    assert len(base["routes"]) == 3
    c = next(route for route in base["routes"] if route["id"] == "C")
    assert c["ledger"]["fees_cny"]["drainage"] == 96_000
    assert c["ledger"]["budget_cny"] == 600_000
    assert budget_check("reduced")["scenario"] == "reduced"

    reduced = route_compare("reduced")
    b = next(route for route in reduced["routes"] if route["id"] == "B")
    assert not b["ledger"]["within_water_cap"]
    assert reduced["portfolio"]["within_water_cap"]


def test_route_scenario_validation():
    try:
        route_compare("dry")
    except ValueError as exc:
        assert "base" in str(exc) and "reduced" in str(exc)
    else:
        raise AssertionError("should reject unknown scenario")


# ---------- 报告 ----------

def test_report_written(tmp_path: Path):
    result = write_report("two_year_plan", output_dir=tmp_path)
    path = Path(result["path"])
    assert path.exists()
    text = path.read_text(encoding="utf-8")
    assert "两年" in text
    assert "ESP" in text
    assert "监测" in text
    assert "教学模拟" in text
    assert "前置条件" in text


def test_report_uses_ratio_and_cap(tmp_path: Path):
    result = write_report("two_year_plan", output_dir=tmp_path)
    text = Path(result["path"]).read_text(encoding="utf-8")
    assert "灌溉水淋洗比例" in text
    assert "不能乘根层厚度" in text
    assert "34" in text
    assert "0.86" in text
    reduced = write_report("two_year_plan", "reduced", output_dir=tmp_path)
    reduced_text = Path(reduced["path"]).read_text(encoding="utf-8")
    assert "30" in reduced_text
    assert "超限" in reduced_text


def test_summary_matches_plot_plan(tmp_path: Path):
    result = write_report("summary", "reduced", output_dir=tmp_path)
    text = Path(result["path"]).read_text(encoding="utf-8")
    compare = route_compare("reduced")
    assert compare["decision"] in text
    for item in compare["plot_plan"]:
        assert item["route"] in text
