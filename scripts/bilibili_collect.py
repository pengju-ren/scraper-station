"""B站UP主全量视频采集 — 支持断点续传、智能延迟、Cookie认证.

用法:
  python bilibili_collect.py <mid> --years 2025,2026
  python bilibili_collect.py <mid> --years 2025,2026 --resume  # 断点续传
"""
import httpx
import json
import re
import sys
import os
import time
import hashlib
import urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path
from collections import Counter
import argparse

TZ_BJ = timezone(timedelta(hours=8))

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 52, 44, 34
]


def get_wbi_keys(client):
    resp = client.get('https://api.bilibili.com/x/web-interface/nav')
    data = resp.json()
    wbi_img = data.get('data', {}).get('wbi_img', {})
    img_key = wbi_img.get('img_url', '').rsplit('/', 1)[-1].split('.')[0]
    sub_key = wbi_img.get('sub_url', '').rsplit('/', 1)[-1].split('.')[0]
    return img_key, sub_key


def get_mixin_key(img_key, sub_key):
    raw = img_key + sub_key
    return ''.join(raw[i] for i in MIXIN_KEY_ENC_TAB if i < len(raw))[:32]


def sign_wbi(params, mixin_key):
    params = {k: v for k, v in params.items() if v is not None}
    params['wts'] = int(time.time())
    sorted_p = sorted(params.items(), key=lambda x: x[0])
    query = urllib.parse.urlencode(sorted_p)
    w_rid = hashlib.md5((query + mixin_key).encode()).hexdigest()
    params['w_rid'] = w_rid
    return params


def fetch_page(client, mid, page, mixin_key, headers, use_wbi=False):
    """Fetch one page of video list. Returns list of video dicts or None on failure."""
    if use_wbi:
        signed = sign_wbi({'mid': mid, 'ps': 30, 'pn': page, 'order': 'pubdate', 'tid': 0, 'keyword': ''}, mixin_key)
        url = f'https://api.bilibili.com/x/space/wbi/arc/search?{urllib.parse.urlencode(signed)}'
    else:
        url = f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=30&pn={page}&order=pubdate'

    resp = client.get(url, headers=headers)
    try:
        data = resp.json()
    except Exception:
        return None

    if data.get('code') != 0:
        return data.get('code')  # Return error code

    vlist = data['data'].get('list', {}).get('vlist', [])
    if page == 1:
        total = data['data'].get('page', {}).get('count', 0)
        return total  # Return total count on first page

    results = []
    for v in vlist:
        ts = v.get('created', 0)
        results.append({
            'bvid': v.get('bvid', ''),
            'aid': v.get('aid', ''),
            'title': v.get('title', ''),
            'description': v.get('description', ''),
            'play': v.get('play', 0),
            'comment': v.get('comment', 0),
            'favorites': v.get('favorites', 0),
            'length': v.get('length', ''),
            'created': ts,
            'date': datetime.fromtimestamp(int(ts), tz=TZ_BJ).strftime('%Y-%m-%d') if ts else 'unknown',
            'pic': v.get('pic', ''),
        })
    return results


