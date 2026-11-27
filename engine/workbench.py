"""工作台交互分析，供 HTTP、MCP 和报告共用。"""
from __future__ import annotations

from typing import Any

from .calc import leaching
from .case_data import (
    BUDGET_CNY, DEPTH_M, EC_METHOD, ECW_DS_M, MANURE_T, MU_M2, PLOTS, ROUTES,
    SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR, STRAW_T, water_cap,
)
from .ledger import investment_ledger
from .rules import FIELD_RANGES, FIELD_UNITS, diagnose_plot, qc


PLOT_FIELDS = ("id", *FIELD_RANGES, "drainage")
LIMITS_BY_RULE = {"R02": "盐分", "R04": "碱度", "R05": "钠化", "R06": "有机质", "R07": "结构", "R08": "排水"}
MATERIAL_LABELS = {"straw": "秸秆", "manure": "腐熟粪肥", "compost": "秸秆堆肥", "biochar": "秸秆生物炭"}


def default_inputs() -> dict[str, Any]:
    return {
        "scenario": "base",
        "plots": [{key: plot[key] for key in PLOT_FIELDS} for plot in PLOTS],
        "ec_method": EC_METHOD,
        "units": dict(FIELD_UNITS),
        "ecw": ECW_DS_M,
        "target_ece": 2.5,
        "planned_water_m3_mu_year": SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
        "net_crop_water_m3_mu_year": None,
        "normal_irrigation_m3_mu_year": None,
        "straw_supply_t": STRAW_T,
        "manure_supply_t": MANURE_T,
        "budget_cny": BUDGET_CNY,
    }


def _allocation(plot: dict, route: str, water: float) -> dict:
    return {
        "plot_id": plot["id"], "area_mu": plot["area_mu"], "route": route,
        "conditional": route in {"A", "B", "C"},
        "water_m3_mu_by_year": [water, water] if route == "B" else [0.0, 0.0],
    }


def _calculation(plot: dict, water: dict) -> dict:
    area = plot["area_mu"]
    density = plot["bd"]
    return {
        "area_m2": round(area * MU_M2, 2),
        "depth_m": DEPTH_M,
        "density_t_m3": density,
        "mass_t": round(area * MU_M2 * DEPTH_M * density, 2),
        "mass_t_per_mu": round(MU_M2 * DEPTH_M * density, 2),
        "water": water,
    }


