"""两年计划与摘要直接使用工作台的分析结果。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .workbench import analyze_case

PUBLIC_DATA = os.environ.get("SOIL_PUBLIC_DATA_DIR")
WORKSPACE = Path(PUBLIC_DATA) / "workspace" if PUBLIC_DATA else Path(__file__).resolve().parents[1] / "agent-workspace"
OUTPUT_DIR = WORKSPACE / "outputs"


def build_two_year_plan(scenario: str = "base", inputs: dict[str, Any] | None = None) -> str:
    result = analyze_case(**{"scenario": scenario, **(inputs or {})})
    if result["report_markdown"] is None:
        raise ValueError(result["decision"])
    return result["report_markdown"]


def build_summary(scenario: str = "base", inputs: dict[str, Any] | None = None) -> str:
    result = analyze_case(**{"scenario": scenario, **(inputs or {})})
    if result["portfolio"] is None:
        raise ValueError(result["decision"])
    portfolio = result["portfolio"]
    return "\n".join([
        "# 盐碱化耕地分析摘要", "",
        f"当前额外淋洗用水上限 {result['water_cap']:g} m³/(亩·年)。", "",
        result["decision"], "",
        f"组合两年模拟费用 {portfolio['total_cny']:,.2f} 元。",
        *(f"- {issue}" for issue in portfolio["constraint_issues"]),
    ]) + "\n"


def write_report(
    kind: str = "two_year_plan", scenario: str = "base", output_dir: Path | str | None = None,
    *, inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if kind == "two_year_plan":
        content = build_two_year_plan(scenario, inputs)
        filename = "two-year-plan.md"
    elif kind == "summary":
        content = build_summary(scenario, inputs)
        filename = "soil-summary.md"
    else:
        raise ValueError("kind 仅支持 two_year_plan / summary")
    target_dir = Path(output_dir) if output_dir is not None else OUTPUT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / filename
    path.write_text(content, encoding="utf-8")
    return {
        "path": str(path), "relative_path": f"outputs/{filename}",
        "scenario": (inputs or {}).get("scenario", scenario), "bytes": len(content.encode("utf-8")),
        "note": "使用同一情景分析和台账；单价、剂量及产率按学生模拟标注。",
    }
