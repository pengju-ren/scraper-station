"""B站UP主全量内容抓取管线 — 视频列表、音频下载、ASR转写、策略提取.

阶段:
  1. WBI签名 → 全量视频列表 (2025+2026)
  2. 视频详情批量获取
  3. 音频下载 (yt-dlp)
  4. ASR转写 (Whisper / Qwen3-ASR)
  5. LLM策略提取
"""
import httpx, json, re, sys, os, time, hashlib, urllib.parse, subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

TZ_BJ = timezone(timedelta(hours=8))
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Referer': 'https://space.bilibili.com/',
    'Accept': 'application/json, text/plain, */*',
}

# WBI mixing key table (hardcoded as of mid-2026, but we get fresh keys each run)
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 52, 44, 34
]


def get_mixin_key(img_key: str, sub_key: str) -> str:
    """Generate WBI mixin key from img_key and sub_key."""
    raw = img_key + sub_key
    return ''.join(raw[i] for i in MIXIN_KEY_ENC_TAB if i < len(raw))[:32]


def get_wbi_keys(client: httpx.Client) -> tuple:
    """Get fresh WBI img_key and sub_key from nav API."""
    resp = client.get('https://api.bilibili.com/x/web-interface/nav', headers=HEADERS)
    data = resp.json()
    wbi_img = data.get('data', {}).get('wbi_img', {})
    img_key = wbi_img.get('img_url', '').rsplit('/', 1)[-1].split('.')[0]
    sub_key = wbi_img.get('sub_url', '').rsplit('/', 1)[-1].split('.')[0]
    return img_key, sub_key


def sign_wbi(params: dict, mixin_key: str) -> dict:
    """Add w_rid and wts to params for WBI signing."""
    params = {k: v for k, v in params.items() if v is not None}
    params['wts'] = int(time.time())
    # Sort params by key
    sorted_params = sorted(params.items(), key=lambda x: x[0])
    # URL-encode and join
    query = urllib.parse.urlencode(sorted_params)
    # Add mixin key and MD5
    sign_str = query + mixin_key
    w_rid = hashlib.md5(sign_str.encode()).hexdigest()
    params['w_rid'] = w_rid
    return params


def wbi_get(client, path, params, headers=None):
    """Make a WBI-signed GET request."""
    img_key, sub_key = get_wbi_keys(client)
    mixin_key = get_mixin_key(img_key, sub_key)
    signed = sign_wbi(params, mixin_key)
    url = f'https://api.bilibili.com{path}?{urllib.parse.urlencode(signed)}'
    return client.get(url, headers=headers or HEADERS)


def get_all_videos_wbi(mid, client, years=None):
    """Get all videos using WBI-signed API."""
    all_videos = []
    page = 1

    while True:
        # Rate limiting with exponential backoff
        delay = 1.5 + (page * 0.1)  # Increasing delay per page
        time.sleep(min(delay, 5.0))

        # Try non-WBI endpoint first (lighter rate limit), fall back to WBI
        resp = client.get(
            f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=50&pn={page}&order=pubdate',
            headers=HEADERS
        )
        data = resp.json()

        if data.get('code') != 0:
            # Fall back to WBI-signed
            time.sleep(1.0)
            resp = wbi_get(client, '/x/space/wbi/arc/search', {
                'mid': mid,
                'ps': 50,
                'pn': page,
                'order': 'pubdate',
                'tid': 0,
                'keyword': '',
            })
            data = resp.json()

        if data.get('code') != 0:
            code = data.get('code')
            msg = data.get('message', '')
            print(f"  第{page}页 失败: code={code} {msg}")
            if code in (-412, -799, -509):
                wait = 10 if code == -412 else 5
                print(f"  被限流(code={code}), 等待{wait}秒...")
                time.sleep(wait)
                # Try once more after waiting
                resp = client.get(
                    f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=30&pn={page}&order=pubdate',
                    headers=HEADERS
                )
                data = resp.json()
                if data.get('code') != 0:
                    print(f"  重试仍然失败, 跳过此页")
                    page += 1
                    continue
            else:
                break

        vlist = data['data'].get('list', {}).get('vlist', [])
        if not vlist:
            break

        total = data['data'].get('page', {}).get('count', 0)
        if page == 1:
            print(f"  WBI API: 总计 {total} 个视频")

        filtered = []
        for v in vlist:
            created = v.get('created', 0)
            year = datetime.fromtimestamp(int(created), tz=TZ_BJ).year if created else 0
            if years and year not in years:
                continue
            filtered.append({
                'bvid': v.get('bvid', ''),
                'aid': v.get('aid', ''),
                'title': v.get('title', ''),
                'description': v.get('description', ''),
                'play': v.get('play', 0),
                'comment': v.get('comment', 0),
                'favorites': v.get('favorites', 0),
                'length': v.get('length', ''),
                'created': created,
                'date': datetime.fromtimestamp(int(created), tz=TZ_BJ).strftime('%Y-%m-%d') if created else 'unknown',
                'pic': v.get('pic', ''),
            })

        all_videos.extend(filtered)

        count_in_page = len(vlist)
        hit_in_page = len(filtered)
        print(f"  第{page}页: {count_in_page}个视频, 命中{hit_in_page}个, 累计{len(all_videos)}个")

        # Stop if oldest video is before target years
        if vlist and created:
            oldest_year = datetime.fromtimestamp(int(vlist[-1].get('created', 0)), tz=TZ_BJ).year
            if oldest_year < min(years):
                print(f"  已到达 {oldest_year} 年, 停止翻页")
                break

        page += 1

    return all_videos


