# A股量化 MVP 使用说明

本文档是量化模块的快速说明版，适合日常查命令与参数。

## 一、能力范围

- 支持样例数据和 Tushare 数据回测
- 支持周频/月频调仓
- 支持 A 股执行约束（T+1、涨跌停、停牌、整手）
- 支持行业约束与基准行业偏离约束
- 支持风险控制（目标波动率、回撤分档）
- 支持成本模型（手续费、印花税、滑点、非线性冲击、ADV 参与率约束）
- 支持网格搜索、Walk-forward、压力测试

## 二、快速命令

### 1) 样例数据回测

```bash
python scripts/run_quant_mvp.py
```

### 2) Tushare 单次回测

```bash
python scripts/run_quant_mvp_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 40 --dynamic-max-symbols 80 --lookback 20 --top-n 8 --max-weight 0.15 --max-industry-weight 0.30 --industry-dev-cap 0.10 --rebalance-freq weekly --lot-size 100 --stamp-duty 0.0005 --impact-coeff 0.0005 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --max-turnover-per-rebalance 0.5 --target-vol-annual 0.25 --vol-lookback-days 20 --drawdown-soft-threshold -0.10 --drawdown-soft-exposure 0.7 --drawdown-hard-threshold -0.20 --drawdown-hard-exposure 0.4
```

### 3) 网格搜索

```bash
python scripts/run_quant_grid_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 40 --lookbacks 10,20,40 --top-n-list 6,8,12 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --lot-size 100 --stamp-duty 0.0005 --impact-coeff 0.0005 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --max-turnover-per-rebalance 0.5 --target-vol-annual 0.25
```

### 4) Walk-forward 滚动验证

```bash
python scripts/run_quant_walkforward_tushare.py --start 2021-01-01 --end 2026-03-20 --dynamic-universe --universe-size 40 --lookbacks 10,20,40 --top-n-list 6,8,12 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --train-months 18 --test-months 3 --lot-size 100 --stamp-duty 0.0005 --impact-coeff 0.0005 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --max-turnover-per-rebalance 0.5 --target-vol-annual 0.25
```

### 5) 成本压力测试

```bash
python scripts/run_quant_stress_tushare.py --start 2025-01-01 --end 2026-03-20 --dynamic-universe --universe-size 20 --dynamic-max-symbols 40 --lookbacks 10,20 --top-n-list 6,8 --max-weight-list 0.10,0.15 --max-industry-weight-list 1.0,0.30 --industry-dev-cap-list 1.0,0.10 --rebalance-freq-list weekly,monthly --fee-rates 0.0003,0.0005,0.0008 --slippage-rates 0.0005,0.0010,0.0015 --stamp-duties 0.0005,0.0005,0.0005 --impact-coeffs 0.0,0.0005,0.0010 --impact-power 1.2 --impact-adv-lookback-days 20 --impact-adv-exponent 0.5 --impact-adv-scale 1.0 --impact-max-multiplier 5.0 --max-adv-participation 0.20 --target-vol-annual 0.25
```

## 三、输出文件

- 单次回测报告：`reports/quant_mvp/tushare_run_<date>.md`、`reports/quant_mvp/tushare_run_<date>.json`
- 网格搜索结果：`reports/quant_mvp/grid_results.csv`
- Walk-forward 结果：`reports/quant_mvp/walkforward_results.csv`
- 压力测试明细：`reports/quant_mvp/stress_detail.csv`
- 压力测试汇总：`reports/quant_mvp/stress_summary.csv`

## 四、说明

- Tushare 日线缺失交易日时，会在回测中按停牌逻辑对齐日期。
- 行业约束与基准偏离约束会在选股阶段生效。
- 成本模型已包含非线性冲击和流动性分层惩罚，`max_adv_participation` 用于限制单票单次调仓交易额占 ADV 比例。
- 每次脚本运行结束后会自动输出“结果解读”，给出收益、风险、稳定性与实盘注意事项评价。
- 建议用“单次回测 -> 网格 -> Walk-forward -> 压力测试”的流程筛选参数。

## 五、详细文档

- 完整文档（含目录结构、参数解释、排障）：`docs/quant-user-guide.md`
- 上线前检查清单：`docs/go-live-checklist.md`

