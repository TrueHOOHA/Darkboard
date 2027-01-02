# 向 Darkboard 基准框架贡献

Darkboard 是一个本地运行的 AI 盲棋评测框架：固定盲棋文字协议与棋规、版本化 **Public Reference Pools**、本地 **Web Console**。框架不发布排行榜，也不接受成绩提交。

## 本地运行

1. 按 [README](README.md) 安装并启动本地 Darkboard Web Console：

   Windows：

   ```bash
   .venv\Scripts\python -m darkboard
   ```

   macOS / Linux：

   ```bash
   .venv/bin/python -m darkboard
   ```

2. 在“配置 AI”中创建 AI Player。候选 AI 的模型、端点与密钥只留在本地。
3. 在“校准参考池”中用两个或更多 AI 完成校准，再在“评测候选 AI”中评测候选。评分、有效对局数和置信区间显示在本地排行榜。
4. 可选：冻结一个 **Public Rating Version**（见下节），并在“公开基准”页面（`/benchmark`）按该版本运行基准对局。“对局”页面的自由对局不计入公开基准。

## 维护者：冻结 Public Rating Version

新版本的 **Public Reference Pool** 必须可复现。每个参考 AI Player 必须声明明确的量化规格，不能是 `unspecified`，并使用固定模型标识，不能使用浮动 `latest` 别名。`verify_public_benchmark_version` 对非归档版本强制执行这两项检查。

1. 按锁定配置在本地创建两个参考 AI Player，并在“校准参考池”中用它们完成官方校准（需要时调高“每个配对的 Paired Match 组数”）。
2. 准备 `reference-config.json`，包含 `id`、`game_kind`、`reference_players`（两个公开参考配置对象）、`local_player_ids`（参考 ID 到本地 AI Player ID 的映射）与 `rating_version_id`（校准所用的本地评分版本 ID）。
3. 运行冻结命令：

   ```bash
   python -m darkboard.benchmark_ci freeze-benchmark \
     --data-dir var \
     --config reference-config.json \
     --output version.json
   ```

   该命令只收该评分版本下的校准 **Paired Match**，确认对局是在当前协议版本下进行的，用本地裁判事件核对每盘终局原因，重放对局，用现有批量 Elo 引擎冻结平均 1500 的参考分，并校验配置中没有端点或密钥字段。冻结分必须与本地校准结果一致。`--catalog` 可以指向另一份目录文件；不传时检查包内目录。
4. 将输出版本对象加入 `src/darkboard/benchmark_data/benchmarks.json` 的 `versions` 列表，作为非归档条目。已冻结版本不可原地修改；棋规、参考池、模型或协议变化必须创建新的版本 ID。

归档版本保留在目录中供审计，并从本机“公开基准”页面隐藏。

## 保密边界

不要把 API 密钥、端点地址、对话文本或本地运行数据写进 issue、提交文件或 commit message。公开 GitHub 会保留推送历史。

## 仓库检查

在仓库根目录运行单一检查入口：

```bash
python scripts/check.py
```

该入口依次运行 ruff check、ruff format --check、strict mypy、pytest、行尾检查与敏感数据扫描。Windows 可直接运行 `.venv/Scripts/python scripts/check.py`，macOS 与 Linux 可运行 `.venv/bin/python scripts/check.py`。`.github/workflows/checks.yml` 在 windows-latest 上运行同一入口。
