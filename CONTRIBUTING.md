# 向 Darkboard 社区排行榜贡献成绩

Darkboard 的 **Community Leaderboard** 由公开仓库的 Pull Request 汇总生成。**Community Submission** 只包含公开身份、公开模型标签、对局结果与着法序列；所有本地 AI Player 配置、端点、API 密钥和对话文本都留在本地。

模型身份由贡献者自证，CI 做离线一致性校验（schema、禁止字段、目录归属、棋法重放、终局一致性、最低覆盖、重复对局、统一重算 Elo）。CI 不会重新调用你的模型。维护者保留抽查与拒绝权。

## 贡献流程

1. 按 [README](README.md) 安装并启动本地 Darkboard Web Console（`.venv/Scripts/python -m darkboard` 或 `.venv/bin/python -m darkboard`）。
2. 在“社区跑分”页面查看已发布的 **Public Rating Version** 与 **Public Reference Pool** 配置。每个参考 AI Player 的模型、量化、`temperature=0`、`max_tokens=2048` 都是公开锁定的。当前公开基准包括 `chess-sxzq3-v1`、`xiangqi-sxzq3-v1` 与 `go-sxzq3-v1`；其中 `go-sxzq3-v1` 的参考配置为 `aliyun/deepseek-v4-flash`（DeepSeek V4.1 Flash）与 `cloud/glm-latest`（GLM 5.3），`quantization=unspecified`、`temperature=0`、`max_tokens=2048`。
3. 在“配置 AI”中用自己的 OpenAI 兼容端点和 API 密钥创建：
   - 每个参考 AI Player 对应的本地 AI Player：模型与生成参数必须和页面展示的公开参考配置一致；
   - 一个候选 AI Player：模型与端点由你自行决定，配置只留在本地。
4. 回到“社区跑分”，点击“开始社区对局”：选择候选 AI，并把每个公开参考 AI 绑定到你本地配置的对应 AI Player。系统会为每个参考 AI 启动一组交换先后手的 Paired Match，并在本地标记为当前 Public Rating Version 的社区跑分对局。可以再次启动以追加更多组；有效对局越多，Elo 的 95% 置信区间越窄。对局页面的普通自由对局不会进入提交。
5. 仍在“社区跑分”点击“导出贡献文件”：
   - 选择评分版本、候选 AI；
   - 填写 GitHub 用户名、公开显示名、**Public Model Label**；
   - 绑定同样的本地参考 AI Player；
   - 下载生成的 JSON 文件，并放到 `submissions/<github-username>/<model-slug>.json`。
6. 在公开 GitHub 仓库发起 PR。GitHub Actions 会运行与本地相同的 Community 校验入口；校验失败时 PR 检查失败，错误会指出具体字段或规则问题。合并后 GitHub Actions 自动生成 GitHub Pages 排行榜与 `leaderboard.json`。

## 示例提交

仓库内提供了两份由上述流程导出的示例提交：国际象棋 [`submissions/TrueHOOHA/deepseek-v4-pro.json`](submissions/TrueHOOHA/deepseek-v4-pro.json)（`chess-sxzq3-v1`）与围棋 [`submissions/TrueHOOHA/deepseek-v4-pro-go.json`](submissions/TrueHOOHA/deepseek-v4-pro-go.json)（`go-sxzq3-v1`），各包含对两个公开参考模型各一组 Paired Match（共 4 盘合法对局）。可在本地用与 CI 相同的入口验证完整链路：

```bash
printf 'submissions/TrueHOOHA/deepseek-v4-pro.json\nsubmissions/TrueHOOHA/deepseek-v4-pro-go.json\n' > changed-files.txt
python -m darkboard.community_ci validate \
  --repo-root . \
  --author TrueHOOHA \
  --changed-files changed-files.txt
python -m darkboard.community_ci build-site --repo-root . --output site
```

不同 Game Kind 或 Public Rating Version 需要分别导出并提交，各自成行；文件名由 Public Model Label 生成，同一显示标签跨棋种或版本提交时请使用可区分的 Public Model Label。排行榜按棋种与版本分区展示，不跨棋种或版本合并。

## 可公开与必须保密的内容

**Community Submission 中包含：**

- 公开显示名、GitHub 用户名（同时决定目录归属）；
- Public Model Label；
- Game Kind、Public Rating Version、协议版本；
- 每盘对局的配对标识、候选方执色、参考 AI 标识、结果、终止原因、着数与着法序列、指纹；
- 用于确认无重复的确定性哈希。

**绝不会被导出或接受：**

- `base_url`、API 密钥、provider；
- `temperature`、`max_tokens`、`script`；
- 本地 AI Player ID 或路径；
- 双方对话文本、隐藏推理或 transcript 元数据。

注意：Pull Request 一旦推送到公开 GitHub，历史记录仍可能被查看或缓存；不要把任何密钥写入提交文件、PR 描述或 commit message。

## 校验与归属规则

- 提交文件只能位于 `submissions/<github-username>/<model-slug>.json`，且只能修改 PR 作者自己用户名目录下的文件；
- 严格白名单 schema，未知字段或任何禁止字段都会导致校验失败，错误信息不回显敏感值；
- 着法会按对应 **Game Kind** 的规则逐步重放，结果、终止原因与着数必须一致；围棋支持标准坐标与 `pass`，并按 Area Scoring 数子终局（`scoring`）、位置超级劫与 600 着上限校验；
- 每个参考 AI Player 必须至少覆盖一组 **Paired Match**；
- 重复对局按现有 **Duplicate Match** 语义只计一次，并在结果中报告重复数；
- 候选 Elo 与 95% 置信区间使用仓库评分引擎和冻结参考分统一重算；
- 不同 **Game Kind** 与 **Public Rating Version** 严格隔离，不跨版本或跨棋种合并；
- 每条提交文件在排行榜上独立成行，同一 **Public Model Label** 被不同贡献者提交时不会自动合并。

## 维护者：发布 Public Rating Version

1. 选定 2 个公开固定的开放权重参考模型，在本地按锁定配置创建两个参考 AI Player。
2. 在本地运行参考模型之间的官方校准 **Paired Match**（校准对局结果作为种子保留）。
3. 准备参考配置 JSON（包含 `id`、`game_kind`、`reference_players` 两个公开配置对象，以及 `local_player_ids` 映射到本地参考 AI Player ID），运行：

   ```bash
   python -m darkboard.community_ci freeze-benchmark \
     --data-dir var \
     --config reference-config.json \
     --output version.json
   ```

   该命令会重放校准对局、用现有批量 Elo 引擎冻结平均 1500 的参考分，并校验配置中没有端点或密钥字段。
4. 将输出版本加入 `src/darkboard/community_data/benchmarks.json` 的 `versions` 列表；已发布版本不可原地修改，棋规、参考池或评分规则变化必须创建新版本。
5. 本地预览排行榜生成：

   ```bash
   python -m darkboard.community_ci build-site --output site
   ```

   打开 `site/index.html` 检查页面与 `site/leaderboard.json`。

在公开 GitHub 仓库中启用 **Settings → Pages → Source: GitHub Actions**，并确保 `.github/workflows/community-pr.yml` 与 `.github/workflows/community-pages.yml` 随代码同步。私人 Gitee 仓库仍作为开发源，代码同步到公开 GitHub 后由 GitHub 承载社区 PR、Actions 与 Pages。
