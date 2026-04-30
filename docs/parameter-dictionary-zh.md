# 参数字典（中文）

本文档与当前代码保持一致，覆盖 `quant_mvp` 主要可调参数。

## 1. 多因子参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `enable_multifactor` | `False` | 是否启用多因子综合打分 |
| `signal_weight_momentum` | `1.0` | 技术动量分数权重 |
| `factor_weight_fundamental` | `0.0` | 基本面因子权重 |
| `factor_weight_event` | `0.0` | 事件因子权重 |
| `factor_weight_alternative` | `0.0` | 另类因子权重（量价/资金流/筹码代理） |
| `factor_weight_institutional` | `0.0` | 机构行为因子权重（北向/融资/沪深港通） |
| `factor_weight_chip` | `0.0` | 筹码分布因子权重（主力资金流/筹码集中/股东户数） |

说明：
- 上述字段定义在 `BacktestConfig`，见 `quant_mvp/config.py`。
- 实际打分使用位置见 `quant_mvp/strategy.py`。

## 2. 组合与执行参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `lookback_days` | `20` | 动量回看窗口 |
| `top_n` | `8` | 持仓股票数量 |
| `max_weight_per_stock` | `0.15` | 单票权重上限 |
| `max_industry_weight` | `1.0` | 行业权重上限 |
| `rebalance_frequency` | `weekly` | 调仓频率（`weekly/monthly`） |
| `max_turnover_per_rebalance` | `0.5` | 单次调仓最大换手 |
| `lot_size` | `100` | 最小交易手数 |

## 3. 成本与冲击参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `fee_rate` | `0.0003` | 双边佣金 |
| `stamp_duty_rate` | `0.0005` | 卖出印花税 |
| `slippage_rate` | `0.0005` | 固定滑点 |
| `impact_coeff` | `0.0` | 冲击成本系数 |
| `impact_power` | `1.2` | 冲击成本幂次 |
| `max_adv_participation` | `0.25` | ADV 参与率上限 |

## 4. 风控参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `target_vol_annual` | `0.0` | 目标年化波动（0 表示关闭） |
| `min_exposure` | `0.2` | 最低风险暴露 |
| `max_exposure` | `1.0` | 最高风险暴露 |
| `drawdown_soft_threshold` | `-0.10` | 软阈值回撤 |
| `drawdown_soft_exposure` | `0.7` | 软阈值暴露 |
| `drawdown_hard_threshold` | `-0.20` | 硬阈值回撤 |
| `drawdown_hard_exposure` | `0.4` | 硬阈值暴露 |

## 5. 市场环境与信号增强参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `enable_regime_filter` | `False` | 是否启用市场环境识别（熊市自动降仓） |
| `regime_lookback_days` | `60` | 市场环境判断回看天数 |
| `regime_bear_exposure` | `0.3` | 熊市最大暴露度 |
| `regime_neutral_exposure` | `0.7` | 震荡市最大暴露度 |
| `enable_mean_reversion` | `False` | 是否启用短期反转因子 |
| `mean_reversion_lookback` | `5` | 反转因子回看天数 |
| `mean_reversion_weight` | `0.3` | 反转因子在信号中的权重 |
| `signal_score_min_threshold` | `0.0` | 最低信号得分门槛 |
| `enable_trend_filter` | `False` | 是否启用趋势均线过滤 |
| `trend_ma_days` | `60` | 趋势均线天数 |

说明：
- **市场环境识别**：基于横截面涨跌比例（≥60% 上涨=牛市，≤35%=熊市，其余=震荡），在下行市自动降低仓位暴露度。
- **短期反转因子**：对近 N 日涨幅取反（超跌得高分），与动量信号按权重混合，可缓解在追高后被困在高位的问题。

## 6. 自动调参发布策略

`run_quant_auto_tune_tushare.py` 支持 `--latest-mode`：
- `production`：发布到 `auto_tune_best_params_latest.json`
- `experiment`：发布到 `auto_tune_best_params_latest_experiment.json`
- `auto`：短区间或 OOS 窗口不足时自动归类为实验

推荐：
- 研究实验用 `experiment` 或 `auto`
- 仅在完整评估后使用 `production`
