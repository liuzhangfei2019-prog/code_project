"""回测参数定义模块。

本模块集中管理策略逻辑、执行规则、成本模型与风控相关的可调参数。
"""

from dataclasses import dataclass


@dataclass(slots=True)
class BacktestConfig:
    """回测与执行参数容器。"""

    initial_cash: float = 1_000_000.0
    lookback_days: int = 20
    top_n: int = 8
    max_weight_per_stock: float = 0.15
    max_industry_weight: float = 1.0
    fee_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005  # A股：仅卖出侧收取印花税。
    slippage_rate: float = 0.0005
    impact_coeff: float = 0.0
    impact_power: float = 1.2
    impact_adv_lookback_days: int = 20
    impact_adv_exponent: float = 0.5
    impact_adv_scale: float = 1.0
    impact_max_multiplier: float = 5.0
    max_adv_participation: float = 0.25
    rebalance_frequency: str = "weekly"  # 调仓频率：weekly/monthly。
    rebalance_weekday: int = 0  # 周调仓时使用，0 表示周一。
    min_price: float = 2.0
    lot_size: int = 100
    max_turnover_per_rebalance: float = 0.5
    target_vol_annual: float = 0.0
    vol_lookback_days: int = 20
    min_exposure: float = 0.2
    max_exposure: float = 1.0
    drawdown_soft_threshold: float = -0.10
    drawdown_soft_exposure: float = 0.7
    drawdown_hard_threshold: float = -0.20
    drawdown_hard_exposure: float = 0.4
    drawdown_recovery_buffer: float = 0.03  # 回撤恢复缓冲区，防止仓位档位反复切换
    enable_trend_filter: bool = False
    trend_ma_days: int = 60
    signal_mode: str = "momentum"
    signal_vol_lookback_days: int = 20
    signal_vol_penalty: float = 0.0
    # 市场环境适应
    enable_regime_filter: bool = False  # 市场环境识别：下行市自动降仓
    regime_lookback_days: int = 60  # 大盘趋势判断回看天数
    regime_bear_exposure: float = 0.3  # 熊市目标暴露
    regime_neutral_exposure: float = 0.7  # 震荡市目标暴露
    # 信号增强
    enable_mean_reversion: bool = False  # 启用短期反转因子
    mean_reversion_lookback: int = 5  # 短期反转回看天数
    mean_reversion_weight: float = 0.3  # 反转因子权重（负动量 = 反转买入）
    signal_score_min_threshold: float = 0.0  # 最低信号得分门槛（<=0 则不过滤）
    enable_multifactor: bool = False
    signal_weight_momentum: float = 1.0
    factor_weight_fundamental: float = 0.0
    factor_weight_event: float = 0.0
    factor_weight_alternative: float = 0.0
    factor_weight_institutional: float = 0.0
    factor_weight_chip: float = 0.0
    enable_signal_cache: bool = True  # 是否启用信号缓存，默认开启
