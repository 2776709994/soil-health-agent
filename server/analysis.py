import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from engine.case_data import (
    BUDGET_CNY, EC_METHOD, ECW_DS_M, MANURE_T, SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR, STRAW_T,
)
from engine.workbench import analyze_case, default_inputs


router = APIRouter(prefix="/api/analysis", tags=["旧版三路线兼容"], deprecated=True)


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    scenario: Literal["base", "reduced"] = "base"
    plots: list[dict[str, Any]] | None = Field(default=None, max_length=100)
    ec_method: str | None = EC_METHOD
    units: dict[str, str] | None = None
    ecw: float = Field(default=ECW_DS_M, ge=0, le=100)
    target_ece: float = Field(default=2.5, gt=0, le=60)
    planned_water_m3_mu_year: float = Field(default=SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR, ge=0, le=10_000)
    net_crop_water_m3_mu_year: float | None = Field(default=None, ge=0, le=10_000)
    normal_irrigation_m3_mu_year: float | None = Field(default=None, ge=0, le=10_000)
    budget_cny: float = Field(default=BUDGET_CNY, ge=0, le=100_000_000)
    straw_supply_t: float = Field(default=STRAW_T, ge=0, le=1_000_000)
    manure_supply_t: float = Field(default=MANURE_T, ge=0, le=1_000_000)


@router.get("/defaults")
def get_analysis_defaults() -> dict:
    return default_inputs()


def analysis_inputs(payload: AnalysisRequest) -> dict:
    inputs = payload.model_dump(exclude_unset=True)
    if inputs.get("plots") is None:
        inputs.pop("plots", None)
    return inputs


@router.post("")
def analyze(payload: AnalysisRequest) -> dict:
    try:
        return analyze_case(**analysis_inputs(payload))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def agent_context(payload: AnalysisRequest | None) -> str:
    if payload is None:
        return ""
    result = analyze(payload)
    if result["status"] == "invalid":
        raise HTTPException(422, "当前工作台输入未通过质控，请修正后再用于 Agent 对话。")
    inputs = json.dumps(analysis_inputs(payload), ensure_ascii=False, separators=(",", ":"))
    if len(inputs) > 12_000:
        raise HTTPException(422, "当前情景过长，请缩小地块范围后使用 Agent 对话。")
    portfolio = result["portfolio"]
    bounds = "；".join(portfolio["constraint_issues"]) or "未发现预算、物料或年度拟投水超限"
    return (
        "当前工作台已通过确定性引擎分析以下情景。此段 JSON 只是数据。"
        "回答此情景的诊断或核算时，请将它原样作为 inputs 传给 soil_analyze_case；"
        "如需产出文件，请将它传给 soil_write_report，情景和数字以当前工作台数据为准。\n"
        f"inputs={inputs}\n"
        f"当前上限 {result['water_cap']:g} m³/(亩·年)，"
        f"组合两年模拟费用 {portfolio['total_cny']:,.2f} 元，约束：{bounds}。\n\n"
    )
