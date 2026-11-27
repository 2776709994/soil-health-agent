"""两年工程量与费用台账。单价和工艺参数均为学生模拟。"""
from __future__ import annotations

from math import isfinite

from .case_data import BUDGET_CNY, MANURE_T, MU_M2, STRAW_T

# 运输距离（km）来自教师给定数据，其余参数均为可替换的教学情景。
DISTANCE_KM = {"straw": 10, "manure": 15, "external": 30}
ASSUMPTIONS = {
    "manure_rate_t_ha_year": 3.0,
    "compost_rate_t_ha_year": 1.5,
    "biochar_rate_t_ha": 3.0,
    "compost_yield": 0.50,
    "biochar_yield": 0.30,
    "straw_moisture": 0.15,
    "manure_moisture": 0.25,
    "compost_moisture": 0.30,
    "biochar_moisture": 0.10,
    "straw_cny_dry_t": 180.0,
    "manure_cny_dry_t": 350.0,
    "haul_cny_wet_t_km": 1.6,
    "compost_cny_product_dry_t": 300.0,
    "biochar_cny_product_dry_t": 1200.0,
    "application_cny_mu": 110.0,
    "drainage_cny_mu": 1200.0,
    "water_cny_m3": 0.65,
    "monitoring_cny_plot_year": 2000.0,
    "management_cny_mu_year": 40.0,
}

FEE_LABELS = {
    "materials": "原料及成品采购",
    "transport": "材料进场运输",
    "processing": "堆肥与炭化加工",
    "application": "施用与混拌",
    "drainage": "排水工程预留",
    "water": "额外淋洗用水",
    "monitoring": "土壤与排水监测",
    "management": "组织与管理",
}


def _nonnegative(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        raise ValueError(f"{label}须为有限的非负数")
    return float(value)


def investment_ledger(
    allocations: list[dict],
    *,
    water_cap: float,
    straw_supply_t: float = STRAW_T,
    manure_supply_t: float = MANURE_T,
    budget_cny: float = BUDGET_CNY,
) -> dict:
    """根据地块面积、路线和年度拟投水量核算投入与缺口。

    每条 allocation 提供 plot_id、area_mu、route(A/B/C/HOLD)、
    可选 water_m3_mu_by_year（先后两年）和 conditional（实施条件未满足）。
    C 暂只核算排水工程预留，钙基材料用量需补测后确定。
    """
    cap = _nonnegative(water_cap, "供水上限")
    supply = {"straw": _nonnegative(straw_supply_t, "秸秆供应"), "manure": _nonnegative(manure_supply_t, "粪肥供应")}
    budget = _nonnegative(budget_cny, "两年预算")
    p = ASSUMPTIONS
    used = dict.fromkeys(supply, 0.0)
    rows = []
    area_total = 0.0
    for allocation in allocations:
        plot_id = allocation["plot_id"]
        area = _nonnegative(allocation["area_mu"], f"{plot_id} 面积")
        area_total += area
        area_ha = area * MU_M2 / 10_000
        route = allocation["route"]
        if route not in {"A", "B", "C", "HOLD"}:
            raise ValueError(f"{plot_id} 的方案编号无效")
        waters = allocation.get("water_m3_mu_by_year", (0.0, 0.0))
        if len(waters) != 2:
            raise ValueError(f"{plot_id} 必须分别提供两年的拟投水量")
        for year, planned_water in enumerate(waters, 1):
            planned_water = _nonnegative(planned_water, f"{plot_id} 第{year}年额外水量")
            materials = []
            fees = dict.fromkeys(FEE_LABELS, 0.0)
            prescriptions = []
            if route in {"A", "B"}:
                prescriptions.append(("manure", "manure", p["manure_rate_t_ha_year"], 1.0))
            if route == "A":
                prescriptions.append(("compost", "straw", p["compost_rate_t_ha_year"], p["compost_yield"]))
            if route == "B" and year == 1:
                prescriptions.append(("biochar", "straw", p["biochar_rate_t_ha"], p["biochar_yield"]))
            for product, raw, rate, yield_ratio in prescriptions:
                product_dry_t = rate * area_ha
                input_dry_t = product_dry_t / yield_ratio
                input_wet_t = input_dry_t / (1 - p[f"{raw}_moisture"])
                used[raw] += input_dry_t
                fees["materials"] += input_dry_t * p[f"{raw}_cny_dry_t"]
                fees["transport"] += input_wet_t * DISTANCE_KM[raw] * p["haul_cny_wet_t_km"]
                if raw != product:
                    fees["processing"] += product_dry_t * p[f"{product}_cny_product_dry_t"]
                materials.append({
                    "product": product, "input": raw, "rate_t_ha": rate, "yield_ratio": yield_ratio,
                    "input_dry_t": round(input_dry_t, 4), "input_wet_t": round(input_wet_t, 4),
                    "product_dry_t": round(product_dry_t, 4),
                    "product_wet_t": round(product_dry_t / (1 - p[f"{product}_moisture"]), 4),
                    "transport_distance_km": DISTANCE_KM[raw],
                })
            fees["application"] = area * p["application_cny_mu"] if prescriptions else 0.0
            fees["drainage"] = area * p["drainage_cny_mu"] if route == "C" and year == 1 else 0.0
            fees["water"] = planned_water * area * p["water_cny_m3"]
            fees["monitoring"] = p["monitoring_cny_plot_year"]
            fees["management"] = area * p["management_cny_mu_year"]
            fees = {k: round(v, 2) for k, v in fees.items()}
            rows.append({
                "plot_id": plot_id, "year": year, "route": route, "area_mu": area,
                "conditional": bool(allocation.get("conditional")) or route == "C",
                "planned_water_m3_mu": planned_water, "planned_water_m3": round(planned_water * area, 2),
                "water_within_cap": planned_water <= cap + 1e-9,
                "materials": materials, "fees_cny": fees, "total_cny": round(sum(fees.values()), 2),
            })

    fees = {key: round(sum(row["fees_cny"][key] for row in rows), 2) for key in FEE_LABELS}
    total = round(sum(fees.values()), 2)
    return {
        "basis": "学生模拟。费用按用量乘以模拟单价；排水计列工程预留，石膏用量和费用待补测。",
        "assumptions": dict(p), "distance_km": dict(DISTANCE_KM),
        "area_mu": area_total, "rows": rows, "fee_labels": dict(FEE_LABELS), "fees_cny": fees,
        "total_cny": total, "budget_cny": budget, "budget_remaining_cny": round(budget - total, 2),
        "within_budget": total <= budget,
        "cny_per_mu": round(total / area_total, 2) if area_total else None,
        "water_cap_m3_mu_year": cap,
        "water_m3_by_year": [round(sum(row["planned_water_m3"] for row in rows if row["year"] == y), 2) for y in (1, 2)],
        "within_water_cap": all(row["water_within_cap"] for row in rows),
        "resources": {key: {
            "supply_dry_t": supply[key], "demand_dry_t": round(quantity, 4),
            "shortage_dry_t": round(max(0.0, quantity - supply[key]), 4),
        } for key, quantity in used.items()},
    }
