"""定量计算：M=A·d·ρ、Q=M·r、LR（灌溉水淋洗比例）、原料→成品、资源平衡。"""
from __future__ import annotations

import math
from typing import Any

from .case_data import (
    PLOTS, MU_M2, DEPTH_M, AREA_PER_PLOT_MU, TOTAL_AREA_MU,
    WATER_CAP_M3_PER_MU_YEAR, SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
    ECW_DS_M, STRAW_T, MANURE_T, STRAW_BIOCHAR_YIELD, COMPOST_YIELD,
    BUDGET_CNY, GYPSUM_COEFFICIENT, water_cap,
)


def _num(value: Any) -> bool:
    """有限实数（排除 bool、NaN、inf）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def get_plot(plot_id: str) -> dict[str, Any]:
    for plot in PLOTS:
        if plot["id"] == plot_id:
            return plot
    raise ValueError(f"unknown plot: {plot_id}")


def soil_mass(plot_id: str, area_mu: float | None = None, depth_m: float = DEPTH_M) -> dict[str, Any]:
    plot = get_plot(plot_id)
    area_mu = plot["area_mu"] if area_mu is None else area_mu
    area_m2 = area_mu * MU_M2
    mass_t = area_m2 * depth_m * plot["bd"]
    per_mu_t = MU_M2 * depth_m * plot["bd"]
    return {
        "plot_id": plot_id,
        "area_mu": area_mu,
        "area_m2": round(area_m2, 1),
        "depth_m": depth_m,
        "bulk_density_t_m3": plot["bd"],
        "M_t": round(mass_t, 1),
        "per_mu_t": round(per_mu_t, 1),
        "formula": "M = A × d × ρ",
        "basis": "干基；0–20 cm 改良层",
    }


def material_need(
    plot_id: str,
    *,
    rate_t_per_ha: float | None = None,
    rate_fraction: float | None = None,
    raw_to_product_yield: float = STRAW_BIOCHAR_YIELD,
    moisture_fraction: float = 0.0,
    material_name: str = "生物炭",
) -> dict[str, Any]:
    """成品需求量 Q 与原料需求量。

    剂量、产率、含水率全部先校验；产率与含水率均为小数（0–1）。
    干基与湿基分列，原料与成品分列。
    """
    get_plot(plot_id)
    if rate_t_per_ha is None and rate_fraction is None:
        return {
            "plot_id": plot_id,
            "status": "need_rate",
            "message": "请给出 rate_t_per_ha 或 rate_fraction；不得把原料质量当成品量。",
        }

    errors: list[str] = []
    if rate_t_per_ha is not None and rate_fraction is not None:
        errors.append("rate_t_per_ha 与 rate_fraction 只能给一个")
    if rate_t_per_ha is not None and (not _num(rate_t_per_ha) or rate_t_per_ha < 0):
        errors.append("剂量 rate_t_per_ha 必须是非负有限数（t/ha，成品干基）")
    if rate_fraction is not None and (not _num(rate_fraction) or not 0 < rate_fraction <= 1):
        errors.append("剂量 rate_fraction 必须在 (0, 1] 内（以干土质量 M 为基准）")
    if not _num(raw_to_product_yield) or not 0 < raw_to_product_yield <= 1:
        errors.append("产率 raw_to_product_yield 必须在 (0, 1] 内（干基成品/干基原料）")
    if not _num(moisture_fraction) or not 0 <= moisture_fraction < 1:
        errors.append("含水率 moisture_fraction 必须在 [0, 1) 内（小数，不是百分数）")
    if errors:
        return {"plot_id": plot_id, "status": "invalid", "errors": errors}

    mass = soil_mass(plot_id)
    area_ha = mass["area_m2"] / 10_000
    if rate_t_per_ha is not None:
        product_dry_t = rate_t_per_ha * area_ha
        source = f"{rate_t_per_ha} t/ha × {area_ha:.3f} ha"
    else:
        product_dry_t = mass["M_t"] * rate_fraction
        source = f"M × {rate_fraction}"

    raw_dry_t = product_dry_t / raw_to_product_yield
    product_wet_t = product_dry_t / (1 - moisture_fraction)
    raw_wet_t = raw_dry_t / (1 - moisture_fraction)
    return {
        "plot_id": plot_id,
        "status": "ok",
        "material": material_name,
        "product_t": round(product_dry_t, 2),
        "product_wet_t": round(product_wet_t, 2),
        "raw_material_t": round(raw_dry_t, 2),
        "raw_material_wet_t": round(raw_wet_t, 2),
        "yield_ratio": raw_to_product_yield,
        "moisture_fraction": moisture_fraction,
        "rate_source": source,
        "formula": "成品(干基) = 剂量 × 面积 或 M × r；原料(干基) = 成品 / 产率；湿基 = 干基 / (1 − 含水率)",
        "basis": "成品/原料分列，干基/湿基分列",
        "note": "产率与含水率需文献或检测支撑；不得把原料质量当成品量。",
    }


def leaching(
    plot_id: str = "S03",
    *,
    target_ece: float = 2.5,
    ecw: float = ECW_DS_M,
    scenario: str = "base",
    cap_m3_per_mu_year: float | None = None,
    net_demand_m3_per_mu: float | None = None,
    applied_m3_per_mu: float | None = None,
    planned_m3_per_mu: float | None = None,
) -> dict[str, Any]:
    """淋洗需水：LR 只是灌溉水淋洗比例，不是亩均水量。

    LR = ECw / (5×ECe,t − ECw)，含义为“淋洗水占施入灌溉水的份额”。
    若给出同口径净作物需水 N 与正常施水量 I（m³/亩·年），
    新增淋洗水 = max(0, N/(1−LR) − I)；否则只返回比例与缺口口径。
    计划投水为显式学生模拟值，仅用于与上限比较，不由 LR 推算。
    """
    get_plot(plot_id)
    errors: list[str] = []
    if not _num(target_ece) or target_ece <= 0:
        errors.append("目标 ECe 必须是正数（dS/m）")
    if not _num(ecw) or ecw < 0:
        errors.append("灌溉水 ECw 必须是非负有限数（dS/m）")
    if scenario not in {"base", "reduced"}:
        errors.append("情景只支持 base 和 reduced")
    if cap_m3_per_mu_year is not None and (not _num(cap_m3_per_mu_year) or cap_m3_per_mu_year < 0):
        errors.append("上限 cap_m3_per_mu_year 必须是非负有限数")
    if errors:
        return {"plot_id": plot_id, "status": "invalid", "reason": "；".join(errors), "errors": errors}

    denominator = 5 * target_ece - ecw
    if denominator <= 0:
        return {"plot_id": plot_id, "status": "invalid", "reason": "目标 ECe 过低，LR 无定义", "errors": ["目标 ECe 过低"]}
    lr = ecw / denominator
    if lr >= 1:
        return {
            "plot_id": plot_id, "status": "invalid",
            "reason": "LR ≥ 1：给定水质无法维持该目标 ECe，需改用更低 ECw 水源或放宽目标",
            "LR": round(lr, 4), "errors": ["LR ≥ 1"],
        }

    cap = cap_m3_per_mu_year if cap_m3_per_mu_year is not None else water_cap(scenario)
    planned = SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR if planned_m3_per_mu is None else planned_m3_per_mu
    if not _num(planned) or planned < 0:
        return {"plot_id": plot_id, "status": "invalid", "reason": "计划投水必须是非负有限数", "errors": ["planned_m3_per_mu"]}
    planned_within_cap = planned <= cap + 1e-9

    extra = total = None
    status = "ratio_only"
    if net_demand_m3_per_mu is not None or applied_m3_per_mu is not None:
        if not (_num(net_demand_m3_per_mu) and net_demand_m3_per_mu >= 0
                and _num(applied_m3_per_mu) and applied_m3_per_mu >= 0):
            return {
                "plot_id": plot_id, "status": "invalid",
                "reason": "给同口径净作物需水 N 与正常施水 I 才能算新增淋洗水，两者必须同时给出且为非负有限数",
                "errors": ["net_demand_m3_per_mu / applied_m3_per_mu"],
            }
        extra = max(0.0, net_demand_m3_per_mu / (1 - lr) - applied_m3_per_mu)
        total = applied_m3_per_mu + extra
        status = "budgeted"

    return {
        "plot_id": plot_id,
        "status": status,
        "scenario": scenario,
        "ECw_dS_m": ecw,
        "target_ECe_dS_m": target_ece,
        "LR": round(lr, 4),
        "lr_basis": "灌溉水淋洗比例：淋洗水量占施入灌溉水的份额，不是 m³/亩，不得乘根层厚度",
        "cap_m3_per_mu_year": round(cap, 1),
        "planned_m3_per_mu_year": planned,
        "planned_basis": "学生模拟：计划淋洗投水，用于与上限比较，不由 LR 推算",
        "planned_within_cap": planned_within_cap,
        "planned_gap_m3_per_mu_year": round(max(0.0, planned - cap), 6),
        "needs_net_demand": status == "ratio_only",
        "net_demand_m3_per_mu": net_demand_m3_per_mu,
        "applied_m3_per_mu": applied_m3_per_mu,
        "extra_m3_per_mu_year": round(extra, 1) if extra is not None else None,
        "extra_m3_per_mu_year_unrounded": extra,
        "total_m3_per_mu_year": round(total, 1) if total is not None else None,
        "actual_within_cap": extra <= cap + 1e-9 if extra is not None else None,
        "within_cap": extra <= cap + 1e-9 if extra is not None else planned_within_cap,
        "formula": "LR = ECw / (5×ECe,t − ECw)；新增淋洗水 = max(0, N/(1−LR) − I)",
        "note": "LR 是比例；只有给出同口径 N 与 I 才能换算亩均新增水量。计划投水为学生模拟，非实测。",
    }


def gypsum_requirement(
    *,
    cec_cmol_kg: float | None,
    esp_percent: float | None,
    target_esp_percent: float = 5.0,
    rho_b: float | None = None,
    depth_cm: float = 20.0,
    plot_id: str | None = None,
    product_purity: float | None = None,
) -> dict[str, Any]:
    """条件性石膏估算：GR = 0.86 × CEC × ΔESP × ρb × d(cm)，kg/ha 纯石膏当量。

    ESP 或 CEC 缺失直接拒绝；有地块号时取该地块容重。
    纯石膏当量与产品处方量分开：未给产品纯度只给当量。
    """
    missing = [name for name, value in (("ESP", esp_percent), ("CEC", cec_cmol_kg)) if value is None]
    if missing:
        return {
            "status": "refused",
            "reason": "ESP/CEC 缺失，不能给精确石膏用量；先补测 ESP、CEC、SAR。",
            "missing": sorted(set(missing) | {"SAR"}),
            "plot_id": plot_id,
        }

    errors: list[str] = []
    if not _num(cec_cmol_kg) or cec_cmol_kg <= 0:
        errors.append("CEC 必须是正数（cmol(+)/kg）")
    if not _num(esp_percent) or not 0 <= esp_percent <= 100:
        errors.append("ESP 必须在 0%–100% 之间")
    if not _num(target_esp_percent) or not 0 <= target_esp_percent <= 100:
        errors.append("目标 ESP 必须在 0%–100% 之间")
    if not _num(depth_cm) or depth_cm <= 0:
        errors.append("改良深度必须是正数（cm）")
    if product_purity is not None and (not _num(product_purity) or not 0 < product_purity <= 1):
        errors.append("产品纯度必须在 (0, 1] 内（小数）")

    if rho_b is None and plot_id:
        try:
            rho_b = get_plot(plot_id)["bd"]
        except ValueError:
            errors.append(f"未知地块：{plot_id}")
    if rho_b is None:
        rho_b = 1.54
    if not _num(rho_b) or not 0.8 <= rho_b <= 2.0:
        errors.append("容重必须在 0.8–2.0 g/cm³ 内")
    if errors:
        return {"status": "invalid", "errors": errors, "plot_id": plot_id}

    delta_esp = max(0.0, esp_percent - target_esp_percent)
    gr_kg_ha = GYPSUM_COEFFICIENT * cec_cmol_kg * delta_esp * rho_b * depth_cm
    pure_t_ha = gr_kg_ha / 1000
    result: dict[str, Any] = {
        "status": "conditional",
        "plot_id": plot_id,
        "delta_ESP": round(delta_esp, 2),
        "rho_b_g_cm3": rho_b,
        "depth_cm": depth_cm,
        "GR_kg_ha": round(gr_kg_ha, 1),
        "pure_gypsum_t_ha": round(pure_t_ha, 3),
        "product_purity": product_purity,
        "product_t_ha": round(pure_t_ha / product_purity, 3) if product_purity else None,
        "formula": "GR = 0.86 × CEC × ΔESP × ρb × d(cm)（kg/ha，纯石膏当量）",
        "note": "系数与适用边界需按正式文本核对；纯石膏当量与产品处方量分列，处方还需纯度与粒径。",
    }
    if product_purity is None:
        result["product_note"] = "未给产品纯度，仅给纯石膏当量；不得当作采购处方量。"
    return result


def resource_balance(scenario: str = "base") -> dict[str, Any]:
    biochar_t = STRAW_T * STRAW_BIOCHAR_YIELD
    biochar_per_plot_t = 3 * (AREA_PER_PLOT_MU * MU_M2 / 10_000)
    plots_by_biochar = biochar_t / biochar_per_plot_t if biochar_per_plot_t else 0
    manure_per_plot_t = 7.5 * (AREA_PER_PLOT_MU * MU_M2 / 10_000)
    plots_by_manure = MANURE_T / manure_per_plot_t if manure_per_plot_t else 0
    cap = water_cap(scenario)
    water_per_plot = cap * AREA_PER_PLOT_MU
    total_water = water_per_plot * len(PLOTS)
    planned_total = SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR * TOTAL_AREA_MU
    return {
        "scenario": scenario,
        "straw_t": STRAW_T,
        "biochar_t": round(biochar_t, 1),
        "biochar_yield": STRAW_BIOCHAR_YIELD,
        "compost_yield": COMPOST_YIELD,
        "biochar_per_plot_t": round(biochar_per_plot_t, 2),
        "plots_covered_by_biochar": round(plots_by_biochar, 2),
        "manure_t": MANURE_T,
        "manure_per_plot_t": round(manure_per_plot_t, 2),
        "plots_covered_by_manure": round(plots_by_manure, 2),
        "water_cap_m3_per_mu_year": cap,
        "water_total_m3_year": round(total_water, 0),
        "planned_water_m3_per_mu_year": SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
        "planned_water_total_m3_year": round(planned_total, 0),
        "planned_exceeds_cap": SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR > cap + 1e-9,
        "resource_gap": {
            "biochar": "不足" if plots_by_biochar + 1e-9 < len(PLOTS) else "足够",
            "manure": "不足" if plots_by_manure + 1e-6 < len(PLOTS) else "足够",
            "water": "受限" if SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR > cap + 1e-9 else "可容纳",
        },
        "note": "秸秆 80 t 按 30% 产炭率约 24 t；3 t/ha 只够约 3 个地块；不能 5 块均摊。计划投水为学生模拟。",
    }


def budget_check(scenario: str = "base") -> dict[str, Any]:
    route_costs = {
        "A": [24, 36],
        "B": [36, 50],
        "C": [50, 70],
    }
    return {
        "budget_wan": BUDGET_CNY / 10_000,
        "scenario": scenario,
        "route_cost_range_wan": route_costs,
        "note": "费用为示意/学生模拟；C 50–70 万元/两年可能超过 60 万元预算。",
        "exceeds_budget": {"A": False, "B": False, "C": "可能"},
    }
