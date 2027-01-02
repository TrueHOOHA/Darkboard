# Darkboard · 暗弈

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)

Darkboard（暗弈）是一个 AI 盲棋评测框架。它用固定盲棋文字协议与规则定义国际象棋、中国象棋和围棋对局，以版本化 **Public Reference Pools** 提供共同锚点，本地 Web Console 负责运行对局、校准参考池和评测候选 AI，维护者用 `python -m darkboard.benchmark_ci freeze-benchmark` 冻结基准版本。框架不发布排行榜，也不收集成绩。

对局胜负是唯一评分证据。评分反映规则遵循、状态记忆、文字理解与决策的综合表现，不提供着法质量分，也不把结果伪装成四项能力的独立诊断。所有用户操作都在本地 HTML Web Console 中完成：配置 AI、选择棋种启动对局、校准参考池、运行公开基准、查看本地评分、实时观战和回放。

## 框架组成

- 固定盲棋文字协议与棋规，覆盖国际象棋、中国象棋与围棋。
- 版本化 **Public Reference Pools** 与 **Public Rating Versions**，目录位于 [`src/darkboard/benchmark_data/benchmarks.json`](src/darkboard/benchmark_data/benchmarks.json)。
- 本地 Web Console：配置 AI、自由对局、校准参考池、评测候选 AI、运行公开基准、实时观战和回放。
- 本地 Elo 评分与 95% 置信区间；SQLite 与 JSONL 保存可复核的完整对局记录。

## 核心原则

- **AI 始终盲弈**：双方只有独立的连续文字对话，不接收棋盘图像、FEN、ASCII 棋盘、合法着法列表或局面摘要，也不能调用外部棋力引擎。
- **人类拥有全知视角**：观战页面显示完整棋盘、走子历史、裁判异常和双方实际收到的文字；这些信息不会回传给 AI。
- **只看结果**：不展示引擎推荐、胜率曲线、过程能力分或模型隐藏推理。
- **评分可复核**：SQLite 保存结构化数据，JSONL 保存完整对局记录；无效与重复对局不增加有效证据。
- **数据留在本地**：端点、密钥、生成参数、对话文本和本地 ID 只存在于本机，不写入仓库。
- **相对评分**：Elo 只在同一评分版本和固定参考池内比较，不是绝对棋力或通用智能分。
- **分棋种评分**：每个“AI Player × 棋种 × 参考池版本”都有独立 Elo、有效样本量和置信区间。不同棋种的 Elo 不比较、不平均；未来同一 AI 可以并排展示三个分数。

## 多棋种评分原则

围棋、国际象棋和中国象棋的状态空间与记忆负担不同，因此各自维护参考池、评分版本、有效对局数、置信区间和去重命名空间。三个棋种都可以产生独立的参考池与 Elo 评分；不同棋种之间绝不共享或合并评分。

如果未来增加 Darkboard Composite Index，它只能是三个独立评分之上的可选摘要，必须显式声明权重和归一化方法，不能直接平均三个 Elo。

## 安装

需要 Python 3.11 或更高版本。

```bash
python -m venv .venv
```

Windows：

```bash
.venv\Scripts\python -m pip install -e ".[dev]"
```

macOS / Linux：

```bash
.venv/bin/python -m pip install -e ".[dev]"
```

仅运行应用而不开发时，可以省略 `.[dev]` 中的开发依赖，改装 `-e .`。

## 启动

Windows：

```bash
.venv\Scripts\python -m darkboard
```

macOS / Linux：

```bash
.venv/bin/python -m darkboard
```

默认打开 <http://127.0.0.1:8765>。这只是启动本地服务，所有业务操作都在 HTML 中完成，没有命令行业务界面。

可选环境变量：

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `DARKBOARD_PORT` | `8765` | 本地服务端口 |
| `DARKBOARD_DATA_DIR` | `var` | SQLite 与 JSONL 数据目录 |
| `DARKBOARD_BENCHMARK_CATALOG` | 包内 `benchmark_data/benchmarks.json` | 改用另一份基准目录文件 |
| `DARKBOARD_NO_BROWSER` | 未设置 | 设为 `1` 时不自动打开浏览器 |

## HTML 使用流程

### 1. 配置 AI Player

在“排行榜”页面选择“配置 AI”。支持：

- **OpenAI 兼容 API**：填写名称、模型、接口地址、API 密钥和固定生成参数。接口使用 `/chat/completions`。
- **模拟玩家**：用于无付费 API 的演示和测试，每行填写一个坐标着法、围棋的 `pass` 或 `resign`。`wait:2` 表示延迟两秒，便于观察实时观战。

