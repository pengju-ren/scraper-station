# scraper-station — 数据采集工作站

全栈数据采集系统，集成从搜索引擎到浏览器自动化的五层采集策略。

## 环境

```bash
cd E:/work/scraper-station
. .venv/Scripts/activate
```

## 项目结构

```
scraper-station/
├── capabilities/             # 可复用的数据采集能力模块 ★ NEW
│   ├── __init__.py           # 能力注册 & 发现
│   ├── bilibili/             # B站UP主视频采集 + 内容提取
│   │   ├── collector.py      # 浏览器驱动的视频列表采集
│   │   └── extractor.py      # 音频下载 + ASR转写
│   └── xiaohongshu/          # 小红书笔记解析
│       └── parser.py         # HTML解析 → 结构化笔记数据
├── scraper_station/          # 核心：智能联网模块
│   └── web_access.py         # 5层采集策略
├── agent-reach/              # 社媒平台 API 脚手架 (16平台)
├── dy-note/                  # 抖音视频笔记 Skill
├── scripts/                  # 独立脚本
│   ├── fetch_social_post.py  # 小红书/抖音 统一抓取
│   └── bilibili_*.py         # B站采集脚本 (开发历程)
├── .claude/skills/           # Claude Code Skill 注册
│   ├── bilibili-fetcher/     # B站视频采集 skill
│   ├── social-fetcher/       # 社媒内容提取 skill
│   └── xhs-parser/           # 小红书解析 skill
├── .venv/                    # 共享虚拟环境
├── CLAUDE.md
├── README.md
└── pyproject.toml
```

## Capabilities — 可复用能力模块

### bilibili — B站能力
```python
from capabilities.bilibili import BilibiliCollector, BilibiliExtractor

# 采集视频列表 (需要 SESSDATA cookie)
collector = BilibiliCollector(mid='1363445034', cookie='...')
videos = collector.collect_video_index(years=[2025, 2026])

# 提取内容 (音频+ASR)
extractor = BilibiliExtractor(cookie='...')
transcript = extractor.transcribe('BV1aNTy6AEiJ')
```

```bash
# CLI
python -m capabilities.bilibili.collector 1363445034 --years 2025,2026 --cookie "..."
```

依赖: `agent-browser` (npm), `yt-dlp`, `openai-whisper` (可选)

### xiaohongshu — 小红书能力
```python
from capabilities.xiaohongshu import XHSParser

parser = XHSParser()
note = parser.parse('https://www.xiaohongshu.com/explore/xxx')
print(note.title, note.author.nickname, note.likes)
```

```bash
python -m capabilities.xiaohongshu.parser "https://www.xiaohongshu.com/explore/xxx?xsec_token=..."
```

无需登录即可获取公开笔记的元数据。

## 已安装工具

| 工具 | 版本 | 来源 |
|------|------|------|
| agent-browser | latest | npm (浏览器自动化CLI) |
| yt-dlp | 2026.7.4 | pip (视频下载) |
| scrapling | 0.4.9 | pip (反爬隐身爬虫) |
| browser-use | 0.13.1 | pip (LLM浏览器自动化) |
| agent-reach | 1.4.0 | git clone (社媒API脚手架) |
| dy-note | main | github (抖音视频笔记 Skill) |
| playwright | 1.60.0 | pip (浏览器驱动) |
| duckduckgo-search | 8.1.1 | pip (搜索引擎) |

## web_access.py — 智能联网

5 层策略自动切换：
- Level 1: WebSearch (DuckDuckGo)
- Level 2: httpx HTTP 抓取
- Level 3: Scrapling 反爬隐身
- Level 4: CDP 接管 Chrome (复用登录态)
- Level 5: Browser-Use LLM 自动化

## agent-reach — 社媒平台

支持小红书/X/抖音/YouTube/公众号/Reddit 等16个平台的 API 访问。

## dy-note — 抖音视频笔记 Skill

三种处理层级：quick-pass / evidence-pass / research-pass
八种场景模式：single-video-note / comment-insight / account-analysis / topic-research / script-mining / commerce-analysis / fact-check / knowledge-archive

## 设计哲学

"从轻到重，够用就停，能不开浏览器就别开"
