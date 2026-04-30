# A股量化项目文档

本文档包含：
- 项目目录结构说明
- 用户安装与使用手册
- 常见运行场景与排障建议

## 1. 项目概述

本项目是一个基于 Python 的 A 股量化研究与回测工程，核心能力包括：
- 日线数据回测（样例数据 / Tushare 数据）
- 选股与调仓（周频/ 月频）
- A股交易约束（T+1、涨跌停、停牌、整手）
- 成本模型（手续费、印花税、滑点、非线性冲击成本）
- 风险控制（行业约束、基准偏离约束、目标波动率、回撤分档降仓）
- 参数搜索（Grid Search）
- 样本外验证（Walk-forward）
- 成本压力测试（Stress Test）

## 2. 目录结构说明

下面是当前仓库的核心目录说明（按功能分组）：

```text
codex_project/
├─ quant_mvp/                    # 量化核心模块
│  ├─ backtest.py                # 回测引擎（交易执行、约束、成本、风险控制）
│  ├─ config.py                  # 回测参数配置
│  ├─ data.py                    # CSV数据加载
│  ├─ models.py                  # 数据结构定义（K线Bar等）
│  ├─ strategy.py                # 选股信号（当前为动量）
│  ├─ report.py                  # 绩效与基准对比计算
│  ├─ sample_data.py             # 样例数据生成
│  └─ tushare_data.py            # Tushare数据拉取、股票池、行业映射
│
├─ scripts/                      # 执行入口脚本
│  ├─ run_quant_mvp.py           # 本地样例数据回测入口
│  ├─ run_quant_mvp_tushare.py   # Tushare单次回测入口
│  ├─ run_quant_grid_tushare.py  # 参数网格搜索
│  ├─ run_quant_walkforward_tushare.py  # Walk-forward滚动验证
│  ├─ run_quant_stress_tushare.py       # 成本压力测试与稳健性排序
│  └─ __init__.py                # 脚本包标记文件
│
├─ data/quant_mvp/               # 本地数据目录（CSV）
│  ├─ daily/                     # 样例数据
│  └─ tushare_daily/             # Tushare下载数据
│
├─ reports/quant_mvp/            # 结果输出目录
│  ├─ tushare_run_<date>.md/json # 单次回测报告
│  ├─ grid_results.csv           # 网格搜索结果
│  ├─ walkforward_results.csv    # Walk-forward结果
│  ├─ stress_detail.csv          # 压力测试明细
│  └─ stress_summary.csv         # 压力测试汇总/稳健性排序
│
├─ tests/                        # 单元测试
├─ docs/                         # 文档目录（本文件在这里）
│  ├─ parameter-dictionary-zh.md # 参数字典手册
│  ├─ factor-scheduling-zh.md    # 因子调度与运行频率规则
│  ├─ strategy-transparency-zh.md # 策略透明度文档
│  └─ CHANGELOG.md               # 变更日志
├─ pyproject.toml                # 项目配置
└─ README.md                     # 仓库入口说明
```

## 3. 环境准备

### 3.1 Python版本
- 建议 Python 3.10+

### 3.2 安装依赖
如果仅跑样例回测，默认依赖即可。
如果使用 Tushare，请安装：

```bash
pip install tushare
```

### 3.3 配置 Tushare Token
PowerShell 示例：

```powershell
$env:TUSHARE_TOKEN="你的token"
```

也可在命令行通过 `--token` 传入。

## 4. 快速开始（用户手册）

### 4.1 最快运行：样例数据回测

```bash
python scripts/run_quant_mvp.py
```

说明：
- 该脚本不走 argparse 参数体系，直接运行。
- 若 `data/quant_mvp/daily` 没有 CSV，会自动生成样例数据。

### 4.2 Tushare 单次回测

```bash
python scripts/run_quant_mvp_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 20 --dynamic-max-symbols 40 --lookback 20 --top-n 8 --max-weight 0.15 --max-industry-weight 0.30 --industry-dev-cap 0.10 --rebalance-freq weekly --lot-size 100 --stamp-duty 0.0005 --impact-coeff 0.0005 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --max-turnover-per-rebalance 0.5 --target-vol-annual 0.25
```

价格口径说明：
- 默认使用 `qfq` 前复权价格。
- 可通过 `--price-adjustment qfq|hfq|none` 显式指定价格口径。
- 若切换价格口径，建议重新拉取对应本地 CSV，避免混用历史缓存。

