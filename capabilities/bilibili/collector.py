"""B站视频列表采集器 — 通过 agent-browser 驱动 Chrome，翻页提取视频元数据.

核心流程:
  1. 打开 UP主空间页 (需登录 Cookie)
  2. 通过 DOM 提取当前页视频卡片 (.bili-video-card)
  3. 点击 "下一页" 翻页
  4. 循环直到目标年份范围覆盖完毕
  5. 保存去重后的 video_index.json

依赖:
  - agent-browser (npm global): 浏览器自动化 CLI
  - 有效的 B站 SESSDATA Cookie

Usage:
  from capabilities.bilibili import BilibiliCollector

  collector = BilibiliCollector(mid='1363445034', cookie='xxx')
  collector.set_output_dir('output/')
  videos = collector.collect_video_index(years=[2025, 2026], max_pages=50)
  collector.save()
"""

import json
import re
import subprocess
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

TZ_BJ = timezone(timedelta(hours=8))

# ---- Extraction JS ----
EXTRACT_JS = r"""
(() => {
    const videos = [];
    const cards = document.querySelectorAll('.bili-video-card');
    cards.forEach(card => {
        const wrap = card.querySelector('.bili-video-card__wrap');
        if (!wrap) return;
        const text = wrap.textContent.replace(/[\uD800-\uDFFF]/g, '').trim();
        const link = card.querySelector('a[href*="/video/BV"]');
        const href = link ? link.getAttribute('href') : '';
        const bvMatch = href.match(/\/video\/(BV[a-zA-Z0-9]+)/);
        const bvid = bvMatch ? bvMatch[1] : '';
        if (!bvid) return;

        let remaining = text;
        const isNew = remaining.includes('最新');
        const isCharging = remaining.includes('充电专属');
        remaining = remaining.replace('最新', '').replace('充电专属', '').replace('稍后再看', '|||').trim();
        const parts = remaining.split('|||');
        const metaPart = parts[0] || '';
        const infoPart = parts[1] || '';

        let duration = '', play = 0, danmaku = 0;
        const durMatch = metaPart.match(/(\d{1,2}:\d{2}(?::\d{2})?)/);
        if (durMatch) {
            duration = durMatch[1];
            const nums = metaPart.substring(0, metaPart.indexOf(duration)).trim().split(/\s+/).filter(n => /^\d+$/.test(n)).map(Number);
            if (nums.length >= 2) { play = nums[nums.length-2]; danmaku = nums[nums.length-1]; }
            else if (nums.length === 1) play = nums[0];
        }
        let title = infoPart.replace(/\d+小时前(\s*编辑)?$/, '').replace(/\d+分钟前$/, '').replace(/\d+天前$/, '').replace(/\d{2}-\d{2}$/, '').trim();
        let dateStr = '';
        const dm = infoPart.match(/(\d{2}-\d{2})/);
        if (dm) dateStr = dm[1];
        else {
            const rm = infoPart.match(/(\d+小时前|\d+分钟前|\d+天前)/);
            if (rm) dateStr = rm[1];
        }
        videos.push({bvid, title, duration, play, danmaku, isNew, isCharging, dateRelative: dateStr});
    });
    return JSON.stringify({count: videos.length, videos: videos});
})();
"""

CLICK_NEXT_JS = r"""
(() => {
    const all = document.querySelectorAll('button, .be-pager-item, [class*=page-item], li');
    for (const el of all) {
        const txt = el.textContent.trim();
        if (txt === '下一页' && !el.classList.contains('be-pager-disabled') && !el.disabled) {
            el.click(); return 'clicked';
        }
    }
    for (const el of all) {
        if (el.textContent.trim() === '下一页' && (el.classList.contains('be-pager-disabled') || el.disabled)) {
            return 'disabled';
        }
    }
    return 'not_found';
})();
"""

CHECK_LOGIN_JS = r"""
JSON.stringify({
    login: !document.body.innerText.includes('登录后'),
    cards: document.querySelectorAll('.bili-video-card').length,
    title: document.title
});
"""