def collect_all_videos(mid, years, headers, out_dir, resume=True):
    """Collect all videos with checkpoint/resume support."""
    client = httpx.Client(follow_redirects=True, timeout=30, headers=headers)

    # Get WBI keys
    img_key, sub_key = get_wbi_keys(client)
    mixin_key = get_mixin_key(img_key, sub_key)
    print(f"WBI mixin: {mixin_key[:8]}...")

    # Check for existing progress
    progress_file = out_dir / 'collect_progress.json'
    index_file = out_dir / 'video_index.json'

    all_videos = []
    start_page = 1
    total_count = None
    errors = Counter()

    if resume and progress_file.exists():
        with open(progress_file, 'r', encoding='utf-8') as f:
            prog = json.load(f)
            all_videos = prog.get('videos', [])
            start_page = prog.get('next_page', 1)
            total_count = prog.get('total_count')
            errors = Counter(prog.get('errors', {}))
            print(f"从断点恢复: {len(all_videos)} 个视频, 从第 {start_page} 页继续")

    target_years = set(years)
    consecutive_fails = 0
    max_consecutive_fails = 5
    page = start_page

    print(f"\n开始采集, 目标年份: {sorted(target_years)}\n")

    while True:
        # ---- Progressive delay ----
        base_delay = 1.5
        if page > 10:
            base_delay = 2.0
        if page > 20:
            base_delay = 3.0
        time.sleep(base_delay)

        # ---- Fetch page ----
        result = fetch_page(client, mid, page, mixin_key, headers)

        # First page returns total count
        if page == 1 and isinstance(result, int):
            total_count = result
            print(f"总视频数: {total_count}, 预计页数: ~{(total_count + 29) // 30}")
            # Re-fetch with actual data
            time.sleep(0.5)
            result = fetch_page(client, mid, page, mixin_key, headers, use_wbi=False)

        # Handle error codes
        if isinstance(result, int):
            code = result
            errors[code] += 1
            consecutive_fails += 1
            print(f"P{page}: code={code} (连续失败 {consecutive_fails}/{max_consecutive_fails})")

            if consecutive_fails >= max_consecutive_fails:
                print(f"  连续失败 {max_consecutive_fails} 次, 保存进度并暂停")
                break

            # Backoff for different error types
            if code == -799:
                wait = 10 + (consecutive_fails * 5)
                print(f"  速率限制, 等待 {wait}s...")
                time.sleep(wait)
                continue
            elif code == -412:
                wait = 20 + (consecutive_fails * 10)
                print(f"  IP被ban, 等待 {wait}s...")
                time.sleep(wait)
                continue
            elif code == -352:
                # Refresh WBI keys
                print(f"  刷新WBI密钥...")
                img_key, sub_key = get_wbi_keys(client)
                mixin_key = get_mixin_key(img_key, sub_key)
                time.sleep(2)
                continue
            else:
                page += 1
                continue

        if result is None or not isinstance(result, list):
            print(f"P{page}: 空响应")
            page += 1
            continue

        # ---- Filter by year ----
        page_items = []
        oldest_ts = None
        for v in result:
            ts = v.get('created', 0)
            if ts:
                oldest_ts = ts
                year = datetime.fromtimestamp(int(ts), tz=TZ_BJ).year
                if year in target_years:
                    page_items.append(v)

        all_videos.extend(page_items)
        consecutive_fails = 0  # Reset on success

        # Progress display
        newest = result[0].get('created', 0) if result else 0
        oldest = result[-1].get('created', 0) if result else 0
        nd = datetime.fromtimestamp(int(newest), tz=TZ_BJ).strftime('%m-%d') if newest else '?'
        od = datetime.fromtimestamp(int(oldest), tz=TZ_BJ).strftime('%m-%d') if oldest else '?'
        print(f"P{page}: {len(result)}vids {od}~{nd} | hit:{len(page_items)} | total:{len(all_videos)}")

        # ---- Check stop condition ----
        if oldest_ts:
            oldest_year = datetime.fromtimestamp(int(oldest_ts), tz=TZ_BJ).year
            if oldest_year < min(target_years):
                print(f"\n已到达 {oldest_year} 年数据, 采集完成!")
                break

        # ---- Save checkpoint ----
        page += 1
        if page % 3 == 0:
            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump({
                    'videos': all_videos,
                    'next_page': page,
                    'total_count': total_count,
                    'errors': dict(errors),
                    'last_update': datetime.now(TZ_BJ).isoformat(),
                }, f, ensure_ascii=False, indent=2)

    # ---- Final save ----
    with open(index_file, 'w', encoding='utf-8') as f:
        json.dump(all_videos, f, ensure_ascii=False, indent=2)

    # Clean up progress file
    if progress_file.exists():
        progress_file.unlink()

    client.close()
    return all_videos, errors


def get_video_details(bvids, headers, out_dir, batch_size=20):
    """Fetch detailed video info in batches."""
    client = httpx.Client(follow_redirects=True, timeout=30)
    detail_file = out_dir / 'video_details.json'

    existing = {}
    if detail_file.exists():
        with open(detail_file, 'r', encoding='utf-8') as f:
            existing = json.load(f)

    to_fetch = [b for b in bvids if b not in existing]
    print(f"\n获取详情: {len(existing)} 已有, {len(to_fetch)} 待获取")

    for i in range(0, len(to_fetch), batch_size):
        batch = to_fetch[i:i+batch_size]
        for bvid in batch:
            resp = client.get(f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}', headers=headers)
            try:
                data = resp.json()
                if data.get('code') == 0:
                    v = data['data']
                    existing[bvid] = {
                        'bvid': bvid,
                        'aid': v.get('aid', ''),
                        'title': v.get('title', ''),
                        'description': v.get('desc', '') or '',
                        'tags': [t.get('tag_name', '') for t in (v.get('tags') or [])],
                        'duration': v.get('duration', 0),
                        'pubdate': v.get('pubdate', 0),
                        'view': v.get('stat', {}).get('view', 0),
                        'like': v.get('stat', {}).get('like', 0),
                        'coin': v.get('stat', {}).get('coin', 0),
                        'favorite': v.get('stat', {}).get('favorite', 0),
                        'reply': v.get('stat', {}).get('reply', 0),
                        'danmaku': v.get('stat', {}).get('danmaku', 0),
                        'tname': v.get('tname', ''),
                        'copyright': v.get('copyright', 0),
                        'pages': len(v.get('pages', [])),
                    }
            except Exception:
                pass
            time.sleep(0.3)

        print(f"  [{i+len(batch)}/{len(to_fetch)}]")
        with open(detail_file, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        time.sleep(1.5)

    client.close()
    return existing


def check_subtitles(bvids, headers, out_dir):
    """Check which videos have CC subtitles."""
    client = httpx.Client(follow_redirects=True, timeout=30)
    sub_file = out_dir / 'subtitle_status.json'

    existing = {}
    if sub_file.exists():
        with open(sub_file, 'r', encoding='utf-8') as f:
            existing = json.load(f)

    to_check = [b for b in bvids if b not in existing]
    print(f"\n字幕检查: {len(existing)} 已有, {len(to_check)} 待检查")

    for i, bvid in enumerate(to_check):
        resp = client.get(f'https://api.bilibili.com/x/player/v2?bvid={bvid}', headers=headers)
        try:
            data = resp.json()
            if data.get('code') == 0:
                subs = data['data'].get('subtitle', {}).get('subtitles', [])
                existing[bvid] = {
                    'has_subtitle': len(subs) > 0,
                    'languages': [s.get('lan_doc', '?') for s in subs],
                    'ai_generated': any(s.get('ai_status', 0) == 1 for s in subs),
                }
            else:
                existing[bvid] = {'has_subtitle': False, 'error': data.get('code')}
        except Exception:
            existing[bvid] = {'has_subtitle': False, 'error': 'exception'}

        if (i + 1) % 50 == 0:
            with open(sub_file, 'w', encoding='utf-8') as f:
                json.dump(existing, f, ensure_ascii=False, indent=2)
            sc = sum(1 for v in existing.values() if v.get('has_subtitle'))
            print(f"  [{i+1}/{len(to_check)}] 有字幕:{sc}")
        time.sleep(0.2)

    with open(sub_file, 'w', encoding='utf-8') as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)

    client.close()
    return existing


