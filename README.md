[English](./README.en.md) | **简体中文**

<p align="center">
  <a href="https://github.com/SuperMarioYL/whosemodel">
    <img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=24&duration=2600&pause=900&color=6C5CE7&center=true&vCenter=true&width=780&lines=WhoseModel;HTTP%20200%20%E5%8F%AA%E8%AF%B4%E6%98%8E%E6%9C%89%E4%BA%BA%E5%9C%A8%E5%BA%94%E7%AD%94;%E5%9B%9B%E7%BB%84%E6%8E%A2%E9%92%88%EF%BC%8C%E5%8F%AA%E8%AF%B4%E5%93%AA%E5%87%A0%E6%97%8F%E5%AF%B9%E4%B8%8D%E4%B8%8A" alt="WhoseModel：四组探针，只说哪几族对不上">
  </a>
</p>

<h1 align="center">WhoseModel</h1>

<p align="center">
  把免费的 <b>DeepSeek V4.1 Flash</b>、<b>Kimi K3</b> 端点挂进 <b>Deepseek Harness</b> 或 Claude Code 之后，
  HTTP 200 只说明对面有服务，不说明它是哪个模型。<br>
  WhoseModel 用分词斜率、特殊 token 边际成本、思考形状与固定行为四组探针，
  把你正在用的中转端点和官方档案逐项比对，输出一张带阈值和盲区说明的身份卡。
</p>

<p align="center">
  <a href="https://github.com/SuperMarioYL/whosemodel/actions/workflows/ci.yml"><img src="https://github.com/SuperMarioYL/whosemodel/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/runtime%20deps-httpx%20only-2F9E44" alt="运行时依赖只有 httpx">
  <img src="https://img.shields.io/badge/battery-16%20probes%20%C2%B7%204%20families-6C5CE7" alt="16 个探针、四个族">
  <img src="https://img.shields.io/badge/license-MIT-3DA639" alt="MIT">
</p>

## <img src="https://api.iconify.design/tabler:alert-triangle.svg?color=%236C5CE7" width="20" height="20" alt=""> 为什么需要它

免费和中转的国产模型端点几乎都是"一个 base_url + 一个 key"接进 harness 的。网关负责路由和配额，harness 负责把配置写对，客户端拿到的唯一证据是一次 200。如果对面把 V4.1 Flash 换成一个更小的同族模型，或者按时间段降级，返回的 token 依然通顺，直到质量下滑、账单变化或者某个固定题目的答案开始漂移，你才发现。

WhoseModel 把"身份"变成一个可以在接端点时执行的检查：先在官方端点上采一份参考档案，再拿声明了同一个模型 id 的中转端点跑同一组探针。它不说"假"，只说哪几族和参考档案对不上、阈值是多少、哪里测不到。

它适合这样的场景：你用 Deepseek Harness、cc-switch 或 Claude Code 挂了若干个"免费 DeepSeek / Kimi K3"端点，想知道其中一个是不是名不副实；你在给团队接一条更便宜的中转，想在上生产前留一份可复核的证据。

## <img src="https://api.iconify.design/tabler:download.svg?color=%236C5CE7" width="20" height="20" alt=""> 安装

需要 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/SuperMarioYL/whosemodel.git
cd whosemodel
uv sync
```

也可以不克隆，直接从 PyPI 走 `uvx`（发布后）：`uvx whosemodel --help`。运行时只依赖 `httpx`，不需要下载任何 tokenizer 文件。

## <img src="https://api.iconify.design/tabler:rocket.svg?color=%236C5CE7" width="20" height="20" alt=""> 十分钟跑通（全程离线）

仓库自带 `fixtures/mock_relay.py`，两个 persona 共用同一份 `/v1/models` 列表：`official` 模拟官方端点，`swapped` 模拟"声明同一个 id、实际是另一个更小模型"的端点。下面四条命令不访问外网。

```bash
# 1. 官方 persona
python3 fixtures/mock_relay.py --persona official --port 8787 --quiet &

# 2. 采一份参考档案（两次电池运行，用来量噪声带）
uv run whosemodel calibrate \
  --base-url http://127.0.0.1:8787/v1 --key mock --model deepseek-flash \
  -o profiles/deepseek-mock.json

# 3. 换一个声明同一个 id 的端点
python3 fixtures/mock_relay.py --persona swapped --port 8788 --quiet &

