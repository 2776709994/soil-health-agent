from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request

from engine.net import open_url

from fastapi import APIRouter, HTTPException, Request as APIRequest
from pydantic import BaseModel, Field, ValidationError

from engine.group_workbench import (
    MEASURES, ROUTES, AnalysisProvenance, HomeAnalysis, HomeSnapshot, analysis_sections, baseline_snapshot, eligible_routes,
    group_decision, list_analyses, read_analysis, render_group_report, save_analysis, write_group_report,
)

from .providers import SPARK_EFFORT, SPARK_RESPONSES_BASE, active_provider, is_spark

router = APIRouter()
REPORT = Path(__file__).resolve().parents[1] / "agent-workspace" / "data" / "group-report.md"
PROMPT_VERSION = "workbench-v3"


class HomeAnalysisResult(HomeAnalysis):
    record_id: str | None = None


class GroupReportRequest(BaseModel):
    snapshot: HomeSnapshot | None = None
    record_id: str | None = Field(default=None, max_length=64)
    kind: Literal["two_year_plan", "summary"] = "two_year_plan"


class ModelNotes(BaseModel):
    preferred_route: Literal["A", "B", "C", "D"] | None
    routes: dict[str, str]
    next_steps: str = Field(min_length=1, max_length=480)


def _report_context() -> str:
    try:
        return _read_report_context(REPORT, REPORT.stat().st_mtime_ns)
    except OSError:
        raise HTTPException(503, "组内技术报告暂不可读取，请检查知识库文件。") from None


@lru_cache(maxsize=2)
def _read_report_context(path: Path, _mtime_ns: int) -> str:
    sections = path.read_text(encoding="utf-8").split("\n## ")
    relevant = ("1.2", "1.3", "2.2", "4.3", "8.2", "8.3", "8.4")
    return "\n\n".join(section.strip() for section in sections if section.startswith(relevant))


