# Changelog

记录口径变更与破坏性变更（按日期倒序）。

## 2026-03-28

### 阶段 D 建议输出分层与合规边界（投资建议级路线图）

#### 审计日志
- 新增 `quant_mvp/audit_log.py`：
  - `build_audit_entry()`: 构建审计记录（数据版本/参数哈希/风险状态/生成时间/模型版本）。
  - `append_audit_log()`: JSONL 格式追加写入，自动截断超过 2000 条的旧记录。
  - `load_audit_log()`: 按类型/数量查询审计记录。
  - `query_audit_by_symbol()`: 按标的追溯审计历史。

#### 投资者适当性
- 新增 `quant_mvp/suitability.py`：
  - `InvestorProfile`: 投资者画像（风险承受力/资金规模/回撤上限/持有周期/经验年限）。
  - `PROFILE_TEMPLATES`: 预定义保守/中等/激进三种投资者模板。
  - `classify_risk_level()`: 根据回撤/夏普/风控状态输出 low/medium/high/very_high。
  - `check_suitability()`: 多维度适当性检查（回撤承受/资金容量/调仓频率/风险等级/经验匹配）。
  - `format_suitability_report()`: Markdown 适当性报告。

#### 建议输出分层
- 新增 `quant_mvp/advice_policy.py`：
  - `scan_forbidden_phrases()` + `sanitize_text()`: 违规用语扫描与清洗（保证收益/稳赚不赔/零风险等）。
  - `build_internal_report()`: 内部研究版（保留全部参数与信号细节）。
  - `build_external_report()`: 对外简化版（剥离参数/仅保留方向性建议/附免责声明）。
  - `require_approval()`: 人工确认标记（pending → approved/rejected）。
  - `save_layered_reports()`: 同时保存 `*_internal_latest.json` 和 `*_external_latest.json`。

#### 流程集成
- `run_quant_daily_guard_tushare.py`: 每日守护完成后自动追加审计日志 + 生成分层输出。
- `run_quant_stock_advice_tushare.py`: 选股建议完成后自动追加审计日志 + 生成分层输出。

#### 测试
- 新增 `tests/test_audit_log.py`（10 tests）：构建/追加/查询/截断/按标的检索。
- 新增 `tests/test_suitability.py`（15 tests）：风险分类/适当性匹配/回撤/容量/频率/经验。
- 新增 `tests/test_advice_policy.py`（13 tests）：违规扫描/分层输出/审批/序列化。

### 阶段 B 执行仿真闭环（投资建议级路线图）

#### 订单状态机
- 新增 `quant_mvp/order_state.py`：
  - 完整状态生命周期：NEW → SUBMITTED → PARTIAL_FILLED → FILLED / CANCELLED / REJECTED。
  - 严格的非法转换拦截（`InvalidTransitionError`）。
  - 成交回报自动累计加权均价与手续费。
  - `Fill` 成交回报数据类。

#### 券商适配层
- 新增 `quant_mvp/broker.py`：
  - `BrokerAdapter` 抽象基类：统一的下单/撤单/查询/持仓/现金接口。
  - `PaperBroker` 模拟券商实现：
    - A 股涨跌停/停牌拒单。
    - T+1 规则（当日买入不可当日卖出）。
    - 风控 STOP 状态阻断买入委托。
    - 可配置的部分成交比例（`fill_ratio`）和随机拒单概率。
    - 滑点与手续费/印花税模型。

#### 纸上交易执行引擎
- 新增 `quant_mvp/execution.py`：
  - `PaperTradingEngine`：目标持仓→差异计算→先卖后买→批量执行。
  - 失败重试机制（`max_retries`）。
  - 人工中止开关（`halt()` / `resume()`）。
  - 执行日志记录。
  - 结果保存为 `paper_trade_latest.json`。

#### 交易对账
- 新增 `quant_mvp/reconciliation.py`：
  - `reconcile_positions()`: 目标 vs 实际持仓对比，检测超持/欠持/意外持仓。
  - `format_reconciliation_md()`: Markdown 对账报告。
  - `save_reconciliation_report()`: JSON 持久化。

#### 纸上交易脚本
- 新增 `scripts/run_quant_paper_trade.py`：
  - 读取 `stock_advice_latest.json` + `daily_execution_plan_latest.json`。
  - 通过 `PaperBroker` 模拟执行调仓。
  - 自动对账并保存 `reconciliation_latest.json`。
  - 维护跨日账户状态（`paper_trade_state.json`）。

#### 测试
- 新增 `tests/test_order_state.py`（16 tests）：状态转换、成交回报、非法操作。
- 新增 `tests/test_broker.py`（14 tests）：买卖、T+1、风控拦截、涨跌停、部分成交。
- 新增 `tests/test_execution.py`（18 tests）：执行引擎、对账模块、先卖后买、中止开关。

## 2026-03-27

### 阶段 A 研究可信度补强（投资建议级路线图）

#### 日期范围与股票池扩展
- `run_quant_daily_pipeline_tushare.py`: 默认 start 从 `2023-01-01` → `2020-01-01`、end 更新至 `2026-03-27`；`dynamic_max_symbols` 从 110 → 200。
- `run_quant_auto_tune_tushare.py`: 默认 start 从 `2023-01-01` → `2020-01-01`、end 更新至 `2026-03-27`；`dynamic_max_symbols` 从 120 → 200。
- Pipeline 现在将 `--train-months` / `--test-months` 参数传递给 auto-tune（之前遗漏）。
- 数学推算：start=2020-01-01 + train=12 + test=3 → 最多可产生 **21+** 个 OOS 窗口（之前仅 1~9 个）。

