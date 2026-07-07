"""Bilibili UP主全量视频抓取 + 字幕提取管线.

用法:
  python bilibili_video_pipeline.py <mid> [--year 2025,2026] [--test]
"""
import httpx
import json
import re
import sys
import os
import time as time_module
from datetime import datetime, timezone, timedelta
from pathlib import Path
import argparse

# Beijing timezone
TZ_BJ = timezone(timedelta(hours=8))

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
    'Referer': 'https://space.bilibili.com/',
    'Accept': 'application/json, text/plain, */*',
}

OUTPUT_DIR = None


def ts_to_date(ts):
    """Convert unix timestamp to Beijing date string."""
    if not ts:
        return 'unknown'
    dt = datetime.fromtimestamp(int(ts), tz=TZ_BJ)
    return dt.strftime('%Y-%m-%d')


def ts_to_year(ts):
    """Extract year from unix timestamp."""
    if not ts:
        return 0
    return datetime.fromtimestamp(int(ts), tz=TZ_BJ).year


def get_all_videos(mid, client, years=None, max_pages=None):
    """Paginate through all videos of a UP主.

    Returns list of video dicts with: bvid, title, play, comment, created, length, pic, description
    """
    all_videos = []
    page = 1

    while True:
        if max_pages and page > max_pages:
            break

        print(f"  获取第 {page} 页...", end=" ", flush=True)
        resp = client.get(
            f'https://api.bilibili.com/x/space/arc/search?mid={mid}&ps=50&pn={page}&order=pubdate',
            headers=HEADERS
        )
        data = resp.json()
        if data.get('code') != 0:
            print(f"失败: {data.get('code')} {data.get('message', '?')}")
            break

        vlist = data['data'].get('list', {}).get('vlist', [])
        if not vlist:
            print("无更多视频")
            break

        total = data['data'].get('page', {}).get('count', 0)
        if page == 1:
            print(f"总计 {total} 个视频")

        # Filter by year if specified
        filtered = []
        for v in vlist:
            year = ts_to_year(v.get('created', 0))
            if years and year not in years:
                continue
            filtered.append({
                'bvid': v.get('bvid', ''),
                'aid': v.get('aid', ''),
                'title': v.get('title', ''),
                'description': v.get('description', ''),
                'play': v.get('play', 0),
                'comment': v.get('comment', 0),
                'video_review': v.get('video_review', 0),  # danmaku
                'favorites': v.get('favorites', 0),
                'length': v.get('length', ''),
                'created': v.get('created', 0),
                'date': ts_to_date(v.get('created', 0)),
                'pic': v.get('pic', ''),
            })

        all_videos.extend(filtered)

        # If we're filtering and getting fewer results, we might have passed the date range
        if years and len(vlist) == 50 and len(filtered) == 0:
            last_date = ts_to_date(vlist[-1].get('created', 0))
            if last_date < f'{min(years)-1}-12-31':
                print(f"已超出年份范围 (最后一条: {last_date})")
                break

        print(f"本页 {len(vlist)} 个, 命中 {len(filtered)} 个, 累计 {len(all_videos)} 个")

        # Check if we've gone past the target year range
        if years and vlist:
            oldest = vlist[-1].get('created', 0)
            oldest_year = ts_to_year(oldest)
            if oldest_year < min(years):
                print(f"  已到达 {oldest_year} 年数据, 停止翻页")
                break

        page += 1
        time_module.sleep(0.3)  # Rate limiting

    return all_videos


