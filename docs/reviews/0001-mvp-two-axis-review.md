# Darkboard MVP 两轴代码审查

审查固定点为 `7b47711eea8802c7841c8ff20627c06ff630a959`，实现 HEAD 为 `33e0ca5`。覆盖 `7023c4f`、`1f2771c`、`827cf0c`、`33e0ca5` 四个实现提交。Standards 与 Spec 由两个独立 subagent 并行完成。

## Standards

### 文档标准

仓库没有额外 CODING_STANDARDS、CONTRIBUTING、AGENTS 或 CLAUDE 规则；未发现文档标准硬违规。Ruff 与 strict mypy 已执行的事项不重复报告。

### Fowler 气味（判断性提示）

- `store.py`：Divergent Change，Store 同时负责迁移、玩家与对局 CRUD、JSONL、评分版本、批次、评分写入、排行榜与恢复。五份对局 JOIN 查询、两张评分表和多处去重规则形成 Duplicated Code / Shotgun Surgery。重复查询与最终更新应放入同一事务。
- `rating.py`：参考池与候选评分各自维护目标函数、Newton 回溯和 pair bootstrap；候选函数内重复去重。需避免数值修正只改一边。
- `rating_service.py`：字符串状态与结果映射形成 Primitive Obsession，未知结果不应静默变成 0 分。
- `runner.py`：provider、密钥和模板分支分散；rating_version_id、purpose、batch_id 形成可表达非法组合的 Data Clump；_run 同时负责执行、持久化、指纹、失效、评分和清理。
- `match.py`：white/black 字符串和胜者映射重复；MatchEvent 的可空列需要 SQL、JSONL、指纹和前端同步修改。
- `web.py`：首页自行统计评分证据，下载路由自行拼 transcript 路径；app.state.api_keys 没有读取方却扩大密钥暴露面。
- `demo.py`：名称看似仅演示，实际是正式 mock provider；应明确其运行时职责。
- `console.js`、`matches.js`、`rating.js`：表单对话框、提交、错误与刷新逻辑重复；状态中文映射散落于多个模板和 match.js。
- 测试：OpenAI 适配器测试可提取资源清理 fixture；参考池浏览器测试可复用辅助函数。

这些气味不是文档标准硬违规。修复优先处理会造成行为错误、规则漂移或密钥边界扩大的部分；纯结构性优化不能以破坏公共测试为代价。

## Spec

### 1. 高：重启后评分版本和批次永远进行中

规格要求服务启动时把遗留运行中对局标为无效。当前只更新 matches，不处理 rating_versions 或 evaluation_batches；旧任务已不存在，RatingService 不再触发，has_pending_rating_work 永久为真，页面每 750ms 无限刷新。

修复要求：启动时所有遗留对局获得无效终态，相关校准和候选批次立即按现有结果收尾；没有有效参考的版本可读地保持“暂无评分”，不得无限轮询。

### 2. 高：已有 AI Player 无法通过 HTML 补交密钥

密钥不持久化是正确边界，但当前只有新建玩家能写入内存密钥。重启后旧 ID 无法恢复，重名新建返回 409；校准和候选接口还缺少提前密钥检查。

修复要求：HTML 为已有 OpenAI 兼容 AI Player 提供补交密钥操作，保持原 ID、配置、参考池与可比性；密钥仍只保存在进程内，所有启动路径统一检查。

### 3. 中高：JSONL 缺少独立复核所需元数据

规格要求完整 Match Record 包含文字对局、受测配置、异常和结果，模型、生成参数与协议版本作为快照保存。当前 JSONL 只有事件和简要结果，没有 match/pair/version IDs、模型、接口、参数或 protocol_version。

修复要求：JSONL 首条为无密钥的完整快照，至少包含协议版本、对局与关联评分版本/批次、双方固定配置；末条始终为终态摘要。API 可复用相同无秘密快照。

### 4. 中：无效中断没有终止事件、JSONL 终态或 SSE 结束

重启和取消只更新 matches；没有 status 事件，可能连 transcript 文件都不存在，SSE 只在 status 时结束。

修复要求：每条无效对局都有统一终态事件与结果摘要；无事件对局也可下载；终态 SSE 对任何 completed/invalid 对局都会结束。

### 5. 中：Duplicate Match 跨版本混用且代表选择漂移

规格要求相同评分版本、相同有序双方和相同正式文字才构成重复。当前 SQL 漏掉版本及用途，跨 v1/v2 误标；Store 以 created_at/id 选代表，rating.py 以 pair/game/outcome 选代表。

修复要求：数据库、评分和页面使用同一版本内规则与同一代表现则。自由对局有明确独立命名空间，不得污染评分版本。

### 6. 中低：运行中着数始终为 0

规格要求列表显示进度。当前只在最终 finish_match 更新 plies。

修复要求：接受 move 事件时原子更新当前 plies，列表刷新能看到真实进度。

### 7. 低中：观战页缺少行动方

规格要求实时显示完整棋盘、最近着法、行动方和异常。当前未读取 FEN 的行动方字段。

修复要求：页面明确显示“白方行动/黑方行动”，终局时显示“对局已结束”，回放时与当前回放位置一致。

### 8. 低：无有效参考分时启动候选评测返回 500

全无效校准可得到 ready 但 rating=NULL 的版本。HTML 仍允许启动，runner 抛 ValueError，端点未捕获。

修复要求：无可用参考时禁用候选评测，API 仍独立返回可读 409/422，不能返回 500。

## Scope creep

未发现实质性越界：没有围棋/中国象棋实现、引擎分析、隐藏推理、业务 CLI、前端框架、伪造评分或真实 API 测试。自动打开浏览器和翻转棋盘属于无害便利。弱高斯先验是无最低样本下避免 MLE 发散的建模约定，应保留文档说明。

## 汇总

Standards：0 项文档硬违规，若干维护气味；最重为存储职责与规则重复。Spec：8 项确定问题；最重为重启后的评分任务与真实 AI 凭据恢复。两轴分别报告，不互相抵销。
