"""上新、降价通知、可视化 HTML 报告生成与风控告警模块。"""

from __future__ import annotations

from datetime import datetime
import html
from pathlib import Path
from typing import Any

import requests

from src.storage import DiffResult, TrackedItem


def _format_diff_message(diff: DiffResult) -> tuple[str, str]:
    today = datetime.now().strftime("%Y-%m-%d")
    title = f"闲鱼 Kig 头壳日报 ({today})：上新 {len(diff.new_items)} / 调价 {len(diff.price_changes)}"

    lines: list[str] = [title, "=" * 48]
    if diff.new_items:
        lines.append(f"\n【今日上新 ({len(diff.new_items)} 件)】")
        for idx, (item, brand) in enumerate(diff.new_items, start=1):
            short_title = item.title.replace("\n", " ")[:60]
            lines.append(
                f"{idx}. [{brand}] ¥{item.price:.0f} | {short_title}\n"
                f"   卖家: {item.seller or '未知'} | {item.url}"
            )

    if diff.price_changes:
        lines.append(f"\n【价格变动 ({len(diff.price_changes)} 件)】")
        for idx, pc in enumerate(diff.price_changes, start=1):
            delta_prev = pc.current_price - pc.previous_price
            trend_prev = f"降 ¥{abs(delta_prev):.0f}" if delta_prev < 0 else f"涨 ¥{delta_prev:.0f}"
            short_title = pc.item.title.replace("\n", " ")[:60]
            lines.append(
                f"{idx}. [{pc.brand}] 最新 ¥{pc.current_price:.0f}（最早 ¥{pc.initial_price:.0f}，本次{trend_prev}）\n"
                f"   {short_title}\n"
                f"   卖家: {pc.item.seller or '未知'} | {pc.item.url}"
            )

    if not diff.new_items and not diff.price_changes:
        lines.append("\n今日暂无上新或价格变动。")

    return title, "\n".join(lines)


def _price_badge(initial_price: float, current_price: float) -> str:
    diff = current_price - initial_price
    if abs(diff) < 1e-6:
        return '<span class="badge badge-neutral">暂无调价</span>'
    if diff < 0:
        return f'<span class="badge badge-drop">较最早降 ¥{abs(diff):.0f}</span>'
    return f'<span class="badge badge-rise">较最早涨 ¥{diff:.0f}</span>'


def _render_card(
    *,
    title: str,
    brand: str,
    seller: str,
    url: str,
    cover_img: str,
    initial_price: float,
    current_price: float,
    tag_html: str,
    meta_text: str,
) -> str:
    safe_title = html.escape(title.replace("\n", " "))
    safe_brand = html.escape(brand)
    safe_seller = html.escape(seller or "未知")
    safe_url = html.escape(url)
    safe_img = html.escape(cover_img)

    img_html = (
        f'<img src="{safe_img}" alt="cover" loading="lazy" />'
        if safe_img
        else '<div class="no-img">暂无封面</div>'
    )
    old_price_html = (
        f'<span class="old-price">最早 ¥{initial_price:.0f}</span>'
        if abs(current_price - initial_price) > 1e-6
        else f'<span class="old-price">首次价 ¥{initial_price:.0f}</span>'
    )

    return f"""
    <div class="card">
      <a class="thumb" href="{safe_url}" target="_blank" rel="noopener">{img_html}</a>
      <div class="info">
        <div class="top-row">
          <span class="brand">{safe_brand}</span>
          {tag_html}
          {_price_badge(initial_price, current_price)}
        </div>
        <a class="title" href="{safe_url}" target="_blank" rel="noopener">{safe_title}</a>
        <div class="price-row">
          <span class="now-price">¥{current_price:.0f}</span>
          {old_price_html}
        </div>
        <div class="meta">卖家：{safe_seller} · {html.escape(meta_text)}</div>
      </div>
    </div>
    """