def get_video_subtitle(bvid, client):
    """Try to get subtitle/CC for a video.

    Returns: dict with subtitle_url, subtitle_type, or None
    """
    try:
        # Get video page info (contains subtitle list)
        resp = client.get(
            f'https://api.bilibili.com/x/player/v2?bvid={bvid}',
            headers=HEADERS
        )
        data = resp.json()
        if data.get('code') != 0:
            return None

        subtitle_info = data.get('data', {}).get('subtitle', {}).get('subtitles', [])
        if not subtitle_info:
            return None

        # Get the first available subtitle (prefer Chinese, then auto-generated)
        best_sub = None
        for sub in subtitle_info:
            lang = sub.get('lan_doc', '')
            if '中文' in lang or 'Chinese' in lang or '汉语' in lang:
                best_sub = sub
                break
        if not best_sub:
            best_sub = subtitle_info[0]

        sub_url = best_sub.get('subtitle_url', '')
        if sub_url and sub_url.startswith('//'):
            sub_url = 'https:' + sub_url

        return {
            'url': sub_url,
            'language': best_sub.get('lan_doc', 'unknown'),
            'is_ai': best_sub.get('ai_status', 0) == 1,
            'id': best_sub.get('id', ''),
        }
    except Exception as e:
        return None


def fetch_subtitle_content(sub_url, client):
    """Download and parse subtitle JSON content.

    Returns: plain text transcript
    """
    try:
        resp = client.get(sub_url, headers=HEADERS)
        data = resp.json()
        # Bilibili subtitle format: {"body": [{"from": 1.0, "to": 3.0, "content": "text"}, ...]}
        body = data.get('body', [])
        lines = []
        for item in body:
            content = item.get('content', '').strip()
            if content:
                lines.append(content)
        return '\n'.join(lines)
    except Exception as e:
        return None


def get_video_detail(bvid, client):
    """Get detailed video info including description, tags, etc."""
    try:
        resp = client.get(
            f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}',
            headers=HEADERS
        )
        data = resp.json()
        if data.get('code') != 0:
            return None

        d = data['data']
        return {
            'bvid': d.get('bvid', ''),
            'aid': d.get('aid', ''),
            'title': d.get('title', ''),
            'description': d.get('desc', ''),
            'tags': [t.get('tag_name', '') for t in (d.get('tags') or [])],
            'duration': d.get('duration', 0),
            'pubdate': d.get('pubdate', 0),
            'view': d.get('stat', {}).get('view', 0),
            'like': d.get('stat', {}).get('like', 0),
            'coin': d.get('stat', {}).get('coin', 0),
            'favorite': d.get('stat', {}).get('favorite', 0),
            'reply': d.get('stat', {}).get('reply', 0),
            'share': d.get('stat', {}).get('share', 0),
            'danmaku': d.get('stat', {}).get('danmaku', 0),
            'copyright': d.get('copyright', 0),
            'owner': {
                'mid': d.get('owner', {}).get('mid', ''),
                'name': d.get('owner', {}).get('name', ''),
            },
            'tid': d.get('tid', ''),
            'tname': d.get('tname', ''),
        }
    except Exception as e:
        return None


