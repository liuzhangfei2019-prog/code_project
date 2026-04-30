#!/usr/bin/env bash
# 配置驱动的定时任务安装器
#
# 用法：
#   bash scripts/install_all_cron.sh           # 按 config/cron_schedule.conf 安装
#   bash scripts/install_all_cron.sh --dry-run  # 仅预览，不写入
#   bash scripts/install_all_cron.sh --remove   # 清除本项目全部 cron
#   bash scripts/install_all_cron.sh --list     # 列出配置表内容
#
# 配置文件：config/cron_schedule.conf
#   字段：NAME | ENABLED | CRON_EXPR | SCRIPT | LOG_FILE | DESCRIPTION
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS="$ROOT/scripts"
CRON_LOG_DIR="$ROOT/reports/quant_mvp/cron"
CONFIG="$ROOT/config/cron_schedule.conf"

# ── 托管块标记（用于精确删除，不影响用户其他 cron 行）────────
BLOCK_BEGIN="# >>> BEGIN quant_mvp_managed <<<"
BLOCK_END="# >>> END quant_mvp_managed <<<"

DRY_RUN=0
REMOVE=0
LIST=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --remove)  REMOVE=1;  shift ;;
    --list)    LIST=1;    shift ;;
    -h|--help)
      sed -n '2,8p' "$0" | sed 's/^# *//'
      exit 0
      ;;
    *) echo "[ERROR] unknown argument: $1" >&2; exit 1 ;;
  esac
done

# ── 工具函数 ─────────────────────────────────────────────────
trim() {
  # 去除首尾空白及 Windows \r
  echo "$1" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//; s/\r//'
}

# ── 配置文件检查 ──────────────────────────────────────────────
if [[ ! -f "$CONFIG" ]]; then
  echo "[ERROR] config not found: $CONFIG" >&2
  exit 1
fi

