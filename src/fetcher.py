"""基于 Playwright 的闲鱼数据抓取与接口响应拦截模块。"""

from __future__ import annotations

from dataclasses import dataclass
import json
import random
import re
import time
from typing import Any
from urllib.parse import quote

from playwright.sync_api import Page, Response, sync_playwright

from src.config import PROJECT_ROOT, load_settings


class RiskControlError(RuntimeError):
    """触发登录失效、滑块验证或风控拦截时抛出。"""


@dataclass
class RawItem:
    item_id: str
    title: str
    price: float
    seller: str
    url: str
    cover_img: str = ""
    description: str = ""


def _random_sleep(settings: dict[str, Any]) -> None:
    browser_cfg = settings.get("browser", {})
    low = float(browser_cfg.get("request_delay_min", 3.0))
    high = float(browser_cfg.get("request_delay_max", 7.0))
    time.sleep(random.uniform(low, max(low, high)))


def _parse_price(raw_price: Any) -> float | None:
    if raw_price is None:
        return None
    if isinstance(raw_price, (int, float)):
        return float(raw_price)
    if isinstance(raw_price, list):
        # 闲鱼接口常见格式: [{"type": "sign", "text": "¥"}, {"type": "integer", "text": "2800"}, ...]
        joined = "".join(str(part.get("text", "")) for part in raw_price if isinstance(part, dict))
        raw_price = joined
    text = str(raw_price).replace(",", "").strip()
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    return float(match.group(1)) if match else None


