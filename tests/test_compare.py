"""Verdict rules: the refusal rule, thresholds and the printed blind spots."""

from __future__ import annotations

import json
from typing import Any, Sequence

from whosemodel.compare import (
    BEHAVIOUR_CAP,
    MIN_BANDS,
    compare,
    family_rows,
)
from whosemodel.fingerprint import Fingerprint, Profile
from whosemodel.report import render_card, render_json

CONTROL_PAIRS = (("<｜User｜>", "User"), ("<|EOT|>", "EOT"), ("<think>", "think"))
THINK_PROBES = ("think-stream", "think-trivial", "think-usage")
BEHAVIOUR_PROMPTS = ("continue-harness", "continue-night", "exact-square", "exact-sort")
BANDS = {"tokenizer": 0.02, "special": 0.5, "thinking": 0.5, "behaviour": 0.08}


def make_families(
    *,
    slope: float = 1.0,
    literal: float = 1.0,
    stripped: float = 1.0,
    escaping: bool = False,
    reasoning_field: str | None = "reasoning_content",
    before: bool = True,
    tag: bool = False,
    presence: Sequence[bool] = (True, True, True),
    detail_keys: Sequence[str] = ("reasoning_tokens",),
    behaviour_text: str = "依据条件逐步核对，最终答案是 256。",
    self_similarity: float = 1.0,
    prompts: Sequence[str] = BEHAVIOUR_PROMPTS,
) -> dict[str, Any]:
    return {
        "tokenizer": {
            "units": {
                unit: {"slope": slope, "intercept": 0.0, "tokens": {}}
                for unit in ("cjk-char", "cjk-word", "latin", "code", "emoji", "digits")
            }
        },
        "special": {
            "tokens": {
                literal_text: {
                    "literal_cost": literal,
                    "stripped_cost": stripped,
                    "stripped": stripped_text,
                    "escaping": escaping,
                }
                for literal_text, stripped_text in CONTROL_PAIRS
            }
        },
        "thinking": {
            "signature": {
                "reasoning_field": reasoning_field,
                "reasoning_before_content": before,
                "tag_embedded": tag,
                "presence": dict(zip(THINK_PROBES, presence)),
                "reasoning_observed": any(presence) or tag,
                "usage_detail_keys": list(detail_keys),
                "usage_present": True,
                "final_usage_empty_choices": True,
            }
        },
        "behaviour": {
            "prompts": {
                prompt: {"samples": [behaviour_text, behaviour_text], "self_similarity": self_similarity}
                for prompt in prompts
            }
        },
    }


def make_profile(families: dict[str, Any] | None = None) -> Profile:
    return Profile(
        model_id="deepseek-flash",
        requested_model="deepseek-flash",
        vendor="deepseek",
        id_source="server",
        thinking_optin={},
        control_tokens=tuple(
            {"literal": literal, "stripped": stripped, "cost": 1.0}
            for literal, stripped in CONTROL_PAIRS
        ),
        families=families if families is not None else make_families(),
        noise_floor=dict(BANDS),
        captured_at="2026-01-01T00:00:00+00:00",
        digest="sha256:testdigest",
        path="profiles/deepseek.json",
    )


def make_target(families: dict[str, Any] | None = None) -> Fingerprint:
    return Fingerprint(
        model_id="deepseek-flash",
        vendor="deepseek",
        id_source="claim",
        families=families if families is not None else make_families(),
        captured_at="2026-01-02T00:00:00+00:00",
    )


def card_for(
    target: Fingerprint, *, claim: str = "deepseek-flash", profile: Profile | None = None
):
    return compare(
        profile or make_profile(),
        target,
        claim=claim,
        endpoint_host="relay.example.test:443",
        tool_version="0.1.0",
    )


def status_of(card, family: str) -> str:
    return next(row.status for row in card.families if row.family == family)


def test_identical_fingerprints_match() -> None:
    card = card_for(make_target())
    assert card.verdict == "match"
    assert card.verdict_label == "一致"
    assert card.exit_code == 0
    assert {row.status for row in card.families} == {"within"}


def test_single_far_family_is_mismatch_and_names_the_family() -> None:
    card = card_for(make_target(make_families(slope=3.0)))
    assert card.verdict == "mismatch"
    assert card.exit_code == 1
    assert status_of(card, "tokenizer") == "far"
    assert "分词" in render_card(card)


def test_behaviour_missing_caps_the_verdict_at_offset() -> None:
    card = card_for(make_target(make_families(prompts=())))
    assert status_of(card, "behaviour") == "unmeasured"
    assert card.verdict == "offset"
    assert card.exit_code == 2
    assert BEHAVIOUR_CAP in card.caveats
    assert BEHAVIOUR_CAP in card.blind_spots
    assert "行为族未测" in render_card(card)


