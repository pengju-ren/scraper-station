"""B站视频列表采集 — 通过浏览器点击翻页，逐步采集.

用法: python bilibili_collect_final.py [--start-page 1] [--max-pages 50]
"""
import subprocess, json, sys, time, re
from pathlib import Path
import argparse

OUTDIR = Path("bilibili_1363445034")
OUTDIR.mkdir(parents=True, exist_ok=True)
PAGEDIR = OUTDIR / "pages"
PAGEDIR.mkdir(exist_ok=True)

EXTRACT_JS = Path("scripts/extract_bilibili.js")
ALLFILE = OUTDIR / "all_videos_raw.json"
INDEX_FILE = OUTDIR / "video_index.json"

# agent-browser full path
AB = "agent-browser"


def run_ab(cmd: str, timeout=30) -> str:
    """Run agent-browser via bash."""
    result = subprocess.run(
        f"bash -c '{cmd}'",
        shell=True, capture_output=True, timeout=timeout,
        encoding='utf-8', errors='replace'
    )
    return (result.stdout or '').strip()


def run_ab_eval(js: str, timeout=30) -> str:
    """Run agent-browser eval, passing JS via temp file."""
    tmp = PAGEDIR / "_tmp_eval.js"
    tmp.write_text(js, encoding='utf-8')
    result = subprocess.run(
        f"bash -c \"agent-browser eval \\\"$(cat '{tmp}')\\\"\"",
        shell=True, capture_output=True, timeout=timeout,
        encoding='utf-8', errors='replace'
    )
    tmp.unlink(missing_ok=True)
    return (result.stdout or '').strip()


def extract_videos() -> list:
    """Extract videos from current browser page."""
    js = EXTRACT_JS.read_text(encoding='utf-8')
    raw = run_ab_eval(js)
    if not raw:
        return []

    try:
        inner = json.loads(raw)
        data = json.loads(inner)
        return data.get('videos', [])
    except json.JSONDecodeError:
        # Try alternate parsing
        start = raw.find('"')
        end = raw.rfind('}"')
        if start >= 0 and end > start:
            inner_str = raw[start+1:end+1]
            inner_str = inner_str.replace('\\"', '"').replace('\\\\', '\\')
            try:
                return json.loads(inner_str).get('videos', [])
            except:
                pass
        return []


def click_next_page() -> bool:
    """Click the 'next page' button. Returns True if successful."""
    js = """
    (() => {
        const all = document.querySelectorAll('button, .be-pager-item, [class*=page-item], li');
        for (const el of all) {
            const txt = el.textContent.trim();
            if (txt === '下一页' && !el.classList.contains('be-pager-disabled') && !el.disabled) {
                el.click();
                return 'clicked';
            }
        }
        // Check if next button is disabled
        for (const el of all) {
            if (el.textContent.trim() === '下一页' && (el.classList.contains('be-pager-disabled') || el.disabled)) {
                return 'disabled';
            }
        }
        return 'not_found';
    })();
    """
    result = run_ab_eval(js)
    return 'clicked' in result


def get_page_info() -> dict:
    """Get current page number from DOM."""
    js = """
    (() => {
        const active = document.querySelector('.be-pager-item.active, [class*=active][class*=page]');
        const page = active ? parseInt(active.textContent.trim()) : 0;
        const all = document.querySelectorAll('.be-pager-item');
        const nums = Array.from(all).map(e => parseInt(e.textContent.trim())).filter(n => !isNaN(n));
        return JSON.stringify({current: page, max: nums.length > 0 ? Math.max(...nums) : 0});
    })();
    """
    result = run_ab_eval(js)
    try:
        inner = json.loads(result)
        return json.loads(inner)
    except:
        return {'current': 0, 'max': 0}


