"""B站视频列表采集 — 通过 agent-browser 逐页抓取."""
import subprocess, json, re, time, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

TZ_BJ = timezone(timedelta(hours=8))
MID = sys.argv[1] if len(sys.argv) > 1 else "1363445034"
OUTPUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(f"bilibili_{MID}")
OUTPUT.mkdir(parents=True, exist_ok=True)

def run_ab(cmd):
    """Run agent-browser command and return output."""
    result = subprocess.run(
        f'agent-browser {cmd}',
        shell=True, capture_output=True, text=True, timeout=30,
        encoding='utf-8', errors='replace'
    )
    return (result.stdout or '').strip()

def extract_page_videos():
    """Extract videos from current page."""
    js = """
    (() => {
        const videos = [];
        const links = document.querySelectorAll('a[href*="/video/BV"]');
        const seen = new Set();
        links.forEach(link => {
            const href = link.getAttribute('href');
            const m = href.match(/\\/video\\/(BV[a-zA-Z0-9]+)/);
            if (!m || seen.has(m[1])) return;
            seen.add(m[1]);
            const container = link.closest('li') || link.parentElement;
            videos.push({
                bvid: m[1],
                text: (container || link).textContent.replace(/\\s+/g, ' ').trim().substring(0, 250),
                href: href,
            });
        });
        return JSON.stringify({count: videos.length, videos: videos});
    })();
    """
    output = run_ab(f'eval "{js}"')
    # Extract JSON from output (agent-browser may add quotes)
    # The output is a JSON string wrapped in quotes
    try:
        # Try direct parse
        return json.loads(output)
    except json.JSONDecodeError:
        # Try stripping outer quotes
        try:
            return json.loads(json.loads(output))
        except:
            print(f"  Parse error, raw: {output[:200]}")
            return {"count": 0, "videos": []}


def parse_video(v):
    """Parse the raw text of a video item into structured data."""
    text = v.get('text', '')
    bvid = v.get('bvid', '')

    # Extract structured parts from the jumbled text
    # Format: [badge] [play_count] [danmaku_count] [duration] [title] [date]

    # Remove common noise
    text = re.sub(r'稍后再看', '', text)
    text = re.sub(r'[​﻿]', '', text)

    # Extract duration (mm:ss or hh:mm:ss)
    duration = ''
    dur_match = re.search(r'(\d{1,2}:\d{2}(?::\d{2})?)', text)
    if dur_match:
        duration = dur_match.group(1)
        text = text.replace(duration, '|||DUR|||', 1)

    # Extract play count (number before danmaku)
    title = ''
    play_count = 0
    danmaku = 0
    date_str = ''
    is_charging = '充电专属' in text or '付费' in text
    is_new = '最新' in text

    # After removing duration marker, extract numbers
    # The pattern is usually: [badge] XXXX YY duration title date
    parts = text.replace('|||DUR|||', duration).split()
    clean_parts = [p for p in parts if p not in ('稍后再看', '最新', '充电专属', '')]

    # Find title - usually the longest part containing Chinese
    for i, p in enumerate(clean_parts):
        if re.search(r'[一-鿿]', p) and len(p) > 3:
            title = p
            # Try to find date nearby
            date_match = re.search(r'(\d{2}-\d{2})', text)
            if date_match:
                date_str = date_match.group(1)
            break

    # Extract numbers for play/danmaku
    numbers = re.findall(r'\b(\d+)\b', text)
    nums = [int(n) for n in numbers if len(n) > 1]

    # First large number is play, second is danmaku (usually 0-2 digits)
    for n in nums:
        if n > 100:  # play count
            if play_count == 0:
                play_count = n
        elif n <= 100 and danmaku == 0:  # danmaku
            danmaku = n

    return {
        'bvid': bvid,
        'title': title,
        'play': play_count,
        'danmaku': danmaku,
        'duration': duration,
        'date': date_str,
        'is_charging': is_charging,
        'is_new': is_new,
        'raw': text[:200],
    }


# ===== Main =====
print(f"采集 UP主 {MID} 的视频列表...")
print(f"输出目录: {OUTPUT}")

all_videos = []
index_file = OUTPUT / 'video_index.json'

# Load existing if resuming
if index_file.exists():
    with open(index_file, 'r', encoding='utf-8') as f:
        all_videos = json.load(f)
    print(f"从已有数据恢复: {len(all_videos)} 个视频")

# Check current session
run_ab('session list')

