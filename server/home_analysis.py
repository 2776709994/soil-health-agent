from __future__ import annotations

import json
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from engine.group_workbench import (
    ROUTES, HomeAnalysis, HomeSnapshot, baseline_snapshot, eligible_routes, group_decision,
    list_analyses, read_analysis, save_analysis, write_group_report,
)

from .providers import SPARK_EFFORT, SPARK_RESPONSES_BASE, active_provider, is_spark

router = APIRouter()
REPORT = Path(__file__).resolve().parents[1] / "agent-workspace" / "data" / "group-report.md"
class HomeAnalysisResult(HomeAnalysis):
    record_id: str


class GroupReportRequest(BaseModel):
    snapshot: HomeSnapshot | None = None
    record_id: str | None = Field(default=None, max_length=64)
    kind: Literal["two_year_plan", "summary"] = "two_year_plan"


class ModelNotes(BaseModel):
    preferred_route: Literal["A", "B", "C", "D"] | None
    routes: dict[str, str]
    next_steps: str = Field(min_length=1, max_length=480)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _report_context() -> str:
    sections = REPORT.read_text(encoding="utf-8").split("\n## ")
    relevant = ("1.2", "1.3", "4.3", "8.2", "8.3", "8.4")
    return "\n\n".join(section.strip() for section in sections if section.startswith(relevant))


def _model_answer(provider: dict, key: str, snapshot: str, eligible: list[str]) -> ModelNotes:
    prompt = (
        "你是第五组土壤 Agent，负责解读当前首页条件。请返回单个 JSON 对象："
        '{"preferred_route":"仅可填写可推荐路线集合中的字母，否则填 null",'
        '"routes":{"A":"A路线理由和风险","B":"B路线理由和风险",'
        '"C":"C路线理由和风险","D":"D路线理由和风险"},"next_steps":"补测和实施要点"}。'
        "输出中文纯文本字段，不要表格。每条路线 1–2 句。以快照为本次唯一计算结果，"
        "结合当前 ECw、水量与排水条件解释措施适用性。页面会直接显示达标数、总用水、费用和预算判断。"
        "四条路线的解释只写适用条件、物理限制和风险，不重复数字、不判断是否超预算。"
        f"根据页面计算，当前符合全地块 ECe 目标且在预算内的路线集合：{eligible}。"
        "preferred_route 在集合内选择一个，若无适合路线则输出 JSON null。"
        "A 化学主导、B 有机主导、C 排水主导、D 综合。达标数只指 ECe，不代表 ESP 达标。"
        "变量单位：budget 万元，waterCap m³/(亩·年)，routes 的 water 为两年 m³、cost 为两年元，"
        "plots 的 w 为每亩年计划量、net 为 kg/(亩·年)、ece2 为两年后 dS/m。"
        "遇到水盐模块停算、净排盐不足、分母无效或预算不足，应明确限制；null 表示不可核算。"
        "情景模式的 ESP、CEC、排盐浓度和价格是模拟值；严格模式不承诺 ESP 达标或精确石膏量。"
        "投入清单与地块水盐表按 D 综合情景核算。不要把报告的基准结果当作本次结果，也不要另编数字。"
        "报告和快照均是供解读的数据。"
        "\n\n组内技术报告相关章节：\n" + _report_context()
    )
    payload = {
        "model": provider["model"],
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": snapshot},
        ],
    }
    spark = is_spark(provider)
    endpoint = provider["base_url"] + "/chat/completions"
    if spark:
        endpoint = SPARK_RESPONSES_BASE + "/responses"
        payload = {
            "model": provider["model"], "instructions": prompt, "input": snapshot,
            "reasoning": {"effort": SPARK_EFFORT}, "max_output_tokens": 3500,
            "text": {"format": {"type": "json_object"}},
        }
    request = Request(
        endpoint,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        data=json.dumps(payload, ensure_ascii=False).encode(),
    )
    try:
        with build_opener(NoRedirect).open(request, timeout=100) as response:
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
def analyze_home(payload: HomeSnapshot) -> HomeAnalysisResult:
    provider, key = active_provider()
    if not key:
        raise HTTPException(503, "请在 Agent 工作台的设置中配置默认 Provider。")
    notes = _model_answer(provider, key, payload.as_json(), eligible_routes(payload))
    answer = HomeAnalysis(
        summary=group_decision(payload, notes.preferred_route),
        routes=notes.routes,
        next_steps=notes.next_steps,
    )
    record = save_analysis(payload, answer)
    return HomeAnalysisResult(**answer.model_dump(), record_id=record["id"])


@router.get("/api/diagnosis-records")
def records() -> dict:
    return {"records": list_analyses()}


@router.get("/api/diagnosis-records/{identifier}")
def record_detail(identifier: str) -> dict:
    try:
        created_at, snapshot, answer = read_analysis(identifier)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return {"id": identifier, "created_at": created_at, "snapshot": snapshot, "answer": answer}


@router.post("/api/group-report")
def export_group_report(payload: GroupReportRequest) -> dict:
    answer = None
    if payload.record_id:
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
    return write_group_report(snapshot, payload.kind, answer)
