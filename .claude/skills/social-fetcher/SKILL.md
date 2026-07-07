---
name: social-fetcher
description: "Fetch and extract content from Xiaohongshu (小红书) and Douyin (抖音) posts — get full text, subtitles, metadata, and comments. Use when the user shares a 小红书/抖音 link and wants to read, analyze, or archive the content."
---

# Social Fetcher — 小红书/抖音内容提取

统一提取小红书和抖音的帖子内容：文字、字幕、评论、元数据。

## 前置条件

- **小红书**：需要 `xhs-cli` 已安装并登录（`xhs login`）。Cookie 保存在 `~/.xiaohongshu-cli/cookies.json`
- **抖音**：需要 dy-note 脚本可用，Chrome 已登录抖音网页版

## 执行流程

### 小红书 (xiaohongshu.com / xhslink.com)

使用 `scripts/fetch_social_post.py`：

```bash
cd e:/work/scraper-station

# 获取单篇帖子（URL 或 note_id）
.venv/Scripts/python scripts/fetch_social_post.py xhs "<url>"

# 搜索
.venv/Scripts/python scripts/fetch_social_post.py xhs search "<关键词>" -n 10
```

**脚本返回 JSON**，包含：
- `title` — 标题
- `desc` — 正文
- `author.nickname` — 作者昵称
- `type` — 类型（normal/video）
- `stats` — 点赞/收藏/评论/分享数
- `tags` — 标签
- `subtitles.text` — 视频字幕全文（如有）
- `video_duration_sec` — 视频时长（秒）

**获取评论**（通过 xhs CLI）：

```bash
.venv/Scripts/xhs comments "<note_id或url>" --fetch-all
```

**输出格式**：用清晰的 Markdown 展示给用户——标题、作者、正文/字幕摘要、互动数据。

### 抖音 (douyin.com)

抖音内容走 dy-note pipeline。先判断用户需求：

1. **快速了解**（quick-pass）：通过 Chrome CDP 读取分享文案 + 页面元数据
2. **完整内容**（evidence-pass）：使用 dy-note `extract_douyin_text.py` 获取字幕/转写
3. **深度分析**（research-pass）：完整 dy-note 流程（ASR + AI 解读 + 评论）

```bash
cd e:/work/scraper-station

# 环境检查
.venv/Scripts/python dy-note/scripts/check_environment.py

# 提取文本（自动选字幕或 ASR）
.venv/Scripts/python dy-note/scripts/extract_douyin_text.py "<url>"

# 评论抓取
.venv/Scripts/python dy-note/scripts/fetch_douyin_comments.py "<url>"
```

## 输出原则

1. **标题 + 作者 + 数据** 放在最前面
2. **正文/字幕** 完整呈现或按需摘要（超过 500 字先给摘要，问用户要不要全文）
3. **标注来源**：URL、平台、抓取时间
4. **投资相关**：如果内容涉及股票/行业，主动关联用户持仓（从 holdings.json 读取）
5. **编码**：所有输出用 UTF-8，避免 GBK 乱码

## 故障排查

| 问题 | 解决 |
|------|------|
| xhs cookie 过期 | `xhs login --cookie-source chrome`（或手动 Cookie-Editor 导出写入 `~/.xiaohongshu-cli/cookies.json`） |
| xhs 需要 xsec_token | URL 中带 `xsec_token=` 参数，或让用户从最新分享链接获取 |
| 抖音需要登录 | Chrome 打开 douyin.com 登录后走 CDP |
| 字幕 URL 过期 | 重新 fetch 获取新签名 URL |

## 已知限制

- 小红书：图片帖子无法 OCR，只能获取标题+正文+标签
- 抖音：很多视频无独立字幕轨，需要本地 ASR（Qwen3-ASR / Whisper）
- 小红书 API 有频率限制，连续请求间隔 1s+