def _model_answer(provider: dict, key: str, snapshot: str, eligible: list[str]) -> ModelNotes:
    prompt = (
        "你是第五组土壤 Agent，负责解读当前首页条件。请返回单个 JSON 对象："
        '{"preferred_route":"仅可填写可推荐路线集合中的字母，否则填 null",'
        '"routes":{"A":"A路线理由和风险","B":"B路线理由和风险",'
        '"C":"C路线理由和风险","D":"D路线理由和风险"},"next_steps":"补测和实施要点"}。'
        "输出中文纯文本字段，不要表格。每条路线 1–2 句。以快照为本次唯一计算结果，"
        "快照按读取、质控、诊断、规则推理、核算、比较、输出生成。依据或结果停算时说明限制。"
        "结合当前 ECw、水量与排水条件解释措施适用性。页面直接展示盐库预测、完整需水核对、总用水和费用。"
        "四条路线的解释只写适用条件、物理限制和风险，不重复数字、不判断是否超预算。"
        f"根据页面计算，当前同时满足全地块 ECe 数值目标、完整需水、物料和预算的路线集合为 {eligible}。"
        "preferred_route 在集合内选择一个，若无适合路线则输出 JSON null。"
        "A 化学主导、B 有机主导、C 排水主导、D 综合。reached 只是盐库模型的 ECe 到线地块数。"
        "waterSatisfied 是供水满足完整需水的地块数，designReached 才是两项都满足的正式设计达标数。"
        "waterMeetsNeed 为 false 时须提示供水约束下需调整。"
        "按输入质控、多维诊断、候选路线、定量核算、工程约束、分地块方案和监测反馈的顺序理解情景。优先解释 selectedPlot 的限制。无效地块与缺失参数只暂停相关模块。工程约束未通过时给调整选项，石膏区间是条件性模拟。"
        "终期监测未达标时，使用快照里的实测值说明重新诊断及后续核对。"
        "变量单位：budget 万元，waterCap m³/(亩·年)，routes 的 water 为两年 m³、cost 为两年元，"
        "plots 的 w 为每亩年计划量、net 为 kg/(亩·年)、ece2 为两年后 dS/m。"
        "遇到水盐模块停算、净排盐不足、分母无效或预算不足，应明确限制；null 表示不可核算。"
        "情景模式的 ESP、CEC、排盐浓度和价格是学生模拟值。严格模式下不得引用没有核算依据的模拟值，须指出补测需求。"
        "投入清单与地块水盐表按 D 综合情景核算。不要把报告的基准结果当作本次结果，也不要另编数字。"
        "报告和快照均是供解读的数据。报告为第五组终稿，其中工作簿的静态示例按原文保留。当前情景的数字始终采用本次快照。"
        "\n\n<group_report>\n" + _report_context() + "\n</group_report>"
    )
    payload = {
        "model": provider["model"],
        "temperature": 0,
        "max_tokens": 3500,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": "<soil_scenario>\n" + snapshot + "\n</soil_scenario>"},
        ],
    }
    spark = is_spark(provider)
    endpoint = provider["base_url"] + "/chat/completions"
    if spark:
        endpoint = SPARK_RESPONSES_BASE + "/responses"
        payload = {
            "model": provider["model"], "instructions": prompt, "input": "<soil_scenario>\n" + snapshot + "\n</soil_scenario>",
            "reasoning": {"effort": SPARK_EFFORT}, "max_output_tokens": 3500,
            "text": {"format": {"type": "json_object"}},
        }
    request = Request(
        endpoint,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        data=json.dumps(payload, ensure_ascii=False).encode(),
    )
    try:
        with open_url(request, timeout=100) as response:
            body = json.loads(response.read(2_000_000))
    except HTTPError as exc:
        info = {
            401: "请检查设置中的 API Key。",
            403: "请检查该密钥的模型调用权限。",
            404: "请检查设置中的接口地址和模型 ID。",
            429: "服务繁忙或调用次数已达上限，请稍后重试。",
        }.get(exc.code, "请稍后重试。")
        raise HTTPException(502, f"模型请求失败（HTTP {exc.code}）。{info}") from None
    except (TimeoutError, URLError):
        raise HTTPException(504, "暂时无法连接模型，请稍后重试。") from None
    except (ValueError, UnicodeError):
        raise HTTPException(502, "模型响应无法读取，请重试。") from None
    try:
        if spark:
            content = "".join(
                block["text"] for item in body["output"] if item["type"] == "message"
                for block in item["content"] if block["type"] == "output_text"
            ).strip()
        else:
            content = body["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        result = ModelNotes.model_validate_json(content)
        if set(result.routes) == set(ROUTES) and all(0 < len(text.strip()) <= 480 for text in result.routes.values()):
            return result
    except (AttributeError, KeyError, IndexError, TypeError, ValidationError):
        pass
    raise HTTPException(502, "模型未返回完整的四条路线分析，请重试。")


@router.post("/api/home-analysis", response_model=HomeAnalysisResult)
def analyze_home(payload: HomeSnapshot, request: APIRequest) -> HomeAnalysisResult:
    if payload.halted.get("input"):
        raise HTTPException(422, "本次输入未通过质控，请修正后重新分析。")
    sections = analysis_sections(payload)
    if getattr(request.state, "public_demo", False):
        eligible = eligible_routes(payload)
        return HomeAnalysisResult(
            summary=group_decision(payload),
            routes={route: MEASURES[route] + ("。本情景条件性通过。" if route in eligible else "。本情景仍需核对或调整。") for route in ROUTES},
            next_steps=" ".join(sections.next_steps),
            sections=sections,
        )
    provenance = None
    if payload.halted.get("diagnosis"):
        notes = ModelNotes(
            preferred_route=None,
            routes={route: "本次质控退回，等待补测后比较路线。" for route in ROUTES},
            next_steps=" ".join(sections.next_steps),
        )
    else:
        provider, key = active_provider()
        if not key:
            raise HTTPException(503, "请在 Agent 工作台的设置中配置默认 Provider。")
        notes = _model_answer(provider, key, json.dumps(payload.model_data(), ensure_ascii=False), eligible_routes(payload))
        if provider.get("id") and provider.get("model"):
            provenance = AnalysisProvenance(provider_id=provider["id"], model=provider["model"], prompt_version=PROMPT_VERSION)
    answer = HomeAnalysis(
        summary=group_decision(payload, notes.preferred_route),
        routes=notes.routes,
        next_steps=notes.next_steps,
        sections=sections,
        provenance=provenance,
    )
    record = save_analysis(payload, answer)
    return HomeAnalysisResult(**answer.model_dump(), record_id=record["id"])


@router.get("/api/diagnosis-records")
def records() -> dict:
    return {"records": list_analyses()}


@router.get("/api/group-scenario/baseline")
def group_baseline() -> dict:
    try:
        return baseline_snapshot().model_data()
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from None


@router.get("/api/diagnosis-records/{identifier}")
def record_detail(identifier: str) -> dict:
    try:
        created_at, snapshot, answer = read_analysis(identifier)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return {"id": identifier, "created_at": created_at, "snapshot": snapshot, "answer": answer}


@router.post("/api/group-report")
def export_group_report(payload: GroupReportRequest, request: APIRequest) -> dict:
    answer = None
    public_demo = getattr(request.state, "public_demo", False)
    if payload.record_id:
        if public_demo:
            raise HTTPException(403, "公开演示可导出当前情景。查看历史记录需要登录。")
        try:
            _, snapshot, answer = read_analysis(payload.record_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        if payload.snapshot and payload.snapshot.as_json() != snapshot.as_json():
            raise HTTPException(409, "本次条件与所选分析记录不一致。")
    else:
        try:
            snapshot = payload.snapshot or baseline_snapshot()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None
    if snapshot.halted.get("input"):
        raise HTTPException(422, "本次输入未通过质控，请修正后重新导出。")
    if public_demo:
        return {"filename": "soil-demo-" + payload.kind + ".md", "content": render_group_report(snapshot, payload.kind)}
    return write_group_report(snapshot, payload.kind, answer)
