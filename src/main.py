"""主流程入口：读取配置 -> 抓取数据 -> 杂牌过滤 -> SQLite Diff -> 生成报告与推送。"""

from __future__ import annotations

from datetime import datetime
import logging
import sys

from src.config import PROJECT_ROOT, load_rules, load_settings
from src.fetcher import RiskControlError, fetch_items
from src.filter import filter_items
from src.notifier import notify_alert, notify_diff, write_html_report
from src.storage import list_on_sale_items, sync_and_diff


def _setup_logging() -> logging.Logger:
    logs_dir = PROJECT_ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"monitor_{datetime.now().strftime('%Y-%m-%d')}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    return logging.getLogger("xianyu_kig_monitor")


def main() -> int:
    logger = _setup_logging()
    settings = load_settings()
    rules = load_rules()
    notifier_cfg = settings.get("notifier") or {}

    try:
        logger.info("开始抓取闲鱼商品列表...")
        raw_items = fetch_items(settings)
        logger.info("抓取完成，原始商品数: %d", len(raw_items))
    except RiskControlError as exc:
        logger.error("触发风控或登录失效: %s", exc)
        notify_alert(str(exc), notifier_cfg)
        return 2
    except Exception as exc:
        logger.exception("抓取过程发生未预期异常")
        notify_alert(f"抓取异常: {exc}", notifier_cfg)
        return 1

    filtered_items = filter_items(raw_items, rules)
    logger.info("白名单与杂牌过滤完成，有效商品数: %d", len(filtered_items))

    db_rel = (settings.get("database") or {}).get("path", "data/kig_monitor.db")
    db_path = (PROJECT_ROOT / db_rel).resolve()

    diff = sync_and_diff(db_path, filtered_items)
    on_sale_items = list_on_sale_items(db_path)
    report_path = write_html_report(PROJECT_ROOT / "data" / "latest_report.html", diff, on_sale_items)
    logger.info(
        "数据库比对完成：今日上新 %d 件，价格变动 %d 件，当前在售 %d 件",
        len(diff.new_items),
        len(diff.price_changes),
        len(on_sale_items),
    )
    logger.info("可视化报告已生成: %s", report_path)

    notify_diff(diff, notifier_cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
