"""首次运行辅助脚本：以有头模式打开闲鱼网页版，供人工扫码登录并持久化 Profile。"""

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from playwright.sync_api import sync_playwright
from src.config import load_settings


def run_login_setup() -> None:
    settings = load_settings()
    browser_cfg = settings.get("browser", {})
    profile_rel = browser_cfg.get("user_data_dir", "data/browser_profile")
    channel = browser_cfg.get("channel") or None
    profile_dir = (PROJECT_ROOT / profile_rel).resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)

    print(f"[login_setup] 浏览器配置目录: {profile_dir}")
    print("[login_setup] 正在启动浏览器，请稍候...")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel=channel,
            headless=False,
            locale="zh-CN",
            viewport={"width": 1280, "height": 860},
            ignore_default_args=["--no-sandbox", "--enable-automation"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto("https://www.goofish.com/", wait_until="domcontentloaded", timeout=60000)

        print("\n" + "=" * 60)
        print("请在弹出的浏览器窗口中完成【闲鱼扫码登录】。")
        print("如果页面出现滑块验证，也请一并手动完成。")
        print("确认右上角已显示你的账号头像后，回到本终端按 Enter 键保存并退出。")
        print("=" * 60)
        input()

        cookies = context.cookies()
        cookies_path = PROJECT_ROOT / "data" / "cookies.json"
        cookies_path.write_text(json.dumps(cookies, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[login_setup] 已导出 {len(cookies)} 条 Cookie 至 {cookies_path}")

        context.close()
    print("[login_setup] 登录态已保存！现在可以运行 `python -m src.fetcher` 测试抓取。")


if __name__ == "__main__":
    run_login_setup()