def _parse_json_or_jsonp(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass
    # 兼容 mtopjsonp1({...}) 格式
    match = re.match(r"^[a-zA-Z0-9_]+\((.*)\);?$", text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _extract_item_from_node(node: dict[str, Any]) -> RawItem | None:
    """兼容闲鱼搜索/个人主页常见 JSON 节点结构。"""
    # 常见结构 1: node["data"]["item"]["main"]["exContent"]
    ex_content = (
        node.get("data", {})
        .get("item", {})
        .get("main", {})
        .get("exContent")
    )
    click_param = (
        node.get("data", {})
        .get("item", {})
        .get("main", {})
        .get("clickParam", {})
        .get("args", {})
    )
    if isinstance(ex_content, dict):
        item_id = str(ex_content.get("itemId") or click_param.get("item_id") or "").strip()
        title = str(ex_content.get("title") or "").strip()
        price = _parse_price(ex_content.get("price"))
        seller = str(ex_content.get("userNickName") or ex_content.get("nick") or "").strip()
        pic_url = str(ex_content.get("picUrl") or "").strip()
        if item_id and title and price is not None:
            return RawItem(
                item_id=item_id,
                title=title,
                price=price,
                seller=seller,
                url=f"https://www.goofish.com/item?id={item_id}",
                cover_img=pic_url,
            )

    # 常见结构 2: 扁平字段（如个人主页接口）
    item_id = str(node.get("itemId") or node.get("id") or "").strip()
    title = str(node.get("title") or node.get("desc") or "").strip()
    price = _parse_price(node.get("price") or node.get("soldPrice"))
    seller = str(node.get("userNick") or node.get("sellerNick") or "").strip()
    pic_url = str(node.get("picUrl") or node.get("firstPicUrl") or "").strip()
    if item_id and title and price is not None:
        return RawItem(
            item_id=item_id,
            title=title,
            price=price,
            seller=seller,
            url=f"https://www.goofish.com/item?id={item_id}",
            cover_img=pic_url,
        )
    return None


def _extract_items_from_payload(payload: Any) -> list[RawItem]:
    """从接口 JSON 中提取商品列表。"""
    results: list[RawItem] = []
    if not isinstance(payload, dict):
        return results

    data = payload.get("data", {})
    if not isinstance(data, dict):
        return results

    candidates = data.get("resultList") or data.get("cardList") or data.get("items") or []
    if not isinstance(candidates, list):
        return results

    for node in candidates:
        if isinstance(node, dict):
            item = _extract_item_from_node(node)
            if item:
                results.append(item)
    return results


def _check_risk_control(page: Page) -> None:
    url = page.url.lower()
    if "login" in url or "passport" in url:
        raise RiskControlError(f"页面跳转至登录页，Cookie 可能已失效: {page.url}")

    # 检查常见滑块/风控容器与非法访问提示
    for selector in ("#nc_1_n1z", ".baxia-dialog", "iframe[src*='captcha']", "iframe[src*='punish']"):
        if page.locator(selector).count() > 0:
            raise RiskControlError(f"检测到风控/滑块验证元素 ({selector})，请人工处理后重试。")
    if page.locator("text=非法访问").count() > 0:
        raise RiskControlError("触发闲鱼「非法访问」拦截，请确认使用正常浏览器且登录态有效。")


def _extract_items_from_dom(page: Page) -> list[RawItem]:
    """当接口拦截未命中时的 DOM 兜底解析。"""
    raw_cards: list[dict[str, Any]] = page.evaluate(
        """() => {
            const links = Array.from(document.querySelectorAll('a[href*="item?id="], a[href*="item.htm"]'));
            return links.map(a => {
                const text = (a.innerText || '').trim();
                const img = a.querySelector('img');
                return {
                    href: a.href || '',
                    text,
                    img: img ? (img.src || '') : ''
                };
            });
        }"""
    )
    items: list[RawItem] = []
    for card in raw_cards:
        href = card.get("href", "")
        id_match = re.search(r"[?&]id=(\d+)", href)
        if not id_match:
            continue
        item_id = id_match.group(1)
        lines = [line.strip() for line in card.get("text", "").splitlines() if line.strip()]
        price = None
        title_parts: list[str] = []
        for line in lines:
            if price is None and ("¥" in line or re.fullmatch(r"\d+(?:\.\d+)?", line)):
                price = _parse_price(line)
            else:
                title_parts.append(line)
        if price is None:
            continue
        items.append(
            RawItem(
                item_id=item_id,
                title=" ".join(title_parts[:2]) or "(无标题)",
                price=price,
                seller="",
                url=f"https://www.goofish.com/item?id={item_id}",
                cover_img=card.get("img", ""),
            )
        )
    return items


def fetch_items(settings: dict[str, Any]) -> list[RawItem]:
    """根据 settings.yaml 的模式（关键词搜索或固定卖家主页）抓取在售列表。"""
    browser_cfg = settings.get("browser", {})
    search_cfg = settings.get("search", {})

    profile_dir = (PROJECT_ROOT / browser_cfg.get("user_data_dir", "data/browser_profile")).resolve()
    cookies_path = PROJECT_ROOT / "data" / "cookies.json"
    if not profile_dir.exists() and not cookies_path.exists():
        raise RiskControlError("未找到浏览器登录态或 cookies.json，请先运行 `python scripts/login_setup.py` 完成扫码登录。")
    profile_dir.mkdir(parents=True, exist_ok=True)

    headless = bool(browser_cfg.get("headless", False))
    channel = browser_cfg.get("channel") or None
    mode = search_cfg.get("mode", "keyword")
    max_pages = int(search_cfg.get("max_pages", 3))
    debug_save_raw = bool(search_cfg.get("debug_save_raw", False))

    captured_payloads: list[tuple[str, dict[str, Any]]] = []
    seen_api_urls: list[str] = []
    collected: dict[str, RawItem] = {}

    def on_response(response: Response) -> None:
        url = response.url
        if "mtop" not in url and "h5api" not in url:
            return
        seen_api_urls.append(f"{response.status} {url.split('?')[0]}")
        try:
            body = response.text()
        except Exception:
            return
        payload = _parse_json_or_jsonp(body)
        if payload is not None:
            captured_payloads.append((url, payload))

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel=channel,
            headless=headless,
            locale="zh-CN",
            viewport={"width": 1280, "height": 860},
            ignore_default_args=["--no-sandbox", "--enable-automation"],
        )
        if cookies_path.exists():
            try:
                saved_cookies = json.loads(cookies_path.read_text(encoding="utf-8"))
                if isinstance(saved_cookies, list) and saved_cookies:
                    context.add_cookies(saved_cookies)
            except Exception:
                pass
        page = context.pages[0] if context.pages else context.new_page()
        page.on("response", on_response)

        try:
            if mode == "seller":
                targets = search_cfg.get("sellers", [])
                for seller_url in targets:
                    page.goto(seller_url, wait_until="domcontentloaded", timeout=60000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    _random_sleep(settings)
                    _check_risk_control(page)
                    for item in _extract_items_from_dom(page):
                        collected.setdefault(item.item_id, item)
            else:
                keywords = search_cfg.get("keywords", [])
                for kw in keywords:
                    search_url = f"https://www.goofish.com/search?q={quote(kw)}"
                    page.goto(search_url, wait_until="domcontentloaded", timeout=60000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except Exception:
                        pass
                    _random_sleep(settings)
                    _check_risk_control(page)

                    for _ in range(1, max_pages):
                        next_btn = page.locator("button:has-text('下一页'), .ant-pagination-next:not(.ant-pagination-disabled)")
                        if next_btn.count() == 0:
                            break
                        next_btn.first.click()
                        _random_sleep(settings)
                        _check_risk_control(page)

                    for item in _extract_items_from_dom(page):
                        collected.setdefault(item.item_id, item)

            for _, payload in captured_payloads:
                for item in _extract_items_from_payload(payload):
                    # 接口数据字段更完整，优先覆盖 DOM 兜底结果
                    collected[item.item_id] = item

            if debug_save_raw:
                data_dir = PROJECT_ROOT / "data"
                data_dir.mkdir(parents=True, exist_ok=True)
                if captured_payloads:
                    (data_dir / "debug_last_response.json").write_text(
                        json.dumps(
                            [{"url": u.split("?")[0], "payload": d} for u, d in captured_payloads[-5:]],
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                if not collected:
                    page.screenshot(path=str(data_dir / "debug_screenshot.png"), full_page=False)
                    print(f"[debug] 当前页面标题: {page.title()} | URL: {page.url}")
                    print(f"[debug] 捕获到的 mtop/h5api 接口数: {len(seen_api_urls)}")
                    for u in seen_api_urls[:10]:
                        print(f"  - {u}")
                    print("[debug] 已保存页面截图至 data/debug_screenshot.png")
        finally:
            try:
                if "login" not in page.url.lower() and "passport" not in page.url.lower():
                    cookies_path.parent.mkdir(parents=True, exist_ok=True)
                    cookies_path.write_text(
                        json.dumps(context.cookies(), ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
            except Exception:
                pass
            context.close()

    return list(collected.values())


if __name__ == "__main__":
    cfg = load_settings()
    items = fetch_items(cfg)
    print(f"共抓取到 {len(items)} 条商品：")
    for idx, it in enumerate(items[:15], start=1):
        print(f"{idx:>2}. [¥{it.price:.0f}] {it.title} | 卖家: {it.seller or '未知'} | {it.url}")
