# 量化策略透明化说明 v2（中文）

## 0. 读者与定位

目标读者（按优先级）：

1. 内部策略开发与复盘人员。
2. 风控审阅人员。
3. 外部模型评审与尽调读者。

文档目标：

1. 说明“策略做什么”。
2. 说明“策略为什么可行/何时失效”。
3. 提供可复核的证据与参数依据，而不是仅做口头描述。

说明范围：严格对应当前代码实现。

## 1. 系统总览（数据 -> 信号 -> 组合 -> 决策）

核心入口：

- `scripts/run_quant_daily_pipeline_tushare.py`
- `scripts/run_quant_auto_tune_tushare.py`
- `scripts/run_quant_daily_guard_tushare.py`
- `scripts/run_quant_stock_advice_tushare.py`
- `scripts/run_quant_intraday_ashare.py`

架构图：

```mermaid
flowchart TD
    subgraph "数据层"
        A["Tushare (日线/行业/财务/事件)"]
        B["Ashare (分钟线)"]
    end

    subgraph "信号层"
        C["技术动量 signal"]
        D["多因子增强 (fund/event/alt/inst/chip)"]
        E["分钟择时信号"]
    end

    subgraph "组合层"
        F["排序选股 + 行业约束"]
        G["仓位风控 (波动目标/回撤档位)"]
        H["交易执行与成本模型"]
    end

    subgraph "决策层"
        I["自动调参 + OOS + 压力测试"]
        J["Gate 门控"]
        K["daily_guard 风控开关"]
        L["日线选股建议"]
        M["分钟级建议"]
    end

    A --> C
    A --> D
    B --> E
    C --> F
    D --> F
    F --> G --> H --> I --> J --> K
    K --> L
    K --> M
    E --> M
```

## 2. 可复核量化证据（当前最新一次）

数据来源文件：

- `reports/quant_mvp/daily_guard_latest.json`
- `reports/quant_mvp/stock_advice_latest.json`
- `reports/quant_mvp/auto_tune_run_20260324_170011.json`
- `reports/quant_mvp/factor_ab_run_20260324_170302.json`
- `reports/quant_mvp/daily_pipeline_20260324_173017/initial_single.log`

最新快照（运行时间 2026-03-24）：

| 维度 | 指标 | 当前值 |
|---|---|---:|
| 风控守护 | `risk_state` | `STOP` |
| 风控守护 | `recommendation` | `暂停交易` |
| 风控守护 | 年化收益 | `-0.2066` |
| 风控守护 | 夏普 | `-1.2304` |
| 风控守护 | 近期夏普 | `-3.1354` |
| 单次主回测 | 年化收益 | `-0.1122` |
| 单次主回测 | 最大回撤 | `-0.2327` |
| 单次主回测 | 夏普 | `-0.61` |
| 单次主回测 | 超额收益 | `-0.3005` |
| 自动调参 | `best_final_score` | `-0.1636` |
| 自动调参 | `best_oos_window_count` | `1` |
| 选股建议 | `allow_new_positions` | `false` |

解释：

1. 当前版本在最近一轮真实验证中，结论不是“可积极开仓”，而是“风险开关触发，暂停交易”。
2. 这说明风控层在生效，但也说明策略层当前样本表现偏弱。
3. 文档中如出现更早时间点的高收益示例，应理解为“历史样本快照”，不是当前最新状态。

注：以上是“当前版本+当前样本”的结果，不代表未来收益承诺。

### 2.1 对 `OOS胜率=100%` 的风险提示（必须同时阅读）

`OOS胜率=100%` 在A股环境下属于“异常优秀”观测值，不能单独作为策略稳定性的证据。  
正确解读方式：

1. 必须与 OOS 窗口数量一起看，窗口数偏少时该指标统计置信度不足。
2. 必须与最大回撤、压力测试最差回撤联合看，防止“只赢小钱、输一次大钱”。
3. 必须做跨市场风格复验（上涨/震荡/下跌区间），避免样本期单边行情偏差。

