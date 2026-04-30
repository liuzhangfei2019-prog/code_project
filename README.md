# A股量化 MVP 项目

本仓库聚焦 A 股量化研究与回测，支持样例数据回测、Tushare 数据回测、参数网格搜索、Walk-forward 样本外验证与压力测试。

## 快速开始

1. 安装依赖

```bash
python3 -m pip install -e .[quant,ui]
```

2. （可选）设置 Tushare Token

```bash
export TUSHARE_TOKEN="你的token"
```

3. 运行样例回测

```bash
python3 scripts/run_quant_mvp.py
```

4. 运行 Tushare 回测

```bash
python3 scripts/run_quant_mvp_tushare.py --start 2023-01-01 --end 2026-03-19
```

说明：
- Tushare 主链路默认使用 `qfq` 前复权价格口径。
- 如需切换，可显式传入 `--price-adjustment qfq|hfq|none`。

5. 一键运行主流程

```bash
bash start_daily_pipeline.sh
```

6. 启动 Web UI

```bash
bash start_webui.sh
# 停止服务：
bash stop_webui.sh
```

## 常用命令

- 运行测试：`python3 -m pytest -q`
- 参数网格：`python3 scripts/run_quant_grid_tushare.py --start 2023-01-01 --end 2026-03-19`
- Walk-forward：`python3 scripts/run_quant_walkforward_tushare.py --start 2021-01-01 --end 2026-03-19`
- 压力测试：`python3 scripts/run_quant_stress_tushare.py --start 2025-01-01 --end 2026-03-19`
- 自动调参：`python3 scripts/run_quant_auto_tune_tushare.py --start 2023-01-01 --end 2026-03-19 --dynamic-universe`

## 文档

- 项目简明说明（推荐先看）：[docs/simple-guide-zh.md](docs/simple-guide-zh.md)
- 投资建议级升级路线图：[docs/investment-adviser-roadmap-zh.md](docs/investment-adviser-roadmap-zh.md)
- 投资建议能力评测报告：[docs/investment-readiness-assessment.md](docs/investment-readiness-assessment.md)
- 策略透明化说明（逻辑原理与边界）：[docs/strategy-transparency-zh.md](docs/strategy-transparency-zh.md)
- 参数字典手册（参数含义与调参方向）：[docs/parameter-dictionary-zh.md](docs/parameter-dictionary-zh.md)
- 项目设计文档：[docs/quant-mvp.md](docs/quant-mvp.md)
- 用户使用手册：[docs/quant-user-guide.md](docs/quant-user-guide.md)
- 策略文件记录：[docs/strategy-file-records.md](docs/strategy-file-records.md)
- 上线前检查清单：[docs/go-live-checklist.md](docs/go-live-checklist.md)
- Web UI 使用说明：[docs/webui-guide-zh.md](docs/webui-guide-zh.md)
