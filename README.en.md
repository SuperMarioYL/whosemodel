**English** | [简体中文](./README.md)

<p align="center">
  <a href="https://github.com/SuperMarioYL/whosemodel">
    <img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=24&duration=2600&pause=900&color=6C5CE7&center=true&vCenter=true&width=780&lines=WhoseModel;HTTP%20200%20proves%20someone%20answers;Four%20probe%20families%20show%20which%20ones%20disagree" alt="WhoseModel: four probe families, one identity card">
  </a>
</p>

<h1 align="center">WhoseModel</h1>

<p align="center">
  After you wire a free <b>DeepSeek V4.1 Flash</b> or <b>Kimi K3</b> endpoint into <b>Deepseek Harness</b> or Claude Code,
  HTTP 200 only proves that something answered. It says nothing about which model answered.<br>
  WhoseModel probes tokenizer slope, control-token marginal cost, thinking/stream shape and fixed behaviour,
  compares your relay endpoint with a profile calibrated on the official one, and prints an identity card
  with the thresholds it used and the blind spots it cannot close.
</p>

<p align="center">
  <a href="https://github.com/SuperMarioYL/whosemodel/actions/workflows/ci.yml"><img src="https://github.com/SuperMarioYL/whosemodel/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/runtime%20deps-httpx%20only-2F9E44" alt="runtime dependency: httpx only">
  <img src="https://img.shields.io/badge/battery-16%20probes%20%C2%B7%204%20families-6C5CE7" alt="16 probes, four families">
  <img src="https://img.shields.io/badge/license-MIT-3DA639" alt="MIT">
</p>

## <img src="https://api.iconify.design/tabler:alert-triangle.svg?color=%236C5CE7" width="20" height="20" alt=""> Why this exists

Free and relay CN-model endpoints reach a harness as a base_url and a key. The gateway routes and enforces quota, the harness writes the config, and the only evidence the client ever sees is one 200. If the other side quietly serves a smaller model from the same family, or downgrades a tier by time of day, the tokens still read fluently — until quality sags, the bill moves, or a fixed question starts drifting.

WhoseModel turns identity into a check you run when you wire the endpoint: calibrate once on the official endpoint, then run the same probe battery against a relay that claims the same model id. It never says "fake". It says which families disagree with the reference, what the thresholds were, and what it could not measure.

Typical use: you run several "free DeepSeek / Kimi K3" endpoints behind Deepseek Harness, cc-switch or Claude Code and want to know whether one of them is actually what it advertises; or you are about to put a cheaper relay in front of a team and want a reviewable record first.

## <img src="https://api.iconify.design/tabler:download.svg?color=%236C5CE7" width="20" height="20" alt=""> Install

Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/SuperMarioYL/whosemodel.git
cd whosemodel
uv sync
```

Once published on PyPI you can skip the clone: `uvx whosemodel --help`. The only runtime dependency is `httpx`; no tokenizer files are downloaded or vendored.

## <img src="https://api.iconify.design/tabler:rocket.svg?color=%236C5CE7" width="20" height="20" alt=""> Ten-minute quickstart (fully offline)

`fixtures/mock_relay.py` ships with the repo. Both personas serve the same `/v1/models` list: `official` behaves like the vendor endpoint, `swapped` behaves like an endpoint that advertises the same id but serves a smaller model. These four commands never touch the network.

```bash
# 1. official persona
python3 fixtures/mock_relay.py --persona official --port 8787 --quiet &

# 2. calibrate a reference profile (two battery runs, to measure the noise band)
uv run whosemodel calibrate \
  --base-url http://127.0.0.1:8787/v1 --key mock --model deepseek-flash \
  -o profiles/deepseek-mock.json

# 3. start an endpoint claiming the same id
python3 fixtures/mock_relay.py --persona swapped --port 8788 --quiet &

# 4. check it
uv run whosemodel check \
  --base-url http://127.0.0.1:8788/v1 --key mock --model deepseek-flash \
  --profile profiles/deepseek-mock.json
```

`calibrate` creates the `profiles/` parent if it is missing, and writes that one file only: no config directory, no login state, no cache. `--quiet` merely silences the mock's per-request log.

Against real endpoints only `--base-url` and `--key` change. Official calibration:

```bash
uv run whosemodel calibrate --base-url https://api.deepseek.com --key "$KEY" \
  --model deepseek-flash -o profiles/deepseek.json
```

Checking a relay:

```bash
uv run whosemodel check --base-url https://relay.example.com/v1 --key "$K" \
  --model deepseek-v4-flash --profile profiles/deepseek.json