def write_html_report(
    report_path: str | Path,
    diff: DiffResult,
    on_sale_items: list[TrackedItem],
) -> Path:
    """生成直观的可视化 HTML 报告，支持双击浏览器直接查看。"""
    out = Path(report_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    new_cards = "\n".join(
        _render_card(
            title=item.title,
            brand=brand,
            seller=item.seller,
            url=item.url,
            cover_img=item.cover_img,
            initial_price=item.price,
            current_price=item.price,
            tag_html='<span class="badge badge-new">今日上新</span>',
            meta_text="今日首次发现",
        )
        for item, brand in diff.new_items
    ) or '<p class="empty">今日暂无新增上架。</p>'

    change_cards = "\n".join(
        _render_card(
            title=pc.item.title,
            brand=pc.brand,
            seller=pc.item.seller,
            url=pc.item.url,
            cover_img=pc.item.cover_img,
            initial_price=pc.initial_price,
            current_price=pc.current_price,
            tag_html='<span class="badge badge-change">价格变动</span>',
            meta_text=f"上次 ¥{pc.previous_price:.0f} → 最新 ¥{pc.current_price:.0f}",
        )
        for pc in diff.price_changes
    ) or '<p class="empty">今日暂无价格变动。</p>'

    all_cards = "\n".join(
        _render_card(
            title=it.title,
            brand=it.brand,
            seller=it.seller,
            url=it.url,
            cover_img=it.cover_img,
            initial_price=it.initial_price,
            current_price=it.current_price,
            tag_html='<span class="badge badge-sale">在售</span>',
            meta_text=f"首次收录 {it.first_seen_at[:10]} · 更新 {it.last_seen_at[:16]}",
        )
        for it in on_sale_items
    ) or '<p class="empty">当前数据库暂无在售记录。</p>'

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>闲鱼 Kig 头壳监控报告</title>
  <style>
    :root {{ --bg:#f6f7fb; --card:#fff; --text:#1f2328; --muted:#656d76; --border:#e5e7eb; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; padding:24px; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }}
    .container {{ max-width:1100px; margin:0 auto; }}
    header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:20px; }}
    h1 {{ margin:0; font-size:22px; }}
    .summary {{ display:flex; gap:12px; flex-wrap:wrap; }}
    .stat {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:10px 16px; font-size:14px; }}
    .stat strong {{ font-size:18px; margin-left:6px; }}
    h2 {{ margin:26px 0 12px; font-size:17px; border-left:4px solid #ffda44; padding-left:10px; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(330px, 1fr)); gap:14px; }}
    .card {{ display:flex; gap:12px; background:var(--card); border:1px solid var(--border); border-radius:12px; padding:12px; transition:box-shadow .15s; }}
    .card:hover {{ box-shadow:0 4px 14px rgba(0,0,0,.06); }}
    .thumb {{ width:96px; height:96px; flex-shrink:0; border-radius:8px; overflow:hidden; background:#f0f1f5; display:flex; align-items:center; justify-content:center; }}
    .thumb img {{ width:100%; height:100%; object-fit:cover; }}
    .no-img {{ font-size:12px; color:var(--muted); }}
    .info {{ flex:1; min-width:0; display:flex; flex-direction:column; gap:6px; }}
    .top-row {{ display:flex; flex-wrap:wrap; gap:6px; align-items:center; }}
    .brand {{ background:#eef2ff; color:#3730a3; font-size:12px; font-weight:600; padding:2px 8px; border-radius:999px; }}
    .badge {{ font-size:11px; font-weight:600; padding:2px 7px; border-radius:999px; }}
    .badge-new {{ background:#dcfce7; color:#166534; }}
    .badge-change {{ background:#fef3c7; color:#92400e; }}
    .badge-sale {{ background:#f3f4f6; color:#374151; }}
    .badge-drop {{ background:#dcfce7; color:#15803d; }}
    .badge-rise {{ background:#fee2e2; color:#b91c1c; }}
    .badge-neutral {{ background:#f3f4f6; color:#6b7280; }}
    .title {{ color:var(--text); text-decoration:none; font-size:14px; font-weight:500; line-height:1.4; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}
    .title:hover {{ color:#2563eb; }}
    .price-row {{ display:flex; align-items:baseline; gap:8px; }}
    .now-price {{ color:#e11d48; font-size:18px; font-weight:700; }}
    .old-price {{ color:var(--muted); font-size:12px; }}
    .meta {{ color:var(--muted); font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
    .empty {{ color:var(--muted); font-size:14px; background:var(--card); border:1px dashed var(--border); border-radius:10px; padding:14px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>闲鱼 Kig 头壳监控报告</h1>
        <div style="color:#656d76;font-size:13px;margin-top:4px;">更新时间：{now_str}（价格仅保留最早价与最新价）</div>
      </div>
      <div class="summary">
        <div class="stat">今日上新<strong>{len(diff.new_items)}</strong></div>
        <div class="stat">价格变动<strong>{len(diff.price_changes)}</strong></div>
        <div class="stat">当前在售<strong>{len(on_sale_items)}</strong></div>
      </div>
    </header>

    <h2>今日上新</h2>
    <div class="grid">{new_cards}</div>

    <h2>价格变动</h2>
    <div class="grid">{change_cards}</div>

    <h2>当前在售全览（按最新价由低到高）</h2>
    <div class="grid">{all_cards}</div>
  </div>
</body>
</html>
"""
    out.write_text(html_doc, encoding="utf-8")
    return out


def _dispatch(title: str, body: str, notifier_cfg: dict[str, Any]) -> None:
    print(body)

    channel = str(notifier_cfg.get("channel", "console")).strip().lower()
    webhook_url = str(notifier_cfg.get("webhook_url", "")).strip()
    if channel == "console" or not webhook_url:
        return

    try:
        if channel == "feishu":
            resp = requests.post(
                webhook_url,
                json={"msg_type": "text", "content": {"text": body}},
                timeout=15,
            )
        elif channel == "wecom":
            resp = requests.post(
                webhook_url,
                json={"msgtype": "markdown", "markdown": {"content": body}},
                timeout=15,
            )
        elif channel == "serverchan":
            resp = requests.post(
                webhook_url,
                data={"title": title, "desp": body},
                timeout=15,
            )
        else:
            print(f"[notifier] 未知推送渠道: {channel}，已仅输出到控制台。")
            return

        if resp.status_code >= 400:
            print(f"[notifier] 推送失败 ({resp.status_code}): {resp.text[:200]}")
    except Exception as exc:
        print(f"[notifier] 推送请求异常: {exc}")


def notify_diff(diff: DiffResult, notifier_cfg: dict[str, Any]) -> None:
    """推送今日上新与价格变动报告。"""
    if not notifier_cfg.get("enabled", True):
        return

    has_updates = bool(diff.new_items or diff.price_changes)
    if not has_updates and not notifier_cfg.get("notify_on_empty", False):
        print("[notifier] 今日无上新且无调价，跳过推送。")
        return

    title, body = _format_diff_message(diff)
    _dispatch(title, body, notifier_cfg)


def notify_alert(message: str, notifier_cfg: dict[str, Any]) -> None:
    """推送需要人工介入的风控/登录态告警。"""
    if not notifier_cfg.get("enabled", True) or not notifier_cfg.get("alert_on_captcha", True):
        print(f"[alert] {message}")
        return

    title = "闲鱼 Kig 监控告警（需人工处理）"
    body = f"[{title}]\n时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n详情: {message}"
    _dispatch(title, body, notifier_cfg)
