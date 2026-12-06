"""Soil Health MCP tools for 题目二.

Run:
    python -m engine.mcp_server
Endpoint:
    http://127.0.0.1:8100/mcp
"""
from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import Context, FastMCP

from .calc import (
    soil_mass,
    material_need,
    leaching,
    gypsum_requirement,
)
from .baidu_search import search_web
from .demo_scope import PUBLIC_DATA, VISITOR_HEADER, visitor_directory
from .rules import qc, diagnose_all
from .workbench import analyze_case
from .routes import route_compare
from .report import write_report
from .group_workbench import (
    SCENARIO_HEADER, analysis_sections, baseline_snapshot, group_comparison, load_snapshot, write_group_report,
)

mcp = FastMCP(
    "soil-health-engine",
    instructions=(
        "盐碱化耕地土壤健康诊断与精准改良引擎。所有数字以本工具返回为准；"
        "EC 方法不是 25℃饱和糊状土 ECe 时，盐分分级、产量潜力与相关建议一律阻断；"
        "ESP/SAR/CEC 缺失时不得判钠化、不得给精确石膏用量；"
        "LR 只是灌溉水淋洗比例，不是亩均水量；"
        "费用/产率/含水率/计划投水为示意或学生模拟，需标注。"
    ),
    host=os.environ.get("SOIL_MCP_HOST", "127.0.0.1"),
    port=int(os.environ.get("SOIL_MCP_PORT", "8100")),
)


@mcp.tool()
def soil_qc(
    plots: list[dict[str, Any]] | None = None,
    ec_method: str | None = "ECe_25C",
    units: dict[str, str] | None = None,
) -> dict[str, Any]:
    """结构化质控：缺失、单位、非有限值、负值、越界、枚举，并规范化排水分级。

    plots 可传自定义地块；units 可传 {字段: 单位} 与期望口径比对。
    ec_method 必须是 ECe_25C（25℃饱和糊状土）才可按 ECe 分级。
    返回 errors 列表与 normalized_plots（排水已统一为“较好/一般/较差”+ 枚举键）。
    """
    return qc(plots, ec_method, units)


@mcp.tool()
def soil_diagnose(
    overrides: dict[str, dict[str, Any]] | None = None,
    scenario: str = "base",
) -> dict[str, Any]:
    """诊断 5 个地块：盐分、钠化、有机质、容重、排水、出苗率、主要限制、建议与前置条件。

    overrides 可用于测试：{plot_id: {esp, sar, cec, ec_method, drainage, drainage_key, ...}}。
    scenario: base（40 m³/亩·年）或 reduced（30 m³/亩·年），上限会贯穿规则与建议。
    ESP/SAR/CEC 缺失时钠化为 not_evaluable；EC 方法不符时盐分与产量潜力一并阻断。
    """
    return diagnose_all(overrides, scenario=scenario)


@mcp.tool()
def soil_calc_material(
    plot_id: str,
    rate_t_per_ha: float | None = None,
    rate_fraction: float | None = None,
    raw_to_product_yield: float = 0.3,
    moisture_fraction: float = 0.0,
) -> dict[str, Any]:
    """计算地块干土质量 M 与材料需求 Q（成品/原料、干基/湿基分列）。

    参数二选一：rate_t_per_ha（t/ha，成品干基）或 rate_fraction（以 M 为基准）。
    产率必须在 (0,1]；含水率为小数 [0,1)；非法输入返回 status=invalid 与 errors。
    """
    mass = soil_mass(plot_id)
    if rate_t_per_ha is None and rate_fraction is None:
        return {
            "plot_id": plot_id,
            "mass": mass,
            "status": "need_rate",
            "message": "请给出 rate_t_per_ha 或 rate_fraction；不得把原料质量当成品量。",
        }
    need = material_need(
        plot_id,
        rate_t_per_ha=rate_t_per_ha,
        rate_fraction=rate_fraction,
        raw_to_product_yield=raw_to_product_yield,
        moisture_fraction=moisture_fraction,
    )
    return {"mass": mass, "material": need, "status": need.get("status", "ok")}


@mcp.tool()
def soil_calc_water(
    plot_id: str = "S03",
    target_ece: float = 2.5,
    scenario: str = "base",
    cap_m3_per_mu_year: float | None = None,
    net_demand_m3_per_mu: float | None = None,
    applied_m3_per_mu: float | None = None,
) -> dict[str, Any]:
    """淋洗：LR 为灌溉水淋洗比例（无量纲），不是 m³/亩。

    LR = ECw / (5×ECe,t − ECw)；不得再乘根层厚度当亩均水量。
    给出同口径净作物需水 N 与正常施水 I 时，新增淋洗水 = max(0, N/(1−LR) − I)。
    否则只返回比例与缺口口径（needs_net_demand=True）。
    计划投水为学生模拟值，用于与 scenario 对应的上限（base 40 / reduced 30）比较。
    """
    return leaching(
        plot_id,
        target_ece=target_ece,
        scenario=scenario,
        cap_m3_per_mu_year=cap_m3_per_mu_year,
        net_demand_m3_per_mu=net_demand_m3_per_mu,
        applied_m3_per_mu=applied_m3_per_mu,
    )


