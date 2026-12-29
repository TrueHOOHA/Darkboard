# 向 Darkboard 基准发布贡献

Darkboard 以公开基准发布：固定盲棋文字协议与棋规、版本化 **Public Reference Pools**、作为本地运行界面的 **Web Console**、维护者发布的 **Benchmark Results**，以及由 GitHub Pages 生成的静态 **Benchmark Leaderboard**。

仓库不接受自助 PR 提交。**Benchmark Result** 只由维护者发布；读者可以在本地运行基准、复核结果，并在公开 GitHub 仓库开 issue 提出候选模型。

## 本地运行基准

1. 按 [README](README.md) 安装并启动本地 Darkboard Web Console：

   Windows：

   ```bash
   .venv\Scripts\python -m darkboard
   ```

   macOS / Linux：

   ```bash
   .venv/bin/python -m darkboard
   ```

2. 在“配置 AI”中创建候选 AI Player，并为当前 **Public Reference Pool** 的每个参考 AI Player 创建对应的本地 AI Player。模型标识、量化与生成参数必须和“公开基准”页面展示的公开参考配置一致。候选 AI 的模型、端点与密钥只留在本地。
3. 打开“公开基准”页面（`/benchmark`）查看已发布且未归档的 **Public Rating Version**。归档版本不会出现在页面中；当前目录里的 `chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1` 均已归档，因此新版本冻结前页面没有可运行的版本。
4. 在“公开基准”点击“开始基准对局”，选择评分版本与候选 AI，并把每个公开参考 AI 绑定到本地对应的参考 AI Player。系统为每个参考 AI 启动一组交换先后手的 **Paired Match**，并标记为当前版本的基准对局。可以再次启动以追加对局；有效对局越多，Elo 的 95% 置信区间越窄。
5. “对局”页面的自由对局不计入任何公开基准结果。

## 没有自助提交

不要在 Pull Request 中提交结果文件，仓库不提供贡献者投稿入口。想推荐一个候选模型时，在公开 GitHub 仓库开 issue，说明模型标识、量化、运行配置与本地复现方式。维护者决定是否评测以及是否发布 **Benchmark Result**。

不要把 API 密钥、端点地址、对话文本或本地运行数据写进 issue、结果文件或 commit message。

## 公开内容与保密边界

**Benchmark Result** 使用 `schema_version` 2，只包含：

- `schema_version`、`display_name`、`model_label`、`game_kind`、`public_rating_version`、`protocol_version`；
- `games` 数组；每盘对局包含 `pair_id`、`candidate_side`、`reference_id`、`outcome`、`reason`、`plies`、`moves`、`fingerprint`。

绝不会被写入或接受：

- `base_url`、API 密钥、provider；
- `temperature`、`max_tokens`、`script` 等生成参数；
- 本地 AI Player ID 或路径；
- 双方对话文本、隐藏推理或 transcript 元数据。

严格白名单 schema 会拒绝未知字段与任何禁止字段，错误信息不回显敏感值。公开 GitHub 会保留推送历史，不要把密钥写入提交文件、issue 或 commit message。

## 校验与排行榜规则

- 结果文件位于 `results/<public-rating-version-id>/<model-slug>.json`。
- 着法会按对应 **Game Kind** 的规则逐步重放，结果、终止原因与着数必须一致。围棋支持标准坐标与 `pass`，并按 **Area Scoring** 数子终局（`scoring`）、位置超级劫与 600 着上限校验；国际象棋与中国象棋按各自规则与 300 着上限校验。
- 每个参考 AI Player 必须至少覆盖一组 **Paired Match**。
- 重复对局按 **Duplicate Match** 语义只计一次，并在结果中报告重复数。
- 候选 Elo 与 95% 置信区间使用仓库评分引擎和冻结参考分统一重算。
- 不同 **Game Kind** 与 **Public Rating Version** 严格隔离，不跨版本或跨棋种合并。
- 排行榜按 **Game Kind** 与 **Public Rating Version** 分区，每份 **Benchmark Result** 独立成行，展示名次、公开显示名、**Public Model Label**、Elo、95% CI、有效对局与重复数。参考模型只作为锚点，不参与排名。
- 归档版本保留在 `src/darkboard/benchmark_data/benchmarks.json` 的 `versions` 列表中供审计，并从静态排行榜与本机“公开基准”页面隐藏。归档版本已有的 `results/<public-rating-version-id>/` 文件可以留在仓库中，仍会被校验，但不出现在排行榜。

## 维护者：冻结 Public Rating Version

新版本的 **Public Reference Pool** 必须可复现。每个参考 AI Player 必须声明明确的量化规格，不能是 `unspecified`，并使用固定模型标识，不能使用浮动 `latest` 别名。`verify_public_benchmark_version` 对非归档版本强制执行这两项检查。

1. 按锁定配置在本地创建两个参考 AI Player，并运行参考 AI Player 之间的官方校准 **Paired Match**。
2. 准备 `reference-config.json`，包含 `id`、`game_kind`、`reference_players`（两个公开参考配置对象）与 `local_player_ids`（参考 ID 到本地 AI Player ID 的映射）。
3. 运行冻结命令：

   ```bash
   python -m darkboard.benchmark_ci freeze-benchmark \
     --data-dir var \
     --config reference-config.json \
     --output version.json
   ```

   该命令重放校准对局，用现有批量 Elo 引擎冻结平均 1500 的参考分，并校验配置中没有端点或密钥字段。
4. 将输出版本对象加入 `src/darkboard/benchmark_data/benchmarks.json` 的 `versions` 列表，作为非归档条目。已发布版本不可原地修改；棋规、参考池或模型变化必须创建新的版本 ID。

## 维护者：发布 Benchmark Result

1. 在“公开基准”页面点击“开始基准对局”，让候选 AI 对每个参考 AI Player 完成基准 **Paired Match**。
2. 运行发布命令。每个参考 AI Player 传一次 `--reference`：

   ```bash
   python -m darkboard.benchmark_ci publish-result \
     --repo-root . \
     --data-dir var \
     --version <public-rating-version-id> \
     --candidate <local-player-id> \
     --display-name <name> \
     --model-label <label> \
     --reference <reference-id>=<local-player-id> \
     --reference <reference-id>=<local-player-id>
   ```

   命令写入 `results/<public-rating-version-id>/<model-slug>.json`；提交该文件。
3. 本地预览静态站点：

   ```bash
   python -m darkboard.benchmark_ci build-site --repo-root . --output site
   ```

   命令生成 `site/index.html` 与 `site/leaderboard.json`。
4. 推送到公开 GitHub 后，`.github/workflows/benchmark-pages.yml` 校验 `results/` 下的每个文件：重放着法、用冻结参考分重算 Elo 与置信区间，然后部署 GitHub Pages 静态排行榜。

在公开 GitHub 仓库启用 Settings → Pages → Source: GitHub Actions。私人 Gitee 仓库仍作为开发源，代码同步到公开 GitHub 后由 GitHub 承载 Actions 与 Pages。

## 仓库检查

在仓库根目录运行单一检查入口：

```bash
python scripts/check.py
```

该入口依次运行 ruff check、ruff format --check、strict mypy、pytest、行尾检查与敏感数据扫描。Windows 可直接运行 `.venv/Scripts/python scripts/check.py`，macOS 与 Linux 可运行 `.venv/bin/python scripts/check.py`。`.github/workflows/checks.yml` 在 windows-latest 上运行同一入口。