# ============================================================
def main():
    parser = argparse.ArgumentParser(description='B站UP主全量视频采集')
    parser.add_argument('mid', type=str, help='UP主UID')
    parser.add_argument('--years', type=str, default='2025,2026')
    parser.add_argument('--output', type=str, default=None)
    parser.add_argument('--cookie', type=str, default=None, help='SESSDATA cookie value')
    parser.add_argument('--resume', action='store_true', help='断点续传')
    parser.add_argument('--phase', type=str, default='all',
                        choices=['list', 'detail', 'subtitle', 'all'])
    args = parser.parse_args()

    mid = args.mid
    years = [int(y.strip()) for y in args.years.split(',')]
    out_dir = Path(args.output) if args.output else Path(f'bilibili_{mid}')
    out_dir.mkdir(parents=True, exist_ok=True)

    # Build headers with optional cookie
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
        'Referer': 'https://space.bilibili.com/',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'zh-CN,zh;q=0.9',
    }
    if args.cookie:
        headers['Cookie'] = f'SESSDATA={args.cookie}'
        print("使用Cookie认证")

    # ---- Phase 1: Collect video list ----
    if args.phase in ('list', 'all'):
        print("=" * 60)
        print(f"Phase 1: 视频列表采集 ({mid}, {years})")
        print("=" * 60)

        # Get user info first
        client = httpx.Client(follow_redirects=True, timeout=15)
        resp = client.get(f'https://api.bilibili.com/x/web-interface/card?mid={mid}', headers=headers)
        card_data = resp.json()
        up_name = f"uid_{mid}"
        if card_data.get('code') == 0:
            card = card_data['data']['card']
            up_name = card.get('name', up_name)
            print(f"UP主: {up_name} | Lv{card.get('level_info',{}).get('current_level','?')} | 粉丝:{card.get('fans','?')}")
        client.close()

        all_videos, errors = collect_all_videos(mid, years, headers, out_dir, resume=args.resume)

        print(f"\n=== 采集结果 ===")
        print(f"视频总数: {len(all_videos)}")
        if all_videos:
            dates = sorted(set(v['date'] for v in all_videos if v['date'] != 'unknown'))
            print(f"日期范围: {dates[0]} ~ {dates[-1]}" if dates else "无日期")
            year_cnt = Counter(v['date'][:4] for v in all_videos if v['date'] != 'unknown')
            for y, c in sorted(year_cnt.items()):
                print(f"  {y}: {c} 个视频")
        if errors:
            print(f"错误统计: {dict(errors)}")

    # ---- Phase 2: Video details ----
    if args.phase in ('detail', 'all'):
        index_file = out_dir / 'video_index.json'
        if not index_file.exists():
            print("ERROR: 先运行 --phase list")
            return

        with open(index_file, 'r', encoding='utf-8') as f:
            videos = json.load(f)

        bvids = [v['bvid'] for v in videos]
        details = get_video_details(bvids, headers, out_dir)
        print(f"\n详情采集完成: {len(details)} 个")

    # ---- Phase 3: Subtitle check ----
    if args.phase in ('subtitle', 'all'):
        index_file = out_dir / 'video_index.json'
        if not index_file.exists():
            print("ERROR: 先运行 --phase list")
            return

        with open(index_file, 'r', encoding='utf-8') as f:
            videos = json.load(f)

        bvids = [v['bvid'] for v in videos]
        subs = check_subtitles(bvids, headers, out_dir)

        with_sub = sum(1 for s in subs.values() if s.get('has_subtitle'))
        total = len(subs)
        print(f"\n字幕覆盖率: {with_sub}/{total} ({100*with_sub/max(1,total):.1f}%)")

    # ---- Summary ----
    print(f"\n数据目录: {out_dir}")
    for f in sorted(out_dir.iterdir()):
        if f.is_file():
            print(f"  {f.name} ({f.stat().st_size / 1024:.1f} KB)")


if __name__ == '__main__':
    main()
