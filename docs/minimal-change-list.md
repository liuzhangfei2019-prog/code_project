# 最小可提交变更清单

说明：该清单默认排除 `reports/quant_mvp` 运行产物。

## 代码文件
- `quant_mvp/`
- `scripts/`

## 测试文件
- `tests/`

## 文档与配置
- `docs/`
- `README.md`
- `.gitignore`

## 可选基础设施文件
- `start_daily_pipeline.cmd`
- `scripts/run_daily_oneclick.ps1`

## 建议提交策略
- 第1个提交：核心代码 + 测试（`quant_mvp/` + `scripts/` + `tests/`）。
- 第2个提交：文档更新（`docs/` + `README.md`）。
- 第3个提交：工程配置（`.gitignore`、启动脚本等，可选）。

## 建议 add 命令（不包含 reports）
- `git add quant_mvp scripts tests`
- `git add docs README.md .gitignore`
- 如需包含启动脚本再执行：`git add start_daily_pipeline.cmd scripts/run_daily_oneclick.ps1`

## 建议排除
- `reports/quant_mvp/**`（运行产物，已由 `.gitignore` 默认忽略）。
- `.cache/`（临时缓存）。
