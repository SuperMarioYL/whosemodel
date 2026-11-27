"""Measurements -> Fingerprint, and the calibrated reference Profile.

A fingerprint is a normalised observation record, not a verdict: tokenizer
slopes, per-literal marginal costs, a thinking/stream signature and two
temperature-0 behaviour samples per prompt.  The profile adds the noise floor
measured by two consecutive calibration runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .battery import (
    BATTERY_VERSION,
    CONTROL_CANDIDATE_BY_PROBE,
    CONTROL_MEMBER_TOLERANCE,
    Measurement,
)

PROFILE_VERSION = 1

# A literal that costs at least this fraction of its character length per
# occurrence is treated as a character split (an escaping server, or no
# vocabulary entry), not as vocabulary membership.
ESCAPING_SPLIT_RATIO = 0.8

TAG_REASONING_RE = re.compile(r"<\s*/?\s*think\s*>", re.IGNORECASE)


class ProfileError(ValueError):
    """The profile cannot be used. The message is user-facing."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalise(text: str) -> str:
    return " ".join(text.lower().split())


def similarity(left: str, right: str) -> float:
    a = _normalise(left)
    b = _normalise(right)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


@dataclass(frozen=True)
class Fingerprint:
    model_id: str
    vendor: str
    id_source: str
    families: dict[str, dict[str, Any]]
    captured_at: str = field(default_factory=_now)


def analyze(
    measurements: Sequence[Measurement],
    *,
    model_id: str,
    vendor: str,
    id_source: str,
    captured_at: str | None = None,
) -> Fingerprint:
    return Fingerprint(
        model_id=model_id,
        vendor=vendor,
        id_source=id_source,
        families={
            "tokenizer": _tokenizer_family(measurements),
            "special": _special_family(measurements),
            "thinking": _thinking_family(measurements),
            "behaviour": _behaviour_family(measurements),
        },
        captured_at=captured_at or _now(),
    )


# -- family analysis ------------------------------------------------------


def _by_probe(measurements: Iterable[Measurement], family: str) -> dict[str, list[Measurement]]:
    grouped: dict[str, list[Measurement]] = {}
    for measurement in measurements:
        if measurement.family == family:
            grouped.setdefault(measurement.probe, []).append(measurement)
    return grouped


def _slope(samples: Mapping[int, int | None]) -> tuple[float, float] | None:
    points = sorted((n, tokens) for n, tokens in samples.items() if tokens is not None)
    if len(points) < 2 or points[0][0] == points[-1][0]:
        return None
    (n0, t0), (n1, t1) = points[0], points[-1]
    slope = (t1 - t0) / (n1 - n0)
    return slope, t0 - slope * n0


def _tokenizer_family(measurements: Sequence[Measurement]) -> dict[str, Any]:
    units: dict[str, dict[str, Any]] = {}
    for probe, items in _by_probe(measurements, "tokenizer").items():
        samples = {item.n: item.prompt_tokens for item in items}
        fitted = _slope(samples)
        if fitted is None:
            continue
        slope, intercept = fitted
        units[probe.removeprefix("tok-")] = {
            "slope": round(slope, 6),
            "intercept": round(intercept, 6),
            "tokens": {str(n): tokens for n, tokens in sorted(samples.items())},
        }
    return {"units": units}


def _special_family(measurements: Sequence[Measurement]) -> dict[str, Any]:
    tokens: dict[str, dict[str, Any]] = {}
    for probe, items in _by_probe(measurements, "special").items():
        candidate = CONTROL_CANDIDATE_BY_PROBE.get(probe)
        if candidate is None:
            continue
        literal_samples = {item.n: item.prompt_tokens for item in items if item.variant == "literal"}
        stripped_samples = {item.n: item.prompt_tokens for item in items if item.variant == "stripped"}
        literal_fit = _slope(literal_samples)
        stripped_fit = _slope(stripped_samples)
        if literal_fit is None or stripped_fit is None:
            continue
        literal_cost = literal_fit[0]
        tokens[candidate.literal] = {
            "stripped": candidate.stripped,
            "literal_cost": round(literal_cost, 6),
            "stripped_cost": round(stripped_fit[0], 6),
            "escaping": literal_cost >= ESCAPING_SPLIT_RATIO * len(candidate.literal),
        }
    return {"tokens": tokens}


def _thinking_family(measurements: Sequence[Measurement]) -> dict[str, Any]:
    signature: dict[str, Any] = {
        "reasoning_field": None,
        "reasoning_before_content": None,
        "tag_embedded": False,
        "presence": {},
        # Whether any reasoning was actually observed in this request shape, in
        # a sibling field or as a tag inside content.  A signature with nothing
        # observed is not evidence of an agreeing shape: it is unmeasured.
        "reasoning_observed": False,
        "usage_detail_keys": [],
        "usage_present": False,
        "final_usage_empty_choices": None,
    }
    detail_keys: set[str] = set()
    for measurement in _by_probe(measurements, "thinking").values():
        for item in measurement:
            signature["presence"][item.probe] = bool(item.reasoning.strip())
            if signature["reasoning_field"] is None and item.reasoning_field:
                signature["reasoning_field"] = item.reasoning_field
            if signature["reasoning_before_content"] is None and item.reasoning_before_content is not None:
                signature["reasoning_before_content"] = item.reasoning_before_content
            if TAG_REASONING_RE.search(item.text):
                signature["tag_embedded"] = True
            detail_keys.update(item.usage_detail_keys)
            if item.prompt_tokens is not None or item.completion_tokens is not None:
                signature["usage_present"] = True
            if item.usage_chunk_empty_choices:
                signature["final_usage_empty_choices"] = True
    signature["usage_detail_keys"] = sorted(detail_keys)
    signature["reasoning_observed"] = any(signature["presence"].values()) or signature[
        "tag_embedded"
    ]
    return {"signature": signature}