def test_two_unclear_families_are_offset() -> None:
    card = card_for(make_target(make_families(slope=1.05, literal=2.5)))
    assert status_of(card, "tokenizer") == "unclear"
    assert status_of(card, "special") == "unclear"
    assert card.verdict == "offset"


def test_one_unclear_family_keeps_match_with_a_caveat() -> None:
    card = card_for(make_target(make_families(slope=1.05)))
    assert status_of(card, "tokenizer") == "unclear"
    assert card.verdict == "match"
    assert any("2×–4×" in caveat for caveat in card.caveats)


def test_empty_behaviour_text_is_unmeasured_not_identical() -> None:
    card = card_for(make_target(make_families(behaviour_text="")))
    assert status_of(card, "behaviour") == "unmeasured"
    assert card.verdict == "offset"
    assert BEHAVIOUR_CAP in card.caveats


def test_thinking_presence_mismatch_is_far() -> None:
    card = card_for(make_target(make_families(presence=(False, False, False))))
    assert status_of(card, "thinking") == "far"
    assert card.verdict == "mismatch"


def test_empty_thinking_families_are_unmeasured_not_identical() -> None:
    # Nothing reasoned on either side in this request shape.  Equal empty fields
    # are not agreement, so the family falls back and the card says 未测.
    empty = make_families(
        presence=(False, False, False),
        reasoning_field=None,
        before=None,
        detail_keys=(),
    )
    card = card_for(make_target(empty), profile=make_profile(empty))
    assert status_of(card, "thinking") == "unmeasured"
    assert card.verdict == "match"  # the other three families carry the verdict
    text = render_card(card)
    assert "所有形状字段相同" not in text
    assert "三族带内（思考形状 未测）" in text


def test_match_justification_lists_only_measured_families() -> None:
    families = make_families()
    families["special"]["tokens"] = {}
    card = card_for(make_target(families), profile=make_profile(families))
    assert status_of(card, "special") == "unmeasured"
    assert card.verdict == "match"
    reason = next(line for line in render_card(card).splitlines() if line.startswith("判据"))
    assert reason == "判据  三族带内（特殊 token 未测），且行为族落在自相似下限内"


def test_escaping_control_token_cannot_produce_far_evidence() -> None:
    card = card_for(make_target(make_families(literal=7.0, escaping=True)))
    row = next(row for row in card.families if row.family == "special")
    assert row.ratio is not None and row.ratio > 4.0
    assert row.status == "unclear"
    assert "不可归因" in row.note
    assert card.verdict == "match"


def test_mapping_warning_makes_behaviour_the_only_driver() -> None:
    card = card_for(make_target(make_families(slope=3.0)), claim="deepseek-v4-flash")
    assert card.mapping_warning is True
    assert card.driving_families == ("behaviour",)
    assert card.verdict == "match"
    assert any("映射警告" in caveat for caveat in card.caveats)


def test_mapping_warning_still_fails_on_behaviour() -> None:
    card = card_for(
        make_target(make_families(behaviour_text="嗯，大概就是这样。")),
        claim="deepseek-v4-flash",
    )
    assert card.verdict == "mismatch"
    assert card.driving_families == ("behaviour",)


def test_insufficient_measurable_families_are_inconclusive() -> None:
    empty = {"tokenizer": {}, "special": {}, "thinking": {}, "behaviour": {}}
    card = card_for(make_target(empty))
    assert card.verdict == "inconclusive"
    assert card.exit_code == 2


def test_card_prints_thresholds_and_json_matches() -> None:
    assert MIN_BANDS["tokenizer"] == 0.02
    card = card_for(make_target(make_families(slope=3.0)))
    text = render_card(card)
    assert "阈值（声明常量，不学习）" in text
    assert "4.0×" in text
    assert "盲区" in text
    assert card.thresholds["far_ratio"] == 4.0
    assert card.thresholds["unclear_ratio"] == 2.0

    payload = json.loads(render_json(card))
    assert payload["schema"] == "whosemodel.card/v1"
    assert payload["verdict"] == "mismatch"
    assert len(payload["families"]) == 4
    assert payload["thresholds"]["bands"]["behaviour"] == 0.08
    assert payload["profile"]["digest"] == "sha256:testdigest"


def test_rows_use_the_profile_noise_floor_when_it_is_wider() -> None:
    profile = Profile(
        model_id="deepseek-flash",
        requested_model="deepseek-flash",
        vendor="deepseek",
        id_source="server",
        thinking_optin={},
        control_tokens=(),
        families=make_families(),
        noise_floor={**BANDS, "tokenizer": 1.0},
        captured_at="2026-01-01T00:00:00+00:00",
    )
    rows = family_rows(profile, make_target(make_families(slope=3.0)))
    tokenizer = next(row for row in rows if row.family == "tokenizer")
    assert tokenizer.band == 1.0
    assert tokenizer.status == "unclear"  # error 2.0 / band 1.0
