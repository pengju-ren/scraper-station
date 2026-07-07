#!/usr/bin/env bash
set -e

OUTDIR="/e/work/scraper-station/bilibili_1363445034"
EXTRACT_JS="/e/work/scraper-station/scripts/extract_bilibili.js"
ALLFILE="$OUTDIR/all_videos_raw.json"
PAGEDIR="$OUTDIR/pages"
mkdir -p "$OUTDIR" "$PAGEDIR"

echo "[]" > "$ALLFILE"

for page in $(seq 1 5); do
    echo -n "P$page: "
    
    # Navigate
    agent-browser open "https://space.bilibili.com/1363445034/video?tid=0&pn=$page&keyword=&order=pubdate" 2>&1 | tail -1
    
    sleep 2.5
    
    # Extract
    RAW=$(agent-browser eval "$(cat "$EXTRACT_JS")" 2>&1)
    
    # Save raw page
    echo "$RAW" > "$PAGEDIR/page_${page}.json"
    
    # The agent-browser output is a JSON string inside JSON string
    # Use python to parse and merge
    python -c "
import json, sys
with open('$PAGEDIR/page_${page}.json', 'r') as f:
    raw = f.read().strip()
try:
    inner = json.loads(raw)
    data = json.loads(inner)
    videos = data.get('videos', [])
except:
    videos = []

# Merge
with open('$ALLFILE', 'r') as f:
    all_v = json.load(f)
all_v.extend(videos)
with open('$ALLFILE', 'w') as f:
    json.dump(all_v, f, ensure_ascii=False)

# Show progress
dates = [v.get('dateRelative','') for v in videos if v.get('dateRelative')]
dr = f'{dates[-1]}~{dates[0]}' if dates else '?'
print(f'{len(videos)}vids | 累计:{len(all_v)} | {dr}')
"
    sleep 2
done

echo ""
echo "===== 完成 ====="
python -c "
import json
with open('$ALLFILE', 'r') as f:
    data = json.load(f)
print(f'总视频: {len(data)}')
if data:
    print(f'首: [{data[0].get(\"bvid\")}] {data[0].get(\"title\",\"?\")[:60]}')
    print(f'尾: [{data[-1].get(\"bvid\")}] {data[-1].get(\"title\",\"?\")[:60]}')
"
