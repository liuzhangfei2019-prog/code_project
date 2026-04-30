#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
# run_tushare_starrocks.sh — 启动 Tushare → StarRocks 数据拉取任务
#
# 环境变量（在此文件或系统环境中设置）：
#   TUSHARE_TOKENS  逗号分隔的 token 列表（多 token 池）
#   TUSHARE_TOKEN   单 token，仅当 TUSHARE_TOKENS 未设置时生效
#   SR_HOST         StarRocks 主机地址，默认 127.0.0.1
#   SR_PASSWORD     StarRocks 密码，默认 12345
#   SR_DATABASE     StarRocks 数据库名，默认 tushare
#
# 定时任务示例（每个交易日 18:30 执行）：
#   crontab -e
#   CRON_TZ=Asia/Shanghai
#   30 18 * * 1-5 bash /opt/pyproject/scripts/run_tushare_starrocks.sh >> /var/log/tushare_starrocks.log 2>&1
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# ── 设置环境变量 ────────────────────────────────────────────────────────────
# Token 配置优先从 .env 文件读取（config.py 自动加载），此处不覆盖。
# 若需要在此处显式指定，取消下面注释：
# export TUSHARE_TOKEN="<proxy_token>"
# export TUSHARE_API_URL="http://tsy.xiaodefa.cn"
# export TUSHARE_OFFICIAL_TOKENS="<official_token>"
# export SR_HOST="127.0.0.1"
# export SR_PASSWORD="12345"
# export SR_DATABASE="tushare"

# ── 激活 Python 虚拟环境（如有）─────────────────────────────────────────────
# source /opt/pyproject/.venv/bin/activate

cd "$PROJECT_DIR"

echo "========================================="
echo "🚀 Tushare → StarRocks  $(date '+%Y-%m-%d %H:%M:%S')"
echo "========================================="

# 支持透传命令行参数，例如：
#   bash run_tushare_starrocks.sh --api daily --start 20240101
python3 -m scripts.tushare_starrocks.main "$@"

echo "✅ 拉取完成  $(date '+%Y-%m-%d %H:%M:%S')"
