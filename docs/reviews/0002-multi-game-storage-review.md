# 多棋种存储与共享表单重构审查

审查固定点为 `007f8f05494eef92f82a227efab543ad55ddbdb3`，实现 HEAD 为 `f2f953d`。覆盖 `cfdbc8c`、`9cc5b31`、`f2f953d`，Standards 与 Spec 独立审查。审查时原有 72 个测试、Ruff 和 strict mypy 均通过。

## Standards

未发现文档标准硬违规。Store 组合根、三个存储模块、TranscriptLog 与共享 forms.js 主体设计有效，但仍有以下判断性问题：

1. MatchOrigin 只约束创建，purpose 仍在 runner、rating_service 和 SQL 查询中裸字符串切换。
2. game_kind 定义在 rating.py，默认值、校验和 SQL 字面量分散；更严重的是任意非空棋种均可创建版本，但执行仍是国际象棋。
3. Duplicate Match 的身份字段同时存在于 SQL 和 rating.py，后续新增字段有漂移风险。
4. store.py 仍重导出 records，数据目录属性无人读取；兼容门面掩盖了真正模块归属。
5. forms.js 支持集合 openers，但所有调用方只传选择器字符串，属于轻度无效泛化。

## Spec

1. game_kind 的字段链路已存在，但 MatchStore、RatingService 和两个 estimator 没有强制单一棋种；混合输入可被联合拟合。
2. runner 可创建 go 版本并实际运行国际象棋，违反“当前仅国际象棋产生真实评分”。
3. 新 game_kind 行为和旧 SQLite 迁移缺少自动化测试。
4. 历史 JSONL 不回填棋种属于兼容口径问题；审计文件应保持不可变，新文件必须带棋种。
5. 未来版本下拉需要显示版本棋种，不能继续假设所有版本都是国际象棋。
6. 未发现 scope creep；围棋、中国象棋规则引擎和 Composite Index 均未提前实现。

## 必须修复的不变量

- 当前只开放受支持的国际象棋；未知棋种在创建工作前被拒绝。
- 每盘评分对局的棋种必须与其评分版本一致。
- 两个公开 Elo 估计接口拒绝任何混合棋种输入，包括混入无效对局。
- 领域枚举、MatchPurpose 与 DuplicateIdentity 有单一来源；存储迁移保持旧库兼容。
- store.py 只保留组合根；前端版本选择显示实际棋种。
- 历史 JSONL 不重写，新 JSONL 继续携带棋种。

## 修复结果

上述问题已在后续修复提交中处理：GameKind 与 MatchPurpose 成为封闭领域枚举，MatchStore 和 RatingService 校验版本棋种，公开 Elo 接口拒绝混合棋种，DuplicateIdentity 统一去重语义，store.py 只保留组合根，版本下拉显示实际棋种。新增领域、评分和旧数据库迁移回归测试；最终为 78 个测试、Ruff、格式检查与 strict mypy 全部通过。
