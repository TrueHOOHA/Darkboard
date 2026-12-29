# Darkboard

Darkboard（暗弈）是一个以公开基准发布的 AI 综合能力评测项目。它用纯文字盲棋协议与固定棋规定义对局，通过版本化 **Public Reference Pools**、**Benchmark Results** 与静态 **Benchmark Leaderboard** 评价 AI。长期覆盖国际象棋、围棋和中国象棋，首个完整对局闭环采用国际象棋。

## Language

**Darkboard**:
项目的英文名称；中文名称为“暗弈”。其评价依据是对局结果，而非对局过程中的着法质量。
_Avoid_: 暗对弈、暗棋、盲棋评测（作为项目名称）

**AI Player**:
模型版本、提示词和运行参数固定的受测 AI 配置。主排行榜只比较 **AI Player** 之间的对局，不把人类成绩混入其中。
_Avoid_: 模型、智能体（在未特指完整受测配置时）

**Blind Match**:
两名 **AI Player** 在 **Referee** 主持下完成的一盘纯文字对局，任何一方都看不到棋盘图像或实时棋局状态，也不能调用外部棋力引擎。双方各有连续文字对话，只接收新增的裁判通知与着法，不接收局面摘要。
_Avoid_: 暗棋

**Referee**:
在 **Blind Match** 中传递文字信息、执行棋规并判定 **Match Result** 的中立角色。
_Avoid_: 主持人、玩家

**Move History**:
**Blind Match** 中已被接受的着法所形成的时间顺序记录，是玩家重建棋局状态的文字依据。
_Avoid_: 实时棋盘、棋局状态快照

**Match Result**:
一盘 **Blind Match** 的胜、和或负；棋规结果与因非法着法、超时、拒答等无法完成的对局均转换为该结果，不附带过程质量分。
_Avoid_: 能力分、着法评分

**Game Kind**:
对局与评分所属的棋种，当前实现为国际象棋、中国象棋与围棋。不同 **Game Kind** 的规则、对局和评分不得混用。

**Elo Rating**:
仅由同一 **Game Kind**、同一评价环境内多盘 **Match Result** 批量估计的相对综合评分，反映 **AI Player** 在该棋种中规则遵循、状态记忆、文字理解和决策的共同表现，但不提供这四项能力的独立分数。每种棋独立维护参考池、评分版本、有效样本量与不确定性，不与其他棋种比较或直接平均。
_Avoid_: 单局得分、绝对能力分、单项能力诊断、跨棋种统一 Elo

**Darkboard Composite Index**:
未来可选的展示层摘要，只能建立在各 **Game Kind** 独立评分之上，并显式声明棋种权重与归一化方法；它不是原始评分，也不能通过直接平均不同 Elo 得到。
_Avoid_: 综合 Elo、三棋平均分

**Paired Match**:
两名 **AI Player** 从同一开局条件进行、交换先后手的两盘 **Blind Match**，是控制先后手优势的基本对战单位。
_Avoid_: 单盘比较

**Reference Pool**:
一个属于单一 **Game Kind** 的带版本固定 **AI Player** 集合，为该棋种的 **Elo Rating** 提供共同参照；参考分由池内对局确定，以平均分 1500 为锚点冻结，池或评分规则变化后形成新的评分版本。
_Avoid_: 临时对手、跨版本混排、跨棋种共享对手池

**Public Reference Pool**:
属于单一 **Game Kind** 的公开固定 **Reference Pool**，由开放权重、声明明确量化规格并使用固定模型标识的公开锁定 **AI Player** 组成，第三方可以在本地复现；其参考分以平均分 1500 冻结，作为 **Benchmark Result** 的共同尺子。非归档版本不得使用 `unspecified` 量化或浮动 `latest` 模型别名。
_Avoid_: 私有参考池、贡献者自定义锚点、跨棋种参考池

