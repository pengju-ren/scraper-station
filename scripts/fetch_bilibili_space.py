"""Fetch Bilibili user space data via public APIs and page parsing."""
import httpx
import json
import re
import sys
import time as time_module

mid = sys.argv[1] if len(sys.argv) > 1 else "1363445034"

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Referer': 'https://space.bilibili.com/',
    'Accept': 'application/json, text/plain, */*',
}

client = httpx.Client(follow_redirects=True, timeout=15)

# ============================================
# Approach 1: Simple APIs that don't need WBI signing
# ============================================
print("=" * 60)
print(f"  B站空间数据抓取 - UID: {mid}")
print("=" * 60)

# 1a. Card API (usually no WBI needed)
print("\n[1] Card API...")
resp = client.get(f'https://api.bilibili.com/x/web-interface/card?mid={mid}', headers=HEADERS)
card_data = resp.json()
if card_data.get('code') == 0:
    card = card_data['data'].get('card', {})
    print(f"  昵称: {card.get('name', 'N/A')}")
    print(f"  UID: {card.get('mid', 'N/A')}")
    print(f"  签名: {card.get('sign', 'N/A')}")
    print(f"  性别: {card.get('sex', 'N/A')}")
    print(f"  等级: Lv{card.get('level_info', {}).get('current_level', '?')}")
    print(f"  粉丝: {card.get('fans', '?')}")
    print(f"  关注: {card.get('attention', '?')}")
    print(f"  投稿数: {card.get('archive_count', '?')}")
    print(f"  获赞数: {card.get('like_num', '?')}")
    print(f"  生日: {card.get('birthday', '?')}")
    print(f"  头像: {card.get('face', 'N/A')}")
    official = card.get('Official', {}) or card.get('official', {})
    if isinstance(official, dict) and official.get('title'):
        print(f"  认证: {official.get('title')} ({official.get('desc', '')})")
    top_photo = card.get('top_photo', '')
    if top_photo:
        print(f"  顶部图: {top_photo[:100]}")
else:
    print(f"  失败: {card_data.get('code')} {card_data.get('message', '')}")

# 1b. Relation stats (usually no WBI needed)
print("\n[2] 关注/粉丝统计...")
resp = client.get(f'https://api.bilibili.com/x/relation/stat?vmid={mid}', headers=HEADERS)
rel_data = resp.json()
if rel_data.get('code') == 0:
    stat = rel_data['data']
    print(f"  关注: {stat.get('following', '?')}")
    print(f"  粉丝: {stat.get('follower', '?')}")
    print(f"  悄悄关注: {stat.get('whisper', '?')}")
else:
    print(f"  失败: {rel_data}")

# 1c. Space acc/info (may need WBI, but worth trying)
print("\n[3] 空间账号信息...")
resp = client.get(f'https://api.bilibili.com/x/space/acc/info?mid={mid}', headers=HEADERS)
acc_data = resp.json()
if acc_data.get('code') == 0:
    acc = acc_data['data']
    print(f"  昵称: {acc.get('name', 'N/A')}")
    print(f"  等级: Lv{acc.get('level', '?')}")
    live_room = acc.get('live_room', {})
    if live_room:
        status = '直播中' if live_room.get('liveStatus') else '未开播'
        print(f"  直播: {status} (房间号: {live_room.get('roomid', '?')})")
else:
    print(f"  失败: {acc_data.get('code')} {acc_data.get('message', '?')}")

# ============================================
# Approach 2: Parse HTML page for __INITIAL_STATE__
# ============================================
print("\n[4] HTML页面解析...")
html_headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
}
resp = client.get(f'https://space.bilibili.com/{mid}', headers=html_headers)
html = resp.text
print(f"  HTML length: {len(html)}")

def extract_balanced_json(html_str, start_pattern):
    """Extract a balanced JSON object from HTML after a pattern."""
    m = re.search(start_pattern, html_str)
    if not m:
        return None
    start = m.end()
    while start < len(html_str) and html_str[start] in ' \t':
        start += 1
    if html_str[start] != '{':
        return None

    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(html_str)):
        c = html_str[i]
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
                    return html_str[start:i+1]
    return None

