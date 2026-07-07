# scraper-station — 全栈数据采集工作站

> "从轻到重，够用就停，能不开浏览器就别开"

基于小红书 @张晓浣 推荐的工具栈搭建的全网数据采集系统。

## 工具栈（5 层策略）

| 层级 | 工具 | 用途 | 何时用 |
|------|------|------|--------|
| L1 | **WebSearch** | 搜索引擎检索 | 公开信息查一下即可 |
| L2 | **WebFetch / httpx** | HTTP 直接抓取 | 简单网页、无 JS 渲染 |
| L3 | **Scrapling** | 自适应爬虫 + 反爬隐身 | 需要绕过 Cloudflare/反爬 |
| L4 | **Agent-reach** | 社媒平台 API 访问 | 小红书/X/抖音/公众号 |
| L5 | **CDP / Browser-Use** | 浏览器自动化 | 需要登录态、复杂交互 |

## 安装

```bash
cd E:/work/scraper-station
. .venv/Scripts/activate
pip install -e .
```

## 快速开始

```python
from scraper_station.web_access import WebAccess, smart_fetch

# 自动选策略
wa = WebAccess(strategy="auto")
result = wa.fetch("https://example.com")
print(result.text[:500])

# 需要登录态
result = wa.fetch("https://admin.example.com", use_login_state=True)

# 搜索引擎
results = wa.search("Python web scraping 2025")
```

```python
# Scrapling — 反爬隐身
import scrapling
page = scrapling.fetch("https://cloudflare-protected-site.com")

# Agent-reach — 社媒 API
from agent_reach import Platform
# 支持: 小红书 / X / 抖音 / YouTube / Reddit / 公众号

# Browser-Use — LLM 浏览器自动化
from browser_use import Browser
```

## 项目结构

```
scraper-station/
├── scraper_station/
│   ├── __init__.py
│   └── web_access.py      # 智能联网模块 (5层策略)
├── agent-reach/            # [git clone] 社媒平台 API
├── .venv/
├── CLAUDE.md
├── README.md
└── pyproject.toml
```

## 核心原则

1. **从轻到重** — WebSearch → WebFetch → Scrapling → CDP → Browser
2. **够用就停** — 上一层能拿到数据，绝不启动下一层
3. **能不开浏览器就别开** — 浏览器是最后手段
4. **复用登录态** — CDP 接管日常 Chrome，无需重复登录