```

In the second command `deepseek-v4-flash` differs from the profile's `deepseek-flash`, so the card prints a mapping warning and the verdict rests on the behaviour family alone. That is the intended reading when the claim is a legacy alias or a different id.

## <img src="https://api.iconify.design/tabler:terminal-2.svg?color=%236C5CE7" width="20" height="20" alt=""> What a card looks like

![Offline demo: 不符 against the mock relay, then 一致 against the official persona](assets/demo.gif)

The gif above is a recording of the same offline commands (the script is `assets/demo.tape`; re-record it with `vhs assets/demo.tape`). Both endpoints are `fixtures/mock_relay.py` personas — no vendor API is called, and the model, tokenizer and answers are synthetic. The gif and the transcript below come from two separate runs, so their profile digest and timestamps differ.

Recorded on 2026-11-27 against the bundled mock; `docs/demo.txt` holds the full transcript. The endpoints, model and answers are synthetic — this is not a measurement of any vendor. The card is printed in Chinese in v0.1, so the recorded output below is verbatim.

```text
$ uv run whosemodel check --base-url http://127.0.0.1:8788/v1 --key mock \
    --model deepseek-flash --profile profiles/deepseek-mock.json

WhoseModel 0.1.0 · 身份卡
时间        2026-11-27T21:51:50+00:00
端点        127.0.0.1:8788
声明        deepseek-flash
档案        profiles/deepseek-mock.json · deepseek-flash · sha256:0bdac59363fa543e
电池        2026.11
────────────────────────────────────────────────────────────────────
族            噪声带     比值  状态
分词           0.020   150.0×  超阈
特殊 token     0.500     6.0×  超阈
思考形状       0.500    14.0×  超阈
行为相似       0.080    12.5×  超阈
────────────────────────────────────────────────────────────────────
判定  不符
判据  4 族超过 4× 噪声带：分词、特殊 token、思考形状、行为相似

证据
  分词        斜率最大相对误差 3.000（digits：参考 2.500，目标 10.000）
  特殊 token  边际成本最大差 3.00 token（<|EOT|> 字面量 1.00→4.00，去分隔符 2.00→3.00）
  思考形状    结构差 7 项（推理字段、推理与内容的先后、tag 内嵌推理、推理有无（think-stream）、
              推理有无（think-trivial）、推理有无（think-usage）、usage 明细键）
  行为相似    最低相似度 0.00（exact-sort，参考自相似 1.00）

阈值（声明常量，不学习）
  不符 ≥ 4.0× 噪声带 · 不清 2.0×–4.0× · 两族不清 → 偏移
  噪声带  分词 0.020 · 特殊 token 0.500 · 思考形状 0.500 · 行为相似 0.080（取校准实测与声明下限的较大者）
  规则  一致要求四族都在噪声带内且行为族可测；任一族超过 4× 噪声带即不符；2×–4× 记不清，
        两族不清记偏移；行为族缺失时封顶偏移；声明 id 与档案 id 不同时只由行为族承载判定。

盲区
  - usage 由服务端自报，可以被伪造；卡片是证据，不是证明。
  - 思考形状与控制 token 边际成本按厂商和模型版本而变，这两族对结构敏感，不是绝对值判定。
  - 中转端点可以只在探测时返回真模型；卡片只对本次采集时间有效。
