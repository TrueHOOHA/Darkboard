# Darkboard · 暗对弈

Darkboard 用**纯文字盲棋的胜、和、负**评价 AI。评分反映规则遵循、状态记忆、文字理解与决策的综合表现，不提供着法质量分，也不把结果伪装成四项能力的独立诊断。

首版实现国际象棋。所有用户操作都在本地 HTML Web Console 中完成：配置 AI、启动对局、校准参考池、评测候选 AI、查看排行榜、实时观战和回放。

## 核心原则

- **AI 始终盲弈**：双方只有独立的连续文字对话，不接收棋盘图像、FEN、ASCII 棋盘、合法着法列表或局面摘要，也不能调用外部棋力引擎。
- **人类拥有全知视角**：观战页面显示完整棋盘、走子历史、裁判异常和双方实际收到的文字；这些信息不会回传给 AI。
- **只看结果**：不展示引擎推荐、胜率曲线、过程能力分或模型隐藏推理。
- **评分可复核**：SQLite 保存结构化数据，JSONL 保存完整对局记录；无效与重复对局不增加有效证据。
- **相对评分**：Elo 只在同一评分版本和固定参考池内比较，不是绝对棋力或通用智能分。
- **分棋种评分**：每个“AI Player × 棋种 × 参考池版本”都有独立 Elo、有效样本量和置信区间。不同棋种的 Elo 不比较、不平均；未来同一 AI 可以并排展示三个分数。

## 多棋种评分原则

围棋、国际象棋和中国象棋的状态空间与记忆负担不同，因此各自维护参考池和评分版本。当前只有国际象棋可以产生真实评分；以后新增其他棋种时，没有有效数据的棋种只显示“暂无评分”。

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
- **模拟玩家**：用于无付费 API 的演示和测试，每行填写一个坐标着法或 `resign`。`wait:2` 表示延迟两秒，便于观察实时观战。

同一模型使用不同运行参数时，应创建不同的 AI Player。规则提示由系统统一提供，不开放单模型提示词优化。

API 密钥仅保存在当前服务进程的内存中，不写入 SQLite、JSONL 或页面响应。服务重启会清除密钥；重启后可在“已配置 AI”中为原有 OpenAI 兼容 AI Player 补交或更新密钥，原 AI Player ID 与固定配置保持不变。

### 2. 直接观看一组对局

在“对局”页面选择“新建对局”，指定白方和黑方。系统启动两盘国际象棋并交换先后手，双方均从标准初始局面自由发挥。

点击“观战 / 回放”可以：

- 实时查看棋盘和裁判事件；
- 切换白方、黑方实际收到的文字；
- 播放、暂停、逐步跳转和调整回放速度；
- 翻转棋盘；
- 下载完整 JSONL Match Record。

### 3. 校准 Reference Pool

配置至少两名 AI 后，在排行榜选择“校准参考池”：

1. 填写不可重复的评分版本名称；
2. 选择参考 AI；
3. 启动池内两两交换颜色的对局。

全部结束后，系统按批量 Elo 模型估计参考分，以平均分 **1500** 为锚点冻结。1500 是坐标原点，不是及格线。

### 4. 评测候选 AI

参考池冻结后，选择“评测候选 AI”，设置每名参考 AI 的 Paired Match 组数。随着新批次完成，候选评分会基于累计有效证据重新估计。

排行榜始终显示：

- Elo 综合评分；
- 95% 置信区间；
- 有效对局数；
- 被排除的完全重复对局数。

没有最低样本量要求。增加独立样本可降低随机波动，但不能消除协议和参考池带来的相对性。

## 对局与故障规则

- 正式响应只允许 `e2e4`、`e7e8q` 等坐标着法或 `resign`；解释文字和代码围栏均为非法。
- 第一次非法响应可获得一次重试，连续第二次非法判负。
- 每次提交限时 120 秒；AI 超时、空响应或拒答判负。
- 网络、认证、限流和供应商故障记为 Invalid Match，不产生胜者。
- 裁判支持标准终局、自动和棋与认输，不支持协商和棋。
- 双方合计 300 着仍未自然结束时判和。
- 相同评分版本与用途内，相同有序双方配置与完全相同正式文字内容会被标记为 Duplicate Match；自由对局使用独立的空版本命名空间。原始记录保留，但评分只计一次。
- 服务重启会将上次遗留的运行中对局标为无效并立即收尾相关校准版本与候选批次，不会将其算成 AI 判负；已有有效证据保留。

## 数据与审计

默认运行时数据位于 `var/`，已被 `.gitignore` 排除：

- `var/darkboard.db`：AI 配置、对局、事件、评分版本与评分结果；
- `var/transcripts/<match-id>.jsonl`：首行为无密钥元数据与双方完整配置快照，随后为逐事件记录，末行为终态结果摘要。

不要在仓库中提交 API 密钥或真实运行数据。

## 测试与检查

安装开发依赖后：

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m mypy
```

测试只使用模拟玩家与 `httpx.MockTransport`，不会调用付费模型。浏览器测试通过 Playwright 驱动本机 Microsoft Edge；其他平台可调整浏览器 fixture 后运行。

## 项目文档

- [领域术语](GLOSSARY.md)
- [MVP 实现规格](docs/specs/0001-darkboard-mvp.md)
- [中国象棋接入规格](docs/specs/0002-xiangqi.md)
- [纯文字盲棋决策](docs/adr/0001-text-only-blind-ai-matches.md)
- [版本化参考池与批量 Elo](docs/adr/0002-versioned-pool-batch-elo.md)
- [纯 HTML 本地控制台](docs/adr/0003-html-only-local-console.md)
- [每种棋独立评分](docs/adr/0004-independent-ratings-per-game.md)
- [中国象棋简化重复裁决](docs/adr/0005-xiangqi-simplified-repetition-rules.md)
- [中国象棋复用先手/后手槽位与事件字段](docs/adr/0006-reuse-chess-side-and-event-slots-for-xiangqi.md)
- [第三方界面来源](THIRD_PARTY_NOTICES.md)

## 后续方向

围棋与中国象棋是长期目标，但尚未包含在首版可运行规则引擎中。公网部署、账户、分布式任务和中断续跑也不属于当前版本。