输出：
- 控制台打印关键绩效
- 文件输出到 `reports/quant_mvp/tushare_run_<date>.md/json`
- 同时额外输出统一归档文件：`reports/quant_mvp/tushare_run_archive_<run_id>.md/json`

全深交所分批示例（推荐）：

```bash
python scripts/run_quant_mvp_tushare.py --all-sz --batch-size 300 --batch-index 0 --skip-existing --start 2025-01-01 --end 2026-03-20
```

说明：
- `--all-sz`：使用全部深交所在市股票。
- `--batch-size/--batch-index`：按批次运行，避免单次任务过大。
- `--skip-existing`：已下载 CSV 不重复拉取，支持断点续跑。

### 4.3 参数网格搜索

```bash
python scripts/run_quant_grid_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 20 --dynamic-max-symbols 40 --lookbacks 10,20 --top-n-list 6,8 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --target-vol-annual 0.25 --out reports/quant_mvp/grid_results.csv
```

输出：
- `reports/quant_mvp/grid_results.csv`
- 控制台打印当前最优参数组合
- 同时额外输出归档文件：`reports/quant_mvp/grid_run_<run_id>.md/json`

### 4.4 Walk-forward（滚动样本外验证）

```bash
python scripts/run_quant_walkforward_tushare.py --start 2024-01-01 --end 2026-03-20 --dynamic-universe --universe-size 20 --dynamic-max-symbols 40 --lookbacks 10,20 --top-n-list 6,8 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --train-months 12 --test-months 3 --target-vol-annual 0.25 --out reports/quant_mvp/walkforward_results.csv
```

输出：
- `reports/quant_mvp/walkforward_results.csv`
- 同时额外输出归档文件：`reports/quant_mvp/walkforward_run_<run_id>.md/json`

### 4.5 成本压力测试（推荐）

```bash
python scripts/run_quant_stress_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 15 --dynamic-max-symbols 30 --lookbacks 10,20 --top-n-list 6 --max-weight-list 0.10 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --fee-rates 0.0003,0.0005,0.0008 --slippage-rates 0.0005,0.0010,0.0015 --stamp-duties 0.0005,0.0005,0.0005 --impact-coeffs 0.0,0.0005,0.0010 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --target-vol-annual 0.25
```

输出：
- `reports/quant_mvp/stress_detail.csv`：逐场景明细
- `reports/quant_mvp/stress_summary.csv`：跨场景稳健性排名
- 同时额外输出归档文件：`reports/quant_mvp/stress_run_<run_id>.md/json`

### 4.6 自动调参（推荐）

```bash
python scripts/run_quant_auto_tune_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 20 --dynamic-max-symbols 40 --lookbacks 10,20 --top-n-list 6,8 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --top-k 8
```

输出：
- `reports/quant_mvp/auto_tune_candidates_<run_id>.csv`：候选参数评估明细
- `reports/quant_mvp/auto_tune_best_params_<run_id>.json`：最优参数文件
- `reports/quant_mvp/auto_tune_best_params_latest.json`：最新参数快照
- `reports/quant_mvp/auto_tune_run_<run_id>.md/json`：自动调参归档报告

统一索引：
- 所有归档会自动登记到 `reports/quant_mvp/run_registry.csv`，用于后续批量对比分析。

## 5. 参数说明（用户高频关注）

### 5.1 股票池相关
- `--symbols`：手工股票池（逗号分隔）
- `--dynamic-universe`：按月快照聚合股票池
- `--universe-size`：每次快照入选数
- `--dynamic-max-symbols`：动态股票池最终上限

### 5.2 组合与约束
- `--top-n`：持仓数量
- `--max-weight`：单票权重上限
- `--max-industry-weight`：单行业权重上限
- `--industry-dev-cap`：相对基准行业最大超配

### 5.3 成本与执行
- `--stamp-duty`：卖出印花税
- `--impact-coeff / --impact-power`：基础冲击成本
- `--impact-adv-*`：流动性分层冲击（与 ADV 相关）
- `--max-adv-participation`：单次调仓单票交易额占 ADV 的上限
- `--max-turnover-per-rebalance`：单次调仓总换手上限

