from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request

from engine.net import open_url

from fastapi import APIRouter, HTTPException, Request as APIRequest
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from engine.group_workbench import (
    ROUTES, AnalysisProvenance, AnalysisSections, HomeAnalysis, HomeSnapshot, analysis_sections, baseline_snapshot, eligible_routes,
    group_decision, list_analyses, read_analysis, render_group_report, save_analysis, write_group_report,
)

from .providers import SPARK_RESPONSES_BASE, active_provider, is_spark

router = APIRouter()
logger = logging.getLogger(__name__)
REPORT = Path(__file__).resolve().parents[1] / "agent-workspace" / "data" / "group-report.md"
PROMPT_VERSION = "workbench-v5"
BASELINE_ANALYSIS = Path(__file__).resolve().parents[1] / "engine" / "group-baseline-analysis.json"
StreamEvent = Callable[[dict], None]


class HomeAnalysisResult(HomeAnalysis):
    record_id: str | None = None


class BaselineAnalysis(HomeAnalysis):
    plots: dict[str, AnalysisSections]


class IncompleteModelResponse(HTTPException):
    def __init__(self, reason: str):
        super().__init__(502, "模型暂未返回完整分析。页面保留上次结果，可再次尝试。")
        self.reason = reason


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


def _model_answer(
    provider: dict, key: str, snapshot: str, eligible: list[str], emit: StreamEvent | None = None,
) -> ModelNotes:
    prompt = (
        "你是第五组土壤 Agent，负责解读当前首页条件。请返回单个 JSON 对象："
        '{"preferred_route":"仅可填写可推荐路线集合中的字母，否则填 null",'
        '"routes":{"A":"A路线理由和风险","B":"B路线理由和风险",'
        '"C":"C路线理由和风险","D":"D路线理由和风险"},"next_steps":"补测和实施要点"}。'
        "用中文。A 化学、B 有机、C 排水、D 综合。每条路线一句，约 30 字，概括适用条件和主要风险。"
        f"可推荐路线为 {eligible}，只能从中选择，缺乏依据时填 null。直接以左花括号开始。"
        "以快照为本次唯一计算结果。reached 是 ECe 预测到线数，designReached 同时要求完整供水。"
        "结合 ECw、供水、排水和选中地块的限制给出具体行动。供水不足时提示分期，缺数据时提示补测。"
        "情景参数和石膏量属于模拟。严格模式只引用有依据的数据。终期监测未达标时建议复测与重新诊断。"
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
            "reasoning": {"effort": "none"}, "max_output_tokens": 2400, "stream": True,
        }
    elif emit:
        payload["stream"] = True
    request = Request(
        endpoint,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        data=json.dumps(payload, ensure_ascii=False).encode(),
    )
    try:
        with open_url(request, timeout=100) as response:
            body = None
            if spark or emit:
                output = []
                final_text = None
                terminal = "stream_closed"
                for line in response:
                    if line.startswith(b"data:") and line[5:].lstrip().startswith(b"{"):
                        event = json.loads(line[5:])
                        if not spark:
                            choices = event.get("choices") or []
                            delta = (choices[0].get("delta") or {}).get("content") if choices else None
                            if delta:
                                output.append(delta)
                                emit({"type": "text_delta", "text": delta})
                            continue
                        kind = event.get("type")
                        if kind == "response.output_text.delta":
                            delta = event.get("delta", "")
                            output.append(delta)
                            if emit and delta:
                                emit({"type": "text_delta", "text": delta})
                        elif kind == "response.output_text.done":
                            final_text = event.get("text")
                        elif kind == "response.completed":
                            body = event.get("response")
                            terminal = kind
                            break
                        elif kind in {"error", "response.failed", "response.incomplete"}:
                            terminal = kind
                            break
            else:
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
            completed_text = ""
            if not final_text and body:
                completed_text = "".join(
                    block["text"] for item in body.get("output", []) if item["type"] == "message"
                    for block in item["content"] if block["type"] == "output_text"
                )
            content = (final_text or completed_text or "".join(output)).strip()
        elif emit:
            content = "".join(output).strip()
        else:
            content = body["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        result = ModelNotes.model_validate_json(content)
        if set(result.routes) == set(ROUTES) and all(0 < len(text.strip()) <= 480 for text in result.routes.values()):
            return result
    except (AttributeError, KeyError, IndexError, TypeError, ValidationError):
        pass
    raise IncompleteModelResponse(terminal if spark else "invalid_chat_completion")


def _analyze_home(payload: HomeSnapshot, emit: StreamEvent | None = None) -> HomeAnalysisResult:
    if payload.halted.get("input"):
        raise HTTPException(422, "本次输入未通过质控，请修正后重新分析。")
    sections = analysis_sections(payload)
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
        snapshot = payload.model_data()
        model_data = {key: snapshot[key] for key in ("mode", "halted", "schemes")}
        model_data["selectedPlot"] = snapshot.get("selectedPlot")
        model_data["params"] = {key: snapshot["params"].get(key) for key in ("ECw", "waterCap", "budget")}
        if "monitoring" in snapshot:
            model_data["monitoring"] = snapshot["monitoring"]
        plot_fields = ("id", "main", "missing", "pH", "ECe", "target", "ece2", "OM", "BD",
                       "esp", "drain", "qcBlocked", "waterMeetsNeed", "designReached")
        model_data["plots"] = [{field: plot[field] for field in plot_fields if field in plot} for plot in snapshot["plots"]]
        prompt_data = json.dumps(model_data, ensure_ascii=False, separators=(",", ":"))
        eligible = eligible_routes(payload)
        for attempt in range(2):
            try:
                args = (provider, key, prompt_data, eligible)
                notes = _model_answer(*args, emit) if emit else _model_answer(*args)
                break
            except IncompleteModelResponse as exc:
                logger.warning("Home analysis attempt %d returned incomplete output: %s", attempt + 1, exc.reason)
                if attempt:
                    raise
                if emit:
                    emit({"type": "retry"})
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


@router.post("/api/home-analysis", response_model=HomeAnalysisResult)
def analyze_home(payload: HomeSnapshot) -> HomeAnalysisResult:
    return _analyze_home(payload)


@router.post("/api/home-analysis/stream")
async def stream_home_analysis(payload: HomeSnapshot) -> StreamingResponse:
    async def events():
        queue: asyncio.Queue[dict] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        connected = True

        def emit(event: dict) -> None:
            if connected:
                loop.call_soon_threadsafe(queue.put_nowait, event)

        async def run() -> None:
            try:
                result = await asyncio.to_thread(_analyze_home, payload, emit)
                queue.put_nowait({"type": "result", "answer": result.model_dump()})
            except HTTPException as exc:
                queue.put_nowait({"type": "error", "message": exc.detail})
            except Exception:
                logger.exception("Home analysis stream failed")
                queue.put_nowait({"type": "error", "message": "分析服务暂时不可用，请重试。"})

        task = asyncio.create_task(run())
        try:
            yield ": analyzing\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=10)
                except TimeoutError:
                    yield ": analyzing\n\n"
                    continue
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                if event["type"] in {"result", "error"}:
                    break
        finally:
            connected = False
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/api/diagnosis-records")
def records() -> dict:
    return {"records": list_analyses()}


@router.get("/api/home-analysis/baseline", response_model=BaselineAnalysis)
def baseline_analysis() -> BaselineAnalysis:
    try:
        return BaselineAnalysis.model_validate_json(BASELINE_ANALYSIS.read_bytes())
    except (OSError, ValidationError):
        raise HTTPException(503, "基准分析暂不可读取。") from None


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
        return {"filename": "soil-demo-" + payload.kind + ".md", "content": render_group_report(snapshot, payload.kind, answer)}
    return write_group_report(snapshot, payload.kind, answer)