# Navigate to page 1 first to get total page count
print("\n获取总页数...")
run_ab(f'open "https://space.bilibili.com/{MID}/video"')

# Wait for load
time.sleep(2)

# Get page count from DOM
js_pages = """
(() => {
    const last = document.querySelector('.be-pager-item:last-child');
    if (last) return JSON.stringify({lastPage: parseInt(last.textContent.trim()) || 0});
    const allPages = document.querySelectorAll('.be-pager-item');
    if (allPages.length > 0) {
        const nums = Array.from(allPages).map(e => parseInt(e.textContent.trim())).filter(n => !isNaN(n));
        return JSON.stringify({lastPage: Math.max(...nums)});
    }
    return JSON.stringify({lastPage: 0});
})();
"""
pages_output = run_ab(f'eval "{js_pages}"')
try:
    pages_info = json.loads(json.loads(pages_output))
    total_pages = pages_info.get('lastPage', 65)
except:
    total_pages = 65

print(f"总页数: {total_pages}")

# Process pages
start_page = 1
if all_videos:
    # Estimate which page we left off
    start_page = min((len(all_videos) // 40) + 1, total_pages)

PAGES_TO_CHECK = min(30, total_pages)  # First 30 pages should cover 2025+

for page in range(start_page, PAGES_TO_CHECK + 1):
    page_url = f'https://space.bilibili.com/{MID}/video?tid=0&pn={page}&keyword=&order=pubdate'

    print(f"\n[P{page}/{PAGES_TO_CHECK}] 加载中...", end=" ", flush=True)
    run_ab(f'open "{page_url}"')
    time.sleep(2)

    result = extract_page_videos()
    count = result.get('count', 0)

    if count == 0:
        print("无视频, 可能已到底")
        break

    # Check dates - extract date patterns from the page
    raw_texts = [v.get('text', '') for v in result.get('videos', [])]
    dates_found = set()
    for t in raw_texts:
        for m in re.finditer(r'(\d{2}-\d{2})', t):
            dates_found.add(m.group(1))

    sorted_dates = sorted(dates_found)
    date_range = f"{sorted_dates[0]}~{sorted_dates[-1]}" if sorted_dates else "?"

    # Parse videos
    parsed = [parse_video(v) for v in result.get('videos', [])]

    # Check if we've gone past 2025
    has_2024 = any(d.startswith('12-') for d in dates_found) and page > 20

    all_videos.extend(parsed)
    print(f"{count}个视频 | 日期:{date_range} | 累计:{len(all_videos)}")

    # Save incrementally
    with open(index_file, 'w', encoding='utf-8') as f:
        json.dump(all_videos, f, ensure_ascii=False, indent=2)

    # If we've scrolled deep enough to pass 2025
    if page > 3 and has_2024:
        # Check if most dates are before 2025
        old_dates = [d for d in dates_found if d < '01-01']
        if len(old_dates) > len(dates_found) * 0.5:
            print("  已到达2024年内容, 停止")
            break

    # Small delay
    if page % 10 == 0:
        print("  中场休息3秒...")
        time.sleep(3)

print(f"\n====== 采集完成 ======")
print(f"总视频数: {len(all_videos)}")
print(f"文件: {index_file}")

# Clean up: remove duplicates by bvid
seen = set()
unique = []
for v in all_videos:
    if v['bvid'] not in seen:
        seen.add(v['bvid'])
        unique.append(v)

if len(unique) < len(all_videos):
    print(f"去重: {len(all_videos)} -> {len(unique)}")
    all_videos = unique
    with open(index_file, 'w', encoding='utf-8') as f:
        json.dump(all_videos, f, ensure_ascii=False, indent=2)

# Stats
dates_with_year = []
for v in all_videos:
    d = v.get('date', '')
    if d and d != '?':
        # Estimate year from context (mm-dd format)
        # For dates like '07-05', if we processed from newest (2026),
        # It's 2026 if month >= latest month seen going backwards
        dates_with_year.append(d)

print(f"日期范围: {dates_with_year[0] if dates_with_year else '?'} ~ {dates_with_year[-1] if dates_with_year else '?'}")

# Show samples
print("\n示例(前5):")
for v in all_videos[:5]:
    print(f"  [{v['bvid']}] {v.get('title','?')[:60]}")
    print(f"    播放:{v.get('play','?')} | 时长:{v.get('duration','?')} | 日期:{v.get('date','?')} | 付费:{v.get('is_charging',False)}")