```

Against the `official` persona the same command lands every family at 0.0×, prints `一致`, and exits 0:

```text
族            噪声带     比值  状态
分词           0.020     0.0×  带内
特殊 token     0.500     0.0×  带内
思考形状       0.500     0.0×  带内
行为相似       0.080     0.0×  带内
判定  一致
```

> The `思考形状` evidence line is wrapped in this README to fit the page width; `docs/demo.txt` keeps the raw terminal output.

## <img src="https://api.iconify.design/tabler:binary-tree.svg?color=%236C5CE7" width="20" height="20" alt=""> How the verdict is built

One `check` runs 16 probe specifications across four independent families; with three control tokens in the profile that is 41 requests (18 tokenizer, 12 special, 3 thinking, 8 behaviour):

| Family | What it measures | What it reads | Why it cannot stand alone |
| --- | --- | --- | --- |
| tokenizer | Token slope over six repeat units (CJK char, CJK word, Latin word, code line, emoji, digits) at n = 4 / 16 / 64 | non-streaming `usage.prompt_tokens` | a distilled model on the same tokenizer passes |
| special | Marginal cost per repetition of a control literal (`<｜User｜>`, `<|EOT|>`, `<think>`), against the same characters with delimiters stripped | `usage.prompt_tokens` | cost is per vendor and per model version; server escaping mimics a character split and must be flagged separately |
| thinking | Reasoning field name, order relative to content, `<think>` embedded in content, `usage` detail keys | streaming chunks and the final usage chunk | only comparable when the request actually switched thinking on; an empty family means "no reasoning in this request shape" |
| behaviour | Four fixed prompts, two temperature-0 samples each, compared text-to-text with the profile | generated text | sampling noise, so the endpoint's own two samples set the self-similarity floor first |

A few deliberate choices:

- **Control tokens are not hard-coded.** `calibrate` measures the marginal cost of each candidate literal on the official endpoint and stores only those that cost about one token in both runs; `check` then probes exactly those. `<think>` is one token in some vocabularies and three in others, so a hard-coded list would be wrong on both at once.
- **The thinking opt-in is per vendor.** Qwen/DashScope gets `enable_thinking=true`; GLM gets `thinking.type=enabled` plus `reasoning_effort=high` to pin the intensity, because GLM-5.3 cannot switch thinking off; Kimi K3 is always on, and DeepSeek follows the model id — no extra field is injected elsewhere. An empty thinking family reads as "no reasoning in this request shape", never as "this endpoint cannot think".
- **The stream parser survives an empty `choices`.** Requests set `stream_options.include_usage=true`; the final usage chunk has `choices: []`, and the parser treats it as a usage chunk rather than corrupt data.
- **A new battery refuses old profiles.** Profiles carry `battery_version`; if the probe set changed, the old profile is rejected instead of being compared under stale thresholds.

### Verdict rules (printed on every card, never learned)

| Condition | Verdict |
| --- | --- |
| any family at ≥ 4× its noise band | 不符 (mismatch) |
| nothing past 4×, but two families between 2× and 4× | 偏移 (offset) |
| behaviour cannot be measured (refused or empty text) | capped at 偏移, with the blind spot printed |
| all four families inside their bands, and behaviour measured | 一致 (match) |
| claim id differs from the profile id | mapping warning: only the behaviour family drives the verdict |

The first two families are tokenizer-level: a smaller model distilled onto the same tokenizer passes both. So **一致 is impossible unless the behaviour family sits inside its noise band**; when behaviour is missing the verdict caps at 偏移 and the blind spot is printed under the verdict. The thresholds are declared constants in `compare.py` and printed on every card: 4× is a mismatch, 2×–4× is unclear, and the per-family floors are 0.020 / 0.5 token / 0.5 items / 0.080 similarity.

## <img src="https://api.iconify.design/tabler:route.svg?color=%236C5CE7" width="20" height="20" alt=""> Architecture

One process, six modules, one fixture server. No daemon, no database, no test network.

| Module | Responsibility |
| --- | --- |
| `cli.py` | `calibrate` / `check`; exit 0 match, 1 mismatch, 2 offset or inconclusive, 3 usage or endpoint error |
| `transport.py` | OpenAI-compatible `/models` and `/chat/completions`; SSE parsing including the usage chunk with empty `choices`; 30 s timeout, no retries |
| `battery.py` | 16 `ProbeSpec`s; per-vendor thinking opt-in; control tokens taken from the profile; `BATTERY_VERSION` |
| `fingerprint.py` | measurements to fingerprint (slopes, marginal costs, shape, behaviour self-similarity); profile load/save and version check |
| `compare.py` | `(profile, target) → family ratios → verdict`, pure, no IO |
| `report.py` | Chinese identity card, `--json`, calibration summary; always prints thresholds and blind spots |
| `fixtures/mock_relay.py` | stdlib `http.server`, two personas, fully offline |

```text
calibrate:  official endpoint ──battery ×2──> fingerprint A / B ──delta──> noise band ──> profile JSON
check:      relay endpoint    ──battery ×1──> fingerprint ──compare(profile, fingerprint)──> card ──> stdout / --json
```

A profile is one self-contained JSON document: `battery_version`, `model_id` and `id_source` (`server` means the id came from GET /models, `user` means the operator supplied it), `control_tokens`, the four family observations, `noise_floor`, and `captured_at`. The `sha256:` prefix on the card is the digest of that file's bytes, so a card can be tied to a profile.

Because `compare.py` is pure, a verdict change is a plain object diff — no need to replay network requests.

## <img src="https://api.iconify.design/tabler:settings.svg?color=%236C5CE7" width="20" height="20" alt=""> Usage

```text
whosemodel calibrate --base-url URL --key KEY --model ID -o PROFILE [--timeout 30]
whosemodel check     --base-url URL --key KEY --model ID --profile PROFILE [--json] [--timeout 30]
```

- `--base-url` accepts both `https://api.deepseek.com` and `.../v1`; the tool appends `/chat/completions` and `/models` itself.
- For DeepSeek and Kimi, `calibrate` reads `GET /models` first and stores the id the server returned. If the model is not in that list it exits with code 3 and prints the available ids. GLM and DashScope publish no list endpoint, so `--model` is the source of truth and the profile records `id_source: user`.
- `--json` prints the same card as `schema: whosemodel.card/v1`, including the four families, thresholds, blind spots and mapping warning — usable in CI.
- Exit codes: `0` match, `1` mismatch, `2` offset or inconclusive, `3` usage, profile or network error.
- The request count follows the probe table: 41 per `check` with three control tokens, and `calibrate` runs the battery twice. There are no retries: when an endpoint keeps failing you want the error, not another batch of quota spent quietly.

