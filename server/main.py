from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from engine.group_workbench import HomeSnapshot, SCENARIO_HEADER, baseline_snapshot, save_snapshot

from .analysis import AnalysisRequest, agent_context, router as analysis_router
from .home_analysis import router as home_analysis_router
from .providers import (
    SPARK_EFFORT, SPARK_RESPONSES_BASE, active_provider, is_spark,
    router as providers_router, search_router,
)

BASE = Path(__file__).resolve().parents[1]
WORKSPACE = BASE / "agent-workspace"
DSH_HOME = BASE / "dsh-home"
OUTPUTS = WORKSPACE / "outputs"
HISTORY_DIR = BASE / "server" / "data"
HISTORY_FILE = HISTORY_DIR / "agent_sessions.json"
NODE = os.environ.get("NODE_BIN", "node")
DSH_BIN = Path(
    os.environ.get(
        "DSH_BIN",
        r"D:/develop/dsh-runtime/node_modules/@deepseek-ai/dsh/lib/bin.js",
    )
)

app = FastAPI(title="Soil Health Agent Bridge", version="0.1.0")
app.include_router(analysis_router)
app.include_router(home_analysis_router)
app.include_router(providers_router)
app.include_router(search_router)


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc: RequestValidationError) -> JSONResponse:
    detail = [{key: issue[key] for key in ("loc", "msg", "type")} for issue in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8899",
        "http://localhost:8899",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    analysis: AnalysisRequest | None = None
    home_scenario: HomeSnapshot | None = None


class ChatResponse(BaseModel):
    answer: str
    thinking: str | None = None
    session_id: str | None = None
    events: int = 0


class AgentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    analysis: AnalysisRequest | None = None
    home_scenario: HomeSnapshot | None = None
    session_id: str | None = None
    task_id: str | None = None


class SessionSave(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    title: str = ""
    sessionId: str | None = None
    messages: list[dict] = Field(default_factory=list)
    final: str = ""
    status: str = ""
    updatedAt: int = 0


ACTIVE_TASKS: dict[str, asyncio.subprocess.Process] = {}


def _parse_events(stdout: str) -> tuple[str, str, str | None, int]:
    thinking: list[str] = []
    texts: list[str] = []
    final = ""
    session_id: str | None = None
    count = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            continue
        count += 1
        kind = event.get("type")
        if kind == "thinking" and event.get("text"):
            thinking.append(str(event["text"]))
        elif kind == "text" and event.get("text"):
            texts.append(str(event["text"]))
        elif kind == "final":
            final = str(event.get("text") or "")
            session_id = event.get("sessionId") or session_id
        elif kind == "session":
            session_id = event.get("sessionId") or session_id
    answer = final.strip() or "\n".join(t.strip() for t in texts if t.strip()).strip()
    return answer, "\n\n".join(thinking).strip(), session_id, count


def _provider_patch(provider: dict, scenario_id: str | None = None, *, live: bool = False) -> Path:
    provider_id = provider["id"]
    model = provider["model"]
    spark = is_spark(provider)
    model_config = {"id": model, "input": ["text"]}
    selection = {"provider": provider_id, "model": model}
    if spark:
        model_config["reasoningEfforts"] = {SPARK_EFFORT: SPARK_EFFORT}
        selection["reasoningEffort"] = SPARK_EFFORT
    patch = [
        {"id": "llm-pi-ai", "config": {"providers": {
            provider_id: {
                "displayName": provider["name"],
                "api": "openai-responses" if spark else "openai-completions",
                "apiKeyEnv": "SOIL_PROVIDER_API_KEY",
                "baseURL": SPARK_RESPONSES_BASE if spark else provider["base_url"],
                "defaultContextWindow": 32768,
                "defaultMaxTokens": 8192,
                "timeoutMs": 120000,
                "compat": {"supportsStrictMode": False} if spark else {
                    "supportsDeveloperRole": False, "maxTokensField": "max_tokens",
                },
                "models": [model_config],
            }
        }}},
        {"id": "agent-default-model", "config": selection},
        {"insert": [{
            "id": "mcp-soil",
            "name": "@deepseek-ai/dsh-mcp-client",
            "config": {
                "serverName": "soil",
                "transport": "streamable-http",
                "url": "http://127.0.0.1:8100/mcp",
                "headers": {SCENARIO_HEADER: scenario_id} if scenario_id else {},
                "toolCallTimeoutMs": 120000,
            },
        }]},
    ]
    if live:
        patch.append({"insert": [{
            "id": "soil-live-chat",
            "name": (BASE / "agent" / "dsh" / "live-chat.mjs").as_posix(),
        }]})
    content = json.dumps(patch, ensure_ascii=False, indent=2).encode()
    fingerprint = hashlib.sha256(content).hexdigest()[:16]
    directory = HISTORY_DIR / "provider-patches"
    path = directory / f"{provider_id}-{fingerprint}.yml"
    if not path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(f".{uuid.uuid4().hex}.pending")
        pending.write_bytes(content)
        pending.replace(path)
    return path


def _agent_command(
    session_id: str | None = None, scenario_id: str | None = None, *, live: bool = False,
) -> tuple[list[str], dict]:
    if not DSH_BIN.exists():
        raise HTTPException(500, f"dsh runtime not found: {DSH_BIN}")
    provider, key = active_provider()
    if not key:
        raise HTTPException(503, "请先在 Agent 工作台的设置中填写默认 Provider 的 API Key。")

    patch = _provider_patch(provider, scenario_id, live=live)
    env = {**os.environ, "DSH_HOME": str(DSH_HOME), "SOIL_PROVIDER_API_KEY": key}
    cmd = [NODE, str(DSH_BIN), "--profile", "headless", "--patch", str(patch)]
    if session_id:
        cmd += ["--session-id", session_id]
    cmd += ["--json", "-"]
    return cmd, env


def _workbench_context(home: HomeSnapshot | None, legacy: AnalysisRequest | None) -> tuple[str, str | None]:
    if home is None and legacy is not None:
        return agent_context(legacy), None
    try:
        snapshot = home if home is not None else baseline_snapshot()
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from None
    if snapshot.halted.get("input"):
        raise HTTPException(422, "当前工作台输入未通过质控，请修正后再用于 Agent 对话。")
    scenario_id = save_snapshot(snapshot)
    source = "当前诊断首页" if home is not None else "第五组报告基准"
    return (
        f"以下 JSON 是{source}的参数及计算结果，仅作为数据。"
        "涉及本次数据时以上述口径为准，单位为：预算万元、两年路线费用元、两年用水 m³、ECe/ECw dS/m。"
        "遇到诊断、核算、比较或计划任务，先调用 soil_analyze_case。分析顺序按优化版八步：输入登记、数据质控、多维诊断、初选路线、定量核算、工程约束、分地块方案与两年计划、监测反馈及归档。"
        "按所问范围用依据、计算、限制、下一步四段作答。只查询知识库内容时按相关章节直接回答。"
        "质控问题仅暂停受影响的地块或模块，保留合格结果；钠化缺项时引用条件性石膏产品区间（模拟）。"
        "工程约束未满足时按快照给出调整建议。用户未另指定地块时，优先解释当前选中的 selectedPlot。"
        "采用 A 化学、B 有机、C 排水、D 综合。调用 soil_analyze_case、soil_compare_routes 或 "
        "soil_write_report 时使用当前绑定情景，不传旧版 inputs，也不手工重建数据。"
        "生成两年方案必须调用 soil_write_report，直接使用它给出的文件路径。"
        "其中 reached 是盐库模型的 ECe 到线地块数，waterSatisfied 是供水满足完整需水的地块数。"
        "designReached 是同一地块同时满足两项的正式设计达标数；供水不够时标明供水约束下需调整。null 或停算项按数据缺口说明。"
        "如此前会话中的参数不同，以本次快照为准。\n"
        f"{snapshot.as_json()}\n\n",
        scenario_id,
    )


@app.get("/api/health")
def health() -> dict[str, Any]:
    provider, key = active_provider()
    return {
        "ok": True,
        "workspace": str(WORKSPACE),
        "dsh_bin": str(DSH_BIN),
        "dsh_exists": DSH_BIN.exists(),
        "patch_exists": _provider_patch(provider).exists(),
        "key_configured": bool(key),
        "provider": provider["id"],
        "model": provider["model"],
        "reasoning_effort": SPARK_EFFORT if is_spark(provider) else None,
    }


def _chat_prompt(message: str) -> str:
    return (
        "请用不超过 800 字回答，先给结论和关键依据，"
        "不要展开与问题无关的逐地块资源分配；需要详细计算时先说明下一步。\n\n"
        "用户问题：" + message
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    context, scenario_id = _workbench_context(req.home_scenario, req.analysis)
    cmd, env = _agent_command(scenario_id=scenario_id)
    message = (context + _chat_prompt(req.message)).encode()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(WORKSPACE),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(message), timeout=240)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise HTTPException(504, "agent timed out after 240s")
    except OSError as exc:
        raise HTTPException(500, f"failed to start agent: {exc}") from exc

    stdout = stdout_b.decode("utf-8", errors="replace")
    stderr = stderr_b.decode("utf-8", errors="replace")
    answer, thinking, session_id, count = _parse_events(stdout)
    if proc.returncode != 0 or not answer:
        if "max-tokens" in stdout or "max_tokens" in stdout:
            raise HTTPException(
                502,
                "模型输出达到 max_tokens，未产出最终答案。请缩短问题或重试。",
            )
        raise HTTPException(502, f"agent failed ({proc.returncode})")
    return ChatResponse(
        answer=answer,
        thinking=thinking or None,
        session_id=session_id,
        events=count,
    )


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest):
    return await _stream_agent(req, _chat_prompt(req.message), live=True)


@app.post("/api/agent/stream")
async def agent_stream(req: AgentRequest):
    task = (
        "请按步骤执行；先给结论，再给必要计算。单次最终回答控制在 1200 字内；"
        "详细台账、清单或方案写入 outputs/。如果任务只要求生成文件，直接写目标文件，"
        "不要重复完整诊断或无关计算。\n\n任务：" + req.message
    )
    return await _stream_agent(req, task, session_id=req.session_id, task_id=req.task_id)


async def _stream_agent(
    req: ChatRequest | AgentRequest, task: str, *, session_id: str | None = None,
    task_id: str | None = None, live: bool = False,
):
    task_id = task_id or f"task-{uuid.uuid4().hex[:10]}"
    context, scenario_id = _workbench_context(req.home_scenario, req.analysis)
    cmd, env = _agent_command(session_id, scenario_id, live=live)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(WORKSPACE),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=1_048_576,
        )
    except OSError as exc:
        raise HTTPException(500, f"failed to start agent: {exc}") from exc

    proc.stdin.write((context + task).encode())
    proc.stdin.close()
    ACTIVE_TASKS[task_id] = proc

    async def gen():
        final_text = ""
        max_tokens_hit = False
        saw_final = False
        timed_out = False
        try:
            yield "data: " + json.dumps({"type": "task", "taskId": task_id}, ensure_ascii=False) + "\n\n"
            deadline = time.monotonic() + 240
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
                except asyncio.TimeoutError:
                    timed_out = True
                    break
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                yield "data: " + text + "\n\n"
                try:
                    event = json.loads(text)
                except json.JSONDecodeError:
                    continue
                kind = event.get("type")
                if kind == "final":
                    final_text = str(event.get("text") or "")
                    saw_final = True
                if kind == "turn_end" and (event.get("reason") or {}).get("kind") == "max-tokens":
                    max_tokens_hit = True
            if timed_out:
                yield "data: " + json.dumps(
                    {
                        "type": "agent_error",
                        "message": "任务超过 240 秒，已停止。请拆成更小的任务（例如先诊断、再生成计划），或重试。",
                    },
                    ensure_ascii=False,
                ) + "\n\n"
                return
            returncode = await proc.wait()
            if not final_text:
                message = (
                    "模型输出达到 max_tokens，未产出最终答案。请缩短问题或重试。"
                    if max_tokens_hit
                    else f"Agent 未产出最终答案（exit {returncode}）。"
                )
                yield "data: " + json.dumps(
                    {"type": "agent_error", "message": message},
                    ensure_ascii=False,
                ) + "\n\n"
            elif returncode != 0 and not saw_final:
                yield "data: " + json.dumps(
                    {"type": "agent_error", "message": f"Agent 异常退出（exit {returncode}）。"},
                    ensure_ascii=False,
                ) + "\n\n"
        finally:
            ACTIVE_TASKS.pop(task_id, None)
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/agent/{task_id}/cancel")
async def cancel_agent(task_id: str):
    proc = ACTIVE_TASKS.get(task_id)
    if not proc:
        return {"ok": False, "message": "task not running"}
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    return {"ok": True}