# ── --list 模式 ────────────────────────────────────────────────
if [[ "$LIST" == "1" ]]; then
  echo "配置文件：$CONFIG"
  echo ""
  printf "%-20s %-7s %-16s %-32s %s\n" "NAME" "ENABLED" "CRON_EXPR" "SCRIPT" "DESCRIPTION"
  printf '%s\n' "$(printf '─%.0s' {1..90})"
  lineno=0
  while IFS='|' read -r name enabled cron_expr script logfile desc || [[ -n "$name" ]]; do
    lineno=$((lineno + 1))
    name="$(trim "$name")"
    [[ "$name" == \#* || -z "$name" ]] && continue
    enabled="$(trim "$enabled")"
    cron_expr="$(trim "$cron_expr")"
    script="$(trim "$script")"
    desc="$(trim "$desc")"
    flag="$([[ "$enabled" == "true" ]] && echo "✓" || echo "✗")"
    printf "%-20s %-7s %-16s %-32s %s\n" "$name" "$flag" "$cron_expr" "$script" "$desc"
  done < "$CONFIG"
  exit 0
fi

mkdir -p "$CRON_LOG_DIR"

# ── 读取现有 crontab ─────────────────────────────────────────
tmp_old="$(mktemp)"
tmp_new="$(mktemp)"
trap 'rm -f "$tmp_old" "$tmp_new"' EXIT
crontab -l 2>/dev/null > "$tmp_old" || true

# ── 删除现有托管块（BEGIN...END 之间，含标记行本身）─────────
awk "
  /^${BLOCK_BEGIN//\//\\/}/{skip=1; next}
  /^${BLOCK_END//\//\\/}/{skip=0; next}
  skip==0{print}
" "$tmp_old" > "$tmp_new"

if [[ "$REMOVE" == "1" ]]; then
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[DryRun] Would remove quant_mvp_managed block from crontab."
    echo "Remaining crontab:"
    cat "$tmp_new"
  else
    crontab - < "$tmp_new"
    echo "✅ 已清除 quant_mvp_managed 全部定时任务"
  fi
  exit 0
fi

# ── 解析配置，构造托管块 ─────────────────────────────────────
errors=0
block_lines=()
block_lines+=("CRON_TZ=Asia/Shanghai")
block_lines+=("$BLOCK_BEGIN")

lineno=0
while IFS='|' read -r name enabled cron_expr script logfile desc || [[ -n "$name" ]]; do
  lineno=$((lineno + 1))
  name="$(trim "$name")"

  # 跳过注释行和空行
  [[ "$name" == \#* || -z "$name" ]] && continue

  enabled="$(trim "$enabled")"
  cron_expr="$(trim "$cron_expr")"
  script="$(trim "$script")"
  logfile="$(trim "$logfile")"
  desc="$(trim "$desc")"

  # ── 行校验 ────────────────────────────────────────────────
  # 字段完整性
  if [[ -z "$enabled" || -z "$cron_expr" || -z "$script" || -z "$logfile" ]]; then
    echo "[ERROR] config line $lineno: missing required field (name=$name)" >&2
    errors=$((errors + 1))
    continue
  fi
  # NAME 合法字符
  if [[ ! "$name" =~ ^[a-zA-Z0-9_]+$ ]]; then
    echo "[ERROR] config line $lineno: NAME contains invalid chars: '$name'" >&2
    errors=$((errors + 1))
    continue
  fi
  # ENABLED 取值
  if [[ "$enabled" != "true" && "$enabled" != "false" ]]; then
    echo "[ERROR] config line $lineno: ENABLED must be 'true' or 'false', got '$enabled'" >&2
    errors=$((errors + 1))
    continue
  fi
  # LOG_FILE 仅文件名（不含路径分隔符）
  if [[ "$logfile" == */* || "$logfile" == *\\* ]]; then
    echo "[ERROR] config line $lineno: LOG_FILE must be a plain filename, got '$logfile'" >&2
    errors=$((errors + 1))
    continue
  fi
  # SCRIPT 文件存在性
  if [[ ! -f "$SCRIPTS/$script" ]]; then
    echo "[WARN]  config line $lineno: script not found: $SCRIPTS/$script (skipping)" >&2
    errors=$((errors + 1))
    continue
  fi

  # disabled → 跳过，不生成 cron 行
  [[ "$enabled" != "true" ]] && continue

  # ── 生成 crontab 行 ────────────────────────────────────────
  chmod +x "$SCRIPTS/$script"
  cmd="cd \"$ROOT\" && bash \"$SCRIPTS/$script\" >> \"$CRON_LOG_DIR/$logfile\" 2>&1"
  block_lines+=("# $name: $desc")
  block_lines+=("$cron_expr  $cmd  # quant_mvp_managed")
  block_lines+=("")
done < "$CONFIG"

block_lines+=("$BLOCK_END")

if [[ "$errors" -gt 0 ]]; then
  echo "[ERROR] $errors config error(s) found, aborting." >&2
  exit 1
fi

# ── 输出 ─────────────────────────────────────────────────────
if [[ "$DRY_RUN" == "1" ]]; then
  echo "=== [DryRun] New crontab would be: ==="
  cat "$tmp_new"
  printf '%s\n' "${block_lines[@]}"
  echo "========================================"
  exit 0
fi

{
  cat "$tmp_new"
  printf '%s\n' "${block_lines[@]}"
} | crontab -

echo ""
echo "✅ 已按 config/cron_schedule.conf 安装定时任务（时区：Asia/Shanghai）"
echo ""
echo "任务清单（已启用）："
lineno=0
while IFS='|' read -r name enabled cron_expr script logfile desc || [[ -n "$name" ]]; do
  lineno=$((lineno + 1))
  name="$(trim "$name")"
  [[ "$name" == \#* || -z "$name" ]] && continue
  enabled="$(trim "$enabled")"
  [[ "$enabled" != "true" ]] && continue
  cron_expr="$(trim "$cron_expr")"
  desc="$(trim "$desc")"
  printf "  %-16s %-18s %s\n" "$name" "$cron_expr" "$desc"
done < "$CONFIG"
echo ""
echo "日志目录   : $CRON_LOG_DIR"
echo "配置文件   : $CONFIG"
echo "查看 crontab: crontab -l"
echo "预览变更   : bash $SCRIPTS/install_all_cron.sh --dry-run"
echo "卸载       : bash $SCRIPTS/install_all_cron.sh --remove"