class BilibiliCollector:
    """B站UP主视频列表采集器.

    Parameters:
      mid: UP主 UID
      cookie: B站 SESSDATA cookie 值
      output_dir: 输出目录
    """

    def __init__(self, mid: str, cookie: Optional[str] = None, output_dir: Optional[str] = None):
        self.mid = mid
        self.cookie = cookie
        self.output_dir = Path(output_dir) if output_dir else Path(f'bilibili_{mid}')
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self._videos = []
        self._seen_bvids = set()
        self._ab = 'agent-browser'

        # Setup cookie on init
        if cookie:
            self._setup_cookie()

    # ---- Public API ----

    def collect_video_index(self, years: list = None, max_pages: int = 50,
                            resume: bool = True) -> list:
        """采集视频索引.

        Args:
          years: 目标年份列表, 如 [2025, 2026]
          max_pages: 最大翻页数
          resume: 是否从已有数据断点续传

        Returns:
          去重后的视频列表
        """
        if years is None:
            years = [2025, 2026]

        if resume:
            self._load_existing()

        print(f"B站采集: UID={self.mid}, 年份={years}, 最大{max_pages}页")
        print(f"已缓存: {len(self._videos)} 条")

        # Navigate to space page
        self._navigate(f'https://space.bilibili.com/{self.mid}/video')
        time.sleep(3)

        # Verify login
        if not self._check_login():
            print("WARNING: 未检测到登录状态，可能无法获取视频")

        # Collect pages
        for page_num in range(1, max_pages + 1):
            print(f"\n[P{page_num}] ", end='', flush=True)

            videos = self._extract_current_page()
            if not videos:
                print("无视频数据")
                if not self._click_next():
                    break
                time.sleep(2)
                continue

            new_count = self._merge_videos(videos)

            dates = [v.get('dateRelative', '') for v in videos if v.get('dateRelative')]
            dr = f"{dates[-1]}~{dates[0]}" if dates else '?'

            print(f"{len(videos)}个 +{new_count}new {len(self._videos)}total {dr}")

            # Checkpoint
            if page_num % 5 == 0:
                self.save()

            # Check if we've gone past target years
            if self._past_target_years(years, dates):
                print(f"  已超出目标年份范围")
                break

            if not self._click_next():
                print("  到达最后一页")
                break

            time.sleep(2.5)

        self.save()
        print(f"\n采集完成: {len(self._videos)} 个视频")
        return self._videos

    def check_subtitles(self) -> dict:
        """检查所有视频的字幕可用性.

        Returns:
          {bvid: {'has_subtitle': bool, 'languages': [...], 'ai_generated': bool}}
        """
        # Navigate to bilibili first to ensure cookies are active
        self._navigate('https://www.bilibili.com')
        time.sleep(1)

        sub_file = self.output_dir / 'subtitle_status.json'
        existing = {}
        if sub_file.exists():
            with open(sub_file, 'r', encoding='utf-8') as f:
                existing = json.load(f)

        to_check = [v['bvid'] for v in self._videos if v['bvid'] not in existing]
        if not to_check:
            print(f"所有 {len(existing)} 个视频已检查过字幕")
            return existing

        print(f"字幕检查: {len(existing)} 已查, {len(to_check)} 待查")

        for i, bvid in enumerate(to_check):
            sub_info = self._get_subtitle_info(bvid)
            existing[bvid] = sub_info

            if (i + 1) % 50 == 0:
                with open(sub_file, 'w', encoding='utf-8') as f:
                    json.dump(existing, f, ensure_ascii=False, indent=2)
                sc = sum(1 for v in existing.values() if v.get('has_subtitle'))
                print(f"  [{i+1}/{len(to_check)}] 有字幕: {sc}")
            time.sleep(0.2)

        with open(sub_file, 'w', encoding='utf-8') as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        sc = sum(1 for v in existing.values() if v.get('has_subtitle'))
        print(f"字幕覆盖率: {sc}/{len(existing)} ({100*sc/max(1,len(existing)):.1f}%)")
        return existing

    def save(self, filepath: str = None):
        """保存视频索引到 JSON 文件."""
        fp = Path(filepath) if filepath else (self.output_dir / 'video_index.json')
        clean = [{
            'bvid': v.get('bvid', ''),
            'title': v.get('title', ''),
            'duration': v.get('duration', ''),
            'play': v.get('play', 0),
            'danmaku': v.get('danmaku', 0),
            'isCharging': v.get('isCharging', False),
            'dateRelative': v.get('dateRelative', ''),
        } for v in self._videos]
        with open(fp, 'w', encoding='utf-8') as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)

    def stats(self) -> dict:
        """返回统计信息."""
        videos = self._videos
        if not videos:
            return {'total': 0}

        months = {}
        for v in videos:
            m = re.search(r'(\d{2}-\d{2})', v.get('dateRelative', ''))
            if m:
                month = m.group(1)[:2]
                months[month] = months.get(month, 0) + 1

        return {
            'total': len(videos),
            'charging': sum(1 for v in videos if v.get('isCharging')),
            'total_plays': sum(v.get('play', 0) for v in videos),
            'first_date': videos[0].get('dateRelative', '?') if videos else '?',
            'last_date': videos[-1].get('dateRelative', '?') if videos else '?',
            'monthly': months,
        }

    # ---- Internal Methods ----

    def _setup_cookie(self):
        """通过 JS 在浏览器中设置 SESSDATA cookie."""
        js = f"""
        document.cookie = 'SESSDATA={self.cookie}; domain=.bilibili.com; path=/; max-age=31536000';
        'done';
        """
        self._run_ab_eval(js)
        # Navigate to activate
        self._navigate('https://www.bilibili.com')
        time.sleep(1)

    def _check_login(self) -> bool:
        result = self._run_ab_eval(CHECK_LOGIN_JS)
        try:
            info = json.loads(json.loads(result))
            print(f"登录: {info.get('login')}, 卡片: {info.get('cards')}")
            return info.get('login', False)
        except Exception:
            return False

    def _extract_current_page(self) -> list:
        """从当前浏览器页面提取视频列表."""
        raw = self._run_ab_eval(EXTRACT_JS)
        if not raw:
            return []

        try:
            inner = json.loads(raw)
            return json.loads(inner).get('videos', [])
        except (json.JSONDecodeError, TypeError):
            return []

    def _click_next(self) -> bool:
        """点击下一页按钮."""
        result = self._run_ab_eval(CLICK_NEXT_JS)
        return 'clicked' in result

    def _navigate(self, url: str):
        """导航到指定 URL."""
        subprocess.run(
            f'{self._ab} open "{url}"',
            shell=True, capture_output=True, timeout=20,
            encoding='utf-8', errors='replace'
        )

    def _run_ab_eval(self, js: str) -> str:
        """通过 agent-browser eval 执行 JS.

        关键: JS 通过临时文件传递，避免 shell 转义问题.
        """
        tmp = self.output_dir / '_tmp_eval.js'
        tmp.write_text(js, encoding='utf-8')

        result = subprocess.run(
            f'bash -c "{self._ab} eval \\"$(cat \'{tmp}\')\\""',
            shell=True, capture_output=True, timeout=25,
            encoding='utf-8', errors='replace'
        )
        tmp.unlink(missing_ok=True)
        return (result.stdout or '').strip()

    def _merge_videos(self, videos: list) -> int:
        """合并去重，返回新增数量."""
        new = 0
        for v in videos:
            bvid = v.get('bvid', '')
            if bvid and bvid not in self._seen_bvids:
                self._seen_bvids.add(bvid)
                self._videos.append(v)
                new += 1
        return new

    def _load_existing(self):
        """加载已有索引."""
        idx = self.output_dir / 'video_index.json'
        if idx.exists():
            with open(idx, 'r', encoding='utf-8') as f:
                existing = json.load(f)
                for v in existing:
                    self._seen_bvids.add(v['bvid'])
                self._videos = existing

    def _past_target_years(self, years: list, dates: list) -> bool:
        """检查是否已超出目标年份范围."""
        if not dates or not years:
            return False
        # dates like ['25-12', '25-12'] indicate Dec 2025
        for d in dates:
            if re.match(r'\d{2}-\d{2}', d):
                year_prefix = int(d[:2])
                # '25' means 2025, younger than 25 means earlier
                if year_prefix < min(years) % 100:
                    return True
        return False

    def _get_subtitle_info(self, bvid: str) -> dict:
        """获取单个视频的字幕信息."""
        self._navigate(f'https://www.bilibili.com/video/{bvid}')
        time.sleep(1)
        js = """
        (async () => {
            try {
                const resp = await fetch('https://api.bilibili.com/x/player/v2?bvid=' + location.href.match(/BV[a-zA-Z0-9]+/)[0], {credentials: 'include'});
                const data = await resp.json();
                if (data.code === 0) {
                    const subs = data.data.subtitle.subtitles || [];
                    return JSON.stringify({
                        has_subtitle: subs.length > 0,
                        languages: subs.map(s => s.lan_doc),
                        ai_generated: subs.some(s => s.ai_status === 1),
                    });
                }
                return JSON.stringify({has_subtitle: false, error: data.code});
            } catch(e) {
                return JSON.stringify({has_subtitle: false, error: 'exception'});
            }
        })();
        """
        result = self._run_ab_eval(js)
        try:
            inner = json.loads(result)
            return json.loads(inner)
        except Exception:
            return {'has_subtitle': False, 'error': 'parse_failed'}


# ---- CLI Entry ----
def main():
    import argparse
    parser = argparse.ArgumentParser(description='B站视频采集器')
    parser.add_argument('mid', help='UP主UID')
    parser.add_argument('--cookie', help='SESSDATA cookie')
    parser.add_argument('--years', default='2025,2026', help='目标年份')
    parser.add_argument('--max-pages', type=int, default=50)
    parser.add_argument('--output', help='输出目录')
    parser.add_argument('--check-subtitles', action='store_true', help='检查字幕')
    parser.add_argument('--resume', action='store_true', help='断点续传')
    args = parser.parse_args()

    years = [int(y.strip()) for y in args.years.split(',')]
    collector = BilibiliCollector(
        mid=args.mid,
        cookie=args.cookie,
        output_dir=args.output
    )

    videos = collector.collect_video_index(
        years=years,
        max_pages=args.max_pages,
        resume=args.resume
    )

    if args.check_subtitles:
        collector.check_subtitles()

    stats = collector.stats()
    print(f"\n统计: {json.dumps(stats, ensure_ascii=False, indent=2)}")


if __name__ == '__main__':
    main()
