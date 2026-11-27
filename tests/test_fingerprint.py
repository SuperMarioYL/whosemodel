"""Fingerprint analysis and profile handling."""

from __future__ import annotations

import json

import pytest

from whosemodel.battery import Measurement
from whosemodel.fingerprint import (
    Fingerprint,
    ProfileError,
    analyze,
    build_profile,
    derive_control_tokens,
    load_profile,
    save_profile,
)



def measurement(
    probe: str,
    family: str,
    n: int,
    *,
    prompt_tokens: int | None = None,
    variant: str = "",
    text: str = "",
    reasoning: str = "",
    reasoning_field: str | None = None,
    reasoning_before_content: bool | None = None,
    detail_keys: tuple[str, ...] = (),
    empty_choices: bool | None = None,
) -> Measurement:
    return Measurement(
        probe=probe,
        family=family,
        n=n,
        variant=variant,
        prompt_tokens=prompt_tokens,
        completion_tokens=None,
        text=text,
        reasoning=reasoning,
        reasoning_field=reasoning_field,
        reasoning_before_content=reasoning_before_content,
        usage_detail_keys=detail_keys,
        usage_chunk_empty_choices=empty_choices,
    )


def tokenizer_measurements(slope: float) -> list[Measurement]:
    return [
        measurement("tok-cjk-char", "tokenizer", n, prompt_tokens=round(7 + slope * n))
        for n in (4, 16, 64)
    ]


def special_measurements(
    literal_cost: float, stripped_cost: float, *, probe: str = "special-eot"
) -> list[Measurement]:
    return [
        measurement(probe, "special", n, variant="literal", prompt_tokens=round(9 + literal_cost * n))
        for n in (4, 12)
    ] + [
        measurement(probe, "special", n, variant="stripped", prompt_tokens=round(9 + stripped_cost * n))
        for n in (4, 12)
    ]


def thinking_measurements(*, tag: bool = False) -> list[Measurement]:
    text = "<think>先想一下</think>4" if tag else "4"
    return [
        measurement(
            "think-stream",
            "thinking",
            1,
            text=text,
            reasoning="" if tag else "先算 2+2。",
            reasoning_field=None if tag else "reasoning_content",
            reasoning_before_content=None if tag else True,
            detail_keys=() if tag else ("reasoning_tokens",),
            empty_choices=True,
        ),
        measurement("think-trivial", "thinking", 1, text="4", empty_choices=True),
        measurement(
            "think-usage",
            "thinking",
            1,
            text="4",
            reasoning="" if tag else "先算 2+2。",
            reasoning_field=None if tag else "reasoning_content",
            detail_keys=() if tag else ("reasoning_tokens",),
        ),
    ]


def behaviour_measurements(text: str = "一样的答案") -> list[Measurement]:
    return [
        measurement("behaviour-continue-harness", "behaviour", sample, text=text)
        for sample in (0, 1)
    ]


def test_tokenizer_slope_comes_from_server_usage() -> None:
    fingerprint = analyze(
        tokenizer_measurements(2.5),
        model_id="deepseek-flash",
        vendor="deepseek",
        id_source="server",
    )
    unit = fingerprint.families["tokenizer"]["units"]["cjk-char"]
    assert unit["slope"] == pytest.approx(2.5)
    assert unit["tokens"] == {"4": 17, "16": 47, "64": 167}


def test_missing_usage_leaves_unit_unmeasured() -> None:
    measurements = [
        measurement("tok-cjk-char", "tokenizer", n, prompt_tokens=None) for n in (4, 16, 64)
    ]
    fingerprint = analyze(
        measurements, model_id="m", vendor="deepseek", id_source="user"
    )
    assert fingerprint.families["tokenizer"]["units"] == {}


def test_special_marginal_cost_and_escaping_branch() -> None:
    normal = analyze(
        special_measurements(1.0, 1.0),
        model_id="m",
        vendor="deepseek",
        id_source="server",
    )
    token = normal.families["special"]["tokens"]["<|EOT|>"]
    assert token["literal_cost"] == pytest.approx(1.0)
    assert token["stripped"] == "EOT"
    assert token["escaping"] is False

    split = analyze(
        special_measurements(7.0, 1.0),
        model_id="m",
        vendor="deepseek",
        id_source="server",
    )
    assert split.families["special"]["tokens"]["<|EOT|>"]["escaping"] is True


