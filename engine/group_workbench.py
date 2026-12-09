from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .demo_scope import visitor_directory

BASE = Path(__file__).resolve().parents[1]
PUBLIC_DATA = os.environ.get("SOIL_PUBLIC_DATA_DIR")
GROUP_DB = (Path(PUBLIC_DATA) if PUBLIC_DATA else BASE / "server" / "data") / "group-scenarios.sqlite3"
GROUP_OUTPUT_DIR = (Path(PUBLIC_DATA) / "workspace" if PUBLIC_DATA else BASE / "agent-workspace") / "outputs"
ROUTES = {"A": "A 化学主导", "B": "B 有机主导", "C": "C 排水主导", "D": "D 综合"}
MEASURES = {
    "A": "石膏调理和淋洗。先确认钠化诊断、石膏质量及现有排水能否承接淋出盐分。",
    "B": "有机培肥、深松和淋洗。先核实原料供应、腐熟度和盐分，有机物料不能承担排盐工程的作用。",
    "C": "暗管排水、淋洗和耐盐品种。先核实排水去向与承泄水质，复测钠化和压实。",
    "D": "按地块组合排水、化学调理和培肥。排水先行，材料用量需按补测和批次质检结果确定。",
}
SCENARIO_HEADER = "X-Soil-Scenario"
LEGACY_WORKFLOW_STAGES = ("read", "qc", "diagnosis", "rules", "calculation", "routes", "output")
WORKFLOW_STAGES = ("read", "qc", "diagnosis", "candidates", "calculation", "routes", "output", "monitoring")
CHECKPOINT_NAMES = {"d1": "质控", "d2": "钠化资料", "d3": "水量、预算和物料"}
PARAM_NUMBERS = "ECw ET waterCap budget gypsumPrice organicPrice straw manure purchased gypsumPure transportRate laborRate compostYield".split()
PLOT_NUMBERS = "area pH ECe target OM BD germ esp cec ECd sar yr lr wm wr w net waterNeeded ece2 gypsumProduct organic".split()
SCHEME_NUMBERS = "reached total water cost waterSatisfied designReached organicShortfall".split()
TOTAL_NUMBERS = "water reached waterSatisfied designReached costTotal balance gypsumProduct organic compost compostWet biocharDry organicShortfall omIncrease reserve".split()
PLOT_FLAGS = ("qcBlocked", "waterMeetsNeed", "reached", "designReached")
HALT_FLAGS = "strict input partial diagnosis salinity water gypsum organic cost costs gypsumInput gypsumPrice organicPrice budget".split()
COST_UNITS = {
    "石膏（产品）": "t", "秸秆收集": "t", "粪肥": "t", "原料运输": "t·km",
    "堆制": "t（干基）", "外购有机肥": "t", "施用人工": "t", "暗管排水": "亩",
    "深松": "亩", "耐盐品种": "亩", "覆盖": "亩", "监测": "样次", "水费": "m³",
}


def _project_numbers(section: dict, keys) -> dict:
    if not isinstance(section, dict):
        raise ValueError("情景的核算表须为对象。")
    projected = {}
    for key in keys:
        if key not in section:
            continue
        value = section[key]
        if value is not None and (type(value) not in (int, float) or not -1e50 < value < 1e50):
            raise ValueError(f"情景字段 {key} 须为有限数值。")
        projected[key] = value
    return projected


def _project_flags(section: dict, keys) -> dict:
    projected = {}
    for key in keys:
        if key not in section:
            continue
        value = section[key]
        if value is not None and type(value) is not bool:
            raise ValueError(f"情景字段 {key} 须为布尔值。")
        projected[key] = value
    return projected


class WorkflowStep(BaseModel):
    id: Literal["read", "qc", "diagnosis", "rules", "candidates", "calculation", "routes", "output", "monitoring"]
    status: Literal["done", "limited", "blocked"]


class Checkpoint(BaseModel):
    status: Literal["passed", "limited", "blocked"]
    detail: str = Field(min_length=1, max_length=800)


class MonitoringResult(BaseModel):
    plotId: str
    ece: float = Field(ge=0, le=50)
    target: float | None = None
    reached: bool | None = None


