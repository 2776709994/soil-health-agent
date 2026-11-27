from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

BASE = Path(__file__).resolve().parents[1]
GROUP_DB = BASE / "server" / "data" / "group-scenarios.sqlite3"
GROUP_OUTPUT_DIR = BASE / "agent-workspace" / "outputs"
ROUTES = {"A": "A 化学主导", "B": "B 有机主导", "C": "C 排水主导", "D": "D 综合"}
MEASURES = {
    "A": "石膏调理和淋洗。先确认钠化诊断、石膏质量及现有排水能否承接淋出盐分。",
    "B": "有机培肥、深松和淋洗。先核实原料供应、腐熟度和盐分，有机物料不能承担排盐工程的作用。",
    "C": "暗管排水、淋洗和耐盐品种。先核实排水去向与承泄水质，复测钠化和压实。",
    "D": "按地块组合排水、化学调理和培肥。排水先行，材料用量需按补测和批次质检结果确定。",
}
SCENARIO_HEADER = "X-Soil-Scenario"


class HomeSnapshot(BaseModel):
    mode: Literal["strict", "scenario"]
    params: dict
    plots: list[dict] = Field(min_length=1, max_length=20)
    schemes: list[dict] = Field(min_length=4, max_length=4)
    totals: dict
    halted: dict
    qc: list[dict] = Field(max_length=100)

    @model_validator(mode="after")
    def valid_snapshot(self):
        if sorted(str(s.get("key")) for s in self.schemes) != list(ROUTES):
            raise ValueError("当前四条路线数据不完整。")
        for key in ("ECw", "ET", "waterCap", "budget"):
            if type(self.params.get(key)) not in (int, float):
                raise ValueError(f"情景参数 {key} 缺失或无效。")
        self.as_json()
        return self

    def as_json(self) -> str:
        content = json.dumps(
            self.model_dump(), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
        if len(content.encode()) > 28_000:
            raise ValueError("当前情景数据过大。")
        return content


class HomeAnalysis(BaseModel):
    summary: str = Field(min_length=1, max_length=600)
    routes: dict[str, str]
    next_steps: str = Field(min_length=1, max_length=480)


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


def _connect():
    GROUP_DB.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(GROUP_DB, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS scenarios (
            id TEXT PRIMARY KEY, snapshot TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS home_analyses (
            id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL REFERENCES scenarios(id),
            created_at INTEGER NOT NULL, answer TEXT NOT NULL
        );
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
    with closing(_connect()) as connection, connection:
        identifier = _save_snapshot(connection, snapshot)
        connection.execute(
            "INSERT INTO home_analyses VALUES (?, ?, ?, ?)",
            (record["id"], identifier, record["created_at"], answer.model_dump_json()),
        )
    return record


def list_analyses() -> list[dict]:
    with closing(_connect()) as connection:
        rows = connection.execute("""
            SELECT a.id, a.created_at, s.snapshot FROM home_analyses a
            JOIN scenarios s ON a.scenario_id = s.id ORDER BY a.created_at DESC LIMIT 200
        """).fetchall()
    return [
        {"id": row["id"], "created_at": row["created_at"], "mode": snapshot["mode"],
         "params": {key: snapshot["params"][key] for key in ("ECw", "waterCap", "budget")}}
        for row in rows
        for snapshot in [json.loads(row["snapshot"])]
    ]


def read_analysis(identifier: str) -> tuple[int, HomeSnapshot, HomeAnalysis]:
    with closing(_connect()) as connection:
        row = connection.execute("""
            SELECT a.created_at, a.answer, s.snapshot FROM home_analyses a
            JOIN scenarios s ON a.scenario_id = s.id WHERE a.id = ?
        """, (identifier,)).fetchone()
    if row is None:
        raise ValueError("找不到这条首页分析记录。")
    return row["created_at"], HomeSnapshot.model_validate_json(row["snapshot"]), HomeAnalysis.model_validate_json(row["answer"])


def eligible_routes(snapshot: HomeSnapshot) -> list[str]:
    if snapshot.halted.get("salinity"):
        return []
    budget = snapshot.params["budget"] * 10_000
    return [
        scheme["key"] for scheme in snapshot.schemes
        if type(scheme.get("cost")) in (int, float)
        and scheme["cost"] <= budget and scheme.get("reached") == len(snapshot.plots)
    ]


def group_decision(snapshot: HomeSnapshot, preferred: str | None = None) -> str:
    if snapshot.halted.get("salinity"):
        return "EC 测定方法未确认，水盐核算暂停。确认后才能比较各路线的达标情况。"
    eligible = eligible_routes(snapshot)
    if not eligible:
        return "当前表中没有同时满足全地块 ECe 目标和预算约束的路线。"
    names = "、".join(ROUTES[key] for key in eligible)
    conclusion = f"本次模拟中，{names}可使全部地块达到 ECe 目标，且表内费用估算在预算内。"
    if snapshot.halted.get("gypsum"):
        return conclusion + "严格模式下，涉及石膏的路线尚未计入石膏费用，钠化需补测后判断。"
    if preferred in eligible:
        conclusion += f"Agent 建议优先评估 {ROUTES[preferred]}路线。"
    return conclusion


def group_comparison(snapshot: HomeSnapshot) -> dict:
    routes = []
    for scheme in snapshot.schemes:
        key = scheme["key"]
        reached = scheme.get("reached")
        total = len(snapshot.plots)
        routes.append({
            **scheme,
            "name": ROUTES[key],
            "measures": MEASURES[key],
            "all_plots_reached": reached == total,
            "ece_target_result": "ECe 未核算" if reached is None else f"ECe 达标 {reached}/{total} 个地块",
        })
    return {
        "scope": "第五组首页 A/B/C/D，reached 是达到 ECe 目标的地块数量。用 ece_target_result 表述，不能将 1 解释为全部达标。",
        "mode": snapshot.mode,
        "params": snapshot.params,
        "routes": routes,
        "eligible_routes": eligible_routes(snapshot),
        "decision": group_decision(snapshot),
        "halted": snapshot.halted,
    }


def _number(value, places=1, divisor=1) -> str:
    return f"{value / divisor:.{places}f}" if type(value) in (float, int) else "—"


def _cell(value) -> str:
    return str(value or "—").replace("|", "｜").replace("\r", " ").replace("\n", " ")


def render_group_report(snapshot: HomeSnapshot, kind: str, answer: HomeAnalysis | None = None) -> str:
    if kind not in ("two_year_plan", "summary"):
        raise ValueError("kind 仅支持 two_year_plan / summary")
    title = "两年改良与监测方案" if kind == "two_year_plan" else "情景分析摘要"
    p = snapshot.params
    mode = "严格模式" if snapshot.mode == "strict" else "情景模式"
    lines = [
        f"# 第五组盐碱地{title}", "",
        "教学情景模拟，适用范围为本案例 0–20 cm 耕层。报告使用诊断首页同一份计算结果。",
        "", "## 当前条件", "",
        f"- {mode}。灌溉水 ECw {p['ECw']:g} dS/m，玉米季 ET {p['ET']:g} mm。",
        f"- 额外淋洗水上限 {p['waterCap']:g} m³/(亩·年)，两年预算 {p['budget']:g} 万元。",
        "", group_decision(snapshot), "", "## 四条路线比较", "",
        "| 路线 | ECe 达标地块 | 两年用水（万 m³） | 两年费用（万元） | 适用条件 |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for s in snapshot.schemes:
        route = s["key"]
        reached = f"{s['reached']}/{s.get('total', len(snapshot.plots))}" if s.get("reached") is not None else "—"
        lines.append(f"| {ROUTES[route]} | {reached} | {_number(s.get('water'), 2, 10_000)} | "
                     f"{_number(s.get('cost'), 1, 10_000)} | {MEASURES[route]} |")
    if snapshot.halted.get("gypsum"):
        lines.extend(["", "严格模式缺少 ESP、CEC 等参数，A、D 费用未含石膏，不能据此给出石膏处方。"])
    if kind == "two_year_plan":
        lines.extend([
            "", "## D 综合情景的分地块水盐表", "",
            "| 地块 | 排水 | 当前 ECe | ECe 目标 | 年额外用水（m³/亩） | 净排盐（kg/亩·年） | 两年后 ECe |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for r in snapshot.plots:
            lines.append(f"| {_cell(r.get('id'))} | {_cell(r.get('drain'))} | {_number(r.get('ECe'), 2)} | "
                         f"{_number(r.get('target'), 2)} | {_number(r.get('w'))} | "
                         f"{_number(r.get('net'))} | {_number(r.get('ece2'), 2)} |")
        if isinstance(snapshot.totals.get("cost"), dict) and snapshot.totals["cost"]:
            lines.extend(["", "## D 综合情景投入清单", "", "| 费用项目 | 金额（元） |", "| --- | ---: |"])
            for item, cost in snapshot.totals["cost"].items():
                value = None if item == "水费" and any(r.get("w") is None for r in snapshot.plots) else cost
                if item == "石膏（产品）" and snapshot.halted.get("gypsum"):
                    value = None
                lines.append(f"| {_cell(item)} | {_number(value, 2)} |")
            complete_cost = not snapshot.halted.get("gypsum") and all(r.get("w") is not None for r in snapshot.plots)
            if complete_cost:
                lines.extend([
                    f"| 预备费 | {_number(snapshot.totals.get('reserve'), 2)} |",
                    f"| 两年合计 | {_number(snapshot.totals.get('costTotal'), 2)} |",
                ])
            else:
                lines.extend(["", "有项目无法完整核算，分项金额仅供参考。"])
        lines.extend([
            "", "## 两年实施与监测", "",
            "- 第一年先做基线采样，补测 ESP、SAR、CEC、盐离子组成和地下水情况。确认排水出路及水质后再安排排水、物料和试验性淋洗。",
            "- 第二年按上一季 ECe、排水效果和材料质检结果决定是否扩大措施。不能满足排盐或预算约束时，先重算情景。",
            "- 播前、收获后对照监测 ECe、pH、ESP、有机质和容重，登记用水量、排水水质及出苗情况。出苗率仅作为现状和监测记录。",
        ])
    if answer is not None:
        lines.extend(["", "## 本次 Agent 路线说明", "", answer.summary, ""])
        lines.extend(f"- {ROUTES[key]}：{answer.routes[key]}" for key in ROUTES if key in answer.routes)
        lines.extend(["", "下一步：" + answer.next_steps])
    lines.extend(["", "## 依据", "", "第五组技术报告第 5.2、5.8、5.9 节及首页当前情景。ECe 单位为 dS/m。"])
    return "\n".join(lines) + "\n"


def write_group_report(snapshot: HomeSnapshot, kind: str = "two_year_plan", answer: HomeAnalysis | None = None) -> dict:
    content = render_group_report(snapshot, kind, answer)
    GROUP_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = "group-two-year-plan" if kind == "two_year_plan" else "group-soil-summary"
    date = time.strftime("%Y%m%d-%H%M%S")
    filename = f"{stem}-{date}-{uuid.uuid4().hex[:8]}.md"
    with (GROUP_OUTPUT_DIR / filename).open("x", encoding="utf-8", newline="\n") as report:
        report.write(content)
    return {"filename": filename, "relative_path": f"outputs/{filename}", "content": content}
