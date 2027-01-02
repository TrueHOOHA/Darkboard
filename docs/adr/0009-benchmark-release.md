# 基准发布采用维护者结果与静态排行榜

本文的维护者结果发布与静态排行榜已由 [ADR 0010](0010-benchmark-framework-scope.md) 取代；版本化参考池、可复现性规则与归档语义仍然适用。

本文取代 [ADR 0007](0007-community-leaderboard.md) 的 PR 提交与自助提交流程，保留其脱敏结果边界与离线校验原则。Darkboard（暗弈）以公开基准发布：固定盲棋文字协议与棋规、版本化 **Public Reference Pools**、作为本地运行界面的 **Web Console**、维护者发布的 **Benchmark Results**，以及由 `.github/workflows/benchmark-pages.yml` 从 `results/` 生成的 GitHub Pages 静态 **Benchmark Leaderboard**。仓库不再接受自助 PR 提交：读者可以在本地运行基准并在公开 GitHub 仓库开 issue 提出候选，**Benchmark Result** 由维护者通过 `python -m darkboard.benchmark_ci publish-result` 写入 `results/<public-rating-version-id>/<model-slug>.json`，再随仓库提交发布。

新版本的 **Public Reference Pool** 必须可复现：每个参考 **AI Player** 必须声明明确的量化规格，不能使用 `unspecified`，并使用固定模型标识，不能使用浮动 `latest` 别名。`verify_public_benchmark_version` 对非归档版本检查这两项。已发布的 `chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1` 使用网关托管模型标识 `aliyun/deepseek-v4-flash` 与 `cloud/glm-latest`，量化为 `unspecified`，外部读者无法复现。三者在 `src/darkboard/benchmark_data/benchmarks.json` 中标记为 `archived`，保留在目录中供审计，但从静态排行榜和本地 **Web Console** 的公开基准页面隐藏。

## Considered Options

- **继续采用 GitHub PR 自助提交**：允许外部提交结果，但需要目录归属、PR 校验工作流与导出界面；结果仍由提交者自证，维护成本高。
- **在线托管评测服务**：能统一运行模型，但需要账户、密钥托管和长期运维，超出本地优先与静态发布的范围。
- **只提交最终分数**：实现简单，但无法重放着法或复算 **Elo Rating**，数字不可验证。

## Consequences

- 当前三个版本均已归档，静态 **Benchmark Leaderboard** 不显示版本，公开基准页面也没有可运行版本。冻结新的非归档版本后页面才会出现可运行版本；发布 **Benchmark Result** 后排行榜才会显示候选成绩。
- 结果由维护者发布，仓库不通过 PR 归属证明作者身份；维护者负责核对模型标签、结果文件与发布范围。
- 离线校验仍逐盘重放着法、检查终局一致性、覆盖每个参考 **AI Player** 的 **Paired Match**、按 **Duplicate Match** 语义去重，并用仓库评分引擎与冻结参考分重算 Elo 与 95% 置信区间。
- 分数只在同一 **Game Kind** 与同一 **Public Rating Version** 内比较，参考模型只作锚点，不参与排名。
- 已发布版本不可变；棋规、参考池或模型变化需要新的版本标识。
