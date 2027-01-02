# 社区排行榜采用脱敏提交与离线校验

本文的 PR 提交与自助提交流程先由 [ADR 0009](0009-benchmark-release.md) 取代，现已被 [ADR 0010](0010-benchmark-framework-scope.md) 取代：Darkboard 不再收集提交或发布排行榜。

Darkboard 的社区排行榜通过公开仓库的 Pull Request 收集 **Community Submission**：贡献者在本地用 **Public Reference Pool** 跑分，只提交脱敏的逐盘 **Match Result** 与着法记录，不提交任何本地 AI Player 配置、密钥、端点或对话文本。参考池由少数公开锁定的开放权重模型组成，其参考分平均 1500 并预先冻结；评审在离线环境中重放着法、校验结果一致性并用仓库评分引擎统一重算 **Elo Rating**，再由 GitHub Actions 生成按 **Game Kind** 和 **Public Rating Version** 隔离的静态 **Community Leaderboard**，不运营在线评测服务。

## Considered Options

- **只提交最终分数**：实现最简单，但无法校验棋规、终局和评分一致性，任何数字都可伪造。
- **在线托管评测服务**：能统一运行模型并提高可信度，但需要长期运维、密钥托管和费用，超出本项目的本地优先原则。
- **完整 Match Record 直接上传**：最便于复核，但会把模型、端点、生成参数和私密对话暴露到公开仓库，违反配置本地保密原则。

## Consequences

- 模型身份由贡献者自证；离线校验只能保证提交内部一致、着法合法、评分重算可复现，不能证明远程模型身份，因此维护者保留抽查和拒绝权。
- 公开提交只暴露公开显示身份、**Public Model Label**、着法序列和对局结果；任何本地配置或密钥字段一旦出现即应被校验拒绝。
- 每个提交按 GitHub 身份分目录归属，仅允许修改自己目录；同一 **Public Model Label** 被多人提交时不自动合并，每条提交在榜单上独立成行。
- 参考池、棋规或评分规则变化会形成新的 **Public Rating Version**，旧提交保留在原版本下，不跨版本或跨棋种合算。
