"""入口：Tushare → StarRocks 数据拉取主程序。

用法：
    python -m scripts.tushare_starrocks.main [OPTIONS]

选项：
    --api NAME          只拉取指定接口（支持逗号分隔多个）
    --start YYYYMMDD    强制起始日期（覆盖增量记录）
    --end   YYYYMMDD    强制结束日期（默认今天）
    --force-full        强制全量重拉（从 history_start 开始）
    --concurrency N     并发数（默认读 config.API_CONCURRENCY）
    --list              列出所有已注册接口后退出
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from . import config as cfg
from .api_catalog import CATALOG, CATALOG_MAP, ApiSpec
from .meta import ensure_log_table
from .puller import pull_one
from .store import connection_ctx

logger = logging.getLogger(__name__)


def _parse_args():
    p = argparse.ArgumentParser(description="Tushare → StarRocks 数据拉取")
    p.add_argument("--api", help="接口名（逗号分隔），不填则拉取全部")
    p.add_argument("--start", dest="start_date", help="起始日期 YYYYMMDD")
    p.add_argument("--end",   dest="end_date",   help="结束日期 YYYYMMDD，默认今天")
    p.add_argument("--force-full", action="store_true",
                   help="强制全量重拉（忽略增量日志）")
    p.add_argument("--concurrency", type=int, default=cfg.API_CONCURRENCY,
                   help=f"并发数（默认 {cfg.API_CONCURRENCY}）")
    p.add_argument("--list", dest="list_apis", action="store_true",
                   help="列出所有接口后退出")
    return p.parse_args()


def _select_specs(api_arg: str | None) -> list[ApiSpec]:
    if not api_arg:
        return list(CATALOG)
    names = [n.strip() for n in api_arg.split(",") if n.strip()]
    specs: list[ApiSpec] = []
    for name in names:
        if name not in CATALOG_MAP:
            logger.error("未知接口：%s，可用接口：%s", name, ", ".join(CATALOG_MAP))
            sys.exit(1)
        specs.append(CATALOG_MAP[name])
    return specs


def _run_spec(spec: ApiSpec, today: str, args) -> tuple[str, str, float]:
    """在线程中执行单接口拉取，返回 (name, status, elapsed)。"""
    t0 = time.monotonic()
    biz_start = args.start_date or "增量"
    biz_end   = args.end_date or today
    logger.info("[%s] 任务开始 业务期间=%s→%s", spec.name, biz_start, biz_end)
    try:
        with connection_ctx() as conn:
            pull_one(
                spec,
                conn,
                today=today,
                force_start=args.start_date,
                force_end=args.end_date,
                force_full=args.force_full,
            )
        elapsed = time.monotonic() - t0
        logger.info("[%s] 任务完成 耗时=%.1fs", spec.name, elapsed)
        return (spec.name, "OK", elapsed)
    except Exception as exc:
        elapsed = time.monotonic() - t0
        logger.error("[%s] 任务失败 耗时=%.1fs 原因=%s", spec.name, elapsed,
                     str(exc)[:200], exc_info=True)
        return (spec.name, f"ERROR: {exc}", elapsed)


def main():
    cfg.setup_logging()
    args = _parse_args()
    today = datetime.now().strftime("%Y%m%d")

    if args.list_apis:
        print(f"{'接口名':<25} {'策略':<20} {'表名'}")
        print("-" * 70)
        for spec in CATALOG:
            print(f"{spec.name:<25} {spec.strategy:<20} {spec.table}")
        return

    # ── 进程锁：防止多个 pipeline 并发导致 FULL_REFRESH 表重复写入 ────────────
    _LOCK_FILE = "/tmp/tushare_starrocks_main.lock"
    lock_fd = open(_LOCK_FILE, "w")
    try:
        import fcntl
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (ImportError, OSError):
        lock_fd.close()
        logger.error("另一个 pipeline 实例正在运行（锁文件 %s），退出", _LOCK_FILE)
        sys.exit(1)

    try:
        specs = _select_specs(args.api)
        logger.info("本次拉取 %d 个接口，并发数 %d，日期范围 %s → %s",
                    len(specs), args.concurrency,
                    args.start_date or "增量",
                    args.end_date or today)

        # 建元数据表（幂等）
        with connection_ctx() as conn:
            ensure_log_table(conn)

        t_start = time.monotonic()
        results: list[tuple[str, str, float]] = []

        if args.concurrency <= 1:
            # 单线程顺序执行
            for spec in specs:
                results.append(_run_spec(spec, today, args))
        else:
            with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
                futures = {executor.submit(_run_spec, spec, today, args): spec
                           for spec in specs}
                for fut in as_completed(futures):
                    results.append(fut.result())

        # ── 汇总摘要 ─────────────────────────────────────────────────────────────
        ok     = [r for r in results if r[1] == "OK"]
        failed = [r for r in results if r[1] != "OK"]
        total_elapsed = time.monotonic() - t_start

        logger.info("=" * 60)
        logger.info("完成：%d 成功 / %d 失败，总耗时 %.1fs", len(ok), len(failed), total_elapsed)
        if failed:
            for name, status, _ in failed:
                logger.warning("  FAIL %s: %s", name, status)
            sys.exit(1)
    finally:
        import fcntl
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()
        try:
            os.unlink(_LOCK_FILE)
        except OSError:
            pass


if __name__ == "__main__":
    main()