**Public Rating Version**:
对应一个 **Public Reference Pool** 与固定评分规则的公开评分版本；棋规、参考池或评分规则变化产生新版本，已有 **Benchmark Result** 保留在原版本中。已发布版本不可原地修改；标记为 `archived` 的版本保留在目录中供审计，其 **Benchmark Result** 仍可留在仓库中校验但不展示，版本从 **Benchmark Leaderboard** 与本地 **Web Console** 的公开基准页面隐藏。
_Avoid_: 跨版本混排、原地修改已发布参考池、修改归档版本

**Match Record**:
一盘 **Blind Match** 的完整可审计记录，包括文字对局、受测配置、异常和 **Match Result**；它用于复核与重算，不产生过程质量分。
_Avoid_: 过程评分、着法质量报告

**Perpetual Check (长将)**:
中国象棋 **Blind Match** 中，同一方在重复循环内每一步都将军的局面；该方因此判负，其余重复局面判和。
_Avoid_: 长捉、重复将军胜

**Pass**:
围棋 **Blind Match** 中不落子并交换行棋方的正式着法，计入 **Move History**；双方连续两次 **Pass** 后按当前盘面自动数子结束对局。
_Avoid_: 停着、跳过、让子

**Area Scoring (数子)**:
围棋对局终局时按盘面棋子与围空之和计算得分，白方另加 7.5 贴目；不进行死子协商。
_Avoid_: 数目法、死子协商、地盘计分

**Invalid Match**:
因网络中断、供应商故障等基础设施问题而未产生可信 **Match Result** 的对局；其 **Match Record** 仍可保留，但不参与 **Elo Rating**。
_Avoid_: 和棋、AI 判负

**Web Console**:
Darkboard 的本地基准运行界面，以本地 HTML 提供 **AI Player** 配置、对局启动、**Elo Rating** 排行榜、对局列表、**Spectator View** 和公开基准运行页面（`/benchmark`），不提供命令行业务界面或公网提交界面。
_Avoid_: CLI 管理、公网控制台、在线评测服务

**Spectator View**:
**Web Console** 中供人类实时观看或回放 **Blind Match** 的视图，可以呈现真实棋盘、对局过程和各方实际收到的文字，但其信息不得进入任何 **AI Player** 的输入，也不产生过程评分。
_Avoid_: AI 局面提示、棋力分析评分、隐藏推理展示

**Duplicate Match**:
与另一盘 **Blind Match** 属于相同 **Game Kind**、评分版本命名空间、用途和有序双方，并具有完全相同文字对局内容的重复记录；原始 **Match Record** 全部保留，但每组重复内容只计一次评分证据。
_Avoid_: 独立样本、无效对局、跨棋种重复

**Public Model Label**:
维护者发布 **Benchmark Result** 时记录的公开展示名称，用于 **Benchmark Leaderboard**；与本地保密的模型、端点与生成参数配置解耦。
_Avoid_: 本地模型配置、端点地址、密钥标识

**Benchmark Result**:
由维护者针对单一 **Game Kind** 与 **Public Rating Version** 发布的脱敏对局结果集合，写入 `results/<public-rating-version-id>/<model-slug>.json`；只包含公开显示名、**Public Model Label**、对 **Public Reference Pool** 的有效 **Match Result** 与着法记录，不包含本地 AI 配置、端点、密钥、生成参数、对话文本或本地 ID。
_Avoid_: 本地配置备份、完整 **Match Record** 上传、密钥提交、自助 PR 提交

**Benchmark Leaderboard**:
由维护者发布的 **Benchmark Result** 生成、按 **Game Kind** 与 **Public Rating Version** 独立展示的公开 **Elo Rating** 排行榜；每份 **Benchmark Result** 为独立一行，参考模型单列为锚点且不参与排名，归档版本不展示，不跨棋种或跨评分版本合并。
_Avoid_: 跨棋种总榜、在线对战平台、实时评测服务
