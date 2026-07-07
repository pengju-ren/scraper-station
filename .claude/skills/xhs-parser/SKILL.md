# Xiaohongshu Parser

Parse Xiaohongshu (小红书) note pages and extract structured content from the embedded `__INITIAL_STATE__` JSON.

## When to Use

- User shares a 小红书 note link (e.g. `https://www.xiaohongshu.com/explore/xxx`)
- User wants to read or archive content from 小红书
- User asks to "parse this XHS link" or "extract content from this 小红书 post"

## How It Works

Xiaohongshu SSR-renders note data into `window.__INITIAL_STATE__` in the HTML. This module extracts and parses that data without needing login (for public notes).

For member-only or login-required notes, the `xsec_token` URL parameter is required (copied from browser).

## Usage

```bash
# From command line
python -m capabilities.xiaohongshu.parser "https://www.xiaohongshu.com/explore/xxx?xsec_token=..."
```

```python
from capabilities.xiaohongshu import XHSParser

parser = XHSParser()
note = parser.parse('https://www.xiaohongshu.com/explore/69cdec9b000000001a0317b9?...')

print(note.title)          # 笔记标题
print(note.desc)           # 笔记正文
print(note.author.nickname) # 作者昵称
print(note.likes)          # 点赞数
print(note.images)         # 图片URL列表
```

## Limitations

- Cannot extract comments (requires login)
- Cannot extract video content (requires different handling)
- `xsec_token` may expire; copy fresh URL from browser
