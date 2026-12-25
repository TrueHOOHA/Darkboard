# 中国象棋接入会话回顾

回顾范围：`0de96fd` 之后的 grill-with-docs、to-spec、实现、两轴 code-review 与修复提交。目标不是重评代码，而是找出值得改代理环境的地方。

## 环境改进候选（按严重度）

1. **自动检查（中高）**：仓库 README 原有检查命令缺少 `ruff format --check .`，导致格式化基线只能靠 code-review 发现；本次已把它补进 README 的测试与检查命令。仓库目前没有 pre-commit 或 CI 任务运行 pytest/Ruff/格式/mypy，下一次可增加单个本地检查入口或 CI job，防止同类回归。
2. **导航与任务追踪（中）**：仓库没有运行过 `/setup-matt-pocock-skills`，缺少 `docs/agents/issue-tracker.md`、triage 标签约定以及本地 `.scratch/` 结构；本次 to-spec 只能沿用既有 `docs/specs/`，to-tickets 没有发布到配置好的 tracker。下次新功能前先运行 setup，让规格与 ticket 的阻塞边有固定归属。
3. **编码标准（中）**：`GLOSSARY.md` 与 ADR 0006 已说明棋种展示标签、提示词与协议版本应由 `GameKind`/规则适配器统一提供，但规则只散落在 ADR 与规格里；可把“棋种相关标签与协议元数据不得硬编码在前端/模板”提炼成简短的 `CODING_STANDARDS.md` 判断规则，供评审直接引用。
4. **测试基础设施（低中）**：浏览器测试使用临时的微软 Edge 与本地端口，曾随机落到 Chromium 禁用端口；`tests/conftest.py` 的端口规避已修复该问题，应保留并在其他浏览器测试夹具中复用同一端口选择方式。
5. **信息获取与工具开销（低）**：`pytest -q` 在当前配置下只给点阵或按文件计数，汇报证据时需要额外汇总；可在项目检查命令中固定使用一个能输出总测试数的参数，减少临时数点成本。
6. **全局 AGENTS.md 与 no-ops（低）**：全局 `AGENTS.md` 很短且内容有效，无需改动；仓库 steering 文档未发现明显 no-op。

## 本任务 ticket 拆分补记与豁免

本任务未在 `/to-tickets` 阶段发布独立 ticket 文件：当时仓库尚未配置 issue tracker（无 `docs/agents/issue-tracker.md` 与 `.scratch/`），且用户已确认这种单人、单会话的规格路径直接写入 `docs/specs/0002-xiangqi.md`。事后补记本应按阻塞顺序切出的垂直切片，作为下次同类任务的 ticket 模板；本次明确豁免生成独立 tracker 文件：

1. **Referee 共享核心与中国象棋规则适配器**（无阻塞）：`GameKind.xiangqi`、ICCS 坐标、走法/终局/重复/长将、共享 Referee 与适配器、协议提示词。
2. **存储迁移、评分隔离与 API**（阻塞于 1）：按棋种内唯一的版本名、SQLite 迁移、候选参考成员校验、对局/版本/评测接口的 `game_kind`。
3. **Spectator View 棋盘、文字视角与回放**（阻塞于 1）：9×10 棋盘、红黑标签、坐标走子历史、FEN 快照回放与 JSONL 元数据。
4. **排行榜矩阵与操作弹窗**（阻塞于 2、3）：三列并排视图、独立版本选择与 URL 状态、围棋占位、校准/评测/新建对局弹窗。
5. **文档、审查与回顾收尾**（阻塞于 1–4）：中文规格、ADR/GLOSSARY/README、两轴 code-review 与修复、本回顾。

实际实现因单会话合并提交到 `9ec7884` 与 `67abff2`，未逐票提交；后续若启用 issue tracker，应按以上阻塞边发布逐票文件。