# Try __INITIAL_STATE__
js_str = extract_balanced_json(html, r'window\.__INITIAL_STATE__\s*=')
if js_str:
    # Fix JS literals to valid JSON
    fixed = re.sub(r':\s*undefined\b', ': null', js_str)
    fixed = re.sub(r'\bundefined\b', 'null', fixed)
    # Remove trailing commas before ] or }
    fixed = re.sub(r',(\s*[}\]])', r'\1', fixed)
    try:
        state = json.loads(fixed)
        print(f"  __INITIAL_STATE__ parsed OK, top keys: {list(state.keys())[:15]}")

        # Extract useful data
        for key in ['spaceInfo', 'videoList', 'articleList', 'albumList', 'audios']:
            if key in state:
                val = state[key]
                if isinstance(val, list):
                    print(f"  {key}: {len(val)} items")
                elif isinstance(val, dict):
                    print(f"  {key}: keys={list(val.keys())[:10]}")

        # Detailed space info
        space_info = state.get('spaceInfo', {})
        if space_info:
            sp_card = space_info.get('card', {})
            if sp_card:
                print(f"\n  [HTML提取] 昵称: {sp_card.get('name', '?')}")
                print(f"  [HTML提取] 签名: {sp_card.get('sign', '?')}")
                print(f"  [HTML提取] 粉丝: {sp_card.get('fans', '?')}")
                print(f"  [HTML提取] 关注: {sp_card.get('attention', '?')}")
                print(f"  [HTML提取] 投稿: {sp_card.get('archive_count', '?')}")
                print(f"  [HTML提取] 获赞: {sp_card.get('like_num', '?')}")
    except json.JSONDecodeError as e:
        print(f"  JSON parse error at char {e.pos}: {e}")
        # Show context
        pos = e.pos
        print(f"  Context: {repr(fixed[max(0,pos-50):pos+50])}")
else:
    print("  No __INITIAL_STATE__ found")

# Also look for __RENDER_DATA__ or embedded video list
# Bilibili often has a videos section in the page
video_count = len(re.findall(r'"bvid"\s*:\s*"BV', html))
print(f"\n  HTML中检测到 {video_count} 个BV号引用")

# ============================================
# Approach 3: Try the WBI signing for protected APIs
# ============================================
print("\n[5] 带WBI签名的视频列表...")

# First try the non-wbi video search (some endpoints work without it)
resp = client.get(
    f'https://api.bilibili.com/x/space/wbi/arc/search?mid={mid}&ps=30&pn=1&order=pubdate',
    headers=HEADERS
)
search_data = resp.json()
if search_data.get('code') == 0:
    vlist = search_data['data'].get('list', {}).get('vlist', [])
    print(f"  不需要WBI签名即可获取! 找到 {len(vlist)} 个视频")
else:
    print(f"  需要WBI签名: {search_data.get('code')} {search_data.get('message', '')}")

    # Try alternative: the new API endpoint
    resp = client.get(
        f'https://api.bilibili.com/x/v2/medialist/resource/list?type=1&biz_id={mid}&ps=20',
        headers=HEADERS
    )
    alt_data = resp.json()
    if alt_data.get('code') == 0:
        media_list = alt_data['data'].get('media_list', [])
        print(f"  替代API成功! 找到 {len(media_list)} 个视频")
        for v in media_list[:10]:
            print(f"    [{v.get('bv_id', '?')}] {v.get('title', 'N/A')[:60]}")
            print(f"      播放:{v.get('play',0)} 评论:{v.get('comment',0)} 时长:{v.get('duration','?')}")
    else:
        print(f"  替代API也失败: {alt_data.get('code')} {alt_data.get('message', '?')}")

# Also try the channel/master endpoint for videos
print("\n[6] 尝试按频道获取视频...")
resp = client.get(
    f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=30&pn=1&order=pubdate&tid=0&keyword=&jsonp=jsonp',
    headers={**HEADERS, 'Origin': 'https://space.bilibili.com'}
)
arc_data = resp.json()
if arc_data.get('code') == 0:
    vlist = arc_data['data'].get('list', {}).get('vlist', [])
    print(f"  成功! 找到 {len(vlist)} 个视频, 总视频数: {arc_data['data'].get('page', {}).get('count', '?')}")
    for v in vlist[:10]:
        print(f"    [{v.get('bvid', '?')}] {v.get('title', 'N/A')[:60]}")
        play = v.get('play', 0)
        comment = v.get('comment', 0)
        length = v.get('length', '?')
        created = v.get('created', '?')
        print(f"      播放:{play} 评论:{comment} 时长:{length} 日期:{created}")
else:
    print(f"  失败: {arc_data.get('code')} {arc_data.get('message', '?')}")

print("\n" + "=" * 60)
print("  抓取完成!")
print("=" * 60)