def analyze_case(**inputs: Any) -> dict[str, Any]:
    settings = default_inputs()
    unknown = set(inputs) - settings.keys()
    if unknown:
        raise ValueError(f"未知分析条件：{', '.join(sorted(unknown))}")
    settings.update(inputs)
    scenario = settings["scenario"]
    if scenario not in ("base", "reduced"):
        raise ValueError("供水情景仅支持 base 和 reduced")
    cap = water_cap(scenario)
    records = settings["plots"]
    if not isinstance(records, list) or any(not isinstance(plot, dict) for plot in records):
        raise ValueError("地块数据须为对象列表")
    method, units = settings["ec_method"], settings["units"]
    if (method is not None and not isinstance(method, str)) or (units is not None and not isinstance(units, dict)):
        raise ValueError("EC 测定方法和单位信息格式无效")
    plot_fields = (*PLOT_FIELDS, "drainage_key", "esp", "sar", "cec", "drainage_destination", "ions_provided", "material_tested")
    records = [{key: plot[key] for key in plot_fields if key in plot} for plot in records]
    check = qc(records, ec_method=method, units=units)
    normalized_plots = check.pop("normalized_plots")
    errors = check["errors"]
    if not records and not any(error["field"] == "plots" for error in errors):
        errors.append({"plot_id": "all", "field": "plots", "issue": "missing"})
    seen = set()
    for plot in normalized_plots:
        pid = plot.get("id")
        if not isinstance(pid, str) or not pid.strip() or len(pid) > 48 or any(mark in pid for mark in "|\r\n"):
            if pid:
                errors.append({"plot_id": str(pid), "field": "id", "issue": "invalid"})
        elif pid in seen:
            errors.append({"plot_id": pid, "field": "id", "issue": "duplicate"})
        else:
            seen.add(pid)
        if plot.get("area_mu") == 0:
            errors.append({"plot_id": pid, "field": "area_mu", "issue": "out_of_range"})
    check["passed"] = not errors
    result = {"scenario": scenario, "water_cap": cap, "qc": check}
    if errors and any(error["field"] != "ec_method" for error in errors):
        return {**result, "status": "invalid", "plots": [], "routes": [], "portfolio": None,
                "water": None, "decision": "请处理质控问题后重新分析。", "report_markdown": None}

    water = leaching(
        "S03", scenario=scenario, target_ece=settings["target_ece"], ecw=settings["ecw"],
        planned_m3_per_mu=settings["planned_water_m3_mu_year"],
        net_demand_m3_per_mu=settings["net_crop_water_m3_mu_year"],
        applied_m3_per_mu=settings["normal_irrigation_m3_mu_year"],
    )
    result["water"] = water
    if water["status"] == "invalid":
        errors.append({"plot_id": "all", "field": "water", "issue": water["reason"]})
        check["passed"] = False
        return {**result, "status": "invalid", "plots": [], "routes": [], "portfolio": None,
                "decision": "请处理用水参数问题后重新分析。", "report_markdown": None}

    water_for_plan = water["extra_m3_per_mu_year_unrounded"]
    if water_for_plan is None:
        water_for_plan = settings["planned_water_m3_mu_year"]
    plots = [
        diagnose_plot(
            plot, scenario=scenario, ec_method=settings["ec_method"],
            esp=plot.get("esp"), sar=plot.get("sar"), cec=plot.get("cec"),
            drainage_destination=plot.get("drainage_destination"),
            ions_provided=plot.get("ions_provided", False), material_tested=plot.get("material_tested", False),
            planned_m3_per_mu=water_for_plan, target_ece=settings["target_ece"], ecw=settings["ecw"],
            water_basis="按 N/I 估算的新增量" if water["status"] == "budgeted" else "学生模拟计划投水",
        )
        for plot in normalized_plots
    ]
    for plot in plots:
        sodicity = next(rule["status"] for rule in plot["rule_results"] if rule["rule_id"] == "R05")
        plot["sodicity"] = {"triggered": "触发钠化判据", "not_triggered": "未触发判据", "not_evaluable": "待测"}[sodicity]
        plot["limits"] = [LIMITS_BY_RULE[rule] for rule in plot["triggered_rule_ids"] if rule in LIMITS_BY_RULE]
        plot["calculation"] = _calculation(plot, {**water, "plot_id": plot["id"]})
    kwargs = {key: settings[key] for key in ("budget_cny", "straw_supply_t", "manure_supply_t")}

    def candidate(plot: dict, route: str) -> str:
        if plot["blocked"]:
            return "HOLD"
        poor = plot["drainage_key"] == "poor"
        if route == "A" and not poor:
            return "A"
        if route == "B" and not poor and plot["ece"] >= 3:
            return "B"
        if route == "C" and poor:
            return "C"
        return "HOLD"

    routes = []
    for route in ROUTES:
        allocations = [_allocation(plot, candidate(plot, route["id"]), water_for_plan) for plot in plots]
        costs = investment_ledger(allocations, water_cap=cap, **kwargs)
        routes.append({
            "id": route["id"], "name": route["name"], "measures": route["measures"],
            "precondition": route["precondition"], "limits": route["limits"],
            "plot_ids": [assignment["plot_id"] for assignment in allocations if assignment["route"] != "HOLD"],
            "treated_area_mu": sum(assignment["area_mu"] for assignment in allocations if assignment["route"] != "HOLD"),
            "ledger": costs,
        })

    routes_by_recommendation = {"A": "A", "A/B": "A", "A+覆盖/耐盐": "A", "B+淋洗": "B", "先排水": "C"}
    allocations = [
        _allocation(plot, routes_by_recommendation.get(plot["recommendation"], "HOLD"), water_for_plan)
        for plot in plots
    ]
    portfolio = investment_ledger(allocations, water_cap=cap, **kwargs)
    portfolio["water_basis"] = ("按提供的 N、I 和稳态 LR 估算的拟新增量" if water["status"] == "budgeted"
                                else "学生模拟的拟新增投水量")
    constraint_issues = [
        f"{MATERIAL_LABELS[key]}干基缺口 {resource['shortage_dry_t']:g} t"
        for key, resource in portfolio["resources"].items() if resource["shortage_dry_t"] > 0
    ]
    if not portfolio["within_budget"]:
        constraint_issues.append(f"两年费用超预算 {-portfolio['budget_remaining_cny']:,.2f} 元")
    if not portfolio["within_water_cap"]:
        constraint_issues.append("有地块的年度拟投水超限")
    portfolio["constraint_issues"] = constraint_issues
    decision = "；".join(f"{plot['id']}：{plot['route']}" for plot in plots)
    result.update(status="ok" if check["passed"] and not constraint_issues else "conditional", plots=plots, routes=routes,
                  portfolio=portfolio, decision=decision)
    result["report_markdown"] = analysis_report(result)
    return result


