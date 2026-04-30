# 因子调度说明（中文）

本文档描述当前项目中“机构行为 + 筹码分布 + 传统三因子”的数据来源、频率与降级规则。

## 1. 当前因子结构

`build_multifactor_scores()` 输出五类分数：
- `fundamental`
- `event`
- `alternative`
- `institutional`
- `chip`

实际总分由 `quant_mvp/strategy.py` 按权重线性组合。

## 2. 数据源与接口

### 2.1 基本面（fundamental）
- `daily_basic`（估值）
- `fina_indicator`（质量/成长）

### 2.2 事件（event）
- `forecast`（业绩预告）
- 关键词映射：`预增/略增/续盈/扭亏/预减/略减/续亏/首亏`

### 2.3 另类（alternative）
- 核心：量价微观（20日收益 + 成交活跃度）
- 增强模式下叠加：
  - `moneyflow`（资金流）
  - `cyq_perf`（筹码分布）
  - `stk_holdernumber`（股东户数变化）

### 2.4 机构行为（institutional）
- `hsgt_top10`（北向 Top10）
- `margin_detail`（融资融券）
- `moneyflow_hsgt`（沪深港通总量）

### 2.5 筹码分布（chip）
- `moneyflow`
- `cyq_perf`
- `stk_holdernumber`

## 3. 频率建议

| 因子组 | 建议频率 | 原因 |
|---|---|---|
| fundamental | 月度/季度 | 财报更新低频 |
| event | 每日 | 公告事件时效性强 |
| alternative | 每日/每周 | 量价与资金流变化快 |
| institutional | 每日 | 资金行为日度变化明显 |
| chip | 每周/月度 | 筹码结构变化相对慢 |

## 4. 限流与降级

- `cyq_perf` 限流或失败时，自动使用 60 日价格位置 + 波动率代理。
- `stk_holdernumber` 为逐票接口，股票数 > 200 时跳过，防止超时。
- 批量接口失败时启用逐票回退，并通过 `warn_once` 去重告警。

## 5. AB 对比口径

`run_quant_factor_ab_tushare.py` 使用同一参数同一区间对比：
- 增强版（`use_enhanced_alternative=True`）
- 旧版（`use_enhanced_alternative=False`）

输出：
- `factor_ab_compare_*.csv`
- `factor_ab_run_*.md/.json`
- `factor_ab_history.csv`

判定：
- 同时给出 `winner_by_annual_return` 与 `winner_by_composite`。
- `composite = annual + 0.35*sharpe + 0.25*drawdown_delta`。

## 6. 发布规范

自动调参 `latest` 文件分流：
- 生产：`auto_tune_best_params_latest.json`
- 实验：`auto_tune_best_params_latest_experiment.json`

避免短窗口实验覆盖生产参数。
