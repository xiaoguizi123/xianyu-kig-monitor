# 闲鱼 Kig 头壳每日监控

基于 Playwright + SQLite 的闲鱼 Kig 头壳每日定点监控工具，支持按固定工作室/卖家白名单筛选、过滤杂牌与引流配件、追踪上新与价格变动（仅保留最早价格与最新价格），并生成可视化 HTML 报告与消息通知。

---

## 目录结构

```text
xianyu-kig-monitor/
├── config/
│   ├── settings.yaml       # 浏览器、搜索模式、数据库与通知配置
│   └── rules.yaml          # 价格区间、工作室/卖家白名单、杂牌黑名单规则
├── data/                   # 运行时数据（已在 .gitignore 中忽略）
│   ├── browser_profile/    # Playwright 持久化浏览器配置
│   ├── cookies.json        # 自动导出与续期的闲鱼 Cookie
│   ├── kig_monitor.db      # SQLite 数据库
│   └── latest_report.html  # 最新一次运行生成的可视化报告
├── logs/                   # 每日运行日志（monitor_YYYY-MM-DD.log）
├── scripts/
│   ├── login_setup.py      # 首次扫码登录并保存 Cookie / Profile
│   └── register_task.ps1   # 注册 Windows 每天 22:00 自动运行任务
├── src/
│   ├── config.py           # YAML 配置加载
│   ├── fetcher.py          # Playwright 有头抓取与接口响应拦截
│   ├── filter.py           # 价格区间、黑名单与白名单过滤
│   ├── storage.py          # SQLite 存储、上新与调价 Diff（仅留最早/最新价）
│   ├── notifier.py         # 控制台/Webhook 推送、风控告警与 HTML 报告生成
│   └── main.py             # 主流程入口
├── .gitignore
└── requirements.txt
```

---

## 环境安装

在项目根目录 `e:\gemini_project\xianyu-kig-monitor` 下执行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

> 默认配置使用本机已安装的 Microsoft Edge（`channel: "msedge"`）并以有头模式（`headless: false`）运行，以降低被闲鱼前端风控拦截的概率。

---

## 使用步骤

### 1. 首次扫码登录（保存 Cookie）

```powershell
python scripts/login_setup.py
```

在弹出的浏览器窗口中完成闲鱼扫码登录（如有滑块请一并手动完成），确认已登录后回到终端按 `Enter` 保存。脚本会自动将登录态持久化到 `data/browser_profile/` 与 `data/cookies.json`，后续运行会自动携带并续期 Cookie。

### 2. 配置监控对象与过滤规则

- **[config/settings.yaml](config/settings.yaml)**：
  - `search.mode`：`keyword`（按关键词全站搜索）或 `seller`（抓取指定卖家主页）。
  - `search.keywords`：搜索关键词列表（例如 `摸鱼工坊`）。
  - `notifier`：配置推送渠道（`console` / `feishu` / `wecom` / `serverchan`）与 `webhook_url`。
- **[config/rules.yaml](config/rules.yaml)**：
  - `price_range`：合理价格区间（过滤引流低价与配件定金）。
  - `whitelist.studios` / `whitelist.sellers`：固定关注的工作室名称及别名，或指定卖家。
  - `blacklist_keywords`：杂牌、配件、求购、白模等排除词。

### 3. 手动运行一次

```powershell
python -m src.main
```

运行完成后：
- **可视化报告**：直接用浏览器打开 `data/latest_report.html`，可直观查看封面图、今日上新、价格变动（最早价 vs 最新价）及当前全部在售列表。
- **运行日志**：查看 `logs/monitor_YYYY-MM-DD.log`。

---

## 定时任务（每天 22:00 自动运行）

项目已提供一键注册 Windows 任务计划程序的脚本 [scripts/register_task.ps1](scripts/register_task.ps1)（任务名：`XianyuKigDailyMonitor`）：

```powershell
# 注册或更新每天 22:00 定时任务
powershell -ExecutionPolicy Bypass -File scripts/register_task.ps1

# 立即手动触发一次定时任务
Start-ScheduledTask -TaskName "XianyuKigDailyMonitor"

# 取消并删除定时任务
Unregister-ScheduledTask -TaskName "XianyuKigDailyMonitor" -Confirm:$false
```

---

## 常见问题

- **提示触发「非法访问」或滑块/登录失效**：说明当前 Cookie 已过期或触发风控，重新执行 `python scripts/login_setup.py` 完成登录后即可恢复。
- **如何只查看某几家新增工作室**：在 `config/settings.yaml` 的 `search.keywords` 添加工作室关键词，同时在 `config/rules.yaml` 的 `whitelist.studios` 补充该工作室名称及常用别名。