def get_video_detail_batch(bvids, client):
    """Get detailed info for a batch of videos."""
    results = {}
    for bvid in bvids:
        resp = client.get(
            f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}',
            headers=HEADERS
        )
        data = resp.json()
        if data.get('code') == 0:
            v = data['data']
            results[bvid] = {
                'bvid': bvid,
                'aid': v.get('aid', ''),
                'title': v.get('title', ''),
                'description': v.get('desc', '') or '',
                'tags': [t.get('tag_name', '') for t in (v.get('tags') or [])],
                'duration': v.get('duration', 0),  # seconds
                'pubdate': v.get('pubdate', 0),
                'view': v.get('stat', {}).get('view', 0),
                'like': v.get('stat', {}).get('like', 0),
                'coin': v.get('stat', {}).get('coin', 0),
                'favorite': v.get('stat', {}).get('favorite', 0),
                'reply': v.get('stat', {}).get('reply', 0),
                'danmaku': v.get('stat', {}).get('danmaku', 0),
                'share': v.get('stat', {}).get('share', 0),
                'tname': v.get('tname', ''),  # category name
                'copyright': v.get('copyright', 0),
                'rights': v.get('rights', {}),
                'owner': {
                    'mid': v.get('owner', {}).get('mid', ''),
                    'name': v.get('owner', {}).get('name', ''),
                },
                'pages': len(v.get('pages', [])),
                'subtitle': bool(v.get('subtitle', {}).get('allow_submit', False)),
            }
        time.sleep(0.2)
    return results


def check_subtitles(bvids, client):
    """Quick check which videos have CC subtitles."""
    with_sub = []
    without_sub = []
    for bvid in bvids:
        resp = client.get(f'https://api.bilibili.com/x/player/v2?bvid={bvid}', headers=HEADERS)
        data = resp.json()
        if data.get('code') == 0:
            subs = data['data'].get('subtitle', {}).get('subtitles', [])
            if subs:
                with_sub.append((bvid, subs))
            else:
                without_sub.append(bvid)
        time.sleep(0.15)
    return with_sub, without_sub