# 4. 核对它
uv run whosemodel check \
  --base-url http://127.0.0.1:8788/v1 --key mock --model deepseek-flash \
  --profile profiles/deepseek-mock.json
```

`calibrate` 会自动创建 `profiles/` 父目录，并且只写这一个文件：没有配置目录、没有登录态、没有缓存。`--quiet` 只是关掉 mock 的逐请求日志。

换成真实端点时只有两处变化：`--base-url` 和 `--key`。官方校准：

```bash
uv run whosemodel calibrate --base-url https://api.deepseek.com --key "$KEY" \
  --model deepseek-flash -o profiles/deepseek.json
```

核对一条中转：

```bash
uv run whosemodel check --base-url https://relay.example.com/v1 --key "$K" \
  --model deepseek-v4-flash --profile profiles/deepseek.json
```

第二条命令里 `deepseek-v4-flash` 与档案里的 `deepseek-flash` 不同，卡片会打出映射警告，判定只由行为族承载——这正是"声明的是别名或另一个 id"时该有的读法。

## <img src="https://api.iconify.design/tabler:terminal-2.svg?color=%236C5CE7" width="20" height="20" alt=""> 一张卡长什么样

![离线演示：在 mock 中转端点上判定「不符」，再在官方 persona 上判定「一致」](assets/demo.gif)

上面的 gif 是同一组离线命令的实录（录屏脚本是 `assets/demo.tape`，`vhs assets/demo.tape` 可重录）。两个端点都是 `fixtures/mock_relay.py` 的 persona，全程没有调用任何厂商 API，模型、tokenizer 和回答都是合成的。gif 与下面的文字记录来自两次独立运行，档案摘要和时间戳因此不同。

下面是 2026-11-27 在仓库自带 mock 上录制的真实输出（完整记录见 `docs/demo.txt`）。端点、模型和回答都是合成的，不是对任何厂商的测量。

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

同一条命令打回 `official` persona 时，四族比值都是 0.0×，判定为 `一致`，退出码 0：

```text
族            噪声带     比值  状态
分词           0.020     0.0×  带内
特殊 token     0.500     0.0×  带内
思考形状       0.500     0.0×  带内
行为相似       0.080     0.0×  带内
判定  一致
```

> 卡片里的 `思考形状` 证据行在 README 中折了行以适配宽度；`docs/demo.txt` 保留终端原始输出。

## <img src="https://api.iconify.design/tabler:binary-tree.svg?color=%236C5CE7" width="20" height="20" alt=""> 它怎么判断

一次 `check` 发 16 个探针规格，分成四个互不依赖的族；档案里有 3 个控制 token 时共 41 个请求（分词 18、特殊 12、思考 3、行为 8）：

| 族 | 测什么 | 读什么 | 单独看会错在哪 |
| --- | --- | --- | --- |
| 分词 | 六种重复单元（CJK 单字、CJK 词、拉丁词、代码行、emoji、数字串）在 n = 4 / 16 / 64 时的 token 斜率 | 非流式 `usage.prompt_tokens` | 同一份词表上蒸馏出来的模型也会通过 |
| 特殊 token | 控制字面量（`<｜User｜>`、`<|EOT|>`、`<think>`）每次重复的边际成本，对照去掉分隔符后的同一段字符 | `usage.prompt_tokens` | 成本按厂商和模型版本而变；服务端转义会伪装成切分，必须单独标出 |
| 思考形状 | 推理字段名、推理与 content 的先后、是否把 `<think>` 写进 content、`usage` 明细键 | 流式 chunk 与末块 usage | 只有请求真的打开思考时才可比；空族只说明"这次请求形状里没有推理" |
| 行为相似 | 4 条固定提示各采两次 temperature-0 样本，与档案文本逐条比对 | 生成文本 | 受采样波动影响，所以要先用同一端点的两次采样定自相似下限 |

几条刻意的设计：

- **控制 token 不在代码里写死。** `calibrate` 在官方端点上实测每个候选字面量的边际成本，只有两次运行都 ≈1 token 的才写进档案；`check` 只测档案里那几个。`<think>` 在有的词表里是 1 个 token，在另一个里是 3 个——把一份列表写死就会在两个模型上同时判错。
- **思考开关按厂商注入。** Qwen/DashScope 发 `enable_thinking=true`，GLM 发 `thinking.type=enabled` 并用 `reasoning_effort=high` 固定强度（GLM-5.3 关不掉思考），Kimi K3 常开、DeepSeek 由模型 id 决定，都不额外塞字段。空思考族读作"这次请求形状下没有推理"，不读作"这个端点不会思考"。
- **流式必须活过空 `choices`。** 请求带 `stream_options.include_usage=true`，最后一块 usage 的 `choices` 是 `[]`；解析器把它当作用量块，而不是坏数据。
- **换电池即拒绝旧档案。** 档案里带 `battery_version`；探针集合变了，旧档案直接拒绝加载，而不是拿旧阈值去比新探针。

### 判定规则（写进卡片，不学习）

| 条件 | 判定 |
| --- | --- |
| 任一族 ≥ 4× 噪声带 | 不符 |
| 没有族超 4×，但有两族落在 2×–4× | 偏移 |
| 行为族测不到（端点拒绝、返回空文本） | 封顶为偏移，并打印盲区 |
| 四族都在带内，且行为族可测 | 一致 |
| 声明 id 与档案 id 不同 | 映射警告：判定只由行为族承载 |

前两族是 tokenizer 级的：一个用同一份词表蒸馏出来的小模型能同时通过分词和特殊 token。所以 **`一致` 只有在行为族落在噪声带内时才可能出现**；行为族缺失时最高只能是 `偏移`，卡片会把这条盲区印在判定下面。阈值是 `compare.py` 里的声明常量，逐卡打印：4× 判不符、2×–4× 记不清、四族噪声带下限分别是 0.020 / 0.5 token / 0.5 项 / 0.080 相似度。

## <img src="https://api.iconify.design/tabler:route.svg?color=%236C5CE7" width="20" height="20" alt=""> 架构

一个进程、六个模块、一个 fixture server，没有守护进程、数据库或测试网络。

| 模块 | 职责 |
| --- | --- |
| `cli.py` | `calibrate` / `check`；退出码 0 一致、1 不符、2 偏移或无法判定、3 用法或端点错误 |
| `transport.py` | OpenAI 兼容 `/models`、`/chat/completions`；SSE 解析（含空 `choices` 的 usage 块）；30 秒超时，不重试 |
| `battery.py` | 16 个 `ProbeSpec`；按厂商注入思考开关；控制 token 来自档案；`BATTERY_VERSION` |
| `fingerprint.py` | 测量 → 指纹（斜率、边际成本、形状、行为自相似）；档案读写与版本校验 |
| `compare.py` | `(档案, 目标) → 四族比值 → 判定`，纯函数，没有 IO |
| `report.py` | 中文身份卡、`--json`、校准摘要；始终打印阈值与盲区 |
| `fixtures/mock_relay.py` | stdlib `http.server`，两个 persona，完全离线 |

```text
calibrate:  官方端点 ──battery ×2──> 指纹 A / B ──差值──> 噪声带 ──> 档案 JSON
check:      中转端点 ──battery ×1──> 指纹 ──compare(档案, 指纹)──> 身份卡 ──> stdout / --json
```

档案是一个自包含 JSON：`battery_version`、`model_id` 与 `id_source`（`server` 表示取自 GET /models，`user` 表示操作者传入）、`control_tokens`、四族的观测、`noise_floor`、`captured_at`。卡片上打印的 `sha256:` 前缀是该文件字节的摘要，方便你把一张卡和一份档案对上。

`compare.py` 是纯函数，所以"判定变了"可以直接 diff 两个对象，不需要重跑网络请求。

## <img src="https://api.iconify.design/tabler:settings.svg?color=%236C5CE7" width="20" height="20" alt=""> 用法

```text
whosemodel calibrate --base-url URL --key KEY --model ID -o PROFILE [--timeout 30]
whosemodel check     --base-url URL --key KEY --model ID --profile PROFILE [--json] [--timeout 30]
```

- `--base-url` 接受 `https://api.deepseek.com` 和 `.../v1` 两种写法，工具自己拼 `/chat/completions` 与 `/models`。
- `calibrate` 对 DeepSeek / Kimi 先读 `GET /models`，把服务端返回的 id 写进档案；模型不在列表里直接以退出码 3 结束并列出可用 id。GLM / DashScope 没有列表端点，`--model` 即事实来源，档案记 `id_source: user`。
- `--json` 输出 `schema: whosemodel.card/v1` 的同一张卡，四个族、阈值、盲区、映射警告都在里面，适合塞进 CI。
- 退出码：`0` 一致，`1` 不符，`2` 偏移或无法判定，`3` 用法、档案或网络错误。
- 每个 `check` 的请求数由探针表决定：3 个控制 token 时 41 个，`calibrate` 跑两遍。没有重试：一个端点连续失败时，你要的是错误，不是悄悄多花一份配额。