### 5.4 风险控制
- `--target-vol-annual`：目标年化波动率
- `--drawdown-soft-threshold / --drawdown-hard-threshold`：回撤阈值
- `--drawdown-soft-exposure / --drawdown-hard-exposure`：回撤触发后的仓位比例

## 6. 结果解读建议

- `tushare_run_<date>.md/json`：看单次策略表现与基准超额
- `grid_results.csv`：看参数敏感性，不只看第一名
- `walkforward_results.csv`：看样本外稳定性
- `stress_summary.csv`：优先选择 `robust_score` 高、`std_sharpe` 低、`worst_drawdown` 可接受的组合

## 7. 常见问题与排障

### 7.1 提示缺少 token
- 处理：设置 `TUSHARE_TOKEN` 或使用 `--token`

### 7.2 股票池为空
- 处理：
  - 放宽 `--min-amount` / `--min-turnover`
  - 减小 `--min-list-days`
  - 直接传 `--symbols`

### 7.3 回测结果差异较大
- 原因可能包括：
  - 成本参数变化（尤其冲击成本）
  - 股票池动态变化
  - 风险参数（vol target / drawdown）触发频率不同

### 7.4 结果文件在哪里
- 默认在 `reports/quant_mvp/`

## 8. 推荐使用流程

1. 先跑 `run_quant_mvp_tushare.py` 验证链路和结果合理性
2. 跑 `run_quant_grid_tushare.py` 找候选参数
3. 跑 `run_quant_walkforward_tushare.py` 做样本外筛选
4. 跑 `run_quant_stress_tushare.py` 做成本鲁棒性检验
5. 选“样本外稳定 + 成本稳健”组合作为生产候选

## 9. 策略文件记录文档

- 若需查看“每个策略文件的策略、原理、实现逻辑、输出、结果解释、衡量标准”，请参考：
  - `docs/strategy-file-records.md`

## 10. 每日守护流程（新增）

新增脚本：`scripts/run_quant_daily_guard_tushare.py`

作用：
1. 从 `auto_tune_best_params_latest.json` 读取最新参数。
2. 将参数冻结 `N` 天，防止频繁改参导致过拟合。
3. 结合近期夏普/回撤输出风险状态：`NORMAL / WARN / STOP`。
4. 输出当日建议等级：`中高置信 / 中性置信 / 轻仓观察 / 暂停交易`。

示例命令：

```bash
python scripts/run_quant_daily_guard_tushare.py \
  --token <你的token> \
  --start 2023-01-01 \
  --end 2026-03-20 \
  --force-refresh-freeze \
  --skip-existing
```

输出文件：
1. `reports/quant_mvp/daily_guard_<run_id>.md/json`：每日评估归档。
2. `reports/quant_mvp/daily_guard_latest.md/json`：最近一次评估快照。
3. `reports/quant_mvp/param_freeze_state.json`：冻结参数与冻结截止日。
4. `reports/quant_mvp/daily_execution_plan_<run_id>.md/json`：次日执行清单（是否允许开仓、目标仓位、操作说明）。
5. `reports/quant_mvp/daily_execution_plan_latest.md/json`：最新次日执行清单。

## 11. 一键日常流水线（新增）

新增脚本：`scripts/run_quant_daily_pipeline_tushare.py`

流程：
1. （可选）自动调参（默认包含多因子权重）
2. 门槛评估（单次/滚动/压力）
3. 若“单次最大回撤”超线且失败项不超过3个，自动触发多方案纠偏重跑（权重/行业/持仓数/调仓频率小网格）
4. （可选）每日守护与次日执行清单
5. 输出汇总报告

示例命令：

```bash
python scripts/run_quant_daily_pipeline_tushare.py \
  --token <你的token> \
  --start 2023-01-01 \
  --end 2026-03-20 \
  --run-auto-tune \
  --run-daily-guard

# 若区间较短，可缩短 WF 窗口避免“无有效窗口”
python scripts/run_quant_daily_pipeline_tushare.py \
  --token <你的token> \
  --start 2025-01-01 \
  --end 2025-12-31 \
  --wf-train-months 6 \
  --wf-test-months 2 \
  --correction-max-profiles 2
```

输出目录：
1. `reports/quant_mvp/daily_pipeline_<run_id>/`：本次流水线全量结果与日志。
2. `reports/quant_mvp/daily_pipeline_latest/pipeline_summary.md/json`：最新汇总快照。