## 2.2 当前样本区间偏差说明（2023-2026）

当前主要评估区间覆盖了 2023-01 到 2026-03 的市场阶段。该区间可能包含特定风格主导行情，因此：

1. 回测与OOS结果可能受阶段性风格红利影响。
2. 对“未来可复制性”的外推应保持保守。
3. 后续应补充更长区间、不同风格切片和滚动重估。

## 2.3 基准超额口径（现状与改造）

现状：

1. 项目已具备基准对比能力（`quant_mvp/report.py` 的 `build_benchmark_comparison`）。
2. 但主日常流水线文档未默认展示“对沪深300/中证500的超额收益”。

建议改造（下一版本）：

1. 在 `daily_pipeline` 汇总中新增：
   - `benchmark_total_return`
   - `benchmark_annual_return`
   - `excess_total_return`
   - `excess_annual_return`
2. 默认至少输出一个大盘基准（如沪深300）和一个中盘基准（如中证500）。

## 2.4 策略容量估算（方法与落地口径）

当前有单票 ADV 参与率约束（`max_adv_participation`），但尚未形成“组合总容量”统一报表。  
建议采用以下保守估算口径（按调仓日）：

1. 单票可成交上限：`cap_i = ADV_i * max_adv_participation`
2. 组合容量近似：`capacity ≈ min_i(cap_i / target_weight_i)`
3. 再乘安全折扣（建议 0.5~0.7）作为可用资金规模。

建议改造（下一版本）：

1. 在 `stock_advice_latest` 中新增 `capacity_estimate` 字段。
2. 输出 `p25/p50/p75` 容量分位值，避免仅看单一估计。

## 3. 信号原理（含处理细节）

代码位置：

- `quant_mvp/strategy.py`
- `quant_mvp/tushare_data.py`

### 3.1 技术信号

1. 动量：
   - `mom = close(t) / close(t-lookback) - 1`
2. 波动惩罚动量（`mom_vol`）：
   - `tech = mom - penalty * sigma`
3. 可选趋势过滤：
   - 仅保留 `close >= trend_ma` 的标的。

### 3.2 多因子构建（回答“因子怎么处理”）

1. 标准化方式：
   - 使用“截面 z-score”（同一时点跨股票标准化）。
   - 采用截尾：`z` 被裁剪到 `[-3, 3]`。
2. 极值处理：
   - 通过 z-score 截尾实现温和去极值。
3. 缺失值策略：
   - 缺失/不可用因子按 `0` 参与（即“中性暴露”）。
4. 方向约定：
   - 估值因子（PE/PB/PS）做反向 z-score（低估值更优）。
   - 质量/成长因子（ROE/营收增速）做正向 z-score。
5. 事件因子：
   - 近 180 天业绩预告/快报，按公告新鲜度衰减加权。
6. 另类因子：
   - 量价代理：`20日收益 + 成交活跃度(5日/20日)`。

### 3.3 因子融合

最终分数：

- `total = w_mom*tech + w_fund*fund + w_event*event + w_alt*alt`

权重来源：

1. 固定输入（来自参数文件）。
2. 由自动调参流程在候选空间内选出当前最优组合，不是训练中“每期动态学习”。

## 4. 组合构建与交易执行

代码位置：`quant_mvp/backtest.py`

### 4.1 选股与约束

1. 先按分数降序排序。
2. 仅保留分数 > 0 标的。
3. 应用：
   - `top_n`
   - 单票权重上限
   - 行业权重上限
   - 行业相对基准偏离上限

### 4.2 交易规则与成本（默认值）

默认参数以 `quant_mvp/config.py` 与主流程常用配置为准：

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `fee_rate` | `0.0003` | 佣金 |
| `stamp_duty_rate` | `0.0005` | 印花税（卖出） |
| `slippage_rate` | `0.0005` | 滑点 |
| `impact_coeff` | `0.0005`（主流程常用） | 冲击成本系数 |
| `impact_power` | `1.2` | 冲击非线性指数 |
| `max_adv_participation` | `0.2`（主流程常用） | 单次成交占 ADV 上限 |
| `max_turnover_per_rebalance` | `0.5`（主流程常用） | 单次调仓换手预算 |