def _behaviour_family(measurements: Sequence[Measurement]) -> dict[str, Any]:
    prompts: dict[str, dict[str, Any]] = {}
    for probe, items in _by_probe(measurements, "behaviour").items():
        ordered = [item.text for item in sorted(items, key=lambda item: item.n)]
        if not ordered:
            continue
        if len(ordered) > 1:
            pairs = [
                similarity(ordered[i], ordered[j])
                for i in range(len(ordered))
                for j in range(i + 1, len(ordered))
            ]
            self_similarity = sum(pairs) / len(pairs)
        else:
            self_similarity = 1.0
        prompts[probe.removeprefix("behaviour-")] = {
            "samples": ordered,
            "self_similarity": round(self_similarity, 6),
        }
    return {"prompts": prompts}


def derive_control_tokens(
    run_a: Fingerprint, run_b: Fingerprint
) -> list[dict[str, Any]]:
    """Keep only literals that cost one token in both official runs."""
    tokens_a = run_a.families.get("special", {}).get("tokens", {})
    tokens_b = run_b.families.get("special", {}).get("tokens", {})
    controls: list[dict[str, Any]] = []
    for literal, entry in tokens_a.items():
        other = tokens_b.get(literal)
        if other is None:
            continue
        member = (
            entry["literal_cost"] <= CONTROL_MEMBER_TOLERANCE
            and other["literal_cost"] <= CONTROL_MEMBER_TOLERANCE
        )
        if not member or entry["escaping"] or other["escaping"]:
            continue
        controls.append(
            {
                "literal": literal,
                "stripped": entry["stripped"],
                "cost": entry["literal_cost"],
            }
        )
    return controls


# -- profile --------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    model_id: str
    requested_model: str
    vendor: str
    id_source: str
    thinking_optin: dict[str, Any]
    control_tokens: tuple[dict[str, Any], ...]
    families: dict[str, dict[str, Any]]
    noise_floor: dict[str, float]
    captured_at: str
    digest: str = ""
    path: str = ""
    battery_version: str = BATTERY_VERSION
    profile_version: int = PROFILE_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_version": self.profile_version,
            "battery_version": self.battery_version,
            "captured_at": self.captured_at,
            "model_id": self.model_id,
            "requested_model": self.requested_model,
            "vendor": self.vendor,
            "id_source": self.id_source,
            "thinking_optin": self.thinking_optin,
            "control_tokens": list(self.control_tokens),
            "families": self.families,
            "noise_floor": self.noise_floor,
        }

    @classmethod
    def from_dict(cls, doc: Mapping[str, Any], *, path: str = "", digest: str = "") -> "Profile":
        battery_version = str(doc.get("battery_version", ""))
        if battery_version != BATTERY_VERSION:
            raise ProfileError(
                f"档案由电池 {battery_version or '未知'} 生成，当前电池是 {BATTERY_VERSION}；"
                "请用当前版本重新 calibrate"
            )
        required = ("model_id", "vendor", "families", "noise_floor", "captured_at")
        missing = [key for key in required if key not in doc]
        if missing:
            raise ProfileError(f"档案缺少字段：{', '.join(missing)}")
        return cls(
            model_id=str(doc["model_id"]),
            requested_model=str(doc.get("requested_model", doc["model_id"])),
            vendor=str(doc["vendor"]),
            id_source=str(doc.get("id_source", "user")),
            thinking_optin=dict(doc.get("thinking_optin") or {}),
            control_tokens=tuple(dict(item) for item in doc.get("control_tokens") or ()),
            families=dict(doc["families"]),
            noise_floor={key: float(value) for key, value in dict(doc["noise_floor"]).items()},
            captured_at=str(doc["captured_at"]),
            digest=digest,
            path=path,
            battery_version=battery_version,
            profile_version=int(doc.get("profile_version", PROFILE_VERSION)),
        )


def save_profile(path: str | Path, profile: Profile) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(profile.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
    target.write_text(payload + "\n", encoding="utf-8")
    return target


def load_profile(path: str | Path) -> Profile:
    target = Path(path)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise ProfileError(f"读不到档案 {target}：{exc}") from exc
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProfileError(f"档案 {target} 不是合法 JSON：{exc}") from exc
    if not isinstance(doc, dict):
        raise ProfileError(f"档案 {target} 的顶层不是对象")
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()[:16]
    return Profile.from_dict(doc, path=str(target), digest=digest)


def build_profile(
    *,
    run_a: Fingerprint,
    run_b: Fingerprint,
    noise_floor: Mapping[str, float],
    requested_model: str,
    thinking_optin: Mapping[str, Any],
) -> Profile:
    """Assemble the reference profile from two official battery runs."""
    control_tokens = derive_control_tokens(run_a, run_b)
    return Profile(
        model_id=run_a.model_id,
        requested_model=requested_model,
        vendor=run_a.vendor,
        id_source=run_a.id_source,
        thinking_optin=dict(thinking_optin),
        control_tokens=tuple(control_tokens),
        families=run_a.families,
        noise_floor={key: float(value) for key, value in noise_floor.items()},
        captured_at=run_a.captured_at,
    )
