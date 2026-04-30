# A 股量化定时任务调度方案

> 时区：`Asia/Shanghai`（UTC+8）
> 适用范围：`/opt/pyproject/quant/` 项目
> 安装命令：`bash scripts/install_all_cron.sh`
> 卸载命令：`bash scripts/install_all_cron.sh --remove`

---

## 一、总览

```
时间          频率           脚本入口                       用途
─────────────────────────────────────────────────────────────────────────────
08:30         交易日         run_daily_pipeline_cron.sh    主流程（全链路）
11:15         交易日         run_intraday_cron.sh          盘中信号刷新（第1次）
14:45         交易日         run_intraday_cron.sh          盘中信号刷新（第2次）
15:30         交易日         run_postmarket_cron.sh        盘后复盘
16:30         交易日*        run_weekly_check_cron.sh      周度自检（本周首个交易日触发）
02:00         每月1日        run_monthly_ab_cron.sh        因子 A/B 月度验证
03:00         每天           （内联 find 命令）              日志轮转
*/30          每天           ensure_webui_alive.sh         WebUI 保活
─────────────────────────────────────────────────────────────────────────────
```

> \* `run_weekly_check_cron.sh` 的 cron 触发为每周一至周五 16:30，脚本内部自动判断"是否为本周首个交易日"后决定是否实际执行，以正确处理节假日补班/调休场景。

---

## 二、任务详情

### 2.1 主流程 — `run_daily_pipeline_cron.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `30 8 * * 1-5` |
| **实际执行** | 交易日（脚本内部含 token 校验，非交易日同样触发但数据无意义，建议后续加交易日守卫） |
| **入口** | `start_daily_pipeline.sh` → `run_quant_daily_pipeline_tushare.py` |
| **串行步骤** | auto-tune → eval (single/walkforward/stress) → correction profiles → daily guard → stock advice → intraday → maturity review → real positions |
| **耗时估算** | 30~90 分钟 |
| **并发保护** | `flock`，同时只允许一个实例 |
| **日志** | `reports/quant_mvp/cron/pipeline_YYYYMMDD_HHMMSS.log` |
| **产出文件** | `auto_tune_best_params_latest.json` · `stock_advice_latest.json` · `daily_guard_latest.json` |
| **依赖** | `TUSHARE_TOKEN`（从 `.secrets/tushare_token.txt` 自动读取） |

**设计说明**：
- 08:30 开市前90分钟触发，为 auto-tune 和多轮回测预留足够时间。
- 每个子进程默认 30 分钟超时（`--cmd-timeout-seconds 1800`），auto-tune 如超时会被截断但不影响后续步骤。
- 产出的 `stock_advice_latest.json`（字段 `asof`）会被盘中脚本做新鲜度校验。

---

### 2.2 盘中信号刷新 — `run_intraday_cron.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `15 11 * * 1-5` 和 `45 14 * * 1-5` |
| **触发时刻说明** | 上午盘收前15分钟（11:15）、下午盘收前15分钟（14:45）|
| **入口** | `run_quant_intraday_ashare.py` |
| **参数** | `--bootstrap-ashare --frequency 15m --count 240 --top-k 10 --objective return_first` |
| **耗时估算** | 5~15 分钟 |
| **并发保护** | `flock` |
| **日志** | `reports/quant_mvp/cron/intraday_YYYYMMDD_HHMMSS.log` |

**守卫条件**（任一不满足则跳过）：
1. 今天是交易日（`check_trade_day.py`）
2. `stock_advice_latest.json` 的 `asof` 字段 == 今天日期（主流程今日已成功跑完）

**设计说明**：
- 盘中刷新仅在主流程当日产出存在时才有意义，否则直接跳过并记录 SKIP。
- 15m 频率、240 根 K 线覆盖约1个完整交易日的分钟数据。

---

### 2.3 盘后复盘 — `run_postmarket_cron.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `30 15 * * 1-5` |
| **触发时刻说明** | 收市后 30 分钟，等待行情数据落地 |
| **入口（按序）** | ① `run_quant_paper_trade.py` → ② `run_quant_real_positions_tushare.py` → ③ `run_quant_daily_recap.py` |
| **并发保护** | `flock` |
| **日志** | `reports/quant_mvp/cron/postmarket_YYYYMMDD_HHMMSS.log` |