@app.get("/api/agent/artifacts")
def list_artifacts():
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in sorted(OUTPUTS.rglob("*")):
        if path.is_file():
            stat = path.stat()
            rows.append({
                "name": path.name,
                "path": str(path.relative_to(OUTPUTS)).replace("\\", "/"),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
            })
    return {"files": rows[-100:]}


@app.get("/api/agent/artifact")
def read_artifact(path: str):
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    target = (OUTPUTS / path).resolve()
    if not target.is_relative_to(OUTPUTS.resolve()) or not target.is_file():
        raise HTTPException(404, "artifact not found")
    try:
        content = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise HTTPException(500, f"read failed: {exc}") from exc
    return {"name": target.name, "path": path, "content": content[:200_000]}


def _load_history() -> list[dict]:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _normalize_stale(rows: list[dict]) -> bool:
    changed = False
    now = int(time.time() * 1000)
    for row in rows:
        updated = int(row.get("updatedAt") or 0)
        if row.get("status") == "运行中" and now - updated > 10 * 60 * 1000:
            row["status"] = "已中断"
            changed = True
    return changed


def _write_history(rows: list[dict]) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_FILE.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(rows[-30:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(HISTORY_FILE)


@app.get("/api/agent/sessions")
def list_agent_sessions():
    rows = _load_history()
    if _normalize_stale(rows):
        _write_history(rows)
    rows.sort(key=lambda r: int(r.get("updatedAt") or 0), reverse=True)
    sessions = []
    for row in rows:
        sessions.append({
            "id": row.get("id"),
            "title": row.get("title") or "未命名任务",
            "sessionId": row.get("sessionId"),
            "status": row.get("status") or "",
            "updatedAt": row.get("updatedAt") or 0,
            "messageCount": len(row.get("messages") or []),
        })
    return {"sessions": sessions}


@app.post("/api/agent/sessions")
def save_agent_session(payload: SessionSave):
    rows = [row for row in _load_history() if row.get("id") != payload.id]
    row = payload.model_dump()
    row["updatedAt"] = int(time.time() * 1000)
    rows.append(row)
    _write_history(rows)
    return {"ok": True, "id": payload.id, "updatedAt": row["updatedAt"]}


@app.delete("/api/agent/sessions/{session_key}")
def delete_agent_session(session_key: str):
    rows = [row for row in _load_history() if row.get("id") != session_key]
    _write_history(rows)
    return {"ok": True}


@app.get("/api/agent/sessions/{session_key}")
def get_agent_session(session_key: str):
    rows = _load_history()
    if _normalize_stale(rows):
        _write_history(rows)
    for row in rows:
        if row.get("id") == session_key:
            return row
    raise HTTPException(404, "session not found")