def test_thinking_signature_records_reasoning_shape() -> None:
    native = analyze(
        thinking_measurements(), model_id="m", vendor="deepseek", id_source="server"
    )
    signature = native.families["thinking"]["signature"]
    assert signature["reasoning_field"] == "reasoning_content"
    assert signature["reasoning_before_content"] is True
    assert signature["tag_embedded"] is False
    assert signature["reasoning_observed"] is True
    assert signature["usage_detail_keys"] == ["reasoning_tokens"]
    assert signature["presence"] == {
        "think-stream": True,
        "think-trivial": False,
        "think-usage": True,
    }

    tagged = analyze(
        thinking_measurements(tag=True), model_id="m", vendor="deepseek", id_source="server"
    )
    assert tagged.families["thinking"]["signature"]["tag_embedded"] is True
    assert tagged.families["thinking"]["signature"]["reasoning_observed"] is True
    assert tagged.families["thinking"]["signature"]["reasoning_field"] is None


def test_thinking_family_without_reasoning_is_not_observed() -> None:
    measurements = [
        measurement(probe, "thinking", 1, text="4", empty_choices=True)
        for probe in ("think-stream", "think-trivial", "think-usage")
    ]
    fingerprint = analyze(
        measurements, model_id="m", vendor="deepseek", id_source="server"
    )
    signature = fingerprint.families["thinking"]["signature"]
    assert signature["presence"] == {
        "think-stream": False,
        "think-trivial": False,
        "think-usage": False,
    }
    assert signature["reasoning_observed"] is False


def test_behaviour_self_similarity_is_recorded() -> None:
    fingerprint = analyze(
        behaviour_measurements("固定答案"),
        model_id="m",
        vendor="deepseek",
        id_source="server",
    )
    prompt = fingerprint.families["behaviour"]["prompts"]["continue-harness"]
    assert prompt["samples"] == ["固定答案", "固定答案"]
    assert prompt["self_similarity"] == pytest.approx(1.0)


def _run_a() -> Fingerprint:
    measurements = (
        tokenizer_measurements(1.0)
        + special_measurements(1.0, 1.0)
        + special_measurements(1.0, 1.0, probe="special-user")
        + special_measurements(1.0, 1.0, probe="special-think")
        + thinking_measurements()
        + behaviour_measurements()
    )
    return analyze(measurements, model_id="deepseek-flash", vendor="deepseek", id_source="server")


def test_control_tokens_are_derived_from_both_official_runs() -> None:
    run_a = _run_a()
    run_b = _run_a()
    # A literal that splits into characters is not a vocabulary member.
    run_b.families["special"]["tokens"]["<think>"]["literal_cost"] = 4.0
    controls = derive_control_tokens(run_a, run_b)
    assert [item["literal"] for item in controls] == ["<|EOT|>", "<｜User｜>"]
    assert controls[0]["stripped"] == "EOT"


def test_profile_roundtrip_creates_parent_and_keeps_noise_floor(tmp_path) -> None:
    run_a = _run_a()
    run_b = _run_a()
    bands = {"tokenizer": 0.02, "special": 0.5, "thinking": 0.5, "behaviour": 0.08}
    profile = build_profile(
        run_a=run_a,
        run_b=run_b,
        noise_floor=bands,
        requested_model="deepseek-flash",
        thinking_optin={},
    )
    path = tmp_path / "nested" / "profiles" / "deepseek.json"
    save_profile(path, profile)
    assert path.exists()

    loaded = load_profile(path)
    assert loaded.model_id == "deepseek-flash"
    assert loaded.id_source == "server"
    assert loaded.digest.startswith("sha256:")
    assert loaded.noise_floor == bands
    assert loaded.families == profile.families

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["battery_version"] == profile.battery_version
    assert document["control_tokens"]


def test_profile_from_another_battery_version_is_refused(tmp_path) -> None:
    run_a = _run_a()
    profile = build_profile(
        run_a=run_a,
        run_b=run_a,
        noise_floor={"tokenizer": 0.02},
        requested_model="deepseek-flash",
        thinking_optin={},
    )
    document = profile.to_dict()
    document["battery_version"] = "m0-old"
    path = tmp_path / "old.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ProfileError, match="电池"):
        load_profile(path)
