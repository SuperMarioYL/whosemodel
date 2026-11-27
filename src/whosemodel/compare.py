"""Pure comparison of a reference profile against a target fingerprint.

Everything here is a function of two observations plus declared constants, so a
verdict regression is an object diff.  The verdict rules are deliberately
asymmetric:

* any family past ``FAR_RATIO`` times its noise band is 不符;
* two families between ``UNCLEAR_RATIO`` and ``FAR_RATIO`` are 偏移;
* 一致 additionally requires the behaviour family inside its band, because the
  tokenizer and special families are tokenizer-level and a distilled model on
  the same tokenizer passes both.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping

from .battery import FAMILIES, detect_vendor
from .fingerprint import Fingerprint, Profile, similarity

FAR_RATIO = 4.0
UNCLEAR_RATIO = 2.0

# Declared floors. A measured calibration noise of zero must not turn a one-token
# drift into an infinite ratio, and a 2% slope change must not look like identity.
MIN_BANDS: dict[str, float] = {
    "tokenizer": 0.02,
    "special": 0.5,
    "thinking": 0.5,
    "behaviour": 0.08,
}

FAMILY_LABELS = {
    "tokenizer": "分词",
    "special": "特殊 token",
    "thinking": "思考形状",
    "behaviour": "行为相似",
}

STATUS_LABELS = {
    "within": "带内",
    "unclear": "不清",
    "far": "超阈",
    "unmeasured": "未测",
}

VERDICT_LABELS = {
    "match": "一致",
    "offset": "偏移",
    "mismatch": "不符",
    "inconclusive": "无法判定",
}

VERDICT_EXIT_CODES = {
    "match": 0,
    "mismatch": 1,
    "offset": 2,
    "inconclusive": 2,
}

RULE_ZH = (
    "一致要求四族都在噪声带内且行为族可测；任一族超过 4× 噪声带即不符；"
    "2×–4× 记不清，两族不清记偏移；行为族缺失时封顶偏移；"
    "声明 id 与档案 id 不同时只由行为族承载判定。"
)

BLIND_SPOTS: tuple[str, ...] = (
    "usage 由服务端自报，可以被伪造；卡片是证据，不是证明。",
    "思考形状与控制 token 边际成本按厂商和模型版本而变，这两族对结构敏感，不是绝对值判定。",
    "中转端点可以只在探测时返回真模型；卡片只对本次采集时间有效。",
)

BEHAVIOUR_CAP = "行为族没有可比的文本，判定封顶为偏移，无法排除同一分词器上的蒸馏模型。"


@dataclass(frozen=True)
class FamilyObservation:
    family: str
    value: float | None
    detail: str
    note: str = ""


@dataclass(frozen=True)
class FamilyRow:
    family: str
    label: str
    value: float | None
    band: float
    ratio: float | None
    status: str
    status_label: str
    detail: str
    note: str = ""


@dataclass(frozen=True)
class IdentityCard:
    schema: str
    tool_version: str
    battery_version: str
    captured_at: str
    endpoint_host: str
    claim: str
    profile_path: str
    profile_model_id: str
    profile_digest: str
    verdict: str
    verdict_label: str
    rule: str
    thresholds: dict[str, Any]
    families: tuple[FamilyRow, ...]
    driving_families: tuple[str, ...]
    mapping_warning: bool
    caveats: tuple[str, ...]
    blind_spots: tuple[str, ...]

    @property
    def exit_code(self) -> int:
        return VERDICT_EXIT_CODES[self.verdict]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "tool_version": self.tool_version,
            "battery_version": self.battery_version,
            "captured_at": self.captured_at,
            "endpoint_host": self.endpoint_host,
            "claim": self.claim,
            "profile": {
                "path": self.profile_path,
                "model_id": self.profile_model_id,
                "digest": self.profile_digest,
            },
            "verdict": self.verdict,
            "verdict_label": self.verdict_label,
            "rule": self.rule,
            "thresholds": self.thresholds,
            "families": [asdict(row) for row in self.families],
            "driving_families": list(self.driving_families),
            "mapping_warning": self.mapping_warning,
            "caveats": list(self.caveats),
            "blind_spots": list(self.blind_spots),
        }


# -- observations ---------------------------------------------------------


def observe(
    reference: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> list[FamilyObservation]:
    """Compare two family maps without thresholds. Pure arithmetic."""
    return [
        _tokenizer_observation(reference, target),
        _special_observation(reference, target),
        _thinking_observation(reference, target),
        _behaviour_observation(reference, target),
    ]


def _tokenizer_observation(
    reference: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> FamilyObservation:
    reference_units = reference.get("tokenizer", {}).get("units", {})
    target_units = target.get("tokenizer", {}).get("units", {})
    common = sorted(set(reference_units) & set(target_units))
    if not common:
        return FamilyObservation("tokenizer", None, "没有共同的分词单元")
    worst = None
    for unit in common:
        ref_slope = float(reference_units[unit].get("slope", 0.0))
        target_slope = float(target_units[unit].get("slope", 0.0))
        error = abs(target_slope - ref_slope) / max(abs(ref_slope), 1e-6)
        if worst is None or error > worst[0]:
            worst = (error, unit, ref_slope, target_slope)
    assert worst is not None
    error, unit, ref_slope, target_slope = worst
    return FamilyObservation(
        family="tokenizer",
        value=error,
        detail=(
            f"斜率最大相对误差 {error:.3f}"
            f"（{unit}：参考 {ref_slope:.3f}，目标 {target_slope:.3f}）"
        ),
    )


def _special_observation(
    reference: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> FamilyObservation:
    reference_tokens = reference.get("special", {}).get("tokens", {})
    target_tokens = target.get("special", {}).get("tokens", {})
    common = sorted(set(reference_tokens) & set(target_tokens))
    if not common:
        return FamilyObservation(
            "special", None, "档案里没有可用的控制 token（官方词表不把它们当单词素）"
        )
    worst: tuple[float, str, float, float, float, float] | None = None
    escaping = False
    for literal in common:
        expected_literal = float(reference_tokens[literal].get("literal_cost", 0.0))
        actual_literal = float(target_tokens[literal].get("literal_cost", 0.0))
        expected_stripped = float(reference_tokens[literal].get("stripped_cost", 0.0))
        actual_stripped = float(target_tokens[literal].get("stripped_cost", 0.0))
        error = max(
            abs(actual_literal - expected_literal),
            abs(actual_stripped - expected_stripped),
        )
        if worst is None or error > worst[0]:
            worst = (
                error,
                literal,
                expected_literal,
                actual_literal,
                expected_stripped,
                actual_stripped,
            )
        if target_tokens[literal].get("escaping"):
            escaping = True
    assert worst is not None
    error, literal, expected_literal, actual_literal, expected_stripped, actual_stripped = worst
    return FamilyObservation(
        family="special",
        value=error,
        detail=(
            f"边际成本最大差 {error:.2f} token"
            f"（{literal} 字面量 {expected_literal:.2f}→{actual_literal:.2f}，"
            f"去分隔符 {expected_stripped:.2f}→{actual_stripped:.2f}）"
        ),
        note=(
            "目标端点疑似把控制字面量按字符切分（转义或词表外），该差值不可归因于词表成员关系"
            if escaping
            else ""
        ),
    )


def _thinking_observation(
    reference: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> FamilyObservation:
    ref_sig = reference.get("thinking", {}).get("signature", {})
    target_sig = target.get("thinking", {}).get("signature", {})
    if not ref_sig.get("presence") or not target_sig.get("presence"):
        return FamilyObservation("thinking", None, "两侧没有可比较的思考探针")
    if not ref_sig.get("reasoning_observed") and not target_sig.get("reasoning_observed"):
        # Nothing reasoned on either side: identical empty fields are not a
        # measured agreement, only "no reasoning in this request shape".
        return FamilyObservation(
            "thinking",
            None,
            "两侧在本次请求形状下都没有推理（无推理字段，也无 tag 内嵌）",
        )

    mismatches: list[str] = []
    if ref_sig.get("reasoning_field") != target_sig.get("reasoning_field"):
        mismatches.append("推理字段")
    if ref_sig.get("reasoning_before_content") != target_sig.get("reasoning_before_content"):
        mismatches.append("推理与内容的先后")
    if bool(ref_sig.get("tag_embedded")) != bool(target_sig.get("tag_embedded")):
        mismatches.append("tag 内嵌推理")
    ref_presence = ref_sig.get("presence", {})
    target_presence = target_sig.get("presence", {})
    for probe in sorted(set(ref_presence) | set(target_presence)):
        if bool(ref_presence.get(probe)) != bool(target_presence.get(probe)):
            mismatches.append(f"推理有无（{probe}）")
    if sorted(ref_sig.get("usage_detail_keys", [])) != sorted(target_sig.get("usage_detail_keys", [])):
        mismatches.append("usage 明细键")

    detail = (
        f"结构差 {len(mismatches)} 项"
        + (f"（{'、'.join(mismatches)}）" if mismatches else "（所有形状字段相同）")
    )
    return FamilyObservation("thinking", float(len(mismatches)), detail)


def _behaviour_observation(
    reference: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> FamilyObservation:
    ref_prompts = reference.get("behaviour", {}).get("prompts", {})
    target_prompts = target.get("behaviour", {}).get("prompts", {})
    common = sorted(set(ref_prompts) & set(target_prompts))
    if not common:
        return FamilyObservation("behaviour", None, "没有共同的固定提示")

    worst: tuple[float, str, float, float] | None = None
    for prompt in common:
        ref_samples = [str(item) for item in ref_prompts[prompt].get("samples", [])]
        target_samples = [str(item) for item in target_prompts[prompt].get("samples", [])]
        if not ref_samples or not target_samples:
            continue
        if any(not text.strip() for text in ref_samples + target_samples):
            # Empty content is a failed probe, not identical behaviour.
            continue
        cross = sum(
            similarity(a, b) for a in ref_samples for b in target_samples
        ) / (len(ref_samples) * len(target_samples))
        floor = float(ref_prompts[prompt].get("self_similarity", 1.0))
        error = max(0.0, floor - cross)
        if worst is None or error > worst[0]:
            worst = (error, prompt, cross, floor)

    if worst is None:
        return FamilyObservation("behaviour", None, "固定提示没有返回可比文本")
    error, prompt, cross, floor = worst
    return FamilyObservation(
        family="behaviour",
        value=error,
        detail=(
            f"最低相似度 {cross:.2f}（{prompt}，参考自相似 {floor:.2f}）"
        ),
    )


# -- verdict --------------------------------------------------------------


def family_rows(reference: Profile, target: Fingerprint) -> list[FamilyRow]:
    bands = {
        family: max(float(reference.noise_floor.get(family, 0.0)), MIN_BANDS[family])
        for family in FAMILIES
    }
    rows: list[FamilyRow] = []
    for observation in observe(reference.families, target.families):
        band = bands[observation.family]
        if observation.value is None:
            rows.append(
                FamilyRow(
                    family=observation.family,
                    label=FAMILY_LABELS[observation.family],
                    value=None,
                    band=band,
                    ratio=None,
                    status="unmeasured",
                    status_label=STATUS_LABELS["unmeasured"],
                    detail=observation.detail,
                    note=observation.note,
                )
            )
            continue
        ratio = observation.value / band
        status = "far" if ratio >= FAR_RATIO else ("unclear" if ratio >= UNCLEAR_RATIO else "within")
        note = observation.note
        if observation.family == "special" and observation.note:
            # An over-threshold margin means nothing until the escaping branch
            # is cleared, so it can never add far evidence.
            status = "unclear"
        rows.append(
            FamilyRow(
                family=observation.family,
                label=FAMILY_LABELS[observation.family],
                value=observation.value,
                band=band,
                ratio=ratio,
                status=status,
                status_label=STATUS_LABELS[status],
                detail=observation.detail,
                note=note,
            )
        )
    return rows


def compare(
    reference: Profile,
    target: Fingerprint,
    *,
    claim: str,
    endpoint_host: str,
    tool_version: str,
) -> IdentityCard:
    rows = family_rows(reference, target)
    by_family = {row.family: row for row in rows}
    mapping_warning = claim != reference.model_id

    behaviour = by_family["behaviour"]
    driving = (behaviour,) if mapping_warning else tuple(rows)
    measured = [row for row in driving if row.status != "unmeasured"]
    verdict = _verdict(rows, behaviour, mapping_warning)

    caveats: list[str] = []
    if mapping_warning:
        caveats.append(
            f"声明 id「{claim}」与档案 id「{reference.model_id}」不同，"
            "该声明是映射警告（mapping warning），判定只由行为族承载。"
        )
    if detect_vendor(claim) != reference.vendor:
        caveats.append(
            f"声明 id 的厂商（{detect_vendor(claim)}）与档案厂商（{reference.vendor}）不同。"
        )
    unclear = [row for row in measured if row.status == "unclear"]
    if not mapping_warning and len(unclear) == 1:
        caveats.append(
            f"「{unclear[0].label}」位于 2×–4× 噪声带之间；单个不清不改变判定，但请连同盲区一起读。"
        )
    for row in rows:
        if row.family == "special" and row.note:
            caveats.append(row.note)
    if behaviour.status == "unmeasured" and not mapping_warning:
        caveats.append(BEHAVIOUR_CAP)
    reference_signature = reference.families.get("thinking", {}).get("signature", {})
    if reference_signature.get("presence") and not reference_signature.get("reasoning_observed"):
        caveats.append(
            "官方档案在本次请求形状下也没有返回推理，思考族按未测处理，"
            "不证明端点不会思考。"
        )

    blind_spots = list(BLIND_SPOTS)
    if behaviour.status == "unmeasured":
        blind_spots.append(BEHAVIOUR_CAP)

    thresholds = {
        "far_ratio": FAR_RATIO,
        "unclear_ratio": UNCLEAR_RATIO,
        "min_bands": dict(MIN_BANDS),
        "bands": {row.family: round(row.band, 6) for row in rows},
        "measured_noise": {key: round(value, 6) for key, value in reference.noise_floor.items()},
    }

    return IdentityCard(
        schema="whosemodel.card/v1",
        tool_version=tool_version,
        battery_version=reference.battery_version,
        captured_at=target.captured_at,
        endpoint_host=endpoint_host,
        claim=claim,
        profile_path=reference.path,
        profile_model_id=reference.model_id,
        profile_digest=reference.digest,
        verdict=verdict,
        verdict_label=VERDICT_LABELS[verdict],
        rule=RULE_ZH,
        thresholds=thresholds,
        families=tuple(rows),
        driving_families=tuple(row.family for row in driving),
        mapping_warning=mapping_warning,
        caveats=tuple(caveats),
        blind_spots=tuple(blind_spots),
    )


def _verdict(
    rows: tuple[FamilyRow, ...] | list[FamilyRow],
    behaviour: FamilyRow,
    mapping_warning: bool,
) -> str:
    if mapping_warning:
        if behaviour.status == "unmeasured":
            return "inconclusive"
        if behaviour.status == "far":
            return "mismatch"
        return "offset" if behaviour.status == "unclear" else "match"

    measured = [row for row in rows if row.status != "unmeasured"]
    if not measured:
        return "inconclusive"
    if any(row.status == "far" for row in measured):
        return "mismatch"
    if len(measured) < 2:
        return "inconclusive"
    if behaviour.status in ("unmeasured", "unclear"):
        return "offset"
    if sum(1 for row in measured if row.status == "unclear") >= 2:
        return "offset"
    return "match"
