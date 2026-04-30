# 项目简明说明（先看这一页）

## 1. 这个项目到底是做什么的

一句话：  
这是一个 **A 股量化研究与决策支持工具**，用于“选参数、做回测、做风控、输出可解释建议”，不是自动下单系统。

## 2. 项目的输出目标（你最关心）

每次运行后，你会得到 4 类结果：

1. 策略是否达标（`PASS/FAIL`）  
2. 当前风控状态（`NORMAL/WARN/STOP`）  
3. 选股观察清单（Top 列表 + 因子解释）  
4. 分钟级择时信号（`strong_buy/buy/hold/avoid`）

这些结果全部会落盘，方便你做历史对比。

## 3. 你只需要记住的 3 个命令

如果你不想记命令，直接看“3.0 一键启动”。

## 3.0 一键启动（最省事）

1. 先准备 Token（二选一）  
   1) 设置环境变量 `TUSHARE_TOKEN`  
   2) 新建文件 `.secrets/tushare_token.txt`，文件内只放 token 文本
2. 在项目根目录执行一键脚本：`bash start_daily_pipeline.sh`

脚本会自动执行主流程，并默认：

1. `objective=return_first`（收益优先）  
2. 结束日期=今天  
3. 启用 `daily_guard + intraday_ashare`

## A. 一键主流程（推荐）

```bash
python3 scripts/run_quant_daily_pipeline_tushare.py --token 你的token --start 2024-01-01 --end 2026-03-23 --objective return_first --run-daily-guard --run-intraday-ashare --intraday-bootstrap-ashare
```

用途：自动完成日线评估 + 风控 + 分钟级分析。

## B. 只看选股建议

```bash
python3 scripts/run_quant_stock_advice_tushare.py --token 你的token --start 2024-01-01 --end 2026-03-23 --dynamic-universe --universe-size 70 --dynamic-max-symbols 110 --skip-existing
```

用途：更新观察池和持仓建议，不跑全流程。

## C. 只看分钟级信号

```bash
python3 scripts/run_quant_intraday_ashare.py --bootstrap-ashare --frequency 15m --count 240 --top-k 10 --objective return_first
```

用途：对当前观察池做分钟级节奏分析。

## 4. 看哪个文件最省事

先看这 4 个“latest”文件：

1. `reports/quant_mvp/daily_pipeline_latest/pipeline_summary.json`  
2. `reports/quant_mvp/daily_guard_latest.json`  
3. `reports/quant_mvp/stock_advice_latest.json`  
4. `reports/quant_mvp/intraday_advice_latest.json`

如果你想先判断“项目现在成熟到什么程度”，再多看 1 个文件：

5. `reports/quant_mvp/maturity_review_latest.json`

这个文件会回答：

1. 当前属于“研究有效 / 稳健有效 / 仿真有效 / 实盘可用”的哪个阶段
2. 综合评分是多少
3. 当前最主要的优势、短板和下一步建议是什么

如果你想看这套成熟度到底是按什么标准打分的，再看：

6. `docs/maturity-standard-zh.md`

????????????????????

7. `reports/quant_mvp/maturity_review_history.csv`

## 5. 如何快速判断“今天能不能做”

按这个顺序看：

1. `daily_guard_latest.json` 的 `risk_state`
2. 如果是 `STOP`：不新开仓，分钟信号只观察
3. 如果是 `WARN`：小仓位试探
4. 如果是 `NORMAL`：再结合 `stock_advice_latest` 和 `intraday_advice_latest` 执行

## 6. 你可能会困惑的点

`pipeline PASS` 但 `risk_state STOP` 并不矛盾：

1. `pipeline` 看的是策略在回测/样本外/压力下是否总体达标  
2. `daily_guard` 看的是“近期状态”是否恶化  
3. 所以可能“长期可行，但近期不该动”

## 7. 边界说明（重要）

本项目输出是 **研究与决策支持**，不构成任何投资建议。  
实盘前请自行做风险评估、交易规则校验和资金管理。