**步骤说明**：

| 步骤 | 脚本 | 必要性 | 前置条件 |
|------|------|--------|----------|
| ① 模拟盘交易 | `run_quant_paper_trade.py` | 必跑 | 无额外依赖 |
| ② 实盘持仓跟踪 | `run_quant_real_positions_tushare.py` | 有 token 且 `real_positions.json` 存在时跑 | `TUSHARE_TOKEN` + 持仓文件 |
| ③ 每日复盘汇总 | `run_quant_daily_recap.py` | 必跑，且必须在①②之后 | 读取①②的输出 |

**设计说明**：
- 步骤顺序严格：recap 会汇总当天 paper trade 和实盘数据，必须最后执行。
- 任一步骤失败不阻断后续步骤，但整体退出码会反映失败。

---

### 2.4 周度自检 — `run_weekly_check_cron.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `30 16 * * 1-5` |
| **实际执行** | 本周首个交易日（脚本内部判断，非首个交易日则 SKIP） |
| **入口（按序）** | ① `run_quant_strategy_self_check.py` → ② `run_self_acceptance_check.py` → ③ `run_quant_paper_trade_acceptance.py` |
| **耗时估算** | 5~20 分钟 |
| **并发保护** | `flock` |
| **日志** | `reports/quant_mvp/cron/weekly_check_YYYYMMDD_HHMMSS.log` |

**"首个交易日"检测逻辑**：
- 向前最多回看4个自然日（不超出本自然周，周六/周日为边界）
- 如果本自然周内有更早的交易日 → SKIP
- 如果本自然周内今天是第一个交易日 → 执行

**示例**：
```
场景：五一假期，周一(5/4)至周三(5/6)休市，周四(5/7)恢复交易
→ 周四16:30触发，回看周三/二/一均为节假日，周四 = 本周首个交易日 ✓
→ 周五16:30触发，回看周四为交易日 → SKIP ✓
```

**步骤说明**：

| 步骤 | 脚本 | 内容 |
|------|------|------|
| ① 策略自检 | `run_quant_strategy_self_check.py` | 因子有效性、参数稳定性检查 |
| ② 项目验收 | `run_self_acceptance_check.py` | 项目整体健康度验收清单 |
| ③ 模拟盘验收 | `run_quant_paper_trade_acceptance.py` | 模拟盘近期表现验收 |

---

### 2.5 月度因子 A/B 验证 — `run_monthly_ab_cron.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `0 2 1 * *` |
| **触发时刻说明** | 每月1日 02:00，避开白天流量高峰 |
| **入口** | `run_quant_factor_ab_tushare.py` |
| **参数** | `--start <1年前> --end <昨天> --skip-existing --snapshot-frequency monthly --params-json <最新参数文件>` |
| **耗时估算** | 30~120 分钟（1年数据回测） |
| **并发保护** | `flock` |
| **日志** | `reports/quant_mvp/cron/monthly_ab_YYYYMMDD_HHMMSS.log` |
| **依赖** | `TUSHARE_TOKEN` + `auto_tune_best_params_latest.json`（或最近时间戳版本） |

**参数文件降级策略**：
1. 优先使用 `auto_tune_best_params_latest.json`
2. 不存在时 fallback 到 `auto_tune_best_params_*.json` 中最新的时间戳版本
3. 均不存在则 exit 1 并告警

---

### 2.6 日志轮转（内联 Cron）

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `0 3 * * *` |
| **操作** | ① 删除 `cron/` 目录下超过 30 天的 `*.log`（排除 `*_latest.log`）<br>② 若 `cron_dispatch.log` 超过 50MB，截断清空 |
| **目标目录** | `reports/quant_mvp/cron/` |

---

### 2.7 WebUI 保活 — `ensure_webui_alive.sh`