def analysis_report(result: dict) -> str:
    portfolio = result["portfolio"]
    water = result["water"]
    scenario_name = "基础" if result["scenario"] == "base" else "供水上限降低 25%"
    lines = [
        "# 盐碱化耕地诊断与两年改良方案", "",
        f"{scenario_name}情景。额外水量上限 {result['water_cap']:g} m³/(亩·年)。",
        f"{portfolio['basis']} 水量口径为{portfolio['water_basis']}。", "",
        "## 分地块诊断与建议", "", "| 地块 | 盐分等级 | 主要限制 | 建议及实施前置条件 |",
        "| --- | --- | --- | --- |",
    ]
    for plot in result["plots"]:
        preconditions = "；".join(plot["preconditions"])
        lines.append(f"| {plot['id']} | {plot['salt_class']} | {'、'.join(plot['limits'])} | {plot['route']}。{preconditions} |")
    lines.extend(["", "## 三条路线比较", "", "| 路线 | 措施 | 进入路线的地块 | 两年模拟费用（元） | 实施条件 |",
                  "| --- | --- | --- | ---: | --- |"])
    for route in result["routes"]:
        ids = "、".join(route["plot_ids"]) or "无"
        lines.append(f"| {route['id']} {route['name']} | {route['measures']} | {ids} | {route['ledger']['total_cny']:,.2f} | {route['precondition']} |")
    lines.extend([
        "", "## 方案资源及费用", "",
        f"两年模拟费用 {portfolio['total_cny']:,.2f} 元。预算 {portfolio['budget_cny']:,.2f} 元，余额 {portfolio['budget_remaining_cny']:,.2f} 元。",
        f"稳态灌溉水淋洗比例 LR 为 {water['LR']:.4f}，不能乘根层厚度当作年水量。",
        f"学生模拟计划投水 {water['planned_m3_per_mu_year']:g} m³/(亩·年)"
        + ("，超限。" if not water["planned_within_cap"] else "，未超限。"),
        "有 ESP 和 CEC 时，可按 0.86 × CEC × ΔESP × 容重 × 深度(cm) 估算纯石膏 kg/ha 当量。",
        *(f"- 待调整约束：{issue}。" for issue in portfolio["constraint_issues"]),
        "", "| 资源 | 供应（干基 t） | 需求（干基 t） | 缺口（干基 t） |", "| --- | ---: | ---: | ---: |",
    ])
    for key, label in (("straw", "秸秆"), ("manure", "腐熟粪肥")):
        resource = portfolio["resources"][key]
        lines.append(f"| {label} | {resource['supply_dry_t']} | {resource['demand_dry_t']} | {resource['shortage_dry_t']} |")
    lines.extend(["", "| 地块 | 年度 | 路线 | 拟投水（m³） | 费用（元） |", "| --- | --- | --- | ---: | ---: |"])
    for row in portfolio["rows"]:
        lines.append(f"| {row['plot_id']} | {row['year']} | {row['route']} | {row['planned_water_m3']} | {row['total_cny']:,.2f} |")
    lines.extend(["", "| 地块/年度 | 材料 | 原料干/湿基（t） | 成品干/湿基（t） |",
                  "| --- | --- | ---: | ---: |"])
    for row in portfolio["rows"]:
        for material in row["materials"]:
            label = MATERIAL_LABELS[material["product"]]
            lines.append(
                f"| {row['plot_id']} / {row['year']} | {label} | "
                f"{material['input_dry_t']} / {material['input_wet_t']} | "
                f"{material['product_dry_t']} / {material['product_wet_t']} |"
            )
    lines.extend([
        "", "## 两年实施与监测", "",
        "- 第一年先核实排水去向和水质，补测 ESP、SAR、CEC 与材料指标，按适用条件安排小试。",
        "- 第二年根据同口径复测结果决定是否延续或扩大措施，分别检查年度淋洗用水与两年材料总量。",
        "- 至少记录基线、每年播前和收获后 ECe、pH，按计划复测 ESP、SAR、有机质和容重；记录排水、用水与出苗率。",
        "- 缺少对照和重复观测时，出苗率变化只作描述。钙基材料剂量在补测和核实排水后另行计算。",
        "", "> 教学模拟参数仅用于课程演示。工程设计与处方需补测和现场复核，依据清单仍待组员补充。",
    ])
    return "\n".join(lines) + "\n"
