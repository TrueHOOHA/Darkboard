## 变更确认

- [ ] 已运行 `python scripts/check.py` 并全部通过
- [ ] 没有提交 `base_url`、API 密钥、provider、生成参数、本地 AI Player ID、本地路径或对话文本
- [ ] 修改 `results/` 时，文件位于 `results/<public-rating-version-id>/<model-slug>.json`，且对应 Public Rating Version 未归档
- [ ] 基准成绩由维护者通过 `python -m darkboard.benchmark_ci publish-result` 发布
