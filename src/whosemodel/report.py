"""Terminal rendering of the identity card and the calibration summary.

The card always carries the thresholds it used and the blind spots, in both the
human and the JSON form.  Column widths are computed with East Asian width so
Chinese labels line up in a terminal.
"""

from __future__ import annotations

import json
import unicodedata
from typing import Iterable

from .battery import BEHAVIOUR_PROMPTS, BEHAVIOUR_SAMPLES, THINK_PROMPTS, TOKENIZER_UNITS
from .compare import IdentityCard
from .fingerprint import Profile

SEPARATOR = "─" * 68
LABEL_WIDTH = 12
FAMILY_COUNTS = {1: "一", 2: "两", 3: "三", 4: "四"}


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)


def _pad(text: str, width: int, *, align: str = "left") -> str:
    gap = max(0, width - _display_width(text))
    return " " * gap + text if align == "right" else text + " " * gap


def _ratio_text(ratio: float | None) -> str:
    return "—" if ratio is None else f"{ratio:.1f}×"


def _number_text(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _verdict_reason(card: IdentityCard) -> str:
    behaviour = next(row for row in card.families if row.family == "behaviour")
    if card.verdict == "mismatch":
        if card.mapping_warning:
            drivers = ["行为相似"]
        else:
            drivers = [row.label for row in card.families if row.status == "far"]
        prefix = "行为族" if card.mapping_warning else f"{len(drivers)} 族"
        return f"{prefix}超过 4× 噪声带：{'、'.join(drivers)}"
    if card.verdict == "match":
        if card.mapping_warning:
            return "声明 id 不同，行为族落在自相似下限内（判定只由行为族承载）"
        within = [row for row in card.families if row.status == "within"]
        gaps = [
            f"{row.label} {row.status_label}"
            for row in card.families
            if row.status != "within"
        ]
        if not gaps:
            return "四族都在噪声带内，且行为族落在自相似下限内"
        count = FAMILY_COUNTS.get(len(within), str(len(within)))
        return f"{count}族带内（{'、'.join(gaps)}），且行为族落在自相似下限内"
    if card.verdict == "offset":
        if card.mapping_warning:
            return "声明 id 不同，行为族位于 2×–4× 噪声带之间"
        if behaviour.status == "unmeasured":
            return "行为族未测，判定封顶为偏移"
        unclear = [row.label for row in card.families if row.status == "unclear"]
        if behaviour.status == "unclear":
            return "行为族不在噪声带内"
        return f"两族以上不清：{'、'.join(unclear)}"
    return "可比较的族不足两族"


def render_card(card: IdentityCard) -> str:
    lines: list[str] = []
    lines.append(f"WhoseModel {card.tool_version} · 身份卡")
    lines.append(f"{_pad('时间', LABEL_WIDTH)}{card.captured_at}")
    lines.append(f"{_pad('端点', LABEL_WIDTH)}{card.endpoint_host or '—'}")
    lines.append(f"{_pad('声明', LABEL_WIDTH)}{card.claim}")
    lines.append(
        f"{_pad('档案', LABEL_WIDTH)}{card.profile_path or '—'} · {card.profile_model_id} · "
        f"{card.profile_digest or '未计算'}"
    )
    lines.append(f"{_pad('电池', LABEL_WIDTH)}{card.battery_version}")
    if card.mapping_warning:
        lines.append(f"{_pad('映射', LABEL_WIDTH)}声明 id 与档案 id 不同，判定只由行为族承载")
    lines.append(SEPARATOR)
    lines.append(
        _pad("族", LABEL_WIDTH)
        + _pad("噪声带", 8, align="right")
        + "  "
        + _pad("比值", 7, align="right")
        + "  "
        + "状态"
    )
    for row in card.families:
        lines.append(
            _pad(row.label, LABEL_WIDTH)
            + _pad(_number_text(row.band), 8, align="right")
            + "  "
            + _pad(_ratio_text(row.ratio), 7, align="right")
            + "  "
            + row.status_label
        )
    lines.append(SEPARATOR)
    lines.append(f"判定  {card.verdict_label}")
    lines.append(f"判据  {_verdict_reason(card)}")
    lines.append("")
    lines.append("证据")
    for row in card.families:
        lines.append(f"  {_pad(row.label, LABEL_WIDTH)}{row.detail}")
        if row.note and row.family != "special":
            lines.append(f"  {_pad('', LABEL_WIDTH)}{row.note}")
    lines.append("")
    lines.append("阈值（声明常量，不学习）")
    lines.append(
        f"  不符 ≥ {card.thresholds['far_ratio']:.1f}× 噪声带 · "
        f"不清 {card.thresholds['unclear_ratio']:.1f}×–{card.thresholds['far_ratio']:.1f}× · "
        "两族不清 → 偏移"
    )
    bands = card.thresholds["bands"]
    lines.append(
        "  噪声带  "
        + " · ".join(f"{label} {bands[key]:.3f}" for key, label in _band_order())
        + "（取校准实测与声明下限的较大者）"
    )
    lines.append(f"  规则  {card.rule}")
    if card.caveats:
        lines.append("")
        lines.append("注意")
        for caveat in card.caveats:
            lines.append(f"  - {caveat}")
    lines.append("")
    lines.append("盲区")
    for spot in card.blind_spots:
        lines.append(f"  - {spot}")
    return "\n".join(lines)


def _band_order() -> Iterable[tuple[str, str]]:
    return (
        ("tokenizer", "分词"),
        ("special", "特殊 token"),
        ("thinking", "思考形状"),
        ("behaviour", "行为相似"),
    )


def render_json(card: IdentityCard) -> str:
    return json.dumps(card.to_dict(), ensure_ascii=False, indent=2)


def render_calibration(profile: Profile, *, path: str) -> str:
    controls = "、".join(token["literal"] for token in profile.control_tokens) or "（无）"
    bands = " · ".join(
        f"{label} {profile.noise_floor.get(key, 0.0):.3f}" for key, label in _band_order()
    )
    lines = [
        f"已写入 {path}",
        f"{_pad('模型', LABEL_WIDTH)}{profile.model_id}（{_id_source_text(profile.id_source)}）",
        f"{_pad('厂商', LABEL_WIDTH)}{profile.vendor}",
        f"{_pad('思考开关', LABEL_WIDTH)}{profile.thinking_optin or '无（未注入开关字段）'}",
        f"{_pad('控制 token', LABEL_WIDTH)}{controls}（各 1 token，来自官方词表实测）",
        f"{_pad('噪声带', LABEL_WIDTH)}{bands}（两次校准运行实测与声明下限取大）",
        f"{_pad('四族', LABEL_WIDTH)}"
        f"分词 {len(TOKENIZER_UNITS)} 单元 · 特殊 {len(profile.control_tokens)} 词 · "
        f"思考 {len(THINK_PROMPTS)} 个形状探针 · 行为 {len(BEHAVIOUR_PROMPTS)} 提示 × "
        f"{len(BEHAVIOUR_SAMPLES)} 采样",
        f"{_pad('采集', LABEL_WIDTH)}{profile.captured_at}",
        f"{_pad('电池', LABEL_WIDTH)}{profile.battery_version}",
        "",
        "档案只对本电池版本有效；换版本后需要重新 calibrate。",
    ]
    return "\n".join(lines)


def _id_source_text(source: str) -> str:
    return {
        "server": "服务端 GET /models 返回的 id",
        "user": "操作者传入的 id（该厂商没有模型列表端点）",
        "claim": "被核对端点声明的 id",
    }.get(source, source)
