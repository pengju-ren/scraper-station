"""Parse Bilibili series page JSON files."""
import json, re
from pathlib import Path

pagedir = Path("moda_series/pages")
all_videos = []
seen = set()

for pf in sorted(pagedir.glob("page_*.json")):
    raw = pf.read_text(encoding='utf-8').strip()

    # Handle agent-browser double-JSON wrapping
    try:
        inner = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find('"')
        end = raw.rfind('}"')
        if start >= 0 and end > start:
            inner_str = raw[start+1:end+1]
            inner_str = inner_str.replace('\\"', '"')
            inner_str = inner_str.replace('\\\\', '\\')
            inner = inner_str
        else:
            print(f"{pf.name}: can't parse")
            continue

    try:
        data = json.loads(inner)
    except Exception as e:
        print(f"{pf.name}: inner parse failed - {e}")
        continue

    videos = data.get('videos', [])
    new = 0
    for v in videos:
        bvid = v['bvid']
        if bvid not in seen:
            seen.add(bvid)
            all_videos.append(v)
            new += 1

    dates = [v.get('date','') for v in videos if v.get('date')]
    dr = f"{dates[-1]}~{dates[0]}" if dates else '?'
    print(f"{pf.name}: {len(videos)}vids, +{new}new, {dr}")

# Show all with dates
print(f"\n=== 全部 {len(all_videos)} 个视频 ===\n")
v2026 = []
for v in all_videos:
    date = v.get('date', '')
    title = v.get('title', '')
    # Detect 2026 from date or title
    is_2026 = '2026' in date or '2026' in title
    # Also check: if date is "06-28" and it's from page 1 (newest), it's 2026
    if re.match(r'^\d{2}-\d{2}$', date):
        month = int(date[:2])
        if month <= 7:  # Jan-July of current year (2026)
            is_2026 = True

    year_tag = "★2026" if is_2026 else ""
    if is_2026:
        v2026.append(v)
    print(f"  {year_tag} [{v['bvid']}] {date:12s} | {v.get('duration','?'):8s} | {v.get('title','')[:60]}")

print(f"\n=== 2026年: {len(v2026)} 个视频 ===")
# Save
out = Path("moda_series/videos_2026.json")
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, 'w', encoding='utf-8') as f:
    json.dump(v2026, f, ensure_ascii=False, indent=2)
print(f"保存到 {out}")