# ===== Main =====
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start-page', type=int, default=1)
    parser.add_argument('--max-pages', type=int, default=50)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()

    print(f"B站视频采集 | 起始页:{args.start_page} | 最多:{args.max_pages}页")

    all_videos = []
    seen_bvids = set()

    # Resume from existing data
    if args.resume and INDEX_FILE.exists():
        with open(INDEX_FILE, 'r', encoding='utf-8') as f:
            existing = json.load(f)
            for v in existing:
                seen_bvids.add(v['bvid'])
            all_videos = existing
        print(f"从断点恢复: {len(all_videos)} 个视频")

    # Navigate to the space page first
    if args.start_page == 1:
        print("导航到UP主空间...")
        run_ab('agent-browser open "https://space.bilibili.com/1363445034/video"', timeout=20)
        time.sleep(3)

    # Check login
    login_js = 'JSON.stringify({loggedIn: !document.body.innerText.includes("登录后"), cards: document.querySelectorAll(".bili-video-card").length})'
    login_raw = run_ab_eval(login_js)
    try:
        login_info = json.loads(json.loads(login_raw))
        print(f"登录状态: {login_info.get('loggedIn')}, 卡片数: {login_info.get('cards')}")
    except:
        print(f"无法检查登录状态, 原始: {login_raw[:100]}")

    # Collect pages
    for page_num in range(1, args.max_pages + 1):
        print(f"\n[P{page_num}] ", end="", flush=True)

        # Extract current page
        videos = extract_videos()
        if not videos:
            print("无视频数据，跳过")
            # Try clicking next anyway
            if not click_next_page():
                print("  无法点击下一页，停止")
                break
            time.sleep(2)
            continue

        # Deduplicate and add
        new_count = 0
        for v in videos:
            bvid = v.get('bvid', '')
            if bvid and bvid not in seen_bvids:
                seen_bvids.add(bvid)
                all_videos.append(v)
                new_count += 1

        dates = [v.get('dateRelative', '') for v in videos if v.get('dateRelative')]
        dr = f"{dates[-1]}~{dates[0]}" if dates else "?"

        print(f"{len(videos)}个视频 +{new_count}新增 累计{len(all_videos)} 日期:{dr}")

        # Save checkpoint every 5 pages
        if page_num % 5 == 0:
            clean = [{
                'bvid': v.get('bvid', ''),
                'title': v.get('title', ''),
                'duration': v.get('duration', ''),
                'play': v.get('play', 0),
                'danmaku': v.get('danmaku', 0),
                'isCharging': v.get('isCharging', False),
                'dateRelative': v.get('dateRelative', ''),
            } for v in all_videos]
            with open(INDEX_FILE, 'w', encoding='utf-8') as f:
                json.dump(clean, f, ensure_ascii=False, indent=2)
            print(f"  [已保存 {len(all_videos)} 条]")

        # Click next page
        if not click_next_page():
            print("  到达最后一页，停止")
            break

        time.sleep(2.5)

    # Final save
    clean = [{
        'bvid': v.get('bvid', ''),
        'title': v.get('title', ''),
        'duration': v.get('duration', ''),
        'play': v.get('play', 0),
        'danmaku': v.get('danmaku', 0),
        'isCharging': v.get('isCharging', False),
        'dateRelative': v.get('dateRelative', ''),
    } for v in all_videos]

    with open(INDEX_FILE, 'w', encoding='utf-8') as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)

    # Stats
    print(f"\n===== 采集完成 =====")
    print(f"总视频数: {len(all_videos)}")
    print(f"文件: {INDEX_FILE} ({INDEX_FILE.stat().st_size // 1024} KB)")

    # Monthly distribution
    months = {}
    for v in all_videos:
        m = re.search(r'(\d{2}-\d{2})', v.get('dateRelative', ''))
        if m:
            month = m.group(1)[:2]
            months[month] = months.get(month, 0) + 1
    for m in sorted(months, reverse=True):
        print(f"  {m}月: {months[m]:4d} {'#' * (months[m] // 5 + 1)}")

    charging = sum(1 for v in all_videos if v.get('isCharging'))
    print(f"充电专属: {charging}/{len(all_videos)}")

    if all_videos:
        print(f"最新: [{all_videos[0]['bvid']}] {all_videos[0]['title'][:60]}")
        print(f"最旧: [{all_videos[-1]['bvid']}] {all_videos[-1]['title'][:60]}")


if __name__ == '__main__':
    main()