| 属性 | 值 |
|------|----|
| **Cron 表达式** | `*/30 * * * *` |
| **检测方式** | `curl http://127.0.0.1:${WEBUI_PORT:-8501}` 3秒超时 |
| **恢复操作** | 调用项目根 `start_webui.sh` 重启 |
| **日志** | `reports/quant_mvp/cron/webui_keepalive.log` |

---

## 三、依赖关系图

```
08:30  主流程 (run_daily_pipeline_cron.sh)
  │
  ├─ 产出: stock_advice_latest.json (asof=今天)
  │         auto_tune_best_params_latest.json
  │         daily_guard_latest.json
  │
  ├──► 11:15/14:45  盘中刷新 (run_intraday_cron.sh)
  │        └─ 前置检查: stock_advice_latest.json asof == 今天
  │
  └──► 15:30  盘后复盘 (run_postmarket_cron.sh)
           ├─ ① paper trade
           ├─ ② real positions (可选)
           └─ ③ daily recap ← 依赖 ①②

每周首个交易日 16:30
  └──► 周度自检 (run_weekly_check_cron.sh)
           ├─ ① strategy self check
           ├─ ② self acceptance check
           └─ ③ paper trade acceptance

每月1日 02:00
  └──► 月度 AB (run_monthly_ab_cron.sh)
           └─ 依赖: auto_tune_best_params_latest.json

每天 03:00  日志轮转
每30分钟    WebUI 保活
```

---

## 四、运维守卫机制

| 机制 | 实现 |
|------|------|
| **交易日守卫** | `check_trade_day.py`（支持自定义节假日配置 `.config/cn_holidays.txt`） |
| **并发锁** | `flock -n`（锁文件位于 `.cache/locks/`，`flock` 不存在则 exit 1 告警） |
| **时区统一** | 所有脚本 `export TZ=Asia/Shanghai`（独立于宿主机系统时区） |
| **Token 加载** | 自动从 `.secrets/tushare_token.txt` 读取，`sed -n '1p'` 规避 pipefail SIGPIPE 问题 |
| **日志滚动** | 每次运行独立时间戳日志 + `*_latest.log` 软链；超30天自动清理 |
| **状态捕获** | 子 shell 用 `\|\| overall_status=$?` 模式，`set -e` 下安全捕获非零退出码 |

---

## 五、首次安装步骤

```bash
# 1. 配置 token
mkdir -p .secrets
echo "your_tushare_token" > .secrets/tushare_token.txt
chmod 600 .secrets/tushare_token.txt

# 2. （可选）自定义节假日
mkdir -p .config
# 每行一个 YYYY-MM-DD
echo "2026-09-19" >> .config/cn_holidays.txt   # 中秋调整示例

# 3. 预览调度内容
bash scripts/install_all_cron.sh --dry-run

# 4. 安装
bash scripts/install_all_cron.sh

# 5. 验证
crontab -l
```

---

## 六、文件清单

| 文件 | 类型 | 说明 |
|------|------|------|
| `scripts/install_all_cron.sh` | 安装器 | 支持 `--dry-run` / `--remove` |
| `scripts/check_trade_day.py` | 工具库 | 交易日判断，exit 0=交易日，exit 1=非交易日 |
| `scripts/run_daily_pipeline_cron.sh` | 主流程 | 08:30 触发，全链路 |
| `scripts/run_intraday_cron.sh` | 盘中 | 11:15 / 14:45 双次触发 |
| `scripts/run_postmarket_cron.sh` | 盘后 | 15:30 触发，3步顺序执行 |
| `scripts/run_weekly_check_cron.sh` | 周检 | 本周首个交易日 16:30 触发 |
| `scripts/run_monthly_ab_cron.sh` | 月检 | 每月1日 02:00 触发 |
| `scripts/ensure_webui_alive.sh` | 保活 | 每30分钟检测 WebUI 存活 |
| `.config/cn_holidays.txt` | 配置（可选） | 自定义休市日（每行 YYYY-MM-DD） |
| `.config/cn_extra_trade.txt` | 配置（可选） | 自定义补班交易日（每行 YYYY-MM-DD） |
| `reports/quant_mvp/cron/` | 日志目录 | 所有 cron 运行日志 |
