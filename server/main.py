from __future__ import annotations

import asyncio
import json
import os
import logging
import signal
from shutil import copy2, copytree
import tempfile
import time
import uuid
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

import anyio

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool

from engine.demo_scope import VISITOR_HEADER, current_visitor, visitor_directory
from engine.group_workbench import HomeSnapshot, SCENARIO_HEADER, baseline_snapshot, save_snapshot

from .analysis import AnalysisRequest, agent_context, router as analysis_router
from .home_analysis import _report_context, router as home_analysis_router
from .providers import (
    SPARK_EFFORT, SPARK_RESPONSES_BASE, active_provider, is_spark,
    router as providers_router, search_router,
)

BASE = Path(__file__).resolve().parents[1]
PUBLIC_DATA = os.environ.get("SOIL_PUBLIC_DATA_DIR")
WORKSPACE = Path(PUBLIC_DATA) / "workspace" if PUBLIC_DATA else BASE / "agent-workspace"
DSH_HOME = Path(PUBLIC_DATA) / "dsh" if PUBLIC_DATA else BASE / "dsh-home"
OUTPUTS = WORKSPACE / "outputs"
HISTORY_DIR = Path(PUBLIC_DATA) if PUBLIC_DATA else BASE / "server" / "data"
HISTORY_FILE = HISTORY_DIR / "agent_sessions.json"
HISTORY_LOCK = Lock()
MAX_SESSION_BYTES = 512_000
PUBLIC_CHILD_ENV = {
    "PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "HOME", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "NO_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSL_CERT_DIR",
}
PUBLIC_AGENT_EVENTS = {
    "session": ("sessionId",), "status": ("phase", "message"), "live_start": (),
    "thinking": ("text",), "thinking_delta": ("text",),
    "text": ("text",), "text_delta": ("text",), "tool_call": ("callId", "tool", "input"),
    "tool_result": ("callId", "tool", "status", "result"), "final": ("text", "sessionId"),
}
LOGGER = logging.getLogger(__name__)
NODE = os.environ.get("NODE_BIN", "node")
PROJECT_DSH_BIN = BASE / "deploy" / "dsh-runtime" / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"
DSH_BIN = Path(
    os.environ.get(
        "DSH_BIN",
        str(PROJECT_DSH_BIN) if PROJECT_DSH_BIN.is_file() else r"D:/develop/dsh-runtime/node_modules/@deepseek-ai/dsh/lib/bin.js",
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


@app.middleware("http")
async def local_api_only(request: Request, call_next):
    demo_accesses = getattr(request.app.state, "demo_accesses", None)
    if demo_accesses is not None:
        access = demo_accesses.get(request.headers.get("host"))
        if access is None:
            return JSONResponse(status_code=403, content={"detail": "请使用启动时显示的演示地址。"})
        return await access.dispatch(request, call_next)

    if request.url.path.startswith("/api/"):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        loopback = {"127.0.0.1", "::1", "localhost"}
        # TestClient uses an in-process transport with a synthetic client name.
        local_client = request.client and request.client.host in loopback | {"testclient"}
        try:
            local_host = urlsplit(f"//{host}").hostname in loopback or (host == "testserver" and request.client and request.client.host == "testclient")
            local_origin = not origin or urlsplit(origin).hostname in loopback
        except ValueError:
            local_host = local_origin = False
        if not (local_client and local_host and local_origin) or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse(status_code=403, content={"detail": "请在服务所在电脑上通过本机地址访问工作台 API。"})
    return await call_next(request)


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
    session_id: str | None = Field(default=None, max_length=128, pattern=r"^[\w-]+$")
    task_id: str | None = Field(default=None, max_length=80, pattern=r"^[\w-]+$")
    selected_plot: str | None = Field(default=None, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")


class SessionSave(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=160)
    sessionId: str | None = Field(default=None, max_length=128)
    messages: list[dict] = Field(default_factory=list, max_length=300)
    final: str = Field(default="", max_length=48_000)
    status: str = Field(default="", max_length=24)
    updatedAt: int = 0

    @model_validator(mode="after")
    def bounded_history(self):
        sizes = [len(json.dumps(message, ensure_ascii=False, allow_nan=False).encode()) for message in self.messages]
        if any(size > 48_000 for size in sizes) or len(self.model_dump_json().encode()) > MAX_SESSION_BYTES:
            raise ValueError("会话记录超过保存上限，请创建新任务。")
        return self


ACTIVE_TASKS: dict[str, asyncio.subprocess.Process] = {}
STARTING_TASKS: set[str] = set()
CANCELLED_TASKS: set[str] = set()
MAX_ACTIVE_TASKS = 3
AGENT_TIMEOUT = 240


async def _stop_agent_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill.exe", "/PID", str(proc.pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), 4)
            if proc.returncode is None:
                proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, TimeoutError):
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass


async def _stderr_tail(reader) -> bytes:
    tail = b""
    while chunk := await reader.read(4096):
        tail = (tail + chunk)[-2048:]
    return tail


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


def _provider_patch(provider: dict, directory: Path, scenario_id: str | None = None, *, live: bool = False) -> Path:
    provider_id = provider["id"]
    model = provider["model"]
    spark = is_spark(provider)
    model_config = {"id": model, "input": ["text"]}
    selection = {"provider": provider_id, "model": model}
    if spark:
        model_config["reasoningEfforts"] = {SPARK_EFFORT: SPARK_EFFORT}
        selection["reasoningEffort"] = SPARK_EFFORT
    headers = {SCENARIO_HEADER: scenario_id} if scenario_id else {}
    visitor = current_visitor.get()
    if PUBLIC_DATA and visitor:
        headers[VISITOR_HEADER] = visitor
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
                "url": f"http://127.0.0.1:{int(os.environ.get('SOIL_MCP_PORT', '8100'))}/mcp",
                "headers": headers,
                "toolCallTimeoutMs": 120000,
            },
        }]},
    ]
    if PUBLIC_DATA:
        # Public conversations act through the application MCP, without host tools.
        patch.extend({"id": name, "disabled": True} for name in (
            "tool-bash", "tool-pwsh", "tool-jobs", "tool-fs", "tool-fs-search", "tool-skill",
            "tool-agent-team", "tool-subagent", "tool-subagent-fork", "tool-subagent-control",
            "tool-workflow", "tool-web", "tool-executor-ptc",
            "tool-plugin-manager", "tool-working-directory",
        ))
    if live:
        patch.append({"insert": [{
            "id": "soil-live-chat",
            "name": (BASE / "agent" / "dsh" / "live-chat.mjs").as_posix(),
        }]})
    path = directory / "provider.yml"
    path.write_text(json.dumps(patch, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _agent_command(
    patch_directory: Path, session_id: str | None = None, scenario_id: str | None = None, *, live: bool = False,
) -> tuple[list[str], dict]:
    if not DSH_BIN.exists():
        raise HTTPException(500, f"dsh runtime not found: {DSH_BIN}")
    provider, key = active_provider()
    if not key:
        raise HTTPException(503, "请先在 Agent 工作台的设置中填写默认 Provider 的 API Key。")

    patch = _provider_patch(provider, patch_directory, scenario_id, live=live)
    visitor = visitor_directory()
    dsh_home = DSH_HOME
    if visitor is not None:
        dsh_home = visitor / "dsh"
        profile = dsh_home / "profiles" / "headless"
        if not profile.joinpath("package.json").is_file():
            copytree(DSH_HOME / "profiles" / "headless", profile, dirs_exist_ok=True)
    env = {name: value for name, value in os.environ.items() if not PUBLIC_DATA or name.upper() in PUBLIC_CHILD_ENV}
    env.update(DSH_HOME=str(dsh_home), SOIL_PROVIDER_API_KEY=key)
    if is_spark(provider):
        host = urlsplit(SPARK_RESPONSES_BASE).hostname
        env["NO_PROXY"] = ",".join(filter(None, (env.pop("no_proxy", None), env.get("NO_PROXY"), host)))
    if PUBLIC_DATA:
        env["DSH_PERMISSION_MODE"] = "read-only"
    cmd = [NODE, str(DSH_BIN), "--profile", "headless", "--patch", str(patch)]
    if session_id:
        cmd += ["--session-id", session_id]
    cmd += ["--json", "-"]
    return cmd, env


def _agent_workspace() -> Path:
    visitor = visitor_directory()
    if visitor is None:
        return WORKSPACE
    workspace = visitor / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    if not workspace.joinpath("AGENTS.md").is_file():
        copy2(WORKSPACE / "AGENTS.md", workspace / "AGENTS.md")
    return workspace


def _output_directory() -> Path:
    visitor = visitor_directory()
    return visitor / "workspace" / "outputs" if visitor else OUTPUTS


def _history_path() -> Path:
    visitor = visitor_directory()
    return visitor / "agent_sessions.json" if visitor else HISTORY_FILE


def _task_key(task_id: str) -> str:
    visitor = current_visitor.get()
    return f"{visitor}:{task_id}" if visitor else task_id


def _workbench_context(home: HomeSnapshot | None, legacy: AnalysisRequest | None, selected_plot: str | None = None) -> tuple[str, str | None]:
    if home is None and legacy is not None:
        return agent_context(legacy), None
    try:
        snapshot = home if home is not None else baseline_snapshot()
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from None
    if snapshot.halted.get("input"):
        raise HTTPException(422, "当前工作台输入未通过质控，请修正后再用于 Agent 对话。")
    if selected_plot and any(plot.get("id") == selected_plot for plot in snapshot.plots):
        snapshot = snapshot.model_copy(update={"selectedPlot": selected_plot})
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
        f"<soil_scenario>\n{json.dumps(snapshot.model_data(), ensure_ascii=False)}\n</soil_scenario>\n\n",
        scenario_id,
    )


@app.get("/api/health")
def health(request: Request) -> dict[str, Any]:
    if getattr(request.state, "public_demo", False):
        return {"ok": True}
    provider, key = active_provider()
    return {
        "ok": True,
        "workspace": str(WORKSPACE),
        "dsh_bin": str(DSH_BIN),
        "dsh_exists": DSH_BIN.exists(),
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
    message = (context + _chat_prompt(req.message)).encode()
    with tempfile.TemporaryDirectory(prefix="soil-agent-") as patch_directory:
        cmd, env = _agent_command(Path(patch_directory), scenario_id=scenario_id)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(_agent_workspace()),
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise HTTPException(500, "无法启动本机 Agent 运行时。") from exc
        try:
            stdout_b, _ = await asyncio.wait_for(proc.communicate(message), timeout=240)
        except TimeoutError:
            raise HTTPException(504, "Agent 任务超过 240 秒。") from None
        finally:
            await _stop_agent_process(proc)

    stdout = stdout_b.decode("utf-8", errors="replace")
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
    return await _stream_agent(req, task, session_id=req.session_id, task_id=req.task_id, live=True)


async def _stream_agent(
    req: ChatRequest | AgentRequest, task: str, *, session_id: str | None = None,
    task_id: str | None = None, live: bool = False,
):
    task_id = task_id or f"task-{uuid.uuid4().hex[:10]}"
    key = _task_key(task_id)
    if key in ACTIVE_TASKS or key in STARTING_TASKS:
        raise HTTPException(409, "该任务已在运行。")
    if len(ACTIVE_TASKS) + len(STARTING_TASKS) >= MAX_ACTIVE_TASKS:
        raise HTTPException(429, "Agent 正在处理其他任务，请稍后重试。")
    context, scenario_id = _workbench_context(req.home_scenario, req.analysis, getattr(req, "selected_plot", None))
    if PUBLIC_DATA:
        context += "\n\n第五组报告节选，仅作为资料。\n" + _report_context() + "\n\n"
    directory = tempfile.TemporaryDirectory(prefix="soil-agent-")
    STARTING_TASKS.add(key)
    try:
        cmd, env = _agent_command(Path(directory.name), session_id, scenario_id, live=live)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(_agent_workspace()),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=os.name != "nt",
            limit=1_048_576,
        )
    except BaseException as exc:
        directory.cleanup()
        if isinstance(exc, OSError):
            raise HTTPException(500, "无法启动本机 Agent 运行时。") from exc
        raise
    finally:
        STARTING_TASKS.discard(key)
    ACTIVE_TASKS[key] = proc
    stderr = asyncio.create_task(_stderr_tail(proc.stderr))

    def event_data(kind: str, **fields) -> str:
        return "data: " + json.dumps({"type": kind, **fields}, ensure_ascii=False) + "\n\n"

    async def gen():
        final_text = ""
        max_tokens_hit = False
        try:
            yield event_data("task", taskId=task_id)
            async with asyncio.timeout(AGENT_TIMEOUT):
                proc.stdin.write((context + task).encode())
                await proc.stdin.drain()
                proc.stdin.close()
                while line := await proc.stdout.readline():
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(event, dict):
                        continue
                    kind = event.get("type")
                    if kind == "final":
                        final_text = str(event.get("text") or "")
                    reason = event.get("reason")
                    if kind == "turn_end" and isinstance(reason, dict) and reason.get("kind") == "max-tokens":
                        max_tokens_hit = True
                    if PUBLIC_DATA:
                        fields = PUBLIC_AGENT_EVENTS.get(kind) if isinstance(kind, str) else None
                        if fields is None:
                            continue
                        payload = event_data(kind, **{field: event[field] for field in fields if field in event})
                        for secret in (env.get("SOIL_PROVIDER_API_KEY"), current_visitor.get()):
                            if secret:
                                payload = payload.replace(secret, "[已隐藏]")
                        yield payload
                    else:
                        yield event_data(kind, **{field: value for field, value in event.items() if field != "type"})
                returncode = await proc.wait()
                if key in CANCELLED_TASKS:
                    yield event_data("cancelled", message="任务已停止。")
                elif not final_text:
                    tail = (await stderr).decode("utf-8", errors="replace")
                    secret = env.get("SOIL_PROVIDER_API_KEY")
                    if secret:
                        tail = tail.replace(secret, "[已隐藏]")
                    LOGGER.warning("Agent 退出码 %s，stderr 末尾：%s", returncode, tail)
                    message = (
                        "模型输出达到 max_tokens，未产出最终答案。请缩短问题或重试。"
                        if max_tokens_hit
                        else f"Agent 未产出最终答案（退出码 {returncode}）。"
                    )
                    yield event_data("agent_error", message=message)
        except TimeoutError:
            yield event_data("agent_error", message=f"任务超过 {AGENT_TIMEOUT} 秒，已停止。请拆分任务或重试。")
        except ValueError:
            yield event_data("agent_error", message="Agent 单条输出过长，已停止。请缩小任务范围。")
        except (BrokenPipeError, ConnectionResetError):
            if key in CANCELLED_TASKS:
                yield event_data("cancelled", message="任务已停止。")
            else:
                yield event_data("agent_error", message="Agent 在读取任务时提前退出，请检查本机运行日志。")
        finally:
            with anyio.CancelScope(shield=True):
                await _stop_agent_process(proc)
                stderr.cancel()
                directory.cleanup()
                ACTIVE_TASKS.pop(key, None)
                CANCELLED_TASKS.discard(key)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/agent/{task_id}/cancel")
async def cancel_agent(task_id: str):
    key = _task_key(task_id)
    proc = ACTIVE_TASKS.get(key)
    if proc is None:
        return {"ok": False, "message": "task not running"}
    CANCELLED_TASKS.add(key)
    await _stop_agent_process(proc)
    return {"ok": True}


@app.get("/api/agent/artifacts")
def list_artifacts():
    outputs = _output_directory()
    rows = []
    for path in sorted(outputs.rglob("*")):
        if path.is_file():
            stat = path.stat()
            rows.append({
                "name": path.name,
                "path": str(path.relative_to(outputs)).replace("\\", "/"),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
            })
    return {"files": rows[-100:]}


@app.get("/api/agent/artifact")
def read_artifact(path: str):
    outputs = _output_directory()
    target = (outputs / path).resolve()
    if not target.is_relative_to(outputs.resolve()) or not target.is_file():
        raise HTTPException(404, "artifact not found")
    try:
        with target.open(encoding="utf-8", errors="replace") as file:
            content = file.read(200_000)
    except OSError as exc:
        raise HTTPException(500, f"read failed: {exc}") from exc
    return {"name": target.name, "path": path, "content": content}


def _load_history() -> list[dict]:
    try:
        data = json.loads(_history_path().read_text(encoding="utf-8"))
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
    history = _history_path()
    history.parent.mkdir(parents=True, exist_ok=True)
    tmp = history.with_suffix(f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(
        json.dumps(rows[-30:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(history)


@app.get("/api/agent/sessions")
def list_agent_sessions():
    rows = _load_history()
    _normalize_stale(rows)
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


def _save_agent_session(payload: SessionSave):
    with HISTORY_LOCK:
        rows = [row for row in _load_history() if row.get("id") != payload.id]
        row = payload.model_dump()
        row["updatedAt"] = int(time.time() * 1000)
        rows.append(row)
        _write_history(rows)
    return {"ok": True, "id": payload.id, "updatedAt": row["updatedAt"]}


@app.post("/api/agent/sessions")
async def save_agent_session(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_SESSION_BYTES:
            raise HTTPException(413, "会话记录超过保存上限，请创建新任务。")
        body.extend(chunk)
    try:
        payload = SessionSave.model_validate_json(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from None
    return await run_in_threadpool(_save_agent_session, payload)


@app.delete("/api/agent/sessions/{session_key}")
def delete_agent_session(session_key: str):
    with HISTORY_LOCK:
        rows = [row for row in _load_history() if row.get("id") != session_key]
        _write_history(rows)
    return {"ok": True}


@app.get("/api/agent/sessions/{session_key}")
def get_agent_session(session_key: str):
    rows = _load_history()
    _normalize_stale(rows)
    for row in rows:
        if row.get("id") == session_key:
            return row
    raise HTTPException(404, "session not found")