同一模型使用不同运行参数时，应创建不同的 AI Player。规则提示由系统统一提供，不开放单模型提示词优化。最大输出 Tokens 默认 **2048**；使用会在内部推理的模型时不要把它设得过低，否则推理过程可能耗尽额度、拿不到正式着法。

API 密钥仅保存在当前服务进程的内存中，不写入 SQLite、JSONL 或页面响应。服务重启会清除密钥；重启后可在“已配置 AI”中为原有 OpenAI 兼容 AI Player 补交或更新密钥，原 AI Player ID 与固定配置保持不变。

### 2. 直接观看一组对局

在“对局”页面选择“新建对局”，选择棋种（国际象棋、中国象棋或围棋）并指定双方 AI。先后手标签按棋种显示为“白方 / 黑方”、“红方 / 黑方”或“黑方 / 白方”。系统启动两盘所选棋种并交换先后手，双方均从标准初始局面自由发挥。

点击“观战 / 回放”可以：

- 实时查看棋盘和裁判事件；中国象棋使用 9×10 交叉点棋盘、九宫与楚河汉界以及传统红黑棋子字形，默认红方在下；围棋使用 19×19 交叉点棋盘与 9 个星位，默认黑方在下、行号从下往上、列字母跳过 `I`；
- 切换双方实际收到的文字（国际象棋为白方/黑方，中国象棋为红方/黑方，围棋为黑方/白方）；
- 播放、暂停、逐步跳转和调整回放速度；
- 翻转棋盘，标尺与双方标签同步交换；
- 下载完整 JSONL Match Record。

### 3. 校准 Reference Pool

配置至少两名 AI 后，在排行榜选择“校准参考池”：

1. 选择棋种，填写该棋种内唯一的评分版本名称；
2. 选择参考 AI；
3. 设置每个配对的 Paired Match 组数（默认 1 组）；
4. 启动池内两两交换先后手的对局。

全部结束后，系统按批量 Elo 模型估计参考分，以平均分 **1500** 为锚点冻结。1500 是坐标原点，不是及格线。不同棋种可以各自使用相同的版本名（例如都叫 `v1`），评分、冻结结果和去重命名空间互相隔离。某个 AI 自己的配对组数少于 5 组时（例如成员少于 6 名且每个配对只跑 1 组），参考行不显示置信区间。

### 4. 评测候选 AI

参考池冻结后，选择“评测候选 AI”，选择一个已完成校准且有参考分的评分版本（列表显示棋种与版本名），再设置每名参考 AI 的 Paired Match 组数。随着新批次完成，候选评分会基于该棋种版本下的累计有效证据重新估计；候选 AI 不能是该版本的参考池成员。

排行榜以每个 AI Player 一行，固定并排展示国际象棋、中国象棋和围棋三列：

- 国际象棋、中国象棋与围棋列各有自己的版本选择，格内显示参考/候选角色、Elo、95% 置信区间、有效对局数和重复对局数；
- 正在校准的版本显示“校准中”并自动刷新，没有评分时显示“暂无评分”；
- 默认按 AI Player 名称排序，也可按单一棋种 Elo 排序，不提供跨棋种平均或综合名次。

每名参考 AI 的 Paired Match 组数默认 **5**。某个 AI 自己的配对组数不足 5 组时不显示置信区间（显示“样本不足”），因为此时按组重采样几乎没有不同的结果；已落库的零宽区间同样显示为“样本不足”。协议已退役的评分版本不能评测，需要重新校准。增加独立样本可降低随机波动，但不能消除协议和参考池带来的相对性。

### 5. 运行公开基准

在“公开基准”页面（`/benchmark`）查看已发布且未归档的 **Public Rating Version** 与 **Public Reference Pool** 配置。归档版本不出现在这里。目录中的 `chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1` 均已归档，因此新版本冻结前页面没有可运行的版本。

版本发布后，先在“配置 AI”中按页面显示的公开配置创建每个参考 AI Player 对应的本地 AI Player，再回到“公开基准”点击“开始基准对局”：

- 选择评分版本与候选 AI；
- 把每个公开参考 AI 绑定到本地对应的参考 AI Player；
- 设置每名参考 AI 的 Paired Match 组数（默认 5 组，最多 100 组）；
- 系统为每个参考 AI 启动指定组数交换先后手的 Paired Match，并标记为当前 Public Rating Version 的基准对局；
- 可以再次启动以追加对局，有效对局越多，Elo 的 95% 置信区间越窄。对局结果与候选评分显示在本地排行榜的 `benchmark:<版本 ID>` 评分版本下。

“对局”页面的自由对局不计入公开基准。

## 冻结 Public Rating Version

**Public Rating Version** 由维护者从本地校准冻结得到。仓库不收集也不发布任何成绩。