## <img src="https://api.iconify.design/tabler:info-circle.svg?color=%236C5CE7" width="20" height="20" alt=""> Limitations and unverified assumptions

The boundaries in v0.1 are deliberate:

- `usage` is server-reported and can be forged. A card is evidence, not proof.
- Thinking shape and control-token cost vary by vendor and model version; those two families are structure-sensitive, not absolute.
- A relay can serve the real model only while it is being probed. Each card is timestamped and tied to a profile digest.
- A distilled model on the same tokenizer passes the tokenizer and special families; only the behaviour family can carry a 一致 verdict.

This version has only run against the bundled mock. The five schema assumptions below come from vendor documentation and have not been verified one by one on live endpoints; treat them as open items when you calibrate for real:

1. `GET /models` works on DeepSeek / Kimi and returns `data[].id`; GLM / DashScope have no list endpoint.
2. Qwen's `enable_thinking` and GLM's `thinking.type` plus `reasoning_effort` are top-level fields in the raw HTTP body (the SDK's `extra_body` is that top level).
3. With `stream_options.include_usage=true`, the final usage chunk has `choices: []`.
4. The reasoning field is named `reasoning_content` and arrives before `content`; when that is not the case, the thinking family records the other shape instead of failing.
5. The three candidate control literals cost one token in the official vocabulary; candidates that do not are left out of the profile.

v0.1 also does no batch scanning and no harness integration: one endpoint, one check.

## <img src="https://api.iconify.design/tabler:circle-off.svg?color=%236C5CE7" width="20" height="20" alt=""> What it does not do

- It does not download or vendor tokenizers; it only reads server-reported `usage` and generated behaviour.
- It does not keep vendor blacklists, publish rankings or make fraud claims. Every card is bound to one endpoint, one timestamp and one threshold set.
- It does not switch or fail over endpoints on a verdict; that belongs to the gateway.
- It does not speak Anthropic-native or Gemini-native protocols, and has no tool-calling, image or audio probes.
- It does not verify context length, price, cache hits or rate-limit behaviour.
- It makes no signed or cryptographic claim. A fingerprint is evidence, not a contract.
- It ships no Windows installer; `uvx` / `pipx` only.
- It does not benchmark or score official models.

## <img src="https://api.iconify.design/tabler:map.svg?color=%236C5CE7" width="20" height="20" alt=""> Roadmap

v0.1 is usable today: one endpoint, four families, an identity card, an offline demo and tests. Two items are planned, not shipped:

- **Batch cards**: read an endpoints file, emit one card per endpoint and summarise them in a table that carries the thresholds and a false-positive note. This only becomes meaningful once real runs exist.
- **Harness panel**: render the latest card into cc-switch's provider panel and a dsh command, cached per endpoint with a capture timestamp so staleness is visible.

## <img src="https://api.iconify.design/tabler:test-pipe.svg?color=%236C5CE7" width="20" height="20" alt=""> Development

```bash
uv run pytest -q
```

Tests cover slope and marginal-cost arithmetic, profile version refusal, parsing of the usage chunk with `choices: []`, and the end-to-end path where the official persona matches and the swapped persona does not. `fixtures/mock_relay.py` can be started on its own to reproduce any card by hand.

## <img src="https://api.iconify.design/tabler:license.svg?color=%236C5CE7" width="20" height="20" alt=""> License

[MIT](./LICENSE)

<p align="center"><sub><a href="./LICENSE">MIT</a> © 2026 SuperMarioYL</sub></p>
