"""Explore and test different Bilibili API approaches for video listing."""
import httpx, json, re, sys, time
from datetime import datetime, timezone, timedelta

mid = sys.argv[1] if len(sys.argv) > 1 else "1363445034"
TZ_BJ = timezone(timedelta(hours=8))

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Referer': 'https://space.bilibili.com/',
    'Accept': 'application/json, text/plain, */*',
    'Origin': 'https://space.bilibili.com',
}

client = httpx.Client(follow_redirects=True, timeout=15)


def extract_json_from_html(html, pattern_name, pattern):
    """Extract a JS object from HTML using a regex pattern."""
    m = re.search(pattern, html)
    if not m:
        return None
    start = m.end()
    while start < len(html) and html[start] in ' \t\n':
        start += 1
    if start >= len(html) or html[start] != '{':
        return None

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
                    js_str = html[start:i+1]
                    break
    if depth != 0:
        return None

    # Fix JS -> JSON
    fixed = re.sub(r':\s*undefined\b', ': null', js_str)
    fixed = re.sub(r'\bundefined\b', 'null', fixed)
    fixed = re.sub(r',(\s*[}\]])', r'\1', fixed)
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        return None


# ============================================================
# A: arc/search with delay and retry
# ============================================================
print("=== A: arc/search (可能有IP临时ban, 试一下) ===")
for attempt in range(3):
    print(f"  Attempt {attempt+1}...", end=" ", flush=True)
    resp = client.get(
        f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=50&pn=1&order=pubdate',
        headers=HEADERS
    )
    data = resp.json()
    code = data.get('code')
    print(f"code={code}")
    if code == 0:
        vlist = data['data'].get('list', {}).get('vlist', [])
        total = data['data'].get('page', {}).get('count', 0)
        print(f"    Total: {total}, Page1: {len(vlist)}")
        for v in vlist[:3]:
            print(f"    [{v.get('bvid','?')}] {v.get('title','')[:60]} - {v.get('created','?')}")
        break
    elif code == -412:
        time.sleep(2)
    else:
        break

# ============================================================
# B: medialist API
# ============================================================
print("\n=== B: medialist/resource/list ===")
resp = client.get(
    f'https://api.bilibili.com/x/v2/medialist/resource/list?type=1&biz_id={mid}&ps=30',
    headers=HEADERS
)
data = resp.json()
print(f"  code={data.get('code')}, msg={data.get('message', '')[:80]}")
if data.get('code') == 0:
    ml = data['data'].get('media_list', [])
    info = data['data'].get('info', {})
    print(f"  Total: {info.get('total', len(ml))}, Got: {len(ml)}")
    for v in ml[:3]:
        print(f"    [{v.get('bv_id','?')}] {v.get('title','?')[:60]} - pubdate:{v.get('pubdate',0)}")

# ============================================================
# C: Page scraping - space.bilibili.com/{mid}/video
# ============================================================
print("\n=== C: 页面抓取 space/{mid}/video ===")
resp = client.get(f'https://space.bilibili.com/{mid}/video', headers={
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'text/html,application/xhtml+xml,*/*',
    'Accept-Language': 'zh-CN,zh;q=0.9',
})
html = resp.text
print(f"  HTML length: {len(html)}, status: {resp.status_code}")

for pname, pat in [
    ('__INITIAL_STATE__', r'window\.__INITIAL_STATE__\s*='),
    ('__RENDER_DATA__', r'window\.__RENDER_DATA__\s*='),
]:
    state = extract_json_from_html(html, pname, pat)
    if state:
        top_keys = list(state.keys())[:20]
        print(f"  {pname}: OK, keys={top_keys}")
        # Look for video lists
        for k in top_keys:
            val = state[k]
            if isinstance(val, dict):
                sub = list(val.keys())[:8]
                print(f"    {k}: {sub}")
                if 'vlist' in val:
                    total = val.get('page', {}).get('count', len(val['vlist']))
                    print(f"      vlist has {len(val['vlist'])} items, total={total}")
            elif isinstance(val, list):
                print(f"    {k}: [{len(val)} items]")
    else:
        print(f"  {pname}: not found or parse failed")

# ============================================================
# D: Test video subtitle availability
# ============================================================
print("\n=== D: 测试字幕可用性 (几个最新视频) ===")

# Get a few BV numbers from approach B
test_bvids = []
resp = client.get(
    f'https://api.bilibili.com/x/v2/medialist/resource/list?type=1&biz_id={mid}&ps=5',
    headers=HEADERS
)
data = resp.json()
if data.get('code') == 0:
    for v in data['data'].get('media_list', []):
        test_bvids.append(v.get('bv_id', ''))

if not test_bvids:
    # Fallback: use known recent bvids
    test_bvids = ['BV1aNTy6AEiJ', 'BV1vMTj64Ei8', 'BV1hATk6dEJp']

for bvid in test_bvids[:5]:
    print(f"\n  视频: {bvid}")

    # Get subtitle info
    resp = client.get(f'https://api.bilibili.com/x/player/v2?bvid={bvid}', headers=HEADERS)
    pdata = resp.json()
    if pdata.get('code') == 0:
        player_data = pdata['data']
        subtitles = player_data.get('subtitle', {}).get('subtitles', [])
        if subtitles:
            print(f"    字幕: {len(subtitles)} 个")
            for s in subtitles:
                print(f"      - {s.get('lan_doc','?')} (AI:{s.get('ai_status',0)}) URL: {s.get('subtitle_url','')[:80]}")
                # Try downloading subtitle content
                sub_url = s.get('subtitle_url', '')
                if sub_url:
                    if sub_url.startswith('//'):
                        sub_url = 'https:' + sub_url
                    resp2 = client.get(sub_url, headers=HEADERS)
                    if resp2.status_code == 200:
                        sub_data = resp2.json()
                        body = sub_data.get('body', [])
                        content = ' '.join(item.get('content', '') for item in body[:10])
                        print(f"        内容预览: {content[:200]}")
                    else:
                        print(f"        下载失败: HTTP {resp2.status_code}")
        else:
            print(f"    无字幕")

    # Get video detail
    resp = client.get(f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}', headers=HEADERS)
    vdata = resp.json()
    if vdata.get('code') == 0:
        v = vdata['data']
        print(f"    标题: {v.get('title','')[:80]}")
        print(f"    时长: {v.get('duration',0)//60}分钟")
        print(f"    标签: {', '.join(t.get('tag_name','') for t in (v.get('tags') or []))}")
        print(f"    互动: 播放{v.get('stat',{}).get('view',0)} 赞{v.get('stat',{}).get('like',0)} 币{v.get('stat',{}).get('coin',0)}")
        print(f"    描述: {(v.get('desc','') or '')[:150]}")
    else:
        print(f"    视频详情: code={vdata.get('code')}")

    time.sleep(0.3)

print("\n=== 完成 ===")
client.close()
