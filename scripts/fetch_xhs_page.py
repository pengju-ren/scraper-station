"""Fetch and parse a Xiaohongshu note page by extracting __INITIAL_STATE__."""
import httpx
import re
import json
import sys

url = sys.argv[1] if len(sys.argv) > 1 else "https://www.xiaohongshu.com/explore/69cdec9b000000001a0317b9"

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}

with httpx.Client(follow_redirects=True, timeout=15) as client:
    resp = client.get(url, headers=headers)

html = resp.text
print(f"Status: {resp.status_code}, Length: {len(html)}")

# Find __INITIAL_STATE__
pattern = r'window\.__INITIAL_STATE__\s*='
m = re.search(pattern, html)
if not m:
    print("ERROR: __INITIAL_STATE__ not found")
    sys.exit(1)

start = m.end()
while start < len(html) and html[start] in ' \t':
    start += 1

if html[start] != '{':
    print(f"ERROR: Expected '{{' at position {start}, got {html[start]!r}")
    sys.exit(1)

# Find balanced braces with proper string handling
depth = 0
in_string = False
escape_next = False
i = start

while i < len(html):
    c = html[i]

    if escape_next:
        escape_next = False
        i += 1
        continue

    if c == '\\':
        escape_next = True
        i += 1
        continue

    if c == '"' and not escape_next:
        in_string = not in_string

    if not in_string:
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                json_str = html[start:i+1]
                break
    i += 1
else:
    print("ERROR: Could not find balanced end of JSON")
    sys.exit(1)

print(f"Extracted JSON string: {len(json_str)} chars")

# Fix invalid JSON values (JS -> JSON)
fixed = re.sub(r':\s*undefined\b', ': null', json_str)
fixed = re.sub(r'\bundefined\b', 'null', fixed)

try:
    data = json.loads(fixed)
except json.JSONDecodeError as e:
    print(f"JSON parse error at char {e.pos}: {e}")
    # Show context
    pos = e.pos
    print(f"Context: {repr(fixed[max(0,pos-80):pos+80])}")
    sys.exit(1)

# Navigate to note data
note = data.get('note')
if not note:
    print(f"ERROR: No 'note' key. Top keys: {list(data.keys())}")
    sys.exit(1)

note_detail_map = note.get('noteDetailMap', {})
note_id = url.split('/')[-1].split('?')[0]
nd = note_detail_map.get(note_id, {})

if not nd:
    # Try first key
    available = list(note_detail_map.keys())
    if available:
        note_id = available[0]
        nd = note_detail_map[note_id]
        print(f"Note ID adjusted to: {note_id}")
    else:
        print("ERROR: empty noteDetailMap")
        sys.exit(1)

note_data = nd.get('note', {})
if not note_data:
    print(f"Keys in nd: {list(nd.keys())}")
    sys.exit(1)

# Output
print("\n" + "=" * 60)
print(f"  标题: {note_data.get('title', 'N/A')}")
print("=" * 60)
print(f"描述: {note_data.get('desc', 'N/A')}")
print(f"类型: {note_data.get('type', 'N/A')}")  # 'normal' = image note, 'video' = video note
print(f"发布时间: {note_data.get('time', 'N/A')}")
print(f"IP属地: {note_data.get('ipLocation', 'N/A')}")

user = note_data.get('user', {})
print(f"\n作者: {user.get('nickname', 'N/A')} (ID: {user.get('userId', 'N/A')})")
print(f"头像: {user.get('avatar', 'N/A')}")
if user.get('nickname'):
    print(f"主页: https://www.xiaohongshu.com/user/profile/{user.get('userId', '')}")

interact = note_data.get('interactInfo', {})
print(f"\n互动数据:")
print(f"  点赞: {interact.get('likedCount', '?')}")
print(f"  收藏: {interact.get('collectedCount', '?')}")
print(f"  评论: {interact.get('commentCount', '?')}")
print(f"  分享: {interact.get('shareCount', '?')}")

tags = note_data.get('tagList', [])
if tags:
    print(f"\n标签: {', '.join(t.get('name', '') or t.get('id', '') for t in tags)}")

# Images
images = note_data.get('imageList', [])
if images:
    print(f"\n图片 ({len(images)}张):")
    for i, img in enumerate(images):
        info_list = img.get('infoList', [])
        for j, info in enumerate(info_list):
            img_url = info.get('url', '')
            if img_url:
                # Remove trace info for cleaner output
                clean_url = img_url.split('?')[0] if '?' in img_url else img_url
                print(f"  {i+1}.{j+1} {clean_url[-100:]}")
                break

# Video
video = note_data.get('video', {})
if video:
    media = video.get('media', {})
    stream = media.get('stream', {})
    h264 = stream.get('h264', [])
    if h264:
        master = h264[0].get('masterUrl', '') if h264 else ''
        if master:
            print(f"\n视频链接: ...{master[-80:]}")
    h265 = stream.get('h265', [])
    if h265:
        print(f"  (H.265 also available)")
    duration = video.get('duration', 0)
    cap = video.get('capability', {})
    if duration:
        print(f"时长: {duration // 1000}s")
    if cap:
        print(f"能力: {', '.join(cap.get('normal', []))}")

# Note attributes
print(f"\n其他属性:")
print(f"  笔记ID: {note_data.get('noteId', note_id)}")
print(f"  置顶: {note_data.get('isPinned', 'N/A')}")
print(f"  私密: {note_data.get('isPrivate', 'N/A')}")
