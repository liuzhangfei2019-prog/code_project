# 策略文件记录说明

本文档用于记录每个策略相关文件的：
- 使用的策略
- 策略原理
- 实现逻辑
- 输出结果
- 结果解释
- 衡量结果好坏的标准

更新时间：2026-03-20

## 1. 核心信号文件

### 文件：`quant_mvp/strategy.py`

- 使用的策略：
  - 横截面动量排序（Momentum Ranking）
- 策略原理：
  - 用“当前收盘价相对 `lookback_days` 前收盘价的涨跌幅”作为动量分数。
  - 动量越高，优先级越高。
- 实现逻辑：
  - 过滤不可交易标的：ST、停牌、低价（`close < min_price`）。
  - 校验回看窗口是否充足，`prev_close > 0`。
  - 计算 `mom = close / prev_close - 1`。
  - 按 `mom` 降序返回 `(symbol, score)`。
- 输出结果：
  - 输出为排序后的候选列表，不直接生成文件。
  - 该列表被回测引擎用于调仓选股。
- 结果解释：
  - 分数越高代表近期趋势更强。
  - 该信号本身不含风险与执行约束，最终效果要结合回测引擎约束一起看。
- 衡量标准（好/坏）：
  - 好：信号在不同窗口、不同成本设定下仍能产生稳定正向收益贡献。
  - 坏：高度依赖单一窗口，换参数后收益显著衰减，或带来高回撤/高换手。

## 2. 策略运行文件（按用途）

### 文件：`scripts/run_quant_mvp.py`

- 使用的策略：
  - 本地样例数据上的单次动量策略回测。
- 策略原理：
  - 用样例数据验证“信号 -> 回测 -> 指标输出”链路。
- 实现逻辑：
  - 自动生成样例 CSV（若不存在）-> 加载数据 -> 用默认参数回测 -> 控制台打印核心指标。
- 输出结果：
  - 控制台输出 `Total Return / Annual Ret / Max DD / Sharpe / Turnover`。
- 结果解释：
  - 用于“功能验收”，不是生产结论。
- 衡量标准（好/坏）：
  - 好：脚本稳定执行、指标可复现、无异常中断。
  - 坏：无法运行、结果明显异常（如空曲线、指标 NaN）。

### 文件：`scripts/run_quant_mvp_tushare.py`

- 使用的策略：
  - Tushare 数据上的单次回测（动量 + 交易/风险/行业约束）。
- 策略原理：
  - 在真实市场数据上验证策略在给定参数下的绝对收益与相对基准超额。
- 实现逻辑：
  - 获取股票池 -> 拉取日线 -> 构建行业映射/基准行业权重 -> 回测 -> 生成 Markdown + JSON 报告。
- 输出结果：
  - `reports/quant_mvp/tushare_run_<date>.md`
  - `reports/quant_mvp/tushare_run_<date>.json`
  - 截至 2026-03-20 的最新样例（`tushare_run_2026-03-20`）：
    - Total Return: `-17.79%`
    - Annual Return: `-6.18%`
    - Max Drawdown: `-45.89%`
    - Sharpe: `-0.33`
    - Excess Total Return(vs 399300.SZ): `-35.67%`
- 结果解释：
  - 该参数组在该区间表现弱于基准，且回撤较深，说明当前参数/股票池组合不可直接用于生产。
- 衡量标准（好/坏）：
  - 好：`Sharpe > 1`、`Excess Total Return > 0`、`Max Drawdown` 可控（例如不低于 `-25%`）。
  - 坏：`Sharpe <= 0`、持续负超额、回撤过深。

### 文件：`scripts/run_quant_grid_tushare.py`

- 使用的策略：
  - 参数网格搜索（lookback/top_n/权重/调仓频率等组合）。
- 策略原理：
  - 用系统遍历找出在给定样本区间中更优参数组合。
- 实现逻辑：
  - 生成参数笛卡尔积 -> 逐组合回测 -> 按 `Sharpe` 与 `Annual Return` 排序 -> 输出 CSV。
- 输出结果：
  - `reports/quant_mvp/grid_results.csv`
  - 当前文件前列最佳示例：
    - `lookback=10, top_n=8, max_weight=0.1, weekly`
    - Sharpe: `2.54`，Annual Return: `74.26%`，Max DD: `-12.43%`
- 结果解释：
  - 样本内结果显示短周期+周调仓在该区间更强，但仍需样本外验证。
- 衡量标准（好/坏）：
  - 好：高 Sharpe 同时回撤、换手不过度，且多组参数都表现稳定。
  - 坏：只有极少数组合“尖峰好”，参数轻微变化即显著退化（过拟合风险）。

### 文件：`scripts/run_quant_walkforward_tushare.py`

- 使用的策略：
  - Walk-forward 滚动验证（训练窗选参 + 测试窗样本外评估）。
- 策略原理：
  - 通过“滚动训练/测试”检验参数是否具备样本外迁移能力。
- 实现逻辑：
  - 按 `train_months`/`test_months` 切窗 -> 每窗训练集选最优 -> 在对应测试集回测 -> 记录 OOS 累积收益。
- 输出结果：
  - `reports/quant_mvp/walkforward_results.csv`
  - 当前文件示例：共 5 个窗口，最后 `oos_cum_return = 84.55%`。
- 结果解释：
  - 样本外累计为正，说明策略具备一定延续性；但窗口间波动明显，存在阶段性失效。
- 衡量标准（好/坏）：
  - 好：多数窗口 `oos_total_return > 0`，`oos_sharpe` 稳定为正，`oos_cum_return` 平滑上行。
  - 坏：窗口胜率低、样本外收益集中于个别窗口、频繁大回撤。

### 文件：`scripts/run_quant_stress_tushare.py`

- 使用的策略：
  - 成本压力测试与稳健性排序。
- 策略原理：
  - 在多成本场景（费率/滑点/冲击）下比较参数组合的抗扰动能力。
- 实现逻辑：
  - 固定参数组合集合 -> 遍历多个成本场景 -> 汇总 `mean_sharpe/std_sharpe/min_annual/worst_dd` -> 计算 `robust_score` 排名。
- 输出结果：
  - `reports/quant_mvp/stress_detail.csv`
  - `reports/quant_mvp/stress_summary.csv`
  - 当前汇总第一名示例：
    - `lb=10|topn=6|mw=0.1|miw=1.0|idc=1.0|rf=weekly`
    - `robust_score=2.2935`，`mean_sharpe=2.2570`，`std_sharpe=0.0556`，`min_annual=51.37%`
- 结果解释：
  - 该组合在成本抬升时仍保持较高夏普和较低波动，稳健性优于其他候选。
- 衡量标准（好/坏）：
  - 好：`robust_score` 高、`std_sharpe` 低、`min_annual_return` 为正、`worst_drawdown` 可接受。
  - 坏：对成本变化敏感（Sharpe 快速下滑）、最差场景收益为负、极端回撤不可接受。

## 3. 建议的统一评估门槛（可按团队风控再调整）

- 生产候选建议同时满足：
  - 单次回测：`Sharpe > 1`，`Excess Total Return > 0`
  - 网格搜索：邻近参数不崩（避免孤立尖峰）
  - Walk-forward：窗口胜率 >= 60%，`oos_cum_return > 0`
  - 压力测试：`robust_score` 排名前列，且 `min_annual_return > 0`
  - 风险约束：`Max Drawdown` 在可承受区间内（例如不低于 `-25%`）

