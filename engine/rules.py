"""可检查的专业规则。阈值均为教学/常用口径，正式引用前必须核对正式文本。"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from copy import deepcopy
from typing import Any

from .case_data import (
    PLOTS, MISSING_FIELDS, ECW_DS_M, EC_METHOD,
    WATER_CAP_M3_PER_MU_YEAR, SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
    DRAINAGE_KEY_TO_LABEL, DRAINAGE_LABEL_TO_KEY, water_cap,
)


@dataclass
class RuleResult:
    rule_id: str
    name: str
    status: str
    severity: str
    conclusion: str
    evidence: list[str] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    preconditions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def resolve_drainage_key(value: Any) -> str | None:
    """把“较好/一般/较差”或“good/fair/poor”统一解析为枚举键。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text in DRAINAGE_KEY_TO_LABEL:
        return text
    return DRAINAGE_LABEL_TO_KEY.get(text)


def normalize_plot(plot: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """把排水分级规范化为单一口径（drainage 标签 + drainage_key 同步）。"""
    out = dict(plot)
    issues: list[dict[str, Any]] = []
    label = plot.get("drainage")
    key = plot.get("drainage_key")
    label_key = resolve_drainage_key(label)
    raw_key = resolve_drainage_key(key)

    if label is not None and label_key is None:
        issues.append({"field": "drainage", "issue": "enum_invalid", "value": label,
                       "allowed": list(DRAINAGE_LABEL_TO_KEY)})
    if key is not None and raw_key is None:
        issues.append({"field": "drainage_key", "issue": "enum_invalid", "value": key,
                       "allowed": list(DRAINAGE_KEY_TO_LABEL)})
    if label_key and raw_key and label_key != raw_key:
        issues.append({"field": "drainage", "issue": "enum_conflict", "value": [label, key]})

    resolved = label_key or raw_key
    if resolved:
        out["drainage_key"] = resolved
        out["drainage"] = DRAINAGE_KEY_TO_LABEL[resolved]
    return out, issues


def salinity_class(ece: float | None) -> str:
    if ece is None:
        return "不可评价"
    if ece < 2:
        return "非盐化"
    if ece < 4:
        return "轻度"
    if ece < 8:
        return "中度"
    if ece < 16:
        return "重度"
    return "盐土"


def om_class(om: float | None) -> str:
    if om is None:
        return "不可评价"
    if om < 6:
        return "极低"
    if om < 10:
        return "很低"
    if om < 20:
        return "低"
    if om < 30:
        return "中"
    return "高"


def corn_yield_potential(ece: float | None) -> float | None:
    """仅按盐分胁迫估算，不是产量预测。阈值 1.7 dS/m、斜率 12%/dS/m。"""
    if ece is None:
        return None
    value = 1 - 0.12 * (ece - 1.7)
    return round(max(0.0, min(1.0, value)) * 100, 1)


def leaching_requirement(target_ece: float = 2.5, ecw: float = ECW_DS_M) -> dict[str, Any]:
    """LR 为灌溉水淋洗比例（无量纲），不含根层厚度。"""
    denominator = 5 * target_ece - ecw
    if denominator <= 0:
        return {"ok": False, "reason": "目标 ECe 过低，LR 无定义"}
    lr = ecw / denominator
    if lr >= 1:
        return {"ok": False, "reason": "LR ≥ 1：该水质无法维持目标 ECe", "LR": round(lr, 4)}
    return {
        "ok": True,
        "ECw": ecw,
        "target_ECe": target_ece,
        "LR": round(lr, 4),
        "basis": "灌溉水淋洗比例（占施入灌溉水的份额），不是 m³/亩",
    }


def plot_advice(
    plot: dict[str, Any],
    *,
    ece: float | None,
    ec_ok: bool,
    drainage_key: str | None,
    cap_m3_per_mu_year: float,
    planned_m3_per_mu: float = SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
) -> dict[str, Any]:
    """分地块建议的唯一来源：逐地块、总决策与摘要都从这里取。"""
    exceeds_cap = planned_m3_per_mu > cap_m3_per_mu_year + 1e-9
    cap_txt = f"{cap_m3_per_mu_year:g}"
    planned = f"{planned_m3_per_mu:g}"

    if not ec_ok:
        return {
            "code": "补测 ECe",
            "route": "先补测 ECe（25℃饱和糊状土浸提）并重算，当前不判盐分等级、不给盐分相关建议",
            "blocked": True,
            "blocked_reasons": ["EC 测定方法不是 ECe 或 ECe 缺失"],
        }
    if drainage_key == "poor":
        route = "先排水改造并确认去向与水质，再分期淋洗；C 仅条件性"
        if exceeds_cap:
            route += f"（供水上限降至 {cap_txt}，淋洗只能分期/部分实施）"
        return {"code": "先排水", "route": route, "blocked": False, "blocked_reasons": []}
    if ece is not None and ece >= 4:
        if exceeds_cap:
            return {
                "code": "A+覆盖/耐盐",
                "route": f"A + 覆盖/耐盐；计划投水 {planned} 超过 {cap_txt} 上限，B 只做分阶段小试",
                "blocked": False,
                "blocked_reasons": [],
            }
        return {"code": "B+淋洗", "route": "B + 定额淋洗（分阶段，先小试再扩面）",
                "blocked": False, "blocked_reasons": []}
    if ece is not None and ece >= 3:
        return {"code": "A/B", "route": "A 为主，B 小试", "blocked": False, "blocked_reasons": []}
    return {"code": "A", "route": "A 有机物料（秸秆堆肥 / 腐熟粪肥）",
            "blocked": False, "blocked_reasons": []}


def plot_preconditions(
    plot: dict[str, Any],
    *,
    ec_ok: bool,
    drainage_destination: str | None,
) -> list[str]:
    """实施前置条件：排水或去向水质未确认时依然保留，不因排水较好而省略。"""
    items: list[str] = []
    if drainage_destination is None:
        items.append("排水去向与排放水质未确认：实施前须确认（含淋洗水排放许可）")
    if plot.get("drainage_key") == "poor":
        items.append("排水较差：先完成明沟/暗管改造并验证排水能力")
    if not ec_ok:
        items.append("EC 方法/数值不满足 ECe 口径：先按 25℃饱和糊状土重测")
    items.append("材料品质（含水率、盐分、重金属、腐熟度）检测合格后再定量施用")
    return items


def evaluate_plot(
    plot: dict[str, Any],
    *,
    ec_method: str | None = EC_METHOD,
    esp: float | None = None,
    sar: float | None = None,
    cec: float | None = None,
    ions_provided: bool = False,
    drainage_destination: str | None = None,
    material_tested: bool = False,
    cap_m3_per_mu_year: float = WATER_CAP_M3_PER_MU_YEAR,
    planned_m3_per_mu: float = SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
    target_ece: float = 2.5,
    ecw: float = ECW_DS_M,
    water_basis: str = "学生模拟计划投水",
) -> list[RuleResult]:
    ece = plot.get("ece")
    ph = plot.get("ph")
    bd = plot.get("bd")
    om = plot.get("om")
    drainage_key = plot.get("drainage_key")
    drainage_label = plot.get("drainage")
    ec_ok = ec_method == EC_METHOD and _num(ece)
    salt_ece = ece if ec_ok else None
    rules: list[RuleResult] = []
    dest_missing = drainage_destination is None
    water_pre: list[str] = ["确认排水去向与排放水质（含淋洗水排放）"] if dest_missing else []

    # R01 EC 测定方法
    if ec_method is None:
        rules.append(RuleResult(
            "R01", "EC 测定方法", "not_evaluable", "high",
            "未提供 EC 测定方法；只有 25℃饱和糊状土浸提液（ECe）才能按 ECe 阈值分级。",
            ["STD-02"], {"ec_method": None}, ["ECe 25℃饱和糊状土与测定方法"],
        ))
    elif ec_method != EC_METHOD:
        rules.append(RuleResult(
            "R01", "EC 测定方法", "not_evaluable", "high",
            f"EC 方法为 {ec_method}，不是 ECe（25℃饱和糊状土），不能按 ECe 阈值分级。",
            ["STD-02"], {"ec_method": ec_method}, ["ECe 25℃饱和糊状土"],
        ))
    else:
        rules.append(RuleResult(
            "R01", "EC 测定方法", "not_triggered", "info",
            "ECe 为 25℃饱和糊状土浸提液电导率，可按 ECe 阈值分级。",
            ["STD-02"], {"ec_method": ec_method},
        ))

    # R02 盐分分级（方法不符即阻断）
    if salt_ece is None:
        rules.append(RuleResult(
            "R02", "盐分分级", "not_evaluable", "high",
            "EC 方法不满足 ECe 或数值缺失，暂不能判定盐分等级。",
            ["STD-03"], {"ece": ece, "ec_method": ec_method}, ["ECe 方法与数值"],
        ))
    else:
        cls = salinity_class(salt_ece)
        rules.append(RuleResult(
            "R02", "盐分分级", "triggered" if cls != "非盐化" else "not_triggered",
            "high" if cls in ("中度", "重度", "盐土") else "medium",
            f"ECe={salt_ece} dS/m，盐分等级：{cls}。",
            ["STD-03"], {"ece": salt_ece}, [],
        ))

    # R03 玉米耐盐（方法不符即阻断产量潜力）
    yp = corn_yield_potential(salt_ece)
    if yp is None:
        rules.append(RuleResult(
            "R03", "玉米耐盐", "not_evaluable", "high",
            "EC 方法不满足 ECe 或 ECe 缺失，不能估算盐分胁迫下的相对产量潜力。",
            ["PAPER-01"], {"ece": ece, "ec_method": ec_method}, ["ECe 方法与数值"],
        ))
    else:
        rules.append(RuleResult(
            "R03", "玉米耐盐", "triggered" if yp < 100 else "not_triggered",
            "medium" if yp < 80 else "info",
            f"仅按盐分胁迫估算，相对产量潜力约 {yp}%（不是产量预测）。",
            ["PAPER-01"], {"ece": salt_ece, "threshold": 1.7, "slope": 0.12}, [],
        ))

    # R04 碱度
    if not _num(ph):
        rules.append(RuleResult(
            "R04", "碱度", "not_evaluable", "info",
            "pH 缺失或无效，暂不能判断碱性。", ["STD-03"], {}, ["pH"],
        ))
    elif ph > 8.5:
        rules.append(RuleResult(
            "R04", "碱度", "triggered", "medium",
            f"pH={ph}（土:水=1:2.5）> 8.5，碱性强；pH 不能单独判定钠化。",
            ["STD-03"], {"ph": ph, "ph_method": "1:2.5"}, [],
        ))
    else:
        rules.append(RuleResult(
            "R04", "碱度", "not_triggered", "info",
            f"pH={ph}，未超过 8.5 的碱性提示阈值。", ["STD-03"], {"ph": ph}, [],
        ))

    # R05 钠化
    if esp is None or sar is None or cec is None:
        rules.append(RuleResult(
            "R05", "钠化判定", "not_evaluable", "high",
            "ESP/SAR/CEC 缺失，钠化程度暂不可判定；只能建议补测。",
            ["STD-03"], {"esp": esp, "sar": sar, "cec": cec},
            [name for name, value in (("ESP", esp), ("SAR", sar), ("CEC", cec)) if value is None],
        ))
    elif not (_num(esp) and 0 <= esp <= 100 and _num(sar) and sar >= 0 and _num(cec) and cec > 0):
        rules.append(RuleResult(
            "R05", "钠化判定", "not_evaluable", "high",
            "ESP、SAR 或 CEC 数值无效，请核实单位与记录后重新评价。",
            ["STD-03"], {}, ["有效 ESP、SAR、CEC"],
        ))
    elif esp > 15 or sar > 13:
        rules.append(RuleResult(
            "R05", "钠化判定", "triggered", "high",
            f"ESP={esp}%、SAR={sar}，达到钠化判据；需结合 CEC 和排水条件。",
            ["STD-03"], {"esp": esp, "sar": sar, "cec": cec}, [],
        ))
    else:
        rules.append(RuleResult(
            "R05", "钠化判定", "not_triggered", "info",
            f"ESP={esp}%、SAR={sar}，未达到常用钠化判据；仍需按正式文本核对。",
            ["STD-03"], {"esp": esp, "sar": sar, "cec": cec}, [],
        ))

    # R06 有机质
    cls = om_class(om)
    rules.append(RuleResult(
        "R06", "有机质", "not_evaluable" if not _num(om) else "triggered" if cls in ("极低", "很低", "低") else "not_triggered",
        "medium" if cls in ("极低", "很低") else "info",
        f"有机质 {om} g/kg，等级：{cls}。" if _num(om) else "有机质缺失或无效，暂不能分级。",
        ["STD-03"], {"om_g_kg": om}, [] if _num(om) else ["有机质"],
    ))

    # R07 容重/结构
    if not _num(bd):
        rules.append(RuleResult(
            "R07", "结构/容重", "not_evaluable", "info",
            "容重缺失或无效，暂不能判断压实程度。", ["PAPER-05"], {}, ["容重"],
        ))
    elif bd > 1.5:
        rules.append(RuleResult(
            "R07", "结构/容重", "triggered", "high",
            f"容重 {bd} g/cm³ > 1.5，明显压实，根系和入渗受限。",
            ["PAPER-05"], {"bd": bd}, [],
        ))
    elif _num(bd) and bd > 1.4:
        rules.append(RuleResult(
            "R07", "结构/容重", "triggered", "medium",
            f"容重 {bd} g/cm³ > 1.4，开始限制根系。", ["PAPER-05"], {"bd": bd}, [],
        ))
    else:
        rules.append(RuleResult(
            "R07", "结构/容重", "not_triggered", "info",
            f"容重 {bd} g/cm³，未超过 1.4 的限制阈值。", ["PAPER-05"], {"bd": bd}, [],
        ))

    # R08 排水（去向/水质未确认时始终带前置条件）
    if drainage_key == "poor":
        rules.append(RuleResult(
            "R08", "排水条件", "triggered", "high",
            "排水较差；淋洗前必须完成排水改造并明确去向与水质，否则只给条件性建议。",
            ["STD-01"], {"drainage": drainage_label, "destination": drainage_destination},
            ["排水去向与水质"] if dest_missing else [],
            water_pre + ["完成排水改造并验证排水能力"],
        ))
    else:
        rules.append(RuleResult(
            "R08", "排水条件", "not_triggered", "info",
            f"排水{drainage_label}，可进一步评估淋洗；仍需确认去向与水质。",
            ["STD-01"], {"drainage": drainage_label, "destination": drainage_destination},
            ["排水去向与水质"] if dest_missing else [], water_pre,
        ))

    # R09 淋洗比例与计划投水（上限贯穿）
    lr = leaching_requirement(target_ece=target_ece, ecw=ecw)
    if lr.get("ok"):
        planned = planned_m3_per_mu
        over = planned > cap_m3_per_mu_year + 1e-9
        rules.append(RuleResult(
            "R09", "淋洗配额", "triggered" if over else "not_triggered",
            "high" if over else "medium",
            f"LR={lr['LR']}（灌溉水淋洗比例，非 m³/亩）；{water_basis} {planned:g} m³/(亩·年)，"
            f"上限 {cap_m3_per_mu_year:g} m³/(亩·年)"
            + ("，超限，须分期/缩面积或提高水源水质。" if over else "，未超限。")
            + " 换算亩均水量需同口径净作物需水 N 与正常施水 I。",
            ["STD-01", "PAPER-06"],
            {"LR": lr["LR"], "cap_m3_per_mu_year": cap_m3_per_mu_year,
             "planned_m3_per_mu_year": planned},
            [] if drainage_key != "poor" else ["排水改造/去向"],
            water_pre,
        ))
    else:
        rules.append(RuleResult(
            "R09", "淋洗配额", "not_evaluable", "high", lr.get("reason", ""),
            ["STD-01"], {}, ["ECw/目标 ECe"], water_pre,
        ))

    # R10 灌溉水水质
    rules.append(RuleResult(
        "R10", "灌溉水水质", "not_evaluable" if not ions_provided else "not_triggered",
        "medium" if not ions_provided else "info",
        (f"ECw={ecw} dS/m。" if _num(ecw) else "ECw 待确认。")
        + ("SAR、Cl⁻ 等主要离子缺失，暂不能评价钠害/氯害。" if not ions_provided else "主要离子已提供，可进一步评价。"),
        ["STD-01"], {"ecw": ecw}, [] if ions_provided else ["主要离子"],
    ))

    # R11 材料品质
    rules.append(RuleResult(
        "R11", "材料品质", "not_evaluable" if not material_tested else "not_triggered",
        "medium" if not material_tested else "info",
        "粪肥含水率、盐分、重金属、腐熟度未提供，材料品质待检。" if not material_tested
        else "材料品质已提供，可按检测结果调整用量。",
        ["STD-03"], {"material_tested": material_tested}, [] if material_tested else ["粪肥品质"],
    ))

    # R12 转化产率
    rules.append(RuleResult(
        "R12", "原料→成品", "not_triggered", "info",
        "秸秆制炭/堆肥必须按干基产率折算成品，不能把原料质量当成品量；产率与含水率需文献支撑。",
        ["PAPER-04"], {"straw_biochar_yield": "25–35%", "compost_yield": "40–60%"}, [],
    ))

    return rules


def diagnose_plot(
    plot: dict[str, Any],
    *,
    ec_method: str | None = EC_METHOD,
    scenario: str = "base",
    esp: float | None = None,
    sar: float | None = None,
    cec: float | None = None,
    ions_provided: bool = False,
    drainage_destination: str | None = None,
    material_tested: bool = False,
    cap_m3_per_mu_year: float | None = None,
    planned_m3_per_mu: float = SIMULATED_PLANNED_WATER_M3_PER_MU_YEAR,
    target_ece: float = 2.5,
    ecw: float = ECW_DS_M,
    water_basis: str = "学生模拟计划投水",
) -> dict[str, Any]:
    cap = water_cap(scenario) if cap_m3_per_mu_year is None else cap_m3_per_mu_year
    normalized, _ = normalize_plot(plot)
    rules = evaluate_plot(
        normalized, ec_method=ec_method, esp=esp, sar=sar, cec=cec,
        ions_provided=ions_provided, drainage_destination=drainage_destination,
        material_tested=material_tested, cap_m3_per_mu_year=cap,
        planned_m3_per_mu=planned_m3_per_mu, target_ece=target_ece, ecw=ecw, water_basis=water_basis,
    )
    rule_dicts = [r.to_dict() for r in rules]
    triggered = [r for r in rules if r.status == "triggered"]
    not_evaluable = [r for r in rules if r.status == "not_evaluable"]

    ece_raw = normalized.get("ece")
    ec_ok = ec_method == EC_METHOD and _num(ece_raw)
    ece = ece_raw if ec_ok else None
    drainage_key = normalized.get("drainage_key")

    advice = plot_advice(normalized, ece=ece, ec_ok=ec_ok,
                         drainage_key=drainage_key, cap_m3_per_mu_year=cap, planned_m3_per_mu=planned_m3_per_mu)
    preconditions = plot_preconditions(
        normalized, ec_ok=ec_ok, drainage_destination=drainage_destination
    )
    missing = sorted({m for r in rules for m in r.missing})

    if not ec_ok:
        status = "blocked"
    elif drainage_key == "poor":
        status = "limited"
    elif ece is not None and ece >= 4:
        status = "watch"
    else:
        status = normalized.get("status", "normal")

    return {
        **normalized,
        "salt_class": salinity_class(ece),
        "yield_potential": corn_yield_potential(ece),
        "recommendation": advice["code"],
        "route": advice["route"],
        "preconditions": preconditions,
        "ec_method_ok": ec_ok,
        "blocked": advice["blocked"],
        "blocked_reasons": advice["blocked_reasons"],
        "rule_results": rule_dicts,
        "triggered_rule_ids": [r.rule_id for r in triggered],
        "not_evaluable_rule_ids": [r.rule_id for r in not_evaluable],
        "missing": missing,
        "status": status,
        "judgement": "不可判定" if not ec_ok else ("条件性" if (drainage_key == "poor" or missing) else "可判定"),
    }


FIELD_RANGES = {
    "ph": (3.0, 11.0),
    "ece": (0.0, 60.0),
    "om": (0.0, 100.0),
    "bd": (0.8, 2.0),
    "emergence": (0.0, 100.0),
    "area_mu": (0.0, 5000.0),
}

FIELD_UNITS = {
    "ph": "1:2.5",
    "ece": "dS/m",
    "om": "g/kg",
    "bd": "g/cm³",
    "emergence": "%",
    "area_mu": "亩",
}


def qc(
    plots: list[dict[str, Any]] | None = None,
    ec_method: str | None = EC_METHOD,
    units: dict[str, str] | None = None,
) -> dict[str, Any]:
    """结构化质控：缺失、单位、非有限值、负值、越界、枚举，并规范化排水单字段。"""
    records = plots if plots is not None else PLOTS
    errors: list[dict[str, Any]] = []
    normalized_plots: list[dict[str, Any]] = []

    if not records:
        errors.append({"plot_id": "all", "field": "plots", "issue": "missing"})

    for plot in records:
        pid = plot.get("id") or "?"
        if not plot.get("id"):
            errors.append({"plot_id": pid, "field": "id", "issue": "missing"})

        normalized, drain_issues = normalize_plot(plot)
        for item in drain_issues:
            errors.append({"plot_id": pid, **item})
        if normalized.get("drainage_key") is None and not drain_issues:
            errors.append({"plot_id": pid, "field": "drainage", "issue": "missing",
                           "allowed": list(DRAINAGE_LABEL_TO_KEY)})

        for key, (low, high) in FIELD_RANGES.items():
            value = plot.get(key)
            if value is None:
                errors.append({"plot_id": pid, "field": key, "issue": "missing"})
            elif not _num(value):
                issue = "non_finite" if isinstance(value, float) else "not_number"
                errors.append({"plot_id": pid, "field": key, "issue": issue, "value": str(value)})
            elif value < 0:
                errors.append({"plot_id": pid, "field": key, "issue": "negative", "value": value})
            elif value < low or value > high:
                errors.append({"plot_id": pid, "field": key, "issue": "out_of_range",
                               "value": value, "range": [low, high]})

        for key in ("esp", "sar", "cec"):
            value = plot.get(key)
            if value is None:
                continue
            if not _num(value) or value < 0 or (key == "esp" and value > 100) or (key == "cec" and value == 0):
                errors.append({"plot_id": pid, "field": key, "issue": "out_of_range", "value": str(value)})

        if units:
            for key, unit in units.items():
                expected = FIELD_UNITS.get(key)
                if expected and unit != expected:
                    errors.append({"plot_id": pid, "field": key, "issue": "unit_mismatch",
                                   "value": unit, "expected": expected})

        normalized_plots.append(normalized)

    if ec_method is None:
        errors.append({"plot_id": "all", "field": "ec_method", "issue": "method_missing"})
    elif ec_method != EC_METHOD:
        errors.append({"plot_id": "all", "field": "ec_method", "issue": "method_not_ECe",
                       "value": ec_method})

    def has(*issues: str) -> bool:
        return any(e["issue"] in issues for e in errors)

    sodicity_ready = bool(records) and all(
        all(_num(plot.get(key)) for key in ("esp", "sar", "cec")) for plot in records
    ) and not any(e["field"] in ("esp", "sar", "cec") for e in errors)
    destination_ready = bool(records) and all(plot.get("drainage_destination") for plot in records)

    checks = [
        {"item": "单位与量纲", "result": "需检查" if has("unit_mismatch") else "通过",
         "detail": "pH 1:2.5；ECe dS/m；有机质 g/kg；容重 g/cm³；出苗率 %；面积 亩"},
        {"item": "缺失值", "result": "有缺失" if has("missing") else "通过",
         "detail": "地块必填项齐全性；ESP/SAR/CEC 等另列为数据缺口"},
        {"item": "负值", "result": "需检查" if has("negative") else "通过", "detail": "理化指标不得为负"},
        {"item": "非有限值", "result": "需检查" if has("non_finite", "not_number") else "通过",
         "detail": "NaN / inf / 非数值"},
        {"item": "越界", "result": "需检查" if has("out_of_range") else "通过",
         "detail": "pH 3–11；ECe 0–60；有机质 0–100；容重 0.8–2.0；出苗率 0–100"},
        {"item": "枚举与规范化", "result": "需检查" if has("enum_invalid", "enum_conflict") else "通过",
         "detail": "排水分级仅 较好/一般/较差（或 good/fair/poor），已统一为单一口径"},
        {"item": "EC 测定方法", "result": "通过" if ec_method == EC_METHOD else "不可评价",
         "detail": ec_method or "未提供"},
        {"item": "钠化判定", "result": "可评估" if sodicity_ready else "待补测",
         "detail": "ESP、SAR、CEC 数值齐全" if sodicity_ready else "部分地块缺少有效的 ESP、SAR 或 CEC"},
        {"item": "排水条件", "result": "已登记去向" if destination_ready else "去向待确认",
         "detail": "结合排水分级与承泄水质复核"},
        {"item": "材料品质", "result": "未提供", "detail": "粪肥含水率、盐分、重金属、腐熟度"},
        {"item": "出苗率", "result": "仅现状", "detail": "只能描述现状，不能作为措施效果"},
    ]
    return {
        "checks": checks,
        "errors": errors,
        "passed": not errors,
        "normalized_plots": normalized_plots,
        "missing_fields": MISSING_FIELDS,
        "plot_count": len(records),
    }


def diagnose_all(
    overrides: dict[str, dict[str, Any]] | None = None,
    *,
    scenario: str = "base",
) -> dict[str, Any]:
    overrides = overrides or {}
    cap = water_cap(scenario)
    result = []
    for base in PLOTS:
        plot = deepcopy(base)
        extra = overrides.get(plot["id"], {})
        plot.update({k: v for k, v in extra.items()
                     if k in {"drainage", "drainage_key", "ph", "ece", "om", "bd", "emergence"}})
        plot, _ = normalize_plot(plot)
        ec_method = extra["ec_method"] if "ec_method" in extra else EC_METHOD
        diag = diagnose_plot(
            plot,
            ec_method=ec_method,
            scenario=scenario,
            esp=extra.get("esp"),
            sar=extra.get("sar"),
            cec=extra.get("cec"),
            ions_provided=extra.get("ions_provided", False),
            drainage_destination=extra.get("drainage_destination"),
            material_tested=extra.get("material_tested", False),
            cap_m3_per_mu_year=cap,
        )
        result.append(diag)
    return {
        "scenario": scenario,
        "cap_m3_per_mu_year": cap,
        "plots": result,
        "missing_fields": MISSING_FIELDS,
        "sodicity_note": f"{sum('R05' in row['not_evaluable_rule_ids'] for row in result)}/{len(result)} 个地块缺少有效的钠化判据。pH 仅用于提示碱性。",
        "data_note": "教师给定教学数据；标准/单价/产率需按正式文本和本地询价核对。",
    }