def main():
    parser = argparse.ArgumentParser(description='B站视频全量抓取+字幕提取')
    parser.add_argument('mid', type=str, help='UP主UID')
    parser.add_argument('--years', type=str, default='2025,2026', help='目标年份, 逗号分隔')
    parser.add_argument('--output', type=str, default=None, help='输出目录')
    parser.add_argument('--test', action='store_true', help='仅测试前3个视频')
    parser.add_argument('--skip-subtitle', action='store_true', help='跳过字幕下载')
    parser.add_argument('--resume', type=str, default=None, help='从已有数据恢复继续')
    args = parser.parse_args()

    mid = args.mid
    years = [int(y.strip()) for y in args.years.split(',')]

    global OUTPUT_DIR
    OUTPUT_DIR = Path(args.output) if args.output else Path(f'bilibili_{mid}')
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"目标: UP主 UID={mid}, 年份={years}, 输出={OUTPUT_DIR}")
    print()

    client = httpx.Client(follow_redirects=True, timeout=30)

    # Step 1: Get user info
    print("=" * 60)
    print("Step 1: 获取UP主信息")
    resp = client.get(f'https://api.bilibili.com/x/web-interface/card?mid={mid}', headers=HEADERS)
    card_data = resp.json()
    if card_data.get('code') == 0:
        card = card_data['data']['card']
        up_name = card.get('name', 'unknown')
        print(f"  UP主: {up_name}")
        print(f"  粉丝: {card.get('fans', '?')}")
        print(f"  等级: Lv{card.get('level_info', {}).get('current_level', '?')}")
    else:
        up_name = f"uid_{mid}"
        print(f"  卡片API失败: {card_data}")

    # Step 2: Get all videos
    print(f"\n{'=' * 60}")
    print(f"Step 2: 翻页获取 {years} 年所有视频...")
    print()

    videos_file = OUTPUT_DIR / 'video_index.json'

    if args.resume and Path(args.resume).exists():
        with open(args.resume, 'r', encoding='utf-8') as f:
            videos = json.load(f)
        print(f"从 {args.resume} 恢复, 已有 {len(videos)} 个视频")
    elif videos_file.exists():
        with open(videos_file, 'r', encoding='utf-8') as f:
            videos = json.load(f)
        print(f"从 {videos_file} 恢复, 已有 {len(videos)} 个视频")
    else:
        videos = get_all_videos(mid, client, years=years)
        with open(videos_file, 'w', encoding='utf-8') as f:
            json.dump(videos, f, ensure_ascii=False, indent=2)
        print(f"\n  索引已保存到 {videos_file}")

    print(f"\n  总计 {len(videos)} 个视频 ({years})")

    if not videos:
        print("无视频可处理, 退出")
        return

    # Show date range
    dates = sorted([v['date'] for v in videos if v['date'] != 'unknown'])
    if dates:
        print(f"  日期范围: {dates[0]} ~ {dates[-1]}")

    if args.test:
        videos = videos[:3]
        print(f"\n  [TEST模式] 仅处理前 {len(videos)} 个视频")

    # Step 3: Get subtitle for each video
    print(f"\n{'=' * 60}")
    print(f"Step 3: 获取视频字幕 ({len(videos)} 个)")

    transcripts_dir = OUTPUT_DIR / 'transcripts'
    transcripts_dir.mkdir(exist_ok=True)

    subtitle_index_file = OUTPUT_DIR / 'subtitle_index.json'
    subtitle_index = {}
    if subtitle_index_file.exists():
        with open(subtitle_index_file, 'r', encoding='utf-8') as f:
            subtitle_index = json.load(f)

    total = len(videos)
    has_subtitle = 0
    no_subtitle = 0
    errors = 0

    for i, v in enumerate(videos):
        bvid = v['bvid']
        print(f"  [{i+1}/{total}] {bvid} {v['title'][:50]}...", end=" ", flush=True)

        # Skip if already processed
        if bvid in subtitle_index:
            status = subtitle_index[bvid]
            if status.get('has_transcript'):
                has_subtitle += 1
            else:
                no_subtitle += 1
            print(f"(已缓存: {'有字幕' if status.get('has_transcript') else '无字幕'})")
            continue

        if args.skip_subtitle:
            print("跳过")
            continue

        sub_info = get_video_subtitle(bvid, client)
        if sub_info:
            transcript = fetch_subtitle_content(sub_info['url'], client)
            if transcript:
                # Save transcript
                transcript_file = transcripts_dir / f'{bvid}.txt'
                with open(transcript_file, 'w', encoding='utf-8') as f:
                    f.write(transcript)

                subtitle_index[bvid] = {
                    'bvid': bvid,
                    'title': v['title'],
                    'date': v['date'],
                    'has_transcript': True,
                    'transcript_file': str(transcript_file.name),
                    'language': sub_info['language'],
                    'is_ai': sub_info['is_ai'],
                    'word_count': len(transcript),
                }
                has_subtitle += 1
                print(f"OK ({len(transcript)}字, {sub_info['language']})")
            else:
                subtitle_index[bvid] = {
                    'bvid': bvid,
                    'title': v['title'],
                    'date': v['date'],
                    'has_transcript': False,
                    'reason': 'subtitle_download_failed',
                }
                no_subtitle += 1
                print("字幕下载失败")
                errors += 1
        else:
            subtitle_index[bvid] = {
                'bvid': bvid,
                'title': v['title'],
                'date': v['date'],
                'has_transcript': False,
                'reason': 'no_subtitle_available',
            }
            no_subtitle += 1
            print("无字幕")

        # Rate limiting + save progress periodically
        time_module.sleep(0.3)
        if (i + 1) % 50 == 0:
            with open(subtitle_index_file, 'w', encoding='utf-8') as f:
                json.dump(subtitle_index, f, ensure_ascii=False, indent=2)
            print(f"  --- 进度: {i+1}/{total}, 有字幕:{has_subtitle}, 无字幕:{no_subtitle}, 错误:{errors} ---")

    # Save final index
    with open(subtitle_index_file, 'w', encoding='utf-8') as f:
        json.dump(subtitle_index, f, ensure_ascii=False, indent=2)

    print(f"\n{'=' * 60}")
    print(f"字幕抓取完成!")
    print(f"  有字幕: {has_subtitle}")
    print(f"  无字幕: {no_subtitle}")
    print(f"  错误: {errors}")
    print(f"  覆盖率: {has_subtitle}/{total} ({100*has_subtitle/max(1,total):.1f}%)")

    # Step 4: Combine all transcripts
    print(f"\n{'=' * 60}")
    print("Step 4: 合并所有字幕文本...")

    combined_file = OUTPUT_DIR / 'all_transcripts.md'
    with open(combined_file, 'w', encoding='utf-8') as out:
        out.write(f"# {up_name} - 视频字幕合集\n\n")
        out.write(f"UID: {mid}\n")
        out.write(f"年份: {years}\n")
        out.write(f"生成时间: {datetime.now(TZ_BJ).isoformat()}\n\n")
        out.write(f"---\n\n")

        for v in videos:
            bvid = v['bvid']
            si = subtitle_index.get(bvid, {})
            out.write(f"## {v['title']}\n\n")
            out.write(f"- BV号: {bvid}\n")
            out.write(f"- 日期: {v['date']}\n")
            out.write(f"- 播放: {v.get('play', 0)}\n")
            out.write(f"- 时长: {v.get('length', '?')}\n")

            if si.get('has_transcript'):
                transcript_file = transcripts_dir / si['transcript_file']
                if transcript_file.exists():
                    with open(transcript_file, 'r', encoding='utf-8') as tf:
                        content = tf.read()
                    out.write(f"- 字幕: {si.get('language', '?')}, {si.get('word_count', 0)}字\n\n")
                    out.write(content)
                else:
                    out.write("\n*(字幕文件丢失)*\n")
            else:
                reason = si.get('reason', 'unknown')
                out.write(f"\n*(无字幕: {reason})*\n")
            out.write(f"\n\n---\n\n")

    print(f"  合并文件: {combined_file}")
    print(f"  文件大小: {combined_file.stat().st_size / 1024:.1f} KB")

    # Summary
    print(f"\n{'=' * 60}")
    print("汇总数据:")
    print(f"  UP主: {up_name}")
    print(f"  视频总数: {len(videos)}")
    print(f"  字幕覆盖率: {has_subtitle}/{total} ({100*has_subtitle/max(1,total):.1f}%)")
    total_words = sum(si.get('word_count', 0) for si in subtitle_index.values())
    print(f"  字幕总字数: {total_words}")

    print(f"\n所有数据已保存到: {OUTPUT_DIR}/")
    for f in sorted(OUTPUT_DIR.iterdir()):
        if f.is_file():
            size_kb = f.stat().st_size / 1024
            print(f"  {f.name} ({size_kb:.1f} KB)")

    client.close()


if __name__ == '__main__':
    main()
