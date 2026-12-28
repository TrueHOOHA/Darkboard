# Darkboard · 暗弈

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](https://github.com/the-shop/mitnc/blob/v1.1/LICENSE)

Darkboard 是一个 AI 综合能力评测项目，用**纯文字盲棋的胜、和、负**评价 AI。评分反映规则遵循、状态记忆、文字理解与决策的综合表现，不提供着法质量分，也不把结果伪装成四项能力的独立诊断。

当前支持国际象棋、中国象棋与围棋。所有用户操作都在本地 HTML Web Console 中完成：配置 AI、选择棋种启动对局、校准参考池、评测候选 AI、查看独立评分排行榜、实时观战和回放。

## 核心原则

- **AI 始终盲弈**：双方只有独立的连续文字对话，不接收棋盘图像、FEN、ASCII 棋盘、合法着法列表或局面摘要，也不能调用外部棋力引擎。
- **人类拥有全知视角**：观战页面显示完整棋盘、走子历史、裁判异常和双方实际收到的文字；这些信息不会回传给 AI。
- **只看结果**：不展示引擎推荐、胜率曲线、过程能力分或模型隐藏推理。
- **评分可复核**：SQLite 保存结构化数据，JSONL 保存完整对局记录；无效与重复对局不增加有效证据。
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
3. 启动池内两两交换先后手的对局。

全部结束后，系统按批量 Elo 模型估计参考分，以平均分 **1500** 为锚点冻结。1500 是坐标原点，不是及格线。不同棋种可以各自使用相同的版本名（例如都叫 `v1`），评分、冻结结果和去重命名空间互相隔离。

### 4. 评测候选 AI

参考池冻结后，选择“评测候选 AI”，选择一个已完成校准且有参考分的评分版本（列表显示棋种与版本名），再设置每名参考 AI 的 Paired Match 组数。随着新批次完成，候选评分会基于该棋种版本下的累计有效证据重新估计；候选 AI 不能是该版本的参考池成员。

排行榜以每个 AI Player 一行，固定并排展示国际象棋、中国象棋和围棋三列：

- 国际象棋、中国象棋与围棋列各有自己的版本选择，格内显示参考/候选角色、Elo、95% 置信区间、有效对局数和重复对局数；
- 正在校准的版本显示“校准中”并自动刷新，没有评分时显示“暂无评分”；
- 默认按 AI Player 名称排序，也可按单一棋种 Elo 排序，不提供跨棋种平均或综合名次。

没有最低样本量要求。增加独立样本可降低随机波动，但不能消除协议和参考池带来的相对性。

## 社区排行榜（GitHub PR）

仓库同步到公开 GitHub 后，贡献者可以在本地用 **Public Reference Pool** 跑分，只提交脱敏的 **Community Submission** 并通过 PR 上榜；模型、端点、密钥、生成参数和对局对话全部留在本地。

- 本地 Web Console 的“社区跑分”页面展示已发布的 **Public Rating Version**、参考模型配置与冻结参考分，并可从“导出贡献文件”下载只带公开身份、模型标签、对局结果与着法序列的 JSON。
- 提交文件位于 `submissions/<github-username>/<model-slug>.json`。GitHub Actions 会校验 schema、禁止字段、目录归属、棋法重放、终局一致性、每个参考 AI 的 Paired Match 覆盖、重复对局，并用仓库评分引擎统一重算 Elo；校验失败 PR 不能合并。
- 合并后由 GitHub Actions 生成按 **Game Kind** 与 **Public Rating Version** 隔离的 GitHub Pages 静态 **Community Leaderboard** 与机器可读 JSON；参考模型单列锚点区，每条提交独立成行。
- 模型身份由贡献者自证，离线校验只保证内部一致与评分可复算；维护者保留抽查与拒绝权。首期不提供在线评测服务。
- 已发布 `chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1` 三个公共基准版本；仓库内提供基于正式公共基准的示例提交：[国际象棋 `submissions/TrueHOOHA/deepseek-v4-pro.json`](submissions/TrueHOOHA/deepseek-v4-pro.json) 与 [围棋 `submissions/TrueHOOHA/deepseek-v4-pro-go.json`](submissions/TrueHOOHA/deepseek-v4-pro-go.json)，可直接用 CI 同一入口校验并生成预览。

完整贡献步骤、隐私边界与维护者发布参考池的流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。校验与生成排行榜的 CI/维护者入口为 `python -m darkboard.community_ci`（`validate`、`build-site`、`freeze-benchmark`）；它属于仓库自动化工具，不是面向贡献者的命令行业务界面。

## 对局与故障规则

- 正式响应只允许坐标着法（围棋另允许 `pass`）或 `resign`：国际象棋使用 `e2e4`、`e7e8q` 等坐标，中国象棋使用 ICCS 坐标（`a`–`i` 为九列、`0`–`9` 为十行，红方在下先走，如 `h2e2`、`b0c2`），围棋使用 19×19 标准坐标（列 `a`–`h`、`j`–`t` 跳过 `I`，行 `1`–`19` 从下往上，如 `d4`、`q16`）以及 `pass`。解释文字、代码围栏和中文记谱均为非法。
- 第一次非法响应可获得一次重试，连续第二次非法判负。
- 每次提交限时 120 秒；AI 超时、空响应或拒答判负。若供应商因达到 `max_tokens` 上限（`finish_reason` 为 `length`）而未返回正式着法，裁判事件会记为 `truncated_response` 并仍按拒答判负，避免与模型主动拒答混淆。
- 网络、认证、限流和供应商故障记为 Invalid Match，不产生胜者。
- 国际象棋裁判支持标准终局、自动和棋与认输。中国象棋采用标准走法；将死与困毙（stalemate）均判被将/无着方负，将帅不得照面；同一局面第三次出现时自动裁决，若仅一方在重复循环中每一步都将军，该方长将判负（`perpetual_check`），其余重复判和（`repetition`）；不实现长捉、60 回合无吃子或无子可胜自动和棋。
- 围棋采用 19 路中国规则 Area Scoring（黑方盘面棋子加围空，白方另加 7.5 贴目）、禁止自杀与位置超级劫；双方连续两次 `pass` 后对当前盘面自动数子判定胜负（自然终止原因 `scoring`），死子留在盘面仍按棋子计算，不进行死子协商。
- 裁判支持认输，不支持协商和棋。
- 国际象棋与中国象棋双方合计 300 着、围棋 600 着仍未自然结束时判和；自然终局优先于重复裁决，重复裁决优先于长度上限。
- 国际象棋协议版本为 `darkboard-blind-chess-v1`，中国象棋协议版本为 `darkboard-blind-xiangqi-v1`，围棋协议版本为 `darkboard-blind-go-v1`；双方各自只收到自己的连续文字对话、规则提示、身份说明和对手着法通知，不收到棋盘、FEN、合法着法列表或局面摘要。
- 相同 Game Kind、评分版本与用途内，相同有序双方配置与完全相同正式文字内容会被标记为 Duplicate Match；自由对局使用独立的空版本命名空间。原始记录保留，但评分只计一次。
- 服务重启会将上次遗留的运行中对局标为无效并立即收尾相关校准版本与候选批次，不会将其算成 AI 判负；已有有效证据保留。

## 数据与审计

默认运行时数据位于 `var/`，已被 `.gitignore` 排除：

- `var/darkboard.db`：AI 配置、对局、事件、评分版本与评分结果；
- `var/transcripts/<match-id>.jsonl`：首行为无密钥元数据与双方完整配置快照（含棋种与对应协议版本），随后为逐事件记录，末行为终态结果摘要。中国象棋着法事件以 `move_uci` 保存 ICCS 坐标、`san` 为空、`fen` 保存该着后的中国象棋 FEN 快照；围棋着法事件以 `move_uci` 保存坐标或 `pass`、`san` 为空、`fen` 保存 19 行 `B`/`W`/`.` 局面快照、行棋方 `b`/`w` 与固定计数占位 `0 1`。新的着法事件还会增量携带 `side_to_move`（下一步行动槽位 `white`/`black`）与棋盘尺寸 `board_rows`/`board_columns`，供 Spectator View 直接渲染；历史 JSONL 不会为了补字段而重写，缺少这些字段时观战页保留 FEN 回退解析。终态 `status` 事件与 `result` 摘要由存储层统一按顺序追加，启动时会补齐写入中断的终态行。

不要在仓库中提交 API 密钥或真实运行数据。

## 测试与检查

安装开发依赖后，运行统一检查入口（pytest、Ruff 检查与格式、mypy、行尾检查）：

```bash
.venv/Scripts/python scripts/check.py   # Windows
.venv/bin/python scripts/check.py       # macOS / Linux
```

测试只使用模拟玩家与 `httpx.MockTransport`，不会调用付费模型。浏览器测试通过 Playwright 驱动本机 Microsoft Edge；其他平台可调整浏览器 fixture 后运行。GitHub Actions 在 push 与 PR 上运行同一检查入口。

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
- [社区排行榜：脱敏提交与离线校验](docs/adr/0007-community-leaderboard.md)
- [围棋采用面积计分与超级劫](docs/adr/0008-go-area-scoring-and-superko.md)
- [中国象棋复用先手/后手槽位与事件字段](docs/adr/0006-reuse-chess-side-and-event-slots-for-xiangqi.md)
- [第三方界面来源](THIRD_PARTY_NOTICES.md)

## 后续方向

公网部署、账户、分布式任务和中断续跑不属于当前版本；Darkboard Composite Index 也仍是未实现的未来可选摘要。
