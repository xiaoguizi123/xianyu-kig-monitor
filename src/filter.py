"""杂牌过滤、价格区间校验与固定几家白名单匹配模块。"""

from __future__ import annotations

from typing import Any

from src.config import PROJECT_ROOT, load_rules
from src.fetcher import RawItem


def _match_whitelist(item: RawItem, whitelist_cfg: dict[str, Any]) -> str | None:
    """匹配固定工作室或固定卖家白名单，命中则返回标准标签，否则返回 None。"""
    sellers = [str(s).strip().lower() for s in (whitelist_cfg.get("sellers") or []) if str(s).strip()]
    if sellers and item.seller.strip().lower() in sellers:
        return f"卖家:{item.seller.strip()}"

    studios: dict[str, list[str]] = whitelist_cfg.get("studios") or {}
    text = f"{item.title} {item.description}".lower()
    for studio_name, aliases in studios.items():
        candidates = [studio_name, *(aliases or [])]
        for alias in candidates:
            alias_norm = str(alias).strip().lower()
            if alias_norm and alias_norm in text:
                return str(studio_name)
    return None


def filter_items(items: list[RawItem], rules: dict[str, Any]) -> list[tuple[RawItem, str]]:
    """返回通过筛选的 (商品, 命中的工作室/卖家标签) 列表。"""
    price_cfg = rules.get("price_range") or {}
    min_price = float(price_cfg.get("min", 0))
    max_price = float(price_cfg.get("max", float("inf")))

    blacklist = [
        str(kw).strip().lower()
        for kw in (rules.get("blacklist_keywords") or [])
        if str(kw).strip()
    ]
    whitelist_cfg = rules.get("whitelist") or {}

    results: list[tuple[RawItem, str]] = []
    for item in items:
        if not (min_price <= item.price <= max_price):
            continue

        text_lower = f"{item.title} {item.description}".lower()
        if any(bad_kw in text_lower for bad_kw in blacklist):
            continue

        matched_tag = _match_whitelist(item, whitelist_cfg)
        if matched_tag is None:
            continue

        results.append((item, matched_tag))

    return results


if __name__ == "__main__":
    import json
    from src.fetcher import _extract_items_from_payload

    debug_file = PROJECT_ROOT / "data" / "debug_last_response.json"
    if not debug_file.exists():
        print("未找到 data/debug_last_response.json，请先运行 `python -m src.fetcher`。")
        raise SystemExit(1)

    raw_records = json.loads(debug_file.read_text(encoding="utf-8"))
    sample_items: dict[str, RawItem] = {}
    for entry in raw_records:
        for it in _extract_items_from_payload(entry.get("payload", {})):
            sample_items[it.item_id] = it

    rules_cfg = load_rules()
    matched = filter_items(list(sample_items.values()), rules_cfg)
    print(f"样本总数: {len(sample_items)} | 过滤后命中白名单: {len(matched)}")
    for idx, (it, tag) in enumerate(matched, start=1):
        print(f"{idx:>2}. [{tag}] [¥{it.price:.0f}] {it.title[:60]}... | {it.url}")
