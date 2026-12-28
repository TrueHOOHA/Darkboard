# 围棋接入会话回顾

回顾范围：围棋接入（`#IL6RIX` 及四张子票）的 `/grill-with-docs`、`/to-spec`、`/to-tickets`、逐票 TDD 实现与两轴 code-review，以及真实参考池校准、示例提交与文档收尾。目标不是重评代码，而是找出值得改代理环境的地方。

## 环境改进候选（按严重度）

1. **自动检查：私密端点与密钥扫描（中高，机械）**：`#IL6RJ5` 的 Standards 评审发现测试文件曾把本机 SXZQ3 网关的内网地址写成断言字面量；当时的全部检查（pytest、Ruff、格式、strict mypy、行尾）都通过，只有 code-review 子代理发现。公开 GitHub 后内部基础设施地址不应进入源码。建议在统一检查入口 `scripts/check.py` 增加针对已跟踪文本文件的扫描步骤（至少匹配 `sk-...` 形式的密钥、`10.x`/`192.168.x`/`172.16–31.x` 私网地址等），并自动带入 GitHub Actions；测试断言改查通用模式（如禁止 URL scheme、禁止 `base_url`/`api_key` 字段），不写死具体主机。本次已落地：`scripts/check.py` 新增敏感数据扫描（私网地址、密钥类模式与私钥块，报告不回声匹配值），并删除测试与文档中的具体内网地址字面量。
2. **文档漂移：用户可见行为变化的票应同步更新 README/CONTRIBUTING（中，流程/判断）**：`#IL6RJ3` 与 `#IL6RJ5` 的两轴评审都把 README 仍写“围棋尚未接入 / 固定暂无评分占位”列为与当前提交矛盾的问题；虽然 `#IL6RJ6` 最终补齐文档，但连续提交到 main 的中间状态不一致，评审也重复报出同一类问题。建议在拆票阶段把用户可见说明放进引入该行为的票的验收条件，收尾票只负责示例、链接与全局校验。本次已落地：约定写入 `docs/agents/delivery.md` 并由 `AGENTS.md` 指向。
3. **验收条件到测试的逐条对照（中，判断）**：本轮四张票的 Spec 轴分别补出了规则边界测试、详情页结果文案、社区对局绑定基准、超级劫重放与示例泄漏断言等缺口，均被两轴评审拦截且修复，但每张票多一轮往返。可在实现完成、提交前按 ticket acceptance criteria 逐条核对对应测试/行为是否存在；这属于实现者自查，不必新增长篇书面标准。本次已落地：同写入 `docs/agents/delivery.md` 的实现前自查约定。
4. **`match.js` 棋种分支分散（低，代码健康）**：Standards 评审指出 `match.js` 中 `gameKind` 条件分支散落在棋盘选择、标尺、行棋方解析、棋盘 class 清理等处（Repeated Switches / Shotgun Surgery 风险）。当前无功能缺陷，可在下一次触及观战棋盘时考虑收敛为按棋种的渲染器/配置表，并复用 SVG 创建逻辑。
5. **无需改动（低）**：`AGENTS.md` 与 `docs/agents/domain.md` 仍短小有效，无 no-op；统一检查入口、两轴评审子代理与 Gitee 票据阻塞边在本轮均正常工作。`scripts/check.py` 在提交前两次拦截 `ruff format` 差异，`.gitattributes` 行尾检查有效；本轮没有必要新增全局 steering 文件。