1. 按锁定配置在本地创建两个参考 AI Player，并在“校准参考池”中用它们完成官方校准。
2. 准备 `reference-config.json`，包含 `id`、`game_kind`、`reference_players`、`local_player_ids` 与 `rating_version_id`（校准所用的本地评分版本 ID）。
3. 运行冻结命令：

   ```bash
   python -m darkboard.benchmark_ci freeze-benchmark \
     --data-dir var \
     --config reference-config.json \
     --output version.json
   ```

   该命令只收该评分版本下的校准 Paired Match，确认对局是在当前协议版本下进行的，用本地裁判事件核对每盘终局原因，重放对局，并用批量 Elo 引擎冻结平均 1500 的参考分。冻结分必须与本地校准结果一致；配置中不能有端点或密钥字段。
4. 将输出版本对象加入 `src/darkboard/benchmark_data/benchmarks.json` 的 `versions` 列表，作为非归档条目。

已冻结版本不可原地修改；棋规、参考池、模型或协议变化必须创建新的版本 ID。

### 归档的 SXZQ3 版本

`chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1` 已在 [`src/darkboard/benchmark_data/benchmarks.json`](src/darkboard/benchmark_data/benchmarks.json) 中标记为 `"archived": true`。它们的参考模型使用网关托管标识 `aliyun/deepseek-v4-flash` 与 `cloud/glm-latest`，量化为 `unspecified`，外部读者无法复现，因此归档版本保留在目录中供审计，但从 `/benchmark` 页面隐藏。冻结新的非归档版本后，页面才会出现可运行的版本。

### 可复现参考池规则

新的非归档 **Public Rating Version** 中，每个参考 AI Player 必须声明明确的量化规格，不能是 `unspecified`，并使用固定模型标识，不能使用浮动 `latest` 别名。`verify_public_benchmark_version` 对非归档版本检查这两项。

冻结命令的 `--catalog` 与控制台的 `DARKBOARD_BENCHMARK_CATALOG` 可以指向另一份目录文件，不必改动包内数据。`python -m darkboard.benchmark_ci` 是维护者冻结基准版本的工具，不是面向读者的命令行业务界面；完整命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 对局与故障规则

- 正式响应只允许坐标着法（围棋另允许 `pass`）或 `resign`：国际象棋使用 `e2e4`、`e7e8q` 等坐标，中国象棋使用 ICCS 坐标（`a`–`i` 为九列、`0`–`9` 为十行，红方在下先走，如 `h2e2`、`b0c2`），围棋使用 19×19 标准坐标（列 `a`–`h`、`j`–`t` 跳过 `I`，行 `1`–`19` 从下往上，如 `d4`、`q16`）以及 `pass`。解释文字、代码围栏和中文记谱均为非法。
- 第一次非法响应可获得一次重试，连续第二次非法判负。
- 每次提交限时 120 秒；AI 超时、空响应或拒答判负。若供应商因达到 `max_tokens` 上限（`finish_reason` 为 `length`）而返回空内容，裁判事件会记为 `truncated_response` 并仍按拒答判负，避免与模型主动拒答混淆；带非空内容的截断回复按普通回复处理，只有内容不是合法着法或 `resign` 时才记为非法响应。
- 网络、认证、限流和供应商故障记为 Invalid Match，不产生胜者。
- 国际象棋裁判支持标准终局、自动和棋与认输。中国象棋采用标准走法；将死与困毙（stalemate）均判被将/无着方负，将帅不得照面；同一局面第三次出现时自动裁决，若仅一方在重复循环中每一步都将军，该方长将判负（`perpetual_check`），其余重复判和（`repetition`）；不实现长捉、60 回合无吃子或无子可胜自动和棋。
- 围棋采用 19 路中国规则 Area Scoring（黑方盘面棋子加围空，白方另加 7.5 贴目）、禁止自杀与位置超级劫；双方连续两次 `pass` 后对当前盘面自动数子判定胜负（自然终止原因 `scoring`），死子留在盘面仍按棋子计算，不进行死子协商。
- 裁判支持认输，不支持协商和棋。
- 国际象棋与中国象棋双方合计 300 着、围棋 600 着仍未自然结束时判和；自然终局优先于重复裁决，重复裁决优先于长度上限。
- 国际象棋协议版本为 `darkboard-blind-chess-v2`，中国象棋协议版本为 `darkboard-blind-xiangqi-v2`，围棋协议版本为 `darkboard-blind-go-v2`；双方各自只收到自己的连续文字对话、规则提示、身份说明和对手着法通知，不收到棋盘、FEN、合法着法列表或局面摘要。中国象棋与围棋的规则提示写明坐标约定，国际象棋后手收到身份说明；v1 提示词没有这些内容，已退役，归档版本仍记录为 v1。升级前校准的本地评分版本不能用于评测，需要重新校准。
- 相同 Game Kind、评分版本与用途内，相同有序双方配置与完全相同正式文字内容会被标记为 Duplicate Match；自由对局使用独立的空版本命名空间。原始记录保留，但评分只计一次。
- 服务重启会将上次遗留的运行中对局标为无效并立即收尾相关校准版本与候选批次，不会将其算成 AI 判负；已有有效证据保留。