#### OOS 窗口数量门槛
- `_gate_thresholds()`: 新增 `oos_window_count` 门槛指标，return_first 和 balanced 模式均要求 ≥4 个 OOS 窗口。
- `_gate_rows()`: 新增 `oos_window_count` 参数。
- `_load_walkforward_metrics()`: 返回值从 5-tuple 扩展为 6-tuple（增加 `oos_window_count`）。

#### 运行期监控模块
- 新增 `quant_mvp/runtime_monitor.py`：
  - `detect_strategy_drift()`: 基于滚动夏普 vs 基线夏普的策略漂移检测。
  - `compute_position_utilization()`: 仓位利用率计算（实际持仓/目标 top_n）。
  - `build_ic_tracking_record()` + `append_ic_tracking_history()`: IC/IR 连续追踪与历史 CSV 输出。
  - `run_runtime_verification()`: 综合运行期验证（漂移+仓位+IC，输出 ok/warning/critical）。
  - `save_runtime_verification()`: 输出 `runtime_verification_latest.json/md`。

#### 运行期验证集成
- `run_quant_daily_guard_tushare.py`: 每日守护完成后自动执行：
  - 所有因子 IC/IR 分析并追加到 `ic_tracking_history.csv`。
  - 策略漂移检测 + 仓位利用率检查。
  - 输出 `runtime_verification_latest.json/md`。

#### 测试
- 新增 `tests/test_runtime_monitor.py`：9 个测试覆盖漂移检测、仓位利用率、IC 追踪、综合验证。
- 全部 144 个测试通过。

## 2026-03-25

### 策略信号增强
- `strategy.py`: 新增 `_compute_mean_reversion_score()` 短期反转因子，`_apply_signal_blend()` 信号混合函数，`compute_market_regime()` 基于横截面广度的市场环境识别（bull/bear/neutral）。
- `compute_momentum()`/`compute_momentum_from_cache()`: 支持动量+反转混合信号模式。

### 市场环境适应
- `backtest.py`: 回测引擎支持市场环境过滤，在熊市/震荡市自动降低暴露度（`enable_regime_filter`）。
- `config.py`: 新增 6 个参数：`enable_regime_filter`、`regime_lookback_days`、`regime_bear_exposure`、`regime_neutral_exposure`、`enable_mean_reversion`、`mean_reversion_lookback`、`mean_reversion_weight`、`signal_score_min_threshold`。

### 参数稳定性集成
- `run_quant_auto_tune_tushare.py`: 自动调参完成后自动执行参数稳定性分析，结果写入 `param_stability` 字段。

### 策略容量修复
- `run_quant_stock_advice_tushare.py`: 修复容量估算在风控 STOP 状态下返回 "unavailable" 的问题，改用名义暴露（1.0）计算容量。

### 测试
- `test_strategy_signal.py`: 新增 5 个测试：反转因子偏好、反转权重零退化、牛市/熊市/震荡市环境识别。

## 2026-03-24

### 六因子扩展
- `config.py`: 新增 `factor_weight_institutional`(默认0.0) 和 `factor_weight_chip`(默认0.0) 两个参数。
- `tushare_data.py`: 新增 `_fetch_northbound_flow`、`_fetch_margin_sentiment`、`_fetch_hsgt_institution_flow` 三个数据获取函数；`build_multifactor_scores()` 返回从 3 维扩展为 5 维（fundamental/event/alternative/institutional/chip）。
- `strategy.py`: `compute_momentum()` 评分公式从 4 项扩展为 6 项。
- 全部 6 个 CLI 脚本（mvp/auto_tune/walkforward/stress/daily_pipeline/stock_advice）同步新增 `--factor-weight-institutional` 和 `--factor-weight-chip` 参数。
- `run_quant_daily_pipeline_tushare.py`: 纠偏 profiles 增加 institutional/chip 权重扰动。
- `run_quant_stock_advice_tushare.py`: 评分公式和观察清单展示扩展至 6 因子。

### 文档
- 新增 `docs/factor-scheduling-zh.md`：因子调度规则、运行频率、API 限频与三层调度架构。
- 更新 `docs/parameter-dictionary-zh.md`：新增 `factor_weight_institutional` 和 `factor_weight_chip` 参数说明。

## 2026-03-23

### 安全与正确性修复
- `config.py`: `max_adv_participation` 默认值从 1.0 改为 0.25，`max_turnover_per_rebalance` 从 1.0 改为 0.5，与实际 pipeline 用参一致。
- `backtest.py`: 买入执行后增加现金下界保护，防止冲击成本导致负现金。
- `tushare_data.py`: 基本面/事件因子加载的宽泛 `except Exception: pass` 改为具体异常类型并记录日志。
- `data.py`: 加载 CSV 时增加重复日期检测与价格一致性校验（`close<=0`, `high<low`）。
- `run_quant_intraday_ashare.py`, `run_quant_stock_advice_tushare.py`: 编码修复与导入的异常捕获收窄为具体类型。

### 可观测性
- 核心模块 (`backtest`, `report`, `data`, `tushare_data`, `archive`) 引入 Python `logging`，为后续结构化日志打基础。
- `archive.py`: 归档文件自动写入 git commit 短哈希 (`code_version` 字段)，支持溯源。
- `run_quant_auto_tune_tushare.py`: 增加 OOS 异常检测（胜率100%/夏普>2.5/窗口<3 时输出警告）。

### 分析能力增强
- `report.py`: 新增 Sortino Ratio、Calmar Ratio、最大连续亏损天数指标。
- `report.py`: `BenchmarkComparison` 新增 Information Ratio（超额日收益/跟踪误差，年化）。
- `backtest.py`: 回测结束后输出策略容量估算（基于 ADV 约束，含 0.6 安全折扣）。

### 测试
- 新增边界测试：单票场景、全部涨停、空选股池、负现金保护。

## Unreleased
- TBD
