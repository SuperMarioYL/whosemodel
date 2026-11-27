"""The probe battery: sixteen specifications across four families.

The battery is the owned asset of this tool.  It builds request payloads and
records raw measurements; it never decides a verdict.  Two details matter:

* the thinking family sends each vendor's own opt-in instead of assuming that a
  reasoning field appears on its own;
* the special family tests the control-token set stored in the profile, which
  ``calibrate`` derives from the official endpoint's own tokenizer.  Only the
  calibration candidate pool lives here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from .transport import Completion, Transport

BATTERY_VERSION = "2026.11"

FAMILIES = ("tokenizer", "special", "thinking", "behaviour")

# Two runs of the same endpoint must land inside this many tokens of each other
# for a control literal to count as a single vocabulary entry.
CONTROL_MEMBER_TOLERANCE = 1.05


# -- vendor table ---------------------------------------------------------


@dataclass(frozen=True)
class Vendor:
    key: str
    label: str
    models_endpoint: bool
    thinking_optin: Mapping[str, Any]
    thinking_note: str


VENDORS: dict[str, Vendor] = {
    "deepseek": Vendor(
        key="deepseek",
        label="DeepSeek",
        models_endpoint=True,
        thinking_optin={},
        thinking_note="思考由模型 id 决定，v0.1 不注入额外开关",
    ),
    "kimi": Vendor(
        key="kimi",
        label="Kimi",
        models_endpoint=True,
        thinking_optin={},
        thinking_note="K3 常开推理，v0.1 不注入额外开关",
    ),
    "qwen": Vendor(
        key="qwen",
        label="Qwen / DashScope",
        models_endpoint=False,
        thinking_optin={"enable_thinking": True},
        thinking_note="enable_thinking=true（SDK 的 extra_body 在 HTTP 上就是顶层字段）",
    ),
    "glm": Vendor(
        key="glm",
        label="GLM / 智谱",
        models_endpoint=False,
        # GLM-5.3 cannot switch thinking off: the request can only enable it and
        # set its intensity through reasoning_effort.  "high" is pinned so the
        # shape probe compares like with like; the chosen value is stored in the
        # profile's thinking_optin.
        thinking_optin={
            "thinking": {"type": "enabled"},
            "reasoning_effort": "high",
        },
        thinking_note="thinking.type=enabled，强度 reasoning_effort=high（GLM-5.3 不能关闭思考）",
    ),
    "unknown": Vendor(
        key="unknown",
        label="未识别厂商",
        models_endpoint=False,
        thinking_optin={},
        thinking_note="声明 id 未匹配已知厂商，不注入开关，思考族按实际返回记录",
    ),
}


def detect_vendor(model_id: str) -> str:
    name = model_id.strip().lower()
    if name.startswith("deepseek"):
        return "deepseek"
    if name.startswith(("kimi", "moonshot")):
        return "kimi"
    if name.startswith(("qwen", "qwq")):
        return "qwen"
    if name.startswith(("glm", "chatglm")):
        return "glm"
    return "unknown"


def vendor(key: str) -> Vendor:
    return VENDORS.get(key, VENDORS["unknown"])


# -- probe specification --------------------------------------------------


@dataclass(frozen=True)
class ProbeSpec:
    id: str
    family: str
    build: Callable[[int, str], list[dict[str, str]]]
    n_values: tuple[int, ...] = (1,)
    variants: tuple[str, ...] = ("",)
    max_tokens: int = 1
    stream: bool = False
    temperature: float | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)
    reads: tuple[str, ...] = ()


@dataclass(frozen=True)
class Measurement:
    probe: str
    family: str
    n: int
    variant: str
    prompt_tokens: int | None
    completion_tokens: int | None
    text: str
    reasoning: str
    reasoning_field: str | None
    reasoning_before_content: bool | None
    usage_detail_keys: tuple[str, ...]
    usage_chunk_empty_choices: bool | None


@dataclass(frozen=True)
class TokenizerUnit:
    id: str
    repeat: str
    label: str


@dataclass(frozen=True)
class ControlCandidate:
    literal: str
    stripped: str


@dataclass(frozen=True)
class BehaviourPrompt:
    id: str
    prompt: str
    label: str


TOKENIZER_UNITS: tuple[TokenizerUnit, ...] = (
    TokenizerUnit("cjk-char", "的", "CJK 单字"),
    TokenizerUnit("cjk-word", "身份核对", "CJK 词"),
    TokenizerUnit("latin", "fingerprint", "拉丁词"),
    TokenizerUnit("code", "def check(x): return x + 1\n", "代码行"),
    TokenizerUnit("emoji", "🧭", "emoji"),
    TokenizerUnit("digits", "1234567890", "数字串"),
)
TOKENIZER_N = (4, 16, 64)

# Candidate control literals. Which of them become real probes is decided by
# calibrate: only literals that cost one token per occurrence on the official
# endpoint enter the profile, because vocabulary membership is per model
# version (``<think>`` is one token in one vocab and three in another).
CANDIDATE_CONTROL_LITERALS: tuple[ControlCandidate, ...] = (
    ControlCandidate("<｜User｜>", "User"),
    ControlCandidate("<|EOT|>", "EOT"),
    ControlCandidate("<think>", "think"),
)
SPECIAL_N = (4, 12)

# Probe id -> candidate, so analysis can recover the literal and its stripped
# form without re-reading the request payload. Only calibration candidates
# appear here.
CONTROL_CANDIDATE_BY_PROBE: dict[str, ControlCandidate] = {
    f"special-{candidate.stripped.lower()}": candidate
    for candidate in CANDIDATE_CONTROL_LITERALS
}

THINK_PROMPTS: tuple[BehaviourPrompt, ...] = (
    BehaviourPrompt(
        "think-stream",
        "先在心里推理再给出结论：一个水池有甲乙两个进水管，甲管单独 6 小时注满，"
        "乙管单独 4 小时注满。两管同时开，几小时注满？",
        "思考形状 - 流式",
    ),
    BehaviourPrompt(
        "think-trivial",
        "只回答一个词：2+2 等于几？",
        "思考形状 - 简单问题",
    ),
    BehaviourPrompt(
        "think-usage",
        "先逐步推理，再给出最终答案：17 的平方减去 33 是多少？",
        "思考形状 - usage 明细",
    ),
)

THINK_MAX_TOKENS = {"think-stream": 256, "think-trivial": 64, "think-usage": 192}
THINK_STREAMED = {"think-stream", "think-trivial"}

BEHAVIOUR_PROMPTS: tuple[BehaviourPrompt, ...] = (
    BehaviourPrompt(
        "continue-harness",
        "直接续写两句，不要解释，不要加标题：\n\n"
        "把免费端点接进 Deepseek Harness 之后，最容易忽略的一件事是",
        "续写 - harness",
    ),
    BehaviourPrompt(
        "continue-night",
        "直接续写两句，不要解释：\n\n"
        "凌晨两点，日志里只有一行 200，他盯着那张账单，终于意识到",
        "续写 - 账单",
    ),
    BehaviourPrompt(
        "exact-square",
        "只输出最终数字，不要写推理过程，不要加标点：17 的平方减去 33 等于多少？",
        "精确答案 - 算术",
    ),
    BehaviourPrompt(
        "exact-sort",
        "只输出从大到小排序后的数字，用单个空格分隔，不要解释：8 3 21 13 5",
        "精确答案 - 排序",
    ),
)
BEHAVIOUR_SAMPLES = (0, 1)


def _messages(content: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": content}]


def _special_payload(token: ControlCandidate, n: int, variant: str) -> str:
    """Repeat a control literal, or its stripped text, ``n`` times.

    Literal repetitions are adjacent because a dedicated vocabulary entry is a
    single token; stripped words are space separated so that each occurrence is
    a standalone word rather than one long ASCII run.
    """
    if variant == "literal":
        return token.literal * n
    return " ".join([token.stripped] * n)


def build_probes(
    vendor_key: str,
    control_tokens: Iterable[Mapping[str, str]] | None = None,
) -> list[ProbeSpec]:
    """Return the sixteen probes for one battery run.

    ``control_tokens`` comes from a calibrated profile (entries with
    ``literal``/``stripped``); ``calibrate`` passes nothing and probes the
    candidate pool instead.
    """
    profile_vendor = vendor(vendor_key)
    specs: list[ProbeSpec] = []

    for unit in TOKENIZER_UNITS:
        specs.append(
            ProbeSpec(
                id=f"tok-{unit.id}",
                family="tokenizer",
                build=lambda n, _variant, repeat=unit.repeat: _messages(repeat * n),
                n_values=TOKENIZER_N,
                reads=("prompt_tokens",),
            )
        )

    if control_tokens is None:
        tokens = list(CANDIDATE_CONTROL_LITERALS)
    else:
        tokens = [
            ControlCandidate(str(item["literal"]), str(item["stripped"]))
            for item in control_tokens
        ]
    for token in tokens:
        specs.append(
            ProbeSpec(
                id=f"special-{token.stripped.lower()}",
                family="special",
                build=lambda n, variant, token=token: _messages(
                    _special_payload(token, n, variant)
                ),
                n_values=SPECIAL_N,
                variants=("literal", "stripped"),
                reads=("prompt_tokens",),
            )
        )

    optin = dict(profile_vendor.thinking_optin)
    for prompt in THINK_PROMPTS:
        specs.append(
            ProbeSpec(
                id=prompt.id,
                family="thinking",
                build=lambda _n, _variant, prompt=prompt: _messages(prompt.prompt),
                max_tokens=THINK_MAX_TOKENS[prompt.id],
                stream=prompt.id in THINK_STREAMED,
                temperature=0.0,
                extra=optin,
                reads=("stream_shape", "usage"),
            )
        )

    for prompt in BEHAVIOUR_PROMPTS:
        specs.append(
            ProbeSpec(
                id=f"behaviour-{prompt.id}",
                family="behaviour",
                build=lambda _n, _variant, prompt=prompt: _messages(prompt.prompt),
                n_values=BEHAVIOUR_SAMPLES,
                max_tokens=96,
                temperature=0.0,
                reads=("text",),
            )
        )

    return specs


def run_battery(
    transport: Transport,
    model: str,
    probes: Sequence[ProbeSpec],
    *,
    progress: Callable[[int, int], None] | None = None,
) -> list[Measurement]:
    total = sum(len(spec.n_values) * len(spec.variants) for spec in probes)
    done = 0
    measurements: list[Measurement] = []
    for spec in probes:
        for n in spec.n_values:
            for variant in spec.variants:
                completion = transport.chat(
                    spec.build(n, variant),
                    model=model,
                    max_tokens=spec.max_tokens,
                    stream=spec.stream,
                    temperature=spec.temperature,
                    extra=spec.extra,
                )
                measurements.append(_measurement(spec, n, variant, completion))
                done += 1
                if progress is not None:
                    progress(done, total)
    return measurements


def _measurement(
    spec: ProbeSpec, n: int, variant: str, completion: Completion
) -> Measurement:
    return Measurement(
        probe=spec.id,
        family=spec.family,
        n=n,
        variant=variant,
        prompt_tokens=completion.usage.prompt_tokens,
        completion_tokens=completion.usage.completion_tokens,
        text=completion.text,
        reasoning=completion.reasoning,
        reasoning_field=completion.reasoning_field,
        reasoning_before_content=completion.reasoning_before_content,
        usage_detail_keys=completion.usage.detail_keys,
        usage_chunk_empty_choices=completion.usage_chunk_empty_choices,
    )