## <img src="https://api.iconify.design/tabler:info-circle.svg?color=%236C5CE7" width="20" height="20" alt=""> 已知限制与未验证的假设

v0.1 的判定边界是刻意的：

- `usage` 是服务端自报的，可以伪造。卡片说证据，不说证明。
- 思考形状和控制 token 成本按厂商与模型版本而变，这两族对结构敏感，不是"绝对值"判定。
- 中转端点可以只在探测时返回真模型。卡片只对本次采集时间有效，所以每张卡都带时间戳和档案摘要。
- 同一份词表上的蒸馏模型能通过分词和特殊 token 两族，只有行为族能把结论推到 `一致`。

这个版本只跑过仓库自带的 mock。下面五条字段假设来自厂商公开文档，没有在真实端点上逐个验证，接第一条真实端点时请当作待确认项：

1. `GET /models` 在 DeepSeek / Kimi 上可用且返回 `data[].id`；GLM / DashScope 没有列表端点。
2. Qwen 的 `enable_thinking`、GLM 的 `thinking.type` 与 `reasoning_effort` 在原始 HTTP body 里是顶层字段（SDK 的 `extra_body` 就是顶层）。
3. `stream_options.include_usage=true` 后，末块 usage 的 `choices` 为 `[]`。
4. 推理字段名为 `reasoning_content`，且出现在 `content` 之前；不满足时思考族会把它记成另一种形状，而不是报错。
5. 三个候选控制字面量在官方词表里的边际成本是 1 token；不是 1 的候选不会进入档案。