交易约束已模拟：T+1、涨跌停、停牌、ST 过滤、买入手数取整。

## 5. 风控与决策优先级

代码位置：

- `quant_mvp/backtest.py`
- `scripts/run_quant_daily_guard_tushare.py`
- `scripts/run_quant_intraday_ashare.py`

### 5.1 仓位风控

1. 波动目标控制：根据近期波动调整暴露。
2. 回撤档位控制：超过 soft/hard 阈值降仓。

### 5.2 日线与分钟冲突时的优先级（明确规则）

执行优先级从高到低：

1. `daily_guard` 状态（最高优先级）。
2. 日线选股池（决定“买什么”）。
3. 分钟信号（决定“何时买/分几笔买”）。

冲突处理：

1. 若 `daily_guard=STOP`：分钟 `buy` 一律不执行新开仓。
2. 若 `daily_guard=WARN`：分钟 `buy` 仅允许小仓/试探仓。
3. 若 `daily_guard=NORMAL`：
   - 日线在池内 + 分钟 `buy/strong_buy`：可执行。
   - 日线在池内 + 分钟 `avoid`：延后或分批减速执行。

## 6. 自动调参与防过拟合细节

代码位置：`scripts/run_quant_auto_tune_tushare.py`

### 6.1 三阶段流程

1. 阶段1：训练窗网格筛选候选。
2. 阶段2：Walk-forward 样本外验证。
3. 阶段3：多成本压力测试。

### 6.2 参数空间规模（当前默认）

按默认网格：

- lookback(3) × top_n(3) × max_weight(2) × max_ind_weight(2) × industry_dev_cap(2) × rebalance(2) × signal_mode(2) × signal_vol_lookback(2) × signal_vol_penalty(3)
- 总组合数 = `1728`
- 阶段1筛选 `top_k=8` 进入后续阶段。

### 6.3 Walk-forward 窗口

主流程常见参数：

1. `train_months=12`
2. `test_months=3`
3. 步长按测试窗滚动（每次前移 3 个月）。

### 6.4 Gate 阈值与依据

`return_first` 当前阈值（代码内固定）：

1. 年化 >= 0.10
2. 最大回撤 >= -0.30
3. 夏普 >= 0.60
4. OOS累计收益 >= 0.15
5. OOS胜率 >= 0.45
6. OOS平均夏普 >= 0.20
7. 压力测试夏普波动 <= 0.40
8. 压力测试最差回撤 >= -0.35

说明：

1. 这是一组“工程化启发式阈值”，用于上线前风控门槛，不是统计显著性证明。
2. 后续建议按策略版本冻结阈值并做年度复审，避免“为过门而调门”。

## 7. 可行性与局限（升级版）

### 7.1 为什么当前版本可行

1. 有明确 alpha 机制（技术 + 多因子）。
2. 有样本外验证与压力场景，不只看单次回测。
3. 有实盘约束（容量/成本/交易规则）和每日风控开关。
4. 有可解释输出（分因子、分层决策、落盘归档）。

### 7.2 已知局限

1. 回测和样本外仍受历史区间影响，存在市场切换失效风险。
2. 事件因子噪声较高，公告标签语义有限。
3. 另类因子目前是量价代理，不含更深层非结构化数据。
4. 分钟数据源在极端行情可能缺失或延迟。
5. 自动调参只能“在给定空间内找相对优”，不能保证未来稳定超额。

## 8. 文档配套关系

本文件回答“原理与证据”。

参数细节请配合：

- `docs/parameter-dictionary-zh.md`

使用操作请配合：

- `docs/simple-guide-zh.md`
- `docs/quant-user-guide.md`

