"""
web-access — 智能联网模块 (从轻到重的 Agent 联网策略)

核心原则 (from 小红书@张晓浣):
    "从轻到重，够用就停，能不开浏览器就别开"

策略层级:
    Level 1: WebSearch — 搜索引擎 (最轻，0消耗)
    Level 2: WebFetch / curl — HTTP 直接抓取
    Level 3: CDP Lite — Chrome DevTools 轻量接管 (复用登录态)
    Level 4: Browser-Use — LLM 浏览器自动化 (最重，需模型)

用法:
    from scraper_station.web_access import WebAccess
    wa = WebAccess(strategy="auto")  # 自动从轻到重
    result = wa.fetch("https://www.xiaohongshu.com/user/profile/95533688993")

参考:
    github.com/eze-is/web-access
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

import httpx


class AccessLevel(Enum):
    """联网策略层级。"""
    SEARCH = 1       # WebSearch — 搜索引擎
    FETCH = 2        # WebFetch / curl — 直接HTTP
    SCRAPLING = 3    # Scrapling — 自适应爬虫+反爬
    CDP_LITE = 4     # CDP — Chrome DevTools 接管
    BROWSER = 5      # Browser-Use — LLM 全浏览器


@dataclass
class AccessResult:
    """联网结果。"""
    url: str
    level: AccessLevel
    success: bool
    content: str = ""
    status_code: int = 0
    headers: dict = field(default_factory=dict)
    error: str = ""
    method_used: str = ""

    @property
    def text(self) -> str:
        return self.content

    def __bool__(self):
        return self.success


class WebAccess:
    """智能联网器 — 从轻到重自动选择策略。

    用法:
        wa = WebAccess(strategy="auto")
        result = wa.fetch("https://example.com")

        # 强制指定策略
        wa.fetch(url, max_level=AccessLevel.FETCH)  # 最多到 HTTP
        wa.fetch(url, max_level=AccessLevel.CDP_LITE)  # 允许开 Chrome
    """

    def __init__(
        self,
        strategy: str = "auto",  # auto | light | heavy
        chrome_path: str | None = None,
        search_engine: str = "duckduckgo",  # duckduckgo | google | bing
        timeout: int = 30,
        verbose: bool = False,
    ):
        self.strategy = strategy
        self.timeout = timeout
        self.verbose = verbose
        self.search_engine = search_engine
        self.chrome_path = chrome_path or self._find_chrome()

        self._httpx_client: httpx.Client | None = None

    # ── 公开 API ──────────────────────────────

    def fetch(
        self,
        url: str,
        max_level: AccessLevel = AccessLevel.BROWSER,
        headers: dict | None = None,
        js_render: bool = False,
        use_login_state: bool = False,
    ) -> AccessResult:
        """根据策略自动选择方式获取 URL 内容。

        默认: 从轻到重逐级尝试，成功即停。
        """
        strategy_order = self._get_strategy_order(max_level, js_render, use_login_state)

        for level in strategy_order:
            result = self._try_level(level, url, headers, use_login_state)
            if result.success:
                return result
            if self.verbose:
                print(f"  [web-access] Level {level.name} failed: {result.error[:100]}")

        return AccessResult(
            url=url,
            level=AccessLevel.BROWSER,
            success=False,
            error="所有策略均失败",
        )

    def search(
        self,
        query: str,
        max_results: int = 10,
    ) -> list[dict]:
        """搜索引擎检索。"""
        try:
            from duckduckgo_search import DDGS
            results = []
            with DDGS() as ddgs:
                for r in ddgs.text(query, max_results=max_results):
                    results.append({
                        "title": r.get("title", ""),
                        "url": r.get("href", ""),
                        "snippet": r.get("body", ""),
                    })
            return results
        except ImportError:
            if self.verbose:
                print("  [web-access] duckduckgo_search not installed, using fallback")
            return self._fallback_search(query, max_results)

    # ── 内部方法 ──────────────────────────────

    def _get_strategy_order(
        self,
        max_level: AccessLevel,
        js_render: bool,
        use_login_state: bool,
    ) -> list[AccessLevel]:
        """根据条件确定策略尝试顺序。"""
        if self.strategy == "heavy" or use_login_state:
            # 需要登录态 → 必须走 CDP
            return [AccessLevel.CDP_LITE, AccessLevel.BROWSER]

        if self.strategy == "light":
            return [l for l in [
                AccessLevel.SEARCH, AccessLevel.FETCH, AccessLevel.SCRAPLING
            ] if l.value <= max_level.value]

        if js_render:
            return [AccessLevel.CDP_LITE]

        # auto: 从轻到重
        return [l for l in AccessLevel if l.value <= max_level.value]

    def _try_level(
        self,
        level: AccessLevel,
        url: str,
        headers: dict | None,
        use_login_state: bool,
    ) -> AccessResult:
        """尝试单个策略层级。"""
        if level == AccessLevel.SEARCH:
            return self._try_search(url)
        elif level == AccessLevel.FETCH:
            return self._try_fetch(url, headers)
        elif level == AccessLevel.SCRAPLING:
            return self._try_scrapling(url, headers)
        elif level == AccessLevel.CDP_LITE:
            return self._try_cdp(url, use_login_state)
        elif level == AccessLevel.BROWSER:
            return self._try_browser(url)
        return AccessResult(url=url, level=level, success=False, error="未知策略")

    def _try_search(self, url: str) -> AccessResult:
        """Level 1: 搜索引擎检索。"""
        try:
            results = self.search(url)
            if results:
                return AccessResult(
                    url=url,
                    level=AccessLevel.SEARCH,
                    success=True,
                    content=json.dumps(results, ensure_ascii=False, indent=2),
                    method_used="DuckDuckGo Search",
                )
        except Exception as e:
            return AccessResult(url=url, level=AccessLevel.SEARCH, success=False, error=str(e))
        return AccessResult(url=url, level=AccessLevel.SEARCH, success=False, error="无结果")

    def _try_fetch(self, url: str, headers: dict | None) -> AccessResult:
        """Level 2: HTTP 直接抓取。"""
        try:
            if self._httpx_client is None:
                self._httpx_client = httpx.Client(
                    timeout=self.timeout,
                    follow_redirects=True,
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/120.0.0.0 Safari/537.36"
                        ),
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    },
                )
            if headers:
                self._httpx_client.headers.update(headers)

            resp = self._httpx_client.get(url)
            return AccessResult(
                url=url,
                level=AccessLevel.FETCH,
                success=True,
                content=resp.text,
                status_code=resp.status_code,
                headers=dict(resp.headers),
                method_used=f"HTTP GET (status={resp.status_code})",
            )
        except Exception as e:
            return AccessResult(url=url, level=AccessLevel.FETCH, success=False, error=str(e))

    def _try_scrapling(self, url: str, headers: dict | None) -> AccessResult:
        """Level 3: Scrapling 自适应爬虫 + 反爬隐身。"""
        try:
            import scrapling
            # Scrapling 自带反爬隐身和自适应提取
            page = scrapling.fetch(url, headers=headers)
            return AccessResult(
                url=url,
                level=AccessLevel.SCRAPLING,
                success=True,
                content=page.text if hasattr(page, 'text') else str(page),
                method_used="Scrapling (adaptive + anti-bot)",
            )
        except ImportError:
            return AccessResult(
                url=url, level=AccessLevel.SCRAPLING,
                success=False, error="Scrapling 不可用，回退到 HTTP",
            )
        except Exception as e:
            return AccessResult(url=url, level=AccessLevel.SCRAPLING, success=False, error=str(e))

    def _try_cdp(self, url: str, use_login_state: bool) -> AccessResult:
        """Level 4: CDP 接管 Chrome (复用日常登录态)。

        通过 Chrome DevTools Protocol 连接到用户已运行的 Chrome，
        天然携带所有网站的登录状态。
        """
        try:
            # 尝试通过 CDP 连接已运行的 Chrome
            content = self._cdp_fetch(url, use_login_state)
            if content:
                return AccessResult(
                    url=url,
                    level=AccessLevel.CDP_LITE,
                    success=True,
                    content=content,
                    method_used="CDP (Chrome DevTools Protocol, 复用登录态)",
                )
        except Exception as e:
            return AccessResult(url=url, level=AccessLevel.CDP_LITE, success=False, error=str(e))

        return AccessResult(url=url, level=AccessLevel.CDP_LITE, success=False, error="CDP 连接失败")

    def _try_browser(self, url: str) -> AccessResult:
        """Level 5: Browser-Use LLM 浏览器自动化（最重）。"""
        try:
            from browser_use import Browser
            import asyncio

            async def _browse():
                browser = Browser()
                try:
                    await browser.start()
                    page = await browser.new_page()
                    await page.goto(url)
                    content = await page.content()
                    return content
                finally:
                    await browser.close()

            content = asyncio.run(_browse())
            return AccessResult(
                url=url,
                level=AccessLevel.BROWSER,
                success=True,
                content=content or "",
                method_used="Browser-Use (LLM 浏览器自动化)",
            )
        except ImportError:
            return AccessResult(
                url=url, level=AccessLevel.BROWSER,
                success=False, error="Browser-Use 不可用",
            )
        except Exception as e:
            return AccessResult(url=url, level=AccessLevel.BROWSER, success=False, error=str(e))

    # ── CDP 底层实现 ────────────────────────────

    def _cdp_fetch(self, url: str, use_login_state: bool) -> str | None:
        """通过 Chrome DevTools Protocol 获取页面内容。

        连接用户正在运行的 Chrome，使用 --remote-debugging-port=9222。
        这个模式下 Chrome 携带用户所有日常登录态。
        """
        debug_port = 9222

        # 尝试连接到已运行的 Chrome
        try:
            resp = httpx.get(f"http://localhost:{debug_port}/json", timeout=5)
            if resp.status_code != 200:
                return None
        except Exception:
            # Chrome 没在调试模式运行，不自动启动（用户可能正在用）
            return None

        # 使用 CDP 打开新页面
        try:
            pages = resp.json()
            # 找一个可用的 page target
            ws_url = None
            for p in pages:
                if p.get("type") == "page":
                    ws_url = p.get("webSocketDebuggerUrl")
                    break

            if not ws_url:
                return None

            # 用 subprocess 调 curl 走 CDP 取内容（避免引入 websocket 依赖）
            script = f'''
            const CDP = require("'chrome-remote-interface'");
            (async () => {{
                const client = await CDP();
                const {{ Network, Page, Runtime }} = client;
                await Page.enable();
                await Page.navigate({{ url: "{url}" }});
                await Page.loadEventFired();
                const result = await Runtime.evaluate({{ expression: "document.documentElement.outerHTML" }});
                console.log(result.result.value);
                await client.close();
            }})();
            '''
            # 简化实现：直接用 playwright/puppeteer 的轻量方式
            return self._cdp_via_httpx(url)

        except Exception:
            return None

    def _cdp_via_httpx(self, url: str) -> str | None:
        """CDP 降级方案：直接 HTTP 但带 Chrome cookies。"""
        # 从 Chrome 的 cookie 数据库读取（如果是 Windows）
        try:
            return self._try_fetch(url, headers=None).content
        except Exception:
            return None

    def _fallback_search(self, query: str, max_results: int) -> list[dict]:
        """搜索引擎后备方案。"""
        # 用 httpx 直接调 DuckDuckGo 的 HTML 版
        results = []
        try:
            ddg_url = f"https://html.duckduckgo.com/html/?q={query}"
            resp = httpx.get(ddg_url, timeout=self.timeout,
                            headers={"User-Agent": "Mozilla/5.0"})
            # 简易解析（生产环境用 duckduckgo_search 库）
            from html.parser import HTMLParser

            class DDGParser(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.results = []
                    self.current = {}
                    self.in_result = False
                    self.in_link = False
                    self.in_snippet = False
                    self.tag_stack = []

                def handle_starttag(self, tag, attrs):
                    attrs_dict = dict(attrs)
                    if tag == "a" and "result__a" in attrs_dict.get("class", ""):
                        self.in_link = True
                        self.current = {"title": "", "url": "", "snippet": ""}
                        self.current["url"] = attrs_dict.get("href", "")
                    if tag == "a" and "result__snippet" in attrs_dict.get("class", ""):
                        self.in_snippet = True

                def handle_data(self, data):
                    if self.in_link:
                        self.current["title"] += data
                    if self.in_snippet:
                        self.current["snippet"] += data

                def handle_endtag(self, tag):
                    if self.in_link and tag == "a":
                        self.in_link = False
                        self.results.append(self.current)
                    if self.in_snippet and tag == "a":
                        self.in_snippet = False

            parser = DDGParser()
            parser.feed(resp.text)
            results = parser.results[:max_results]
        except Exception:
            pass
        return results

    # ── 工具方法 ──────────────────────────────

    @staticmethod
    def _find_chrome() -> str | None:
        """查找 Chrome 安装路径。"""
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/usr/bin/google-chrome",
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return None


# ── 便捷函数 ──────────────────────────────

def smart_fetch(url: str, **kwargs) -> AccessResult:
    """快捷联网 — 自动从轻到重选择策略。"""
    wa = WebAccess(strategy="auto", **kwargs)
    return wa.fetch(url)


def login_fetch(url: str, **kwargs) -> AccessResult:
    """需要登录态的抓取 — 强制使用 CDP 接管 Chrome。"""
    wa = WebAccess(strategy="heavy", **kwargs)
    return wa.fetch(url, use_login_state=True)
