#!/bin/bash
# B站视频列表采集 — 通过浏览器点击翻页
# set -e (disabled: don't stop on individual errors)

EXTRACT_JS="/e/work/scraper-station/scripts/extract_bilibili.js"
PAGEDIR="/e/work/scraper-station/bilibili_1363445034/pages"
mkdir -p "$PAGEDIR"

echo "导航到UP主空间..."
agent-browser open "https://space.bilibili.com/1363445034/video" 2>&1 | tail -1
sleep 3

# Check login
LOGIN=$(agent-browser eval 'JSON.stringify({login: !document.body.innerText.includes("登录后"), cards: document.querySelectorAll(".bili-video-card").length})' 2>&1)
echo "状态: $LOGIN"

CLICK_JS='
(() => {
    const all = document.querySelectorAll("button, .be-pager-item, [class*=page-item], li");
    for (const el of all) {
        const txt = el.textContent.trim();
        if (txt === "下一页" && !el.classList.contains("be-pager-disabled") && !el.disabled) {
            el.click();
            return "clicked";
        }
    }
    for (const el of all) {
        if (el.textContent.trim() === "下一页" && (el.classList.contains("be-pager-disabled") || el.disabled)) {
            return "disabled";
        }
    }
    return "not_found";
})();
'

for page in $(seq 1 50); do
    OUTFILE="$PAGEDIR/page_$(printf '%02d' $page).json"
    
    # Skip if already has valid data (>100 bytes)
    if [ -f "$OUTFILE" ] && [ $(wc -c < "$OUTFILE") -gt 1000 ]; then
        echo "P$page: 已有数据 (跳过)"
        # Still need to click next
        NEXT=$(agent-browser eval "$CLICK_JS" 2>&1)
        if echo "$NEXT" | grep -q "disabled"; then
            echo "  到达最后一页"
            break
        fi
        sleep 2
        continue
    fi
    
    echo -n "P$page: "
    
    # Extract
    RAW=$(agent-browser eval "$(cat "$EXTRACT_JS")" 2>&1)
    echo "$RAW" > "$OUTFILE"
    
    SIZE=$(wc -c < "$OUTFILE")
    echo -n "saved ${SIZE}B "
    
    # Show first title using python (will parse the double-JSON)
    python -c "
import json
with open('$OUTFILE', 'r') as f:
    raw = f.read().strip()
try:
    inner = json.loads(raw)
    data = json.loads(inner)
    vs = data.get('videos', [])
    if vs:
        print(f'[{len(vs)}vids] {vs[0].get(\"title\",\"?\")[:50]}... {vs[-1].get(\"dateRelative\",\"?\")}')
    else:
        print('empty')
except Exception as e:
    print(f'err:{e}')
" 2>&1
    
    # Click next
    NEXT=$(agent-browser eval "$CLICK_JS" 2>&1)
    if echo "$NEXT" | grep -q "disabled"; then
        echo "  到达最后一页!"
        break
    fi
    
    sleep 2.5
done

echo ""
echo "===== 采集完成 ====="
ls -la "$PAGEDIR/"page_*.json 2>/dev/null | wc -l
echo "个页面文件"
