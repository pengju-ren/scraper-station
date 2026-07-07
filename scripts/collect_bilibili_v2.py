"""B站视频列表采集 v2 — agent-browser + 稳健JSON解析."""
import subprocess, json, sys, time, re
from pathlib import Path

MID = sys.argv[1] if len(sys.argv) > 1 else "1363445034"
OUTDIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(f"bilibili_{MID}")
OUTDIR.mkdir(parents=True, exist_ok=True)

EXTRACT_JS = Path(__file__).parent / "extract_bilibili.js"
ALLFILE = OUTDIR / "all_videos_raw.json"


def run_ab(cmd: str) -> str:
    """Run agent-browser command, return stdout."""
    r = subprocess.run(
        f'agent-browser {cmd}',
        shell=True, capture_output=True, timeout=30,
        encoding='utf-8', errors='replace'
    )
    return (r.stdout or '').strip()


def extract_page() -> list:
    """Extract videos from current page. Returns list of dicts."""
    js = EXTRACT_JS.read_text(encoding='utf-8')
    raw = run_ab(f'eval "{js}"')

    # agent-browser wraps output as a JSON string:  "escaped inner JSON"
    # Strategy: find the first '"' and last '"', extract inner, unescape
    if not raw:
        return []

    # The output is a JSON-encoded string. Just json.loads it.
    try:
        inner = json.loads(raw)
    except json.JSONDecodeError:
        # Fallback: try to extract the first complete JSON object
        # Find the outermost quotes
        start = raw.find('"')
        if start < 0:
            return []
        # Find matching end quote (rough - find last quote preceded by }
        end = raw.rfind('}"')
        if end < 0:
            end = raw.rfind('"')
        if end <= start:
            return []
        inner = raw[start+1:end+1]  # include the closing }
        # Undo JSON string escaping: \" -> "
        inner = inner.replace('\\"', '"').replace('\\\\', '\\')

    try:
        data = json.loads(inner)
    except json.JSONDecodeError as e:
        # Last resort: try parsing with ast
        print(f"  JSON error at {e.pos}: {e}")
        return []

    return data.get('videos', [])


def load_all() -> list:
    if ALLFILE.exists():
        with open(ALLFILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def save_all(videos: list):
    with open(ALLFILE, 'w', encoding='utf-8') as f:
        json.dump(videos, f, ensure_ascii=False, indent=2)


# ===== Main =====
print(f"B站采集 v2 | UID={MID} | 输出={OUTDIR}")

all_videos = load_all()
seen_bvids = {v['bvid'] for v in all_videos}
print(f"已有: {len(all_videos)} 个视频")

# Get total pages first
run_ab(f'open "https://space.bilibili.com/{MID}/video"')
time.sleep(2)

pages_js = '(() => { const items = document.querySelectorAll(".be-pager-item"); const nums = Array.from(items).map(e => parseInt(e.textContent)).filter(n => !isNaN(n)); return JSON.stringify({max: Math.max(...nums, 0)}); })();'
pages_raw = run_ab(f'eval "{pages_js}"')
try:
    total_pages = json.loads(json.loads(pages_raw)).get('max', 65)
except:
    total_pages = 65

print(f"总页数: {total_pages}")

# Collect pages
START_PAGE = 1
MAX_PAGES = min(50, total_pages)

for page in range(START_PAGE, MAX_PAGES + 1):
    print(f"\n[P{page}/{MAX_PAGES}] ", end="", flush=True)

    # Navigate
    url = f'https://space.bilibili.com/{MID}/video?tid=0&pn={page}&keyword=&order=pubdate'
    run_ab(f'open "{url}"')
    time.sleep(2.5)

    # Extract
    videos = extract_page()

    if not videos:
        print("无视频数据")
        continue

    # Deduplicate
    new_count = 0
    for v in videos:
        if v['bvid'] not in seen_bvids:
            seen_bvids.add(v['bvid'])
            all_videos.append(v)
            new_count += 1

    # Get date range
    dates = [v.get('dateRelative', '') for v in videos if v.get('dateRelative')]
    date_str = f"{dates[-1]}~{dates[0]}" if dates else "?"

    print(f"{len(videos)}个 新增{new_count}个 累计{len(all_videos)}个 日期:{date_str}")

    # Save every 5 pages
    if page % 5 == 0:
        save_all(all_videos)
        print(f"  已保存 {len(all_videos)} 个视频")

    # Check if reached 2024 content
    if dates and len(dates) > 5:
        old_dates = [d for d in dates if d.startswith('12-')]
        if len(old_dates) > len(dates) * 0.3 and page > 15:
            print("  检测到年末数据，可能已到2024年")
            # Continue a few more pages to be sure

    time.sleep(1)

# Final save
save_all(all_videos)

# Stats
print(f"\n===== 采集完成 =====")
print(f"总视频数(含去重): {len(all_videos)}")

# Show date distribution
date_pattern = re.compile(r'(\d{2}-\d{2})')
months = {}
for v in all_videos:
    dr = v.get('dateRelative', '')
    m = date_pattern.search(dr)
    if m:
        month = m.group(1)[:2]
        months[month] = months.get(month, 0) + 1

print("月度分布(推测):")
for m in sorted(months.keys(), reverse=True):
    print(f"  {m}月: ~{months[m]}个")

charging = sum(1 for v in all_videos if v.get('isCharging'))
print(f"充电专属: {charging}/{len(all_videos)}")

# Save clean version
clean = []
for v in all_videos:
    clean.append({
        'bvid': v.get('bvid', ''),
        'title': v.get('title', ''),
        'duration': v.get('duration', ''),
        'play': v.get('play', 0),
        'danmaku': v.get('danmaku', 0),
        'isCharging': v.get('isCharging', False),
        'dateRelative': v.get('dateRelative', ''),
    })

clean_file = OUTDIR / 'video_index.json'
with open(clean_file, 'w', encoding='utf-8') as f:
    json.dump(clean, f, ensure_ascii=False, indent=2)
print(f"\n清洁版索引: {clean_file}")
print(f"前5个:")
for v in clean[:5]:
    print(f"  [{v['bvid']}] {v['title'][:70]}")
    print(f"    {v['play']}播放 | {v['duration']} | 付费:{v['isCharging']} | {v['dateRelative']}")