另外，v0.1 不做批量扫描和 harness 集成，只对一条端点做一次检查。

## <img src="https://api.iconify.design/tabler:circle-off.svg?color=%236C5CE7" width="20" height="20" alt=""> 它不做什么

- 不下载或打包任何 tokenizer，只读端点自报的 `usage` 与生成行为。
- 不维护厂商黑名单，不发榜单，不作欺诈指控。每张卡只绑定本次端点、时间和阈值。
- 不按判定结果自动切端点或回退——那是网关的职责。
- 不做 Anthropic 原生 / Gemini 原生协议，也不做 tool-calling、图片、音频探针。
- 不核对上下文长度、价格、缓存命中或限流行为。
- 不做签名或密码学证明。指纹是证据，不是契约。
- 不提供 Windows 安装包，只走 `uvx` / `pipx`。
- 不对官方模型做质量跑分。

## <img src="https://api.iconify.design/tabler:map.svg?color=%236C5CE7" width="20" height="20" alt=""> 路线图

v0.1 已经可用：单端点、四族、身份卡、离线 demo、测试。下面两项是计划，不在本版本里：

- **批量出卡**：读一个 endpoints 文件，逐条出卡并汇总成表，表里带阈值和假阳性说明。需要真实运行数据积累之后才有意义。
- **harness 面板**：把最近一张卡渲染到 cc-switch 的 provider 面板和 dsh 命令里，按端点缓存并显示采集时间，让过期可见。

## <img src="https://api.iconify.design/tabler:test-pipe.svg?color=%236C5CE7" width="20" height="20" alt=""> 开发

```bash
uv run pytest -q
```

测试覆盖斜率与边际成本的计算、档案版本拒绝、`choices: []` 的用量块解析，以及"官方 persona 一致 / swapped persona 不符"的端到端路径。`fixtures/mock_relay.py` 可以单独启动，用来手工复现任何一张卡。

## <img src="https://api.iconify.design/tabler:license.svg?color=%236C5CE7" width="20" height="20" alt=""> 许可证

[MIT](./LICENSE)

<p align="center"><sub><a href="./LICENSE">MIT</a> © 2026 SuperMarioYL</sub></p>