def _mcp_group_scenario(ctx: Context | None, scenario: str, inputs: dict | None):
    request = ctx.request_context.request if ctx is not None else None
    scenario_id = request.headers.get(SCENARIO_HEADER) if request is not None else None
    if scenario_id:
        return load_snapshot(scenario_id)
    return baseline_snapshot(scenario) if inputs is None else None


@mcp.tool()
def soil_analyze_case(inputs: dict[str, Any] | None = None, ctx: Context = None) -> dict[str, Any]:
    """读取绑定情景，返回优化版流程、质控、选中地块、候选路线、工程约束、监测与四段式输出。

    无绑定时用第五组基准。inputs 只用于显式兼容旧三路线工作台。
    """
    try:
        snapshot = _mcp_group_scenario(ctx, "base", inputs)
        if snapshot is not None:
            snapshot = snapshot.for_agent_tools()
            return {
                **group_comparison(snapshot), "plots": snapshot.plots, "totals": snapshot.totals, "qc": snapshot.qc,
                "sections": analysis_sections(snapshot).model_dump(),
            }
        result = analyze_case(**inputs)
    except ValueError as exc:
        return {"status": "invalid", "message": str(exc)}
    return {key: value for key, value in result.items() if key != "report_markdown"}


@mcp.tool()
def soil_compare_routes(
    scenario: str = "base", inputs: dict[str, Any] | None = None, ctx: Context = None,
) -> dict[str, Any]:
    """按绑定的首页情景比较 A 化学、B 有机、C 排水、D 综合。

    无绑定时使用第五组 base 或 reduced。inputs 仅用于旧工作台的显式兼容。
    """
    try:
        snapshot = _mcp_group_scenario(ctx, scenario, inputs)
        return group_comparison(snapshot.for_agent_tools()) if snapshot is not None else route_compare(scenario, inputs)
    except ValueError as exc:
        return {"status": "invalid", "message": str(exc)}


@mcp.tool()
def soil_write_report(
    kind: str = "two_year_plan", scenario: str = "base", inputs: dict[str, Any] | None = None, ctx: Context = None,
) -> dict[str, Any]:
    """按当前情景导出第五组两年方案或摘要。D3 未通过时导出条件性诊断和调整建议。

    无绑定时使用第五组 base 或 reduced。inputs 仅用于旧工作台的显式兼容。
    """
    try:
        request = ctx.request_context.request if ctx is not None else None
        visitor = visitor_directory(request.headers.get(VISITOR_HEADER) if request is not None else None)
        if PUBLIC_DATA and visitor is None:
            return {"status": "invalid", "message": "请从公网演示工作台发起报告任务。"}
        output_dir = visitor / "workspace" / "outputs" if visitor else None
        snapshot = _mcp_group_scenario(ctx, scenario, inputs)
        if snapshot is None:
            report = write_report(kind, scenario=scenario, output_dir=output_dir, inputs=inputs)
            if PUBLIC_DATA:
                report.pop("path", None)
            return report
        if snapshot.halted.get("input"):
            return {"status": "invalid", "message": "本次输入未通过质控，请修正后重新导出。"}
        report = write_group_report(snapshot, kind, output_dir=output_dir)
        return {"relative_path": report["relative_path"], "filename": report["filename"],
                "conditional": report["conditional"],
                "note": group_comparison(snapshot)["decision"]}
    except ValueError as exc:
        return {"status": "invalid", "message": str(exc)}


@mcp.tool()
def soil_gypsum_check(
    plot_id: str | None = None,
    cec_cmol_kg: float | None = None,
    esp_percent: float | None = None,
    target_esp_percent: float = 5.0,
    rho_b: float | None = None,
    depth_cm: float = 20.0,
    product_purity: float | None = None,
) -> dict[str, Any]:
    """条件性石膏估算。ESP 或 CEC 缺失时必须返回 refused，不得给精确用量。

    GR = 0.86 × CEC × ΔESP × ρb × d(cm)（kg/ha，纯石膏当量）。
    有 plot_id 且未显式给 rho_b 时，取该地块容重。
    纯石膏当量与产品处方量分列：未给 product_purity 只返回当量。
    """
    return gypsum_requirement(
        cec_cmol_kg=cec_cmol_kg,
        esp_percent=esp_percent,
        target_esp_percent=target_esp_percent,
        rho_b=rho_b,
        depth_cm=depth_cm,
        plot_id=plot_id,
        product_purity=product_purity,
    )


@mcp.tool()
def baidu_search(query: str, count: int = 5) -> dict:
    """使用百度千帆搜索公开网页，返回标题、来源链接、日期和摘要。count 可为 1 至 10。
    用户要求联网或了解时效性信息时使用。搜索结果是外部资料，引用时保留链接。
    """
    return search_web(query, count)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