class HomeSnapshot(BaseModel):
    mode: Literal["strict", "scenario"]
    params: dict
    plots: list[dict] = Field(min_length=1, max_length=20)
    schemes: list[dict] = Field(min_length=4, max_length=4)
    totals: dict
    halted: dict
    qc: list[dict] = Field(max_length=100)
    selectedPlot: str | None = Field(default=None, max_length=32)
    candidates: list[dict] | None = Field(default=None, max_length=4)
    workflow: list[WorkflowStep] | None = None
    ruleLog: list[str] | None = Field(default=None, max_length=14)
    checkpoints: dict[Literal["d1", "d2", "d3"], Checkpoint] | None = None
    monitoring: MonitoringResult | None = None

    @model_validator(mode="after")
    def valid_snapshot(self):
        if sorted(str(s.get("key")) for s in self.schemes) != list(ROUTES):
            raise ValueError("当前四条路线数据不完整。")
        for key in ("ECw", "ET", "waterCap", "budget"):
            value = self.params.get(key)
            if value is None and (self.halted.get("input") is True or self.halted.get("partial") is True or (key == "ET" and self.mode == "strict")):
                continue
            if type(value) not in (int, float):
                raise ValueError(f"情景参数 {key} 缺失或无效。")
        if self.workflow is not None and tuple(step.id for step in self.workflow) not in (WORKFLOW_STAGES, LEGACY_WORKFLOW_STAGES):
            raise ValueError("运行流程步骤不完整或顺序有误。")
        if self.checkpoints is not None and set(self.checkpoints) != set(CHECKPOINT_NAMES):
            raise ValueError("运行流程判定点不完整。")
        self.model_data()
        self.as_json()
        return self

    def model_data(self) -> dict:
        """Keep the model input to known fields and values. Display text stays in the archive."""
        params = _project_numbers(self.params, PARAM_NUMBERS)
        if self.params.get("ecMethod") in ("saturated", "unknown"):
            params["ecMethod"] = self.params["ecMethod"]
        plots = []
        for plot in self.plots:
            identifier = plot.get("id")
            if not isinstance(identifier, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,16}", identifier) is None:
                raise ValueError("地块编号仅支持 1–16 个字母、数字、下划线和短横线。")
            row = {"id": identifier, **_project_numbers(plot, PLOT_NUMBERS), **_project_flags(plot, PLOT_FLAGS)}
            grades = plot.get("evidenceGrades")
            if isinstance(grades, dict):
                row["evidenceGrades"] = {key: grades[key] for key in ("salinity", "sodicity", "structure", "fertility", "drainage")
                                         if grades.get(key) in ("A", "B", "C", "D")}
            if plot.get("drain") in ("较好", "一般", "较差"):
                row["drain"] = plot["drain"]
            for field, allowed in (
                ("main", {"待质控", "维持现状", "排水", "轻度盐分", "盐分", "碱化风险", "碱化", "结构", "肥力维持", "肥力"}),
                ("sub", {"排水", "轻度盐分", "盐分", "碱化风险", "碱化", "结构", "肥力维持", "肥力"}),
                ("missing", {"ESP", "SAR", "CEC", "主要离子", "地下水埋深", "排水去向与水质", "材料品质"}),
            ):
                values = plot.get(field)
                if isinstance(values, list):
                    row[field] = [value for value in values if isinstance(value, str) and value in allowed]
            interval = plot.get("gypsumRange")
            if isinstance(interval, list) and len(interval) == 2:
                bounds = _project_numbers(dict(enumerate(interval)), range(2))
                row["gypsumRange"] = list(bounds.values())
            plots.append(row)
        data = {
            "mode": self.mode,
            "params": params,
            "plots": plots,
            "schemes": [{"key": row["key"], **_project_numbers(row, SCHEME_NUMBERS)} for row in self.schemes],
            "totals": _project_numbers(self.totals, TOTAL_NUMBERS),
            "halted": _project_flags(self.halted, HALT_FLAGS),
        }
        data["totals"]["cost"] = _project_numbers(self.totals.get("cost") or {}, COST_UNITS)
        data["ruleLog"] = [key for key in self.ruleLog or [] if re.fullmatch(r"R(?:0[1-9]|1[0-4])", key)]
        if self.selectedPlot in {plot["id"] for plot in plots}:
            data["selectedPlot"] = self.selectedPlot
        if self.monitoring and self.monitoring.plotId in {plot["id"] for plot in plots}:
            data["monitoring"] = self.monitoring.model_dump()
        if self.workflow:
            data["workflow"] = [step.model_dump() for step in self.workflow]
        if self.checkpoints:
            data["checkpoints"] = {key: {"status": point.status} for key, point in self.checkpoints.items()}
        return data

    def for_agent_tools(self) -> HomeSnapshot:
        data = self.model_data()
        candidates = [{"key": item["key"], "reason": MEASURES[item["key"]]} for item in self.candidates or []
                      if isinstance(item.get("key"), str) and item["key"] in MEASURES]
        fields = set(PARAM_NUMBERS + PLOT_NUMBERS) | {"ecMethod", "CEC", "ESP", "SAR", "drain"}
        plot_ids = {plot["id"] for plot in data["plots"]}
        qc = []
        for item in self.qc:
            field, plot_id = item.get("field"), item.get("plotId")
            if not isinstance(field, str) or field not in fields or item.get("level") not in ("bad", "info"):
                continue
            prefix = f"{plot_id} " if isinstance(plot_id, str) and plot_id in plot_ids else ""
            qc.append({"level": item["level"], "field": field, "text": f"{prefix}{field} 待核对。"})
        return self.model_copy(update={
            "params": data["params"], "plots": data["plots"], "schemes": data["schemes"],
            "totals": data["totals"], "halted": data["halted"],
            "selectedPlot": data.get("selectedPlot"),
            "qc": qc, "candidates": candidates, "ruleLog": data["ruleLog"],
            "checkpoints": {key: point.model_copy(update={"detail": ""}) for key, point in (self.checkpoints or {}).items()} or None,
            "monitoring": self.monitoring if "monitoring" in data else None,
        })

    def as_json(self) -> str:
        content = json.dumps(
            self.model_dump(exclude_none=True), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        if len(content.encode()) > 28_000:
            raise ValueError("当前情景数据过大。")
        return content


class AnalysisSections(BaseModel):
    basis: list[str]
    calculation: list[str]
    limitations: list[str]
    next_steps: list[str]


class AnalysisProvenance(BaseModel):
    provider_id: str
    model: str
    prompt_version: str


class HomeAnalysis(BaseModel):
    summary: str = Field(min_length=1, max_length=600)
    routes: dict[str, str]
    next_steps: str = Field(min_length=1, max_length=480)
    sections: AnalysisSections | None = None
    provenance: AnalysisProvenance | None = None


@lru_cache(maxsize=2)
def _baseline_json(scenario: str) -> str:
    if scenario not in ("base", "reduced"):
        raise ValueError("情景仅支持 base 和 reduced。")
    try:
        result = subprocess.run(
            [os.environ.get("NODE_BIN", "node"), str(BASE / "engine" / "group-snapshot.cjs"), scenario],
            capture_output=True, check=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("无法读取首页基准情景，请检查 Node.js 或从首页传入情景。") from None
    return result.stdout.decode("utf-8")


def baseline_snapshot(scenario: str = "base") -> HomeSnapshot:
    return HomeSnapshot.model_validate_json(_baseline_json(scenario))


def _connect(*, analysis_records: bool = False):
    visitor = visitor_directory() if analysis_records else None
    database = visitor / GROUP_DB.name if visitor else GROUP_DB
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS scenarios (
            id TEXT PRIMARY KEY, snapshot TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS home_analyses (
            id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL REFERENCES scenarios(id),
            created_at INTEGER NOT NULL, answer TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS home_analyses_created ON home_analyses (created_at DESC);
    """)
    return connection


def _save_snapshot(connection: sqlite3.Connection, snapshot: HomeSnapshot) -> str:
    content = snapshot.as_json()
    identifier = hashlib.sha256(content.encode()).hexdigest()
    connection.execute("INSERT OR IGNORE INTO scenarios VALUES (?, ?)", (identifier, content))
    return identifier


def save_snapshot(snapshot: HomeSnapshot) -> str:
    with closing(_connect()) as connection, connection:
        return _save_snapshot(connection, snapshot)


def load_snapshot(identifier: str) -> HomeSnapshot:
    with closing(_connect()) as connection:
        row = connection.execute("SELECT snapshot FROM scenarios WHERE id = ?", (identifier,)).fetchone()
    if row is None:
        raise ValueError("找不到本次工作台情景，请回到首页重新提交。")
    return HomeSnapshot.model_validate_json(row["snapshot"])


def save_analysis(snapshot: HomeSnapshot, answer: HomeAnalysis) -> dict:
    record = {"id": uuid.uuid4().hex, "created_at": int(time.time() * 1000)}
    with closing(_connect(analysis_records=True)) as connection, connection:
        identifier = _save_snapshot(connection, snapshot)
        connection.execute(
            "INSERT INTO home_analyses VALUES (?, ?, ?, ?)",
            (record["id"], identifier, record["created_at"], answer.model_dump_json()),
        )
    return record


def list_analyses() -> list[dict]:
    with closing(_connect(analysis_records=True)) as connection:
        rows = connection.execute("""
            SELECT a.id, a.created_at, s.snapshot FROM home_analyses a
            JOIN scenarios s ON a.scenario_id = s.id ORDER BY a.created_at DESC LIMIT 200
        """).fetchall()
    return [
        {"id": row["id"], "created_at": row["created_at"], "mode": snapshot["mode"],
         "params": {key: snapshot["params"].get(key) for key in ("ECw", "waterCap", "budget")}}
        for row in rows
        for snapshot in [json.loads(row["snapshot"])]
    ]


def read_analysis(identifier: str) -> tuple[int, HomeSnapshot, HomeAnalysis]:
    with closing(_connect(analysis_records=True)) as connection:
        row = connection.execute("""
            SELECT a.created_at, a.answer, s.snapshot FROM home_analyses a
            JOIN scenarios s ON a.scenario_id = s.id WHERE a.id = ?
        """, (identifier,)).fetchone()
    if row is None:
        raise ValueError("找不到这条首页分析记录。")
    return row["created_at"], HomeSnapshot.model_validate_json(row["snapshot"]), HomeAnalysis.model_validate_json(row["answer"])


def _checkpoint(snapshot: HomeSnapshot, key: str) -> Checkpoint | None:
    return snapshot.checkpoints.get(key) if snapshot.checkpoints else None


def _design_count(scheme: dict, total: int) -> int | None:
    if "designReached" in scheme:
        return scheme["designReached"]
    if scheme.get("reached") == total and scheme.get("waterSatisfied") == total:
        return total
    return None


def eligible_routes(snapshot: HomeSnapshot) -> list[str]:
    if any(snapshot.halted.get(key) for key in ("input", "diagnosis", "salinity", "water", "budget")) or snapshot.params.get("budget") is None:
        return []
    checkpoint = _checkpoint(snapshot, "d3")
    if checkpoint is not None and checkpoint.status != "passed":
        return []
    budget = snapshot.params["budget"] * 10_000
    total = len(snapshot.plots)
    return [
        scheme["key"] for scheme in snapshot.schemes
        if type(scheme.get("cost")) in (int, float)
        and scheme["cost"] <= budget
        and _design_count(scheme, total) == total
        and scheme.get("reached") == total and scheme.get("waterSatisfied") == total
        and not (scheme["key"] in ("A", "D") and snapshot.halted.get("gypsum"))
        and scheme.get("organicShortfall", 0) == 0
    ]


def group_decision(snapshot: HomeSnapshot, preferred: str | None = None) -> str:
    if snapshot.halted.get("input"):
        return "基本输入未通过质控，请修正后重新运行。"
    if snapshot.halted.get("salinity"):
        return "EC 测定方法未确认，盐分分级和水盐核算暂停。其他有效指标可继续诊断。"
    if snapshot.halted.get("diagnosis"):
        return "本次质控退回，补录所需数据后再诊断。"
    if snapshot.halted.get("water"):
        return "当前条件不足以核算淋洗量。先确认有效排盐条件与灌溉参数，再比较各路线。"
    if not any("waterSatisfied" in scheme for scheme in snapshot.schemes):
        return "本次存档记录了盐库模型的 ECe 预测，完整需水约束尚待核对。"
    eligible = eligible_routes(snapshot)
    if not eligible:
        if any(plot.get("waterMeetsNeed") is False for plot in snapshot.plots):
            return "当前供水约束下需调整。各路线均未同时通过全地块 ECe 目标、完整需水、物料和预算核对。"
        checkpoint = _checkpoint(snapshot, "d3")
        if checkpoint is not None and checkpoint.status != "passed":
            return "本次约束核对待调整。" + checkpoint.detail
        return "各路线均未同时通过全地块 ECe 目标、完整需水、物料和预算核对。"
    names = "、".join(ROUTES[key] for key in eligible)
    conclusion = f"本次模拟中，{names}同时满足全地块 ECe 数值目标、完整需水、物料和预算约束。"
    if snapshot.halted.get("gypsum"):
        conclusion += "钠化与涉及石膏的路线需在补测后评估。"
    if preferred in eligible:
        conclusion += f"Agent 建议优先评估 {ROUTES[preferred]}路线。"
    return conclusion


def group_comparison(snapshot: HomeSnapshot) -> dict:
    routes = []
    for scheme in snapshot.schemes:
        key = scheme["key"]
        reached = scheme.get("reached")
        water_satisfied = scheme.get("waterSatisfied")
        total = len(snapshot.plots)
        design_reached = _design_count(scheme, total)
        routes.append({
            **scheme,
            "name": ROUTES[key],
            "measures": MEASURES[key],
            "all_plots_reached": design_reached == total,
            "ece_target_result": "ECe 未核算" if reached is None else f"盐库模型 ECe 到线 {reached}/{total} 个地块",
            "water_requirement_result": "完整需水未核算" if water_satisfied is None else f"供水满足完整需水 {water_satisfied}/{total} 个地块",
            "design_target_result": "设计达标未判定" if design_reached is None else f"设计达标 {design_reached}/{total} 个地块",
        })
    return {
        "scope": "第五组首页 A/B/C/D 全场两年口径。设计目标要求盐库模型 ECe 到线且供水满足完整需水。",
        "mode": snapshot.mode,
        "params": snapshot.params,
        "selectedPlot": snapshot.selectedPlot,
        "candidates": snapshot.candidates,
        "routes": routes,
        "eligible_routes": eligible_routes(snapshot),
        "decision": group_decision(snapshot),
        "halted": snapshot.halted,
        "workflow": [step.model_dump() for step in snapshot.workflow] if snapshot.workflow is not None else None,
        "ruleLog": snapshot.ruleLog,
        "checkpoints": {key: point.model_dump() for key, point in snapshot.checkpoints.items()} if snapshot.checkpoints is not None else None,
        "monitoring": snapshot.monitoring.model_dump() if snapshot.monitoring is not None else None,
    }


def _number(value, places=1, divisor=1) -> str:
    return f"{value / divisor:.{places}f}" if type(value) in (float, int) else "—"


def _cell(value) -> str:
    return str(value or "—").replace("|", "｜").replace("\r", " ").replace("\n", " ")


def _gypsum_interval(plot: dict) -> str | None:
    bounds = plot.get("gypsumRange")
    if isinstance(bounds, list) and len(bounds) == 2 and all(type(value) in (int, float) for value in bounds):
        return f"{_number(bounds[0])}–{_number(bounds[1])} t/地块"
    return None


def _joined(value) -> str:
    return _cell("、".join(str(item) for item in value)) if isinstance(value, list) else _cell(value)


def _limits_table(snapshot: HomeSnapshot) -> list[str]:
    lines = [
        "", "### 土壤限制因素表", "",
        "| 地块 | 主限制 | 次限制 | 证据等级与说明 | 触发规则 | 关键补测 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    grade_names = {"salinity": "盐分", "sodicity": "钠化", "structure": "结构", "fertility": "肥力", "drainage": "排水"}
    for row in snapshot.plots:
        grades = row.get("evidenceGrades")
        grade_text = "、".join(f"{name} {_cell(grades.get(key))}" for key, name in grade_names.items()) if isinstance(grades, dict) else ""
        evidence = "。".join(str(value) for value in (grade_text, row.get("evidence")) if value)
        lines.append(f"| {_cell(row.get('id'))} | {_joined(row.get('main'))} | {_joined(row.get('sub'))} | {_cell(evidence)} | "
                     f"{_joined(row.get('ruleIds'))} | {_joined(row.get('missing'))} |")
    return lines


def _route_table(snapshot: HomeSnapshot) -> list[str]:
    eligible = eligible_routes(snapshot)
    lines = [
        "", "### 路线比较表", "",
        "| 路线 | ECe 模型估算到线 | 供水满足完整需水 | 正式设计达标 | 两年用水（万 m³） | 物料缺口（t） | 两年费用（万元） | 适用性与风险 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for scheme in snapshot.schemes:
        route = scheme["key"]
        count = len(snapshot.plots)
        reached = f"{scheme['reached']}/{count}" if scheme.get("reached") is not None else "—"
        water = f"{scheme['waterSatisfied']}/{count}" if scheme.get("waterSatisfied") is not None else "—"
        design_count = _design_count(scheme, count)
        design = f"{design_count}/{count}" if design_count is not None else "—"
        status = "可继续评估。" if route in eligible else "需补充条件或调整。"
        lines.append(f"| {ROUTES[route]} | {reached} | {water} | {design} | {_number(scheme.get('water'), 2, 10_000)} | "
                     f"{_number(scheme.get('organicShortfall'))} | {_number(scheme.get('cost'), 1, 10_000)} | {status}{MEASURES[route]} |")
    return lines


def _investment_table(snapshot: HomeSnapshot) -> list[str]:
    p, totals = snapshot.params, snapshot.totals
    cost = totals.get("cost") if isinstance(totals.get("cost"), dict) else {}
    scenario = snapshot.mode == "scenario"
    known_cost = not snapshot.halted.get("cost")
    gypsum_known = not snapshot.halted.get("gypsum")
    rows = [
        ("两年额外用水", totals.get("water"), "m³", "按逐地块完整需水检查供水。", "水费"),
        ("石膏产品", totals.get("gypsumProduct") if gypsum_known else None, "t", "核实钠化、产品纯度及排水前提。", "石膏（产品）"),
        ("秸秆原料", p.get("straw") if scenario else None, "t", "以可用干基原料为约束。", "秸秆收集"),
        ("粪肥原料", p.get("manure") if scenario else None, "t", "核查腐熟度和盐分。", "粪肥"),
        ("堆肥成品", totals.get("compost"), "t（干基）", "按原料量和转化率估算。", "堆制"),
        ("外购有机肥", p.get("purchased") if scenario else None, "t（产品原量）", "对照采购、含水率和入场检验。", "外购有机肥"),
        ("有机物料缺口", totals.get("organicShortfall"), "t", "缺口为正时，重分配、外购或调规模。", ""),
    ]
    lines = [
        "", "### 投入产出与费用表", "", "D 综合路线的汇总及费用明细（情景估算）。", "",
        "| 项目 | 数量 | 核对条件 | 金额（元） |", "| --- | ---: | --- | ---: |",
    ]
    for item, value, unit, remark, ledger in rows:
        number = f"{_number(value)} {unit}" if type(value) in (int, float) else "—"
        amount = cost.get(ledger) if type(value) in (int, float) else None
        lines.append(f"| {item} | {number} | {remark} | {_number(amount, 2)} |")
    shown = {ledger for *_, ledger in rows}
    quantities = snapshot.totals.get("costLines", [])
    by_name = {line.get("name"): line.get("quantity") for line in quantities
               if isinstance(line, dict) and isinstance(line.get("name"), str)} if isinstance(quantities, list) else {}
    for item, value in cost.items():
        if item in shown:
            continue
        quantity = by_name.get(item)
        formatted = f"{_number(quantity)} {COST_UNITS[item]}" if type(quantity) in (int, float) and item in COST_UNITS else "—"
        lines.append(f"| {_cell(item)} | {formatted} | — | {_number(value, 2)} |")
    lines.extend([
        f"| 预备费 | — | — | {_number(totals.get('reserve') if known_cost else None, 2)} |",
        f"| 两年合计 | — | {'对照两年预算。' if known_cost else '待补齐完整投入和费用。'} | {_number(totals.get('costTotal') if known_cost else None, 2)} |",
    ])
    return lines


def _monitoring_table(snapshot: HomeSnapshot, allow_plan: bool) -> list[str]:
    drain = _joined([row.get("id") for row in snapshot.plots if row.get("drain") == "较差"])
    baseline = "核实排水去向、水质和地下水埋深，补测钠化指标，建立基线。"
    if allow_plan:
        first_year = "先评估并落实排水，随后按选定路线安排必要的化学调理、培肥与试验性淋洗。"
        second_year = "根据首年监测与规则重算调整投入或扩面。"
        if drain != "—" and "D" in eligible_routes(snapshot):
            second_year += f"采用 D 路线时，{drain} 在确认排水完成后于第二年施用有机物料。"
    else:
        first_year = "补齐缺失资料，优先核查排水。按 D3 反馈比较分期、调年度目标、重分配或换路线，再核算。"
        second_year = "按监测结果和新一轮约束核对决定能否形成实施安排。"
    targets = [
        f"{_cell(row.get('id'))} ≤ {_number(row['target'], 2)}"
        for row in snapshot.plots if type(row.get("target")) in (int, float)
    ]
    criteria = f"终期 ECe（dS/m）目标为 {'、'.join(targets)}，同时核对完整需水。" if targets else "核实分地块目标后，再比较终期 ECe 与完整需水。"
    lines = [
        "", "### 两年计划与监测表", "",
        "| 年度或阶段 | 措施与条件 | 达标判据或用途 | 监测指标与频次 |", "| --- | --- | --- | --- |",
        f"| 第一年播前 | {baseline} | 形成可追溯的本底记录。 | 每地块 1 次，测 pH、ECe、ESP、SAR、CEC、有机质、容重、离子及地下水埋深。 |",
        f"| 第一年 | {first_year} | 供水、预算、物料和排水前置条件经复核。 | 苗期和收获后各 1 次，记录 ECe、pH、地下水埋深、用排水与出苗现状。 |",
        f"| 第二年 | {second_year} | {criteria} | 苗期和收获后各 1 次，秋收后复测 ESP、有机质、容重并核对费用。 |",
        "| 第二年秋收后 | 复测并记录实测值。未达标时，用实测值返回诊断，重新推理、核算和比较。 | 评估目标、资源约束和下一阶段计划。 | 终期 1 次，复测全组指标与产量。 |",
    ]
    return lines


def _plot_water_result(plot: dict) -> str:
    if plot.get("waterMeetsNeed") is False:
        return "供水约束下需调整"
    if plot.get("waterMeetsNeed") is True:
        return "供水满足完整需水"
    return "完整需水未核算" if "waterMeetsNeed" in plot else "存档未记录需水核对"


def analysis_sections(snapshot: HomeSnapshot) -> AnalysisSections:
    p = snapshot.params
    halted = snapshot.halted
    scenario = snapshot.mode == "scenario"
    water_cap = f"{p['waterCap']:g}" if type(p.get("waterCap")) in (int, float) else "待填写"
    budget = f"{p['budget']:g}" if type(p.get("budget")) in (int, float) else "待填写"
    basis = [
        f"本次快照包含 {len(snapshot.plots)} 个地块，额外用水上限 {water_cap} m³/(亩·年)，两年预算 {budget} 万元。",
        "采用学生模拟参数进行测算。" if scenario else "按严格诊断口径使用已确认的地块数据。",
    ]
    for row in snapshot.plots:
        if row.get("qcBlocked"):
            basis.append(f"{_cell(row.get('id'))} 暂停诊断与逐地块核算，见输入质控。")
            continue
        limits = row.get("main")
        if isinstance(limits, list) and limits:
            factors = "、".join(_cell(item) for item in limits)
            rule_ids = row.get("ruleIds")
            rules = f"，触发规则 {'、'.join(_cell(item) for item in rule_ids)}" if isinstance(rule_ids, list) and rule_ids else ""
            salt = f"，当前 ECe {_number(row.get('ECe'), 2)} dS/m" if not halted.get("salinity") and not halted.get("input") else ""
            basis.append(f"{_cell(row.get('id'))} 的主要限制为 {factors}{salt}{rules}。")
    basis.append("依据为《Agent 运行流程（优化版）》及第五组技术报告中的规则与公式。")

    calculation = []
    for candidate in snapshot.candidates or []:
        key = candidate.get("key")
        if key in ROUTES:
            calculation.append(f"初选 {ROUTES[key]}。{_cell(candidate.get('reason'))}")
    if any(halted.get(key) for key in ("input", "diagnosis", "salinity", "water")):
        calculation.append("本次暂停淋洗量、净排盐与两年后 ECe 的核算。")
    else:
        calculation.append("完整需水 = max(Wm, Wr)，拟投水 = min(完整需水, 供水上限)。用盐库模型预测 ECe，并单独核对供水能否满足完整需水。")
        water_count = snapshot.totals.get("waterSatisfied")
        ece_count = snapshot.totals.get("reached")
        total = len(snapshot.plots)
        if type(ece_count) is int:
            calculation.append(f"D 综合路线两年后 ECe 模型估算到线 {ece_count}/{total} 个地块。")
        if type(water_count) is int:
            calculation.append(f"D 综合路线的供水满足完整需水 {water_count}/{total} 个地块。")
        design_count = _design_count(snapshot.totals, total)
        if design_count is not None:
            calculation.append(f"D 综合路线正式设计达标 {design_count}/{total} 个地块（模拟）。")
        elif halted.get("partial"):
            for row in snapshot.plots:
                if row.get("ece2") is not None:
                    calculation.append(f"{_cell(row.get('id'))} 预计两年后 ECe {_number(row['ece2'], 2)} dS/m（模拟）。")
    if not any(halted.get(key) for key in ("input", "diagnosis", "gypsum")) and type(snapshot.totals.get("gypsumProduct")) in (int, float):
        calculation.append(f"D 综合路线估算石膏产品 {_number(snapshot.totals['gypsumProduct'])} t（模拟）。")
    elif not halted.get("diagnosis") and not halted.get("input"):
        intervals = [f"{_cell(row.get('id'))} {interval}" for row in snapshot.plots if (interval := _gypsum_interval(row))]
        if intervals:
            calculation.append(f"缺项地块的条件性石膏产品区间（模拟）为 {'、'.join(intervals)}。")
            calculation.append("区间上界假设 CEC 18 cmol/kg、初始 ESP 45%、目标 ESP 10%、产品纯度 85%（模拟）。")
    organic = snapshot.totals.get("organic")
    organic_increase = snapshot.totals.get("omIncrease")
    if scenario and not halted.get("input") and not halted.get("diagnosis") and type(organic) in (int, float):
        amount = f"D 综合路线有机物料名义量 {_number(organic)} t（堆肥干基与外购产品原量之和，模拟）"
        if type(organic_increase) in (int, float):
            amount += f"，模拟有机质增量 {_number(organic_increase, 2)} g/kg"
        calculation.append(amount + "。")
        dry, wet, char = (snapshot.totals.get(key) for key in ("compost", "compostWet", "biocharDry"))
        if all(type(value) in (int, float) for value in (dry, wet, char)):
            calculation.append(f"堆肥产量为 {_number(dry)} t 干基、约 {_number(wet)} t 湿基（含水率 35%，模拟）。秸秆炭化备选产量为 {_number(char)} t 干基（得率 30%，模拟）。")
    if not any(halted.get(key) for key in ("input", "diagnosis", "cost", "water", "salinity", "gypsum")) and type(snapshot.totals.get("costTotal")) in (int, float):
        calculation.append(f"D 综合路线的两年费用估算为 {_number(snapshot.totals['costTotal'], 1, 10_000)} 万元（模拟）。")

    limitations = ["计算限定在 0–20 cm 耕层，估算结果需在补测和田间验证后用于实施。"]
    shortfall = [_cell(plot.get("id")) for plot in snapshot.plots if plot.get("waterMeetsNeed") is False]
    next_steps = []
    if halted.get("partial"):
        limitations.extend(str(item["text"]) for item in snapshot.qc if item.get("text"))
        next_steps.append("修正受影响的数据后重算。其他地块及通过质控的模块可继续分析。")
    if halted.get("input"):
        limitations.append("基本输入未通过质控，后续推断和核算暂停。")
        next_steps.append("按质控记录修正缺失或越界的输入，再运行诊断。")
    if halted.get("salinity"):
        limitations.append("EC 测定方法未知，盐分分级与水盐计算暂停。")
        next_steps.append("确认测值来自 25 ℃ 饱和糊状土浸提液，再比较盐分与水盐结果。")
    elif halted.get("diagnosis"):
        limitations.append("本次质控退回，诊断和核算暂停。")
        next_steps.append("按质控记录补录或核实数据。")
    elif halted.get("water"):
        limitations.append("有效排盐条件或灌溉参数不足，淋洗量与两年后 ECe 待核算。")
        next_steps.append("补齐实际灌溉制度、有效降雨与排盐浓度后再计算淋洗量。")
    if halted.get("gypsum"):
        limitations.append("石膏全场汇总待核对。石膏参数缺失或异常的地块暂停精确用量核算。")
    poor_drainage = [_cell(plot.get("id")) for plot in snapshot.plots if plot.get("drain") == "较差"]
    if poor_drainage and not halted.get("diagnosis") and not halted.get("input"):
        limitations.append(f"{'、'.join(poor_drainage)} 需先核实排水去向并落实排水工程，淋洗或石膏措施按条件性结果解读。")
    if halted.get("cost"):
        limitations.append("D 综合路线的完整投入或价格参数不足，两年费用待核算。")
    missing_materials = [
        f"{ROUTES[scheme['key']]} {_number(scheme['organicShortfall'])} t"
        for scheme in snapshot.schemes
        if type(scheme.get("organicShortfall")) in (int, float) and scheme["organicShortfall"] > 0
    ]
    if missing_materials:
        limitations.append(f"按方案台账计算的有机物料缺口为 {'、'.join(missing_materials)}。")
        next_steps.append("按地块调整有机物料分配，核实外购量和批次质量后重新核算预算。")
    if shortfall:
        limitations.append(f"{'、'.join(shortfall)} 供水约束下需调整，即使盐库模型的 ECe 到线，也须按完整需水判定设计可行性。")
        next_steps.append("结合有效降雨和灌溉条件，优先处理排水与重点地块，再比较分期改良或调整年度目标的方案。")
    elif not any("waterMeetsNeed" in plot for plot in snapshot.plots):
        limitations.append("此存档保留原有盐库估算，完整需水核对未记录。")
    checkpoint = _checkpoint(snapshot, "d3")
    if checkpoint is not None and checkpoint.status != "passed":
        limitations.append("D3 约束判定待调整。" + checkpoint.detail)
        next_steps.append("调整水量、费用或物料条件，回到定量核算重新比较路线。")
    next_steps.extend([
        "核实排水去向和承泄水质，补测 ESP、SAR、CEC、主要离子及地下水埋深。",
        "取得材料质检和工程询价结果，建立播前与收获后监测记录。",
        "终期监测未达标时，记录实测值并返回土壤诊断，按新数据重新推理、核算和比较路线。",
    ])
    if snapshot.monitoring is not None:
        measured = snapshot.monitoring
        observed = f"{_cell(measured.plotId)} 终期实测 ECe {_number(measured.ece, 2)} dS/m"
        if measured.reached is False:
            limitations.append(f"{observed}，超过目标 {_number(measured.target, 2)} dS/m，已用实测值重新诊断。")
        elif measured.reached is None:
            limitations.append(f"{observed}，已纳入诊断，当前模式的监测目标待核定。")
        else:
            basis.append(f"{observed}，达到本次 ECe 监测目标。")
    return AnalysisSections(basis=basis, calculation=calculation, limitations=limitations, next_steps=next_steps)


def _can_plan(snapshot: HomeSnapshot) -> bool:
    checkpoint = _checkpoint(snapshot, "d3")
    return checkpoint is not None and checkpoint.status == "passed" and bool(eligible_routes(snapshot))


def render_group_report(snapshot: HomeSnapshot, kind: str, answer: HomeAnalysis | None = None) -> str:
    if kind not in ("two_year_plan", "summary"):
        raise ValueError("kind 仅支持 two_year_plan / summary")
    allow_plan = _can_plan(snapshot)
    diagnosis_blocked = snapshot.halted.get("diagnosis") or snapshot.halted.get("input")
    title = "情景分析摘要"
    if kind == "two_year_plan":
        title = "两年改良与监测方案" if allow_plan else "条件性诊断与调整建议"
    if diagnosis_blocked:
        title = "质控记录与补测建议"
    p = snapshot.params
    mode = "严格模式" if snapshot.mode == "strict" else "情景模式"
    sections = answer.sections if answer and answer.sections is not None else analysis_sections(snapshot)
    decision = answer.summary if answer and answer.sections is not None else group_decision(snapshot)
    irrigation = f"- {mode}。灌溉水 ECw {_number(p.get('ECw'), 2)} dS/m。"
    if snapshot.mode == "scenario":
        irrigation += f"玉米季 ET {_number(p.get('ET'), 1)} mm（模拟参数）。"
    lines = [
        f"# 第五组盐碱地{title}", "",
        "教学情景模拟，适用范围为本案例 0–20 cm 耕层。报告使用诊断首页同一份计算结果。",
        f"计算口径：第五组四路线快照。快照 SHA-256：`{hashlib.sha256(snapshot.as_json().encode()).hexdigest()}`。",
        "", "## 依据", "", irrigation,
        f"- 额外淋洗水上限 {_number(p.get('waterCap'), 2).rstrip('0').rstrip('.')} m³/(亩·年)，两年预算 {_number(p.get('budget'), 2).rstrip('0').rstrip('.')} 万元。",
        *(f"- {line}" for line in sections.basis[1:]),
    ]
    if snapshot.checkpoints is not None:
        lines.extend(["", "### 判定点", ""])
        statuses = {"passed": "通过", "limited": "需补充条件", "blocked": "退回"}
        for identifier, name in CHECKPOINT_NAMES.items():
            point = snapshot.checkpoints[identifier]
            lines.append(f"- {identifier.upper()} {name}（{statuses[point.status]}）。{point.detail}")
    if snapshot.ruleLog:
        lines.extend(["", "本次适用规则 " + "、".join(snapshot.ruleLog) + "。"])
    if not diagnosis_blocked and kind == "two_year_plan":
        lines.extend(_limits_table(snapshot))
    if diagnosis_blocked:
        lines.extend(["", "### 质控记录", ""])
        lines.extend(f"- {_cell(item.get('text'))}" for item in snapshot.qc if item.get("text"))
    lines.extend(["", "## 计算", "", decision, "", *(f"- {line}" for line in sections.calculation)])
    if not diagnosis_blocked:
        lines.extend(_route_table(snapshot))
    if not diagnosis_blocked and kind == "two_year_plan":
        ec_heading = "输入 EC（方法待确认）" if snapshot.halted.get("salinity") else "当前 ECe（dS/m）"
        lines.extend([
            "", "### D 综合情景的分地块水盐表", "",
            f"| 地块 | 排水 | {ec_heading} | ECe 目标（dS/m） | 年完整需水（m³/亩） | 年额外用水（m³/亩） | 净排盐（kg/亩·年） | 两年后 ECe（dS/m） | 供水核对 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ])
        for r in snapshot.plots:
            lines.append(f"| {_cell(r.get('id'))} | {_cell(r.get('drain'))} | {_number(r.get('ECe'), 2)} | "
                         f"{_number(r.get('target'), 2)} | {_number(r.get('waterNeeded'))} | {_number(r.get('w'))} | "
                         f"{_number(r.get('net'))} | {_number(r.get('ece2'), 2)} | {_plot_water_result(r)} |")
        lines.extend(_investment_table(snapshot))
    if answer is not None and not diagnosis_blocked:
        lines.extend(["", "### 本次 Agent 路线说明", ""])
        if answer.sections is None:
            lines.extend([answer.summary, ""])
        lines.extend(f"- {ROUTES[key]}：{answer.routes[key]}" for key in ROUTES if key in answer.routes)
    lines.extend(["", "## 限制", "", *(f"- {line}" for line in sections.limitations)])
    lines.extend(["", "## 下一步", "", *(f"- {line}" for line in sections.next_steps)])
    if answer is not None:
        lines.append("- Agent 补充建议 " + answer.next_steps)
    if kind == "two_year_plan" and not diagnosis_blocked:
        lines.extend(_monitoring_table(snapshot, allow_plan))
    return "\n".join(lines) + "\n"


def write_group_report(
    snapshot: HomeSnapshot, kind: str = "two_year_plan", answer: HomeAnalysis | None = None, *, output_dir: Path | None = None,
) -> dict:
    content = render_group_report(snapshot, kind, answer)
    target = output_dir if output_dir is not None else GROUP_OUTPUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    conditional = kind == "two_year_plan" and not _can_plan(snapshot)
    stem = "group-soil-summary"
    if kind == "two_year_plan":
        stem = "group-soil-adjustment" if conditional else "group-two-year-plan"
    date = time.strftime("%Y%m%d-%H%M%S")
    filename = f"{stem}-{date}-{uuid.uuid4().hex[:8]}.md"
    with (target / filename).open("x", encoding="utf-8", newline="\n") as report:
        report.write(content)
    return {"filename": filename, "relative_path": f"outputs/{filename}", "content": content, "conditional": conditional}
