"""scraper-station — 全栈数据采集工作站

集成了小红书上推荐的全网采集工具栈：

工具栈（从轻到重，够用就停）：
  1. WebSearch — 搜索引擎检索（最轻）
  2. WebFetch / curl — HTTP 直接抓取（适中）
  3. Scrapling — 自适应爬虫 + 反爬隐身
  4. Agent-reach — 社媒平台 API 访问
  5. Browser-Use — LLM 驱动的浏览器自动化
  6. CDP (Chrome DevTools) — 接管日常 Chrome（最重）

核心原则：
  - 从轻到重，够用就停
  - 能不开浏览器就别开
  - 能静态抓就不渲染
  - 能 API 就不爬虫
"""

__version__ = "0.1.0"