## 数据与审计

默认运行时数据位于 `var/`，已被 `.gitignore` 排除：

- `var/darkboard.db`：AI 配置、对局、事件、评分版本与评分结果；
- `var/transcripts/<match-id>.jsonl`：首行为无密钥元数据与双方完整配置快照（含棋种与对应协议版本），随后为逐事件记录，末行为终态结果摘要。中国象棋着法事件以 `move_uci` 保存 ICCS 坐标、`san` 为空、`fen` 保存该着后的中国象棋 FEN 快照；围棋着法事件以 `move_uci` 保存坐标或 `pass`、`san` 为空、`fen` 保存 19 行 `B`/`W`/`.` 局面快照、行棋方 `b`/`w` 与固定计数占位 `0 1`。新的着法事件还会增量携带 `side_to_move`（下一步行动槽位 `white`/`black`）与棋盘尺寸 `board_rows`/`board_columns`，供 Spectator View 直接渲染；历史 JSONL 不会为了补字段而重写，缺少这些字段时观战页保留 FEN 回退解析。终态 `status` 事件与 `result` 摘要由存储层统一按顺序追加，启动时会补齐写入中断的终态行。

不要在仓库中提交 API 密钥或真实运行数据。

## 测试与检查

安装开发依赖后，在仓库根目录运行统一检查入口。该入口运行 ruff check、ruff format --check、strict mypy、pytest、行尾检查与敏感数据扫描：

```bash
.venv/Scripts/python scripts/check.py   # Windows
.venv/bin/python scripts/check.py       # macOS / Linux
```

在已激活的虚拟环境中也可以直接运行 `python scripts/check.py`。测试只使用模拟玩家与 `httpx.MockTransport`，不会调用付费模型。浏览器测试通过 Playwright 驱动本机 Microsoft Edge；其他平台可调整浏览器 fixture 后运行。[`.github/workflows/checks.yml`](.github/workflows/checks.yml) 在 windows-latest 上对 push 与 PR 运行同一检查入口。

## 许可

本项目采用 [MIT + No Capture License (MITNC-1.1)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)，许可证全文见根目录 [`LICENSE`](LICENSE)，版权声明为 `Copyright (c) 2026 Heng Liu`。MITNC-1.1 是 source-available 许可而非 OSI 开源许可：一般使用、修改、分发与商业使用均被允许，但按许可证第 2 条对 Excluded Party 及其关联方保留权利并禁止其抓取、训练、评测、蒸馏等使用；`NC` 指 **No Capture**，不是 NonCommercial。第三方界面组件的许可说明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 项目文档

- [领域术语](GLOSSARY.md)
- [MVP 实现规格](docs/specs/0001-darkboard-mvp.md)
- [中国象棋接入规格](docs/specs/0002-xiangqi.md)
- [围棋接入规格](docs/specs/0003-go.md)
- [纯文字盲棋决策](docs/adr/0001-text-only-blind-ai-matches.md)
- [版本化参考池与批量 Elo](docs/adr/0002-versioned-pool-batch-elo.md)
- [纯 HTML 本地控制台](docs/adr/0003-html-only-local-console.md)
- [每种棋独立评分](docs/adr/0004-independent-ratings-per-game.md)
- [中国象棋简化重复裁决](docs/adr/0005-xiangqi-simplified-repetition-rules.md)
- [社区排行榜：脱敏提交与离线校验（已被 ADR 0010 取代）](docs/adr/0007-community-leaderboard.md)
- [围棋采用面积计分与超级劫](docs/adr/0008-go-area-scoring-and-superko.md)
- [中国象棋复用先手/后手槽位与事件字段](docs/adr/0006-reuse-chess-side-and-event-slots-for-xiangqi.md)
- [基准发布采用维护者结果与静态排行榜（已被 ADR 0010 取代）](docs/adr/0009-benchmark-release.md)
- [基准框架定位：移除公开排行榜与成绩发布](docs/adr/0010-benchmark-framework-scope.md)
- [第三方界面来源](THIRD_PARTY_NOTICES.md)

## 后续方向

公网部署、账户、分布式任务、排行榜和中断续跑不属于当前版本；框架只在本地运行，不提供在线评测服务；Darkboard Composite Index 仍是未实现的未来可选摘要。
