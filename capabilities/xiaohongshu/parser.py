"""小红书笔记解析器 — 从 HTML 页面提取笔记内容.

原理: 小红书 SSR 渲染的页面中，笔记数据嵌入在 window.__INITIAL_STATE__
中。无需登录即可获取标题、描述、作者、互动数、图片URL等元数据。

Usage:
  from capabilities.xiaohongshu import XHSParser

  parser = XHSParser()
  note = parser.parse('https://www.xiaohongshu.com/explore/69cdec9b000000001a0317b9')
  print(note.title, note.author.nickname)
"""

import json
import re
from dataclasses import dataclass, field
from typing import Optional

import httpx


@dataclass
class XHSAuthor:
    nickname: str = ''
    user_id: str = ''
    avatar: str = ''


@dataclass
class XHSNote:
    note_id: str = ''
    title: str = ''
    desc: str = ''
    note_type: str = ''  # 'normal' = image, 'video' = video
    publish_time: int = 0
    ip_location: str = ''

    author: XHSAuthor = field(default_factory=XHSAuthor)

    likes: int = 0
    collects: int = 0
    comments: int = 0
    shares: int = 0

    tags: list = field(default_factory=list)
    images: list = field(default_factory=list)
    video_url: str = ''


class XHSParser:
    """小红书笔记解析器.

    从公开的笔记页面 URL 中提取笔记元数据.
    使用 httpx 获取页面，解析 __INITIAL_STATE__ JSON.
    """

    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self._headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        }
        self._client = httpx.Client(follow_redirects=True, timeout=self.timeout)

    def parse(self, url: str) -> Optional[XHSNote]:
        """解析小红书笔记.

        Args:
          url: 笔记页面完整 URL (包含 xsec_token 参数)

        Returns:
          XHSNote 对象, 失败返回 None
        """
        note_id = self._extract_note_id(url)

        resp = self._client.get(url, headers=self._headers)
        if resp.status_code != 200:
            print(f"HTTP {resp.status_code}")
            return None

        html = resp.text
        state_json = self._extract_initial_state(html)
        if not state_json:
            print("未找到 __INITIAL_STATE__")
            return None

        try:
            state = json.loads(state_json)
        except json.JSONDecodeError as e:
            print(f"JSON解析失败: {e}")
            return None

        return self._parse_state(state, note_id)

    def parse_html(self, html: str, note_id: str = '') -> Optional[XHSNote]:
        """从已获取的 HTML 文本解析."""
        state_json = self._extract_initial_state(html)
        if not state_json:
            return None
        state = json.loads(state_json)
        return self._parse_state(state, note_id)

    def close(self):
        self._client.close()

    # ---- Internal ----

    def _extract_note_id(self, url: str) -> str:
        """从URL提取笔记ID."""
        # e.g. https://www.xiaohongshu.com/explore/69cdec9b000000001a0317b9?...
        m = re.search(r'/explore/([a-zA-Z0-9]+)', url)
        return m.group(1) if m else ''

    def _extract_initial_state(self, html: str) -> Optional[str]:
        """提取 __INITIAL_STATE__ JSON 字符串."""
        m = re.search(r'window\.__INITIAL_STATE__\s*=\s*', html)
        if not m:
            return None

        start = m.end()
        while start < len(html) and html[start] in ' \t':
            start += 1
        if start >= len(html) or html[start] != '{':
            return None

        # Balanced brace matching
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(html)):
            c = html[i]
            if esc:
                esc = False
                continue
            if c == '\\':
                esc = True
                continue
            if c == '"' and not esc:
                in_str = not in_str
            if not in_str:
                if c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        js_str = html[start:i + 1]
                        # Fix JS -> JSON
                        fixed = re.sub(r':\s*undefined\b', ': null', js_str)
                        fixed = re.sub(r'\bundefined\b', 'null', fixed)
                        fixed = re.sub(r',(\s*[}\]])', r'\1', fixed)
                        return fixed

        return None

    def _parse_state(self, state: dict, note_id: str = '') -> Optional[XHSNote]:
        """解析 __INITIAL_STATE__ 为 XHSNote."""
        note = state.get('note')
        if not note:
            return None

        note_map = note.get('noteDetailMap', {})
        if not note_map:
            return None

        # Auto-detect note_id if not provided
        if not note_id:
            note_id = next(iter(note_map.keys()), '')

        nd = note_map.get(note_id, {})
        note_data = nd.get('note', {})
        if not note_data:
            return None

        # Parse author
        user = note_data.get('user', {})
        author = XHSAuthor(
            nickname=user.get('nickname', ''),
            user_id=user.get('userId', ''),
            avatar=user.get('avatar', ''),
        )

        # Parse interactions
        interact = note_data.get('interactInfo', {})

        # Parse tags
        tags = [t.get('name', '') or t.get('id', '')
                for t in (note_data.get('tagList') or [])]

        # Parse images
        images = []
        for img in (note_data.get('imageList') or []):
            for info in (img.get('infoList') or []):
                img_url = info.get('url', '')
                if img_url:
                    images.append(img_url)
                    break

        # Parse video
        video_url = ''
        video = note_data.get('video', {})
        if video:
            media = video.get('media', {})
            stream = media.get('stream', {})
            h264 = stream.get('h264', [])
            if h264:
                video_url = h264[0].get('masterUrl', '')

        return XHSNote(
            note_id=note_id,
            title=note_data.get('title', ''),
            desc=note_data.get('desc', ''),
            note_type=note_data.get('type', ''),
            publish_time=note_data.get('time', 0),
            ip_location=note_data.get('ipLocation', ''),
            author=author,
            likes=interact.get('likedCount', 0) or 0,
            collects=interact.get('collectedCount', 0) or 0,
            comments=interact.get('commentCount', 0) or 0,
            shares=interact.get('shareCount', 0) or 0,
            tags=tags,
            images=images,
            video_url=video_url,
        )


# ---- CLI ----
def main():
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else input('小红书URL: ')

    parser = XHSParser()
    note = parser.parse(url)

    if note:
        print(f"标题: {note.title}")
        print(f"描述: {note.desc[:200]}")
        print(f"作者: {note.author.nickname} ({note.author.user_id})")
        print(f"互动: {note.likes}赞 {note.collects}藏 {note.comments}评")
        print(f"标签: {', '.join(note.tags)}")
        print(f"图片: {len(note.images)}张")
    else:
        print("解析失败")

    parser.close()


if __name__ == '__main__':
    main()
