"""路线比较与单地块检查的公共入口。"""
from __future__ import annotations

from typing import Any

from .workbench import analyze_case


def route_compare(scenario: str = "base", inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    result = analyze_case(**{"scenario": scenario, **(inputs or {})})
    plan = [{
        "plot_id": plot["id"], "limits": plot["limits"], "route": plot["route"],
        "recommendation": plot["recommendation"], "preconditions": plot["preconditions"],
        "missing": plot["missing"], "judgement": plot["judgement"], "blocked": plot["blocked"],
    } for plot in result["plots"]]
    portfolio = result["portfolio"]
    return {
        "status": result["status"], "scenario": result["scenario"],
        "cap_m3_per_mu_year": result["water_cap"], "qc": result["qc"],
        "routes": result["routes"], "plot_plan": plan,
        "decision": result["decision"], "summary": result["decision"],
        "resource_balance": portfolio["resources"] if portfolio else None,
        "portfolio": portfolio, "water": result["water"],
    }


def plot_detail(plot_id: str, scenario: str = "base", inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    result = analyze_case(**{"scenario": scenario, **(inputs or {})})
    for plot in result["plots"]:
        if plot["id"] == plot_id:
            return {"scenario": result["scenario"], "cap_m3_per_mu_year": result["water_cap"],
                    "plot": plot, "water": plot["calculation"]["water"]}
    raise ValueError(f"未知或不可分析的地块：{plot_id}")