# ============================================================
# MAIN
# ============================================================
def main():
    import argparse
    parser = argparse.ArgumentParser(description='B站全量内容抓取管线')
    parser.add_argument('mid', type=str, help='UP主UID')
    parser.add_argument('--years', type=str, default='2025,2026', help='目标年份')
    parser.add_argument('--output', type=str, default=None)
    parser.add_argument('--phase', type=str, default='list',
                        choices=['list', 'detail', 'subtitle', 'download', 'asr', 'extract'])
    parser.add_argument('--test', action='store_true')
    args = parser.parse_args()

    mid = args.mid
    years = [int(y.strip()) for y in args.years.split(',')]
    out_dir = Path(args.output) if args.output else Path(f'bilibili_{mid}')
    out_dir.mkdir(parents=True, exist_ok=True)

    client = httpx.Client(follow_redirects=True, timeout=30)

    # ===== PHASE 1: Get all videos =====
    if args.phase == 'list':
        print(f"Phase 1: 获取 {years} 年所有视频列表")
        print("=" * 60)

        # Get user info
        resp = client.get(f'https://api.bilibili.com/x/web-interface/card?mid={mid}', headers=HEADERS)
        card_data = resp.json()
        up_name = f"uid_{mid}"
        if card_data.get('code') == 0:
            card = card_data['data']['card']
            up_name = card.get('name', up_name)
            print(f"UP主: {up_name} | Lv{card.get('level_info',{}).get('current_level','?')} | 粉丝:{card.get('fans','?')}")

        # Get WBI keys
        img_key, sub_key = get_wbi_keys(client)
        mixin_key = get_mixin_key(img_key, sub_key)
        print(f"WBI mixin key: {mixin_key[:8]}...")

        # Fetch videos
        videos = get_all_videos_wbi(mid, client, years=years)

        # Save
        index_file = out_dir / 'video_index.json'
        with open(index_file, 'w', encoding='utf-8') as f:
            json.dump(videos, f, ensure_ascii=False, indent=2)
        print(f"\n  保存 {len(videos)} 个视频到 {index_file}")

        if videos:
            dates = sorted(set(v['date'] for v in videos if v['date'] != 'unknown'))
            print(f"  日期范围: {dates[0]} ~ {dates[-1]}")

        if args.test:
            videos = videos[:5]

    # ===== PHASE 2: Get video details =====
    elif args.phase == 'detail':
        index_file = out_dir / 'video_index.json'
        if not index_file.exists():
            print("ERROR: 先运行 --phase list")
            return
        with open(index_file, 'r', encoding='utf-8') as f:
            videos = json.load(f)
        if args.test:
            videos = videos[:5]

        print(f"Phase 2: 获取 {len(videos)} 个视频详情")
        print("=" * 60)

        detail_file = out_dir / 'video_details.json'
        existing = {}
        if detail_file.exists():
            with open(detail_file, 'r', encoding='utf-8') as f:
                existing = json.load(f)

        batch_size = 20
        for i in range(0, len(videos), batch_size):
            batch = videos[i:i+batch_size]
            bvids = [v['bvid'] for v in batch if v['bvid'] not in existing]
            if bvids:
                details = get_video_detail_batch(bvids, client)
                existing.update(details)
                print(f"  [{i+len(bvids)}/{len(videos)}] 获取 {len(details)} 个详情")

            # Save progress
            with open(detail_file, 'w', encoding='utf-8') as f:
                json.dump(existing, f, ensure_ascii=False, indent=2)

            if i + batch_size < len(videos):
                time.sleep(1)  # Longer pause between batches

        print(f"\n  保存 {len(existing)} 个视频详情到 {detail_file}")

    # ===== PHASE 3: Subtitle check =====
    elif args.phase == 'subtitle':
        index_file = out_dir / 'video_index.json'
        if not index_file.exists():
            print("ERROR: 先运行 --phase list")
            return
        with open(index_file, 'r', encoding='utf-8') as f:
            videos = json.load(f)
        if args.test:
            videos = videos[:20]

        print(f"Phase 3: 检查 {len(videos)} 个视频字幕")
        print("=" * 60)

        # Check in batches
        batch_size = 30
        all_with_sub = []
        all_without_sub = []

        sub_file = out_dir / 'subtitle_status.json'
        if sub_file.exists():
            with open(sub_file, 'r', encoding='utf-8') as f:
                saved = json.load(f)
                all_with_sub = [(item['bvid'], []) for item in saved.get('with_subs', [])]
                all_without_sub = saved.get('without_subs', [])

        remaining = [v for v in videos if v['bvid'] not in [s[0] for s in all_with_sub] and v['bvid'] not in all_without_sub]

        for i in range(0, len(remaining), batch_size):
            batch = remaining[i:i+batch_size]
            bvids = [v['bvid'] for v in batch]
            with_sub, without_sub = check_subtitles(bvids, client)
            all_with_sub.extend(with_sub)
            all_without_sub.extend(without_sub)

            print(f"  [{i+len(batch)}/{len(remaining)}] 有字幕:{len(with_sub)} 无字幕:{len(without_sub)}")

            with open(sub_file, 'w', encoding='utf-8') as f:
                json.dump({
                    'with_subs': [{'bvid': b, 'langs': [s.get('lan_doc','') for s in subs]} for b, subs in all_with_sub],
                    'without_subs': all_without_sub,
                }, f, ensure_ascii=False, indent=2)

            time.sleep(0.5)

        total = len(all_with_sub) + len(all_without_sub)
        print(f"\n  字幕覆盖率: {len(all_with_sub)}/{total} ({100*len(all_with_sub)/max(1,total):.1f}%)")

    # ===== Summary =====
    print(f"\n所有数据保存在: {out_dir}")
    for f in sorted(out_dir.iterdir()):
        if f.is_file():
            size_kb = f.stat().st_size / 1024
            print(f"  {f.name} ({size_kb:.1f} KB)")

    client.close()


if __name__ == '__main__':
    main()
