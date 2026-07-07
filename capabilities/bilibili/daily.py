"""B站每日视频处理管线.

流程:
  ① 增量检测 — 对比昨天索引，找新视频
  ② 视频下载 — yt-dlp
  ③ ASR 转写 — SenseVoice (或 Whisper fallback)
  ④ 关键帧截取 — ffmpeg，按 segment 时间戳
  ⑤ Vision 看图 — GLM-4V-Plus
  ⑥ 策略合成 — Qwen3-Max

Usage:
  from capabilities.bilibili.daily import DailyPipeline

  pipe = DailyPipeline(
      mid='1363445034',
      cookie='SESSDATA=...',
      zhipuai_key='...',
      qwen_key='...',
  )
  # 处理今天的新视频
  notes = pipe.run_daily(limit=2)

  # 或处理指定视频
  note = pipe.process_video('BV1aNTy6AEiJ')
"""

import json
import os
import re
import subprocess
import time
import base64
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional

TZ_BJ = timezone(timedelta(hours=8))


# ---- Data Classes ----

@dataclass
class TranscriptSegment:
    """ASR 转写片段."""
    start: float       # 开始时间 (秒)
    end: float         # 结束时间 (秒)
    text: str          # 转写文本


@dataclass
class FrameAnalysis:
    """单帧视觉分析结果."""
    timestamp: float   # 对应时间点 (秒)
    transcript: str    # 对应的语音文本
    frame_path: str    # 截图路径
    chart_type: str    # 图表类型 (日线/周线/分时/...)
    symbol: str        # 讨论的品种
    pattern: str       # 技术形态
    indicators: str    # 指标状态
    up_opinion: str    # UP主观点的视觉证据
    consistency: str   # 语音与画面是否一致


@dataclass
class VideoResult:
    """单个视频的完整处理结果."""
    bvid: str
    title: str
    date: str
    duration: int
    output_dir: Path

    transcript: list = field(default_factory=list)    # list[TranscriptSegment]
    frames: list = field(default_factory=list)        # list[FrameAnalysis]
    note: str = ''
    errors: list = field(default_factory=list)


# ---- Pipeline ----

class DailyPipeline:
    """B站每日视频处理管线.

    每个视频经过: 下载 → ASR → 截帧 → Vision → 合成
    """

    def __init__(
        self,
        mid: str,
        cookie: str,
        zhipuai_key: str = '',
        qwen_key: str = '',
        deepseek_key: str = '',
        output_dir: str = None,
    ):
        self.mid = mid
        self.cookie = cookie

        # API keys
        self.zhipuai_key = zhipuai_key or os.environ.get('ZHIPUAI_API_KEY', '')
        self.qwen_key = qwen_key or os.environ.get('DASHSCOPE_API_KEY', '')
        self.deepseek_key = deepseek_key or os.environ.get('DEEPSEEK_API_KEY', '')

        # Output
        self.output_dir = Path(output_dir or f'bilibili_{mid}_daily')
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # State
        self._index_file = self.output_dir / 'video_index.json'
        self._processed_file = self.output_dir / 'processed.json'
        self._videos = []
        self._processed = {}  # bvid → date_processed

        self._load_state()
        self._init_clients()

    # ---- Public API ----

    def run_daily(self, limit: int = 2) -> list[VideoResult]:
        """运行每日管线: 检测新视频 → 逐一处理.

        Args:
          limit: 最多处理几个视频

        Returns:
          处理结果列表 (空列表表示没有新视频)
        """
        today = datetime.now(TZ_BJ).strftime('%Y-%m-%d')
        print(f"\n{'='*60}")
        print(f"  B站每日管线 — {today}")
        print(f"  UP主: UID={self.mid}")
        print(f"{'='*60}\n")

        # ① 增量检测
        new_videos = self._detect_new(limit=limit)
        if not new_videos:
            print("✅ 没有新视频，今天休息～")
            return []

        print(f"\n发现 {len(new_videos)} 个新视频")
        for v in new_videos:
            print(f"  [{v['bvid']}] {v['title'][:60]}  ({v.get('dateRelative', '?')})")

        # ②-⑥ 逐视频处理
        results = []
        for v in new_videos:
            print(f"\n{'─'*60}")
            print(f"处理: [{v['bvid']}] {v['title'][:50]}")
            print(f"{'─'*60}")

            result = self.process_video(v)
            results.append(result)

            if result.errors:
                for e in result.errors:
                    print(f"  ⚠ {e}")
            if result.note:
                print(f"  ✅ 笔记生成完成 ({len(result.note)} 字)")

            # Wait between videos
            if len(results) < len(new_videos):
                time.sleep(2)

        # 保存处理状态
        self._save_state()

        print(f"\n{'='*60}")
        print(f"  今日完成: {len(results)} 个视频")
        print(f"{'='*60}")

        return results

    def process_video(self, video_info: dict) -> VideoResult:
        """处理单个视频的完整管线.

        Args:
          video_info: {'bvid': '...', 'title': '...', ...}  来自 video_index

        Returns:
          VideoResult
        """
        bvid = video_info['bvid']
        title = video_info.get('title', '')
        date = video_info.get('dateRelative', '')

        # 创建视频专属目录
        vdir = self.output_dir / bvid
        vdir.mkdir(exist_ok=True)

        result = VideoResult(
            bvid=bvid,
            title=title,
            date=date,
            duration=0,
            output_dir=vdir,
        )

        try:
            # ② 下载视频
            video_path = self._download_video(bvid, vdir)
            if not video_path:
                result.errors.append('视频下载失败')
                return result

            # 提取音频
            audio_path = self._extract_audio(video_path, vdir)
            if not audio_path:
                # Fallback: use video file directly for ASR
                audio_path = video_path

            # ③ ASR 转写
            result.transcript = self._transcribe(audio_path, vdir)
            if not result.transcript:
                result.errors.append('ASR转写失败')
                return result

            print(f"  语音: {len(result.transcript)} 个片段, "
                  f"{sum(len(s.text) for s in result.transcript)} 字")

            # ④ 关键帧截取
            result.frames = self._capture_frames(video_path, result.transcript, vdir)
            print(f"  截帧: {len(result.frames)} 帧")

            # ⑤ Vision 看图
            result.frames = self._vision_analyze(result.frames)
            print(f"  视觉: {sum(1 for f in result.frames if f.pattern)} 帧有有效分析")

            # ⑥ 合成笔记
            result.note = self._synthesize(result)
            if result.note:
                note_file = vdir / 'note.md'
                note_file.write_text(result.note, encoding='utf-8')
                print(f"  笔记: {note_file}")

        except Exception as e:
            result.errors.append(f'{type(e).__name__}: {e}')

        # 标记已处理
        self._processed[bvid] = datetime.now(TZ_BJ).isoformat()
        return result

    # ---- ① 增量检测 ----

    def _detect_new(self, limit: int = 2) -> list:
        """检测新视频: 获取首页视频列表, 过滤已处理的.

        策略: B站空间页按 pubdate 降序排列, 首页就是最新的.
              对比 self._processed, 取前 limit 个未处理的.
        """
        from .collector import BilibiliCollector

        collector = BilibiliCollector(
            mid=self.mid,
            cookie=self.cookie,
            output_dir=str(self.output_dir),
        )

        # 只采集第一页 (最新40个)
        collector._navigate(f'https://space.bilibili.com/{self.mid}/video')
        time.sleep(3)

        videos = collector._extract_current_page()
        if not videos:
            print("  ⚠ 无法获取视频列表")
            return []

        # 过滤已处理
        new_videos = []
        for v in videos:
            bvid = v.get('bvid', '')
            if bvid and bvid not in self._processed:
                new_videos.append(v)
                if len(new_videos) >= limit:
                    break

        # 更新视频索引
        self._videos = videos
        collector.save(str(self._index_file))

        return new_videos

    # ---- ② 视频下载 ----

    def _download_video(self, bvid: str, vdir: Path) -> Optional[Path]:
        """下载高清视频文件."""
        output = vdir / 'video.mp4'
        if output.exists() and output.stat().st_size > 1000000:
            print(f"  视频已存在: {output}")
            return output

        url = f'https://www.bilibili.com/video/{bvid}'

        # Write Netscape cookie file
        cookie_file = vdir / '_cookies.txt'
        cookie_file.write_text(
            f'# Netscape HTTP Cookie File\n'
            f'.bilibili.com\tTRUE\t/\tFALSE\t1798775032\tSESSDATA\t{self.cookie}\n'
        )

        cmd = [
            'yt-dlp',
            '-f', 'bestvideo[height<=1080]+bestaudio/best[height<=1080]',
            '-o', str(output),
            '--cookies', str(cookie_file),
            '--no-playlist', '--no-progress',
            '--merge-output-format', 'mp4',
            url,
        ]

        print(f"  下载中...")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if r.returncode != 0:
                # Try audio-only fallback
                stderr = r.stderr[-300:] if r.stderr else ''
                print(f"  yt-dlp警告: {stderr}")
                # Try best quality overall
                cmd[1] = 'best'
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

            cookie_file.unlink(missing_ok=True)
            return output if output.exists() and output.stat().st_size > 0 else None
        except subprocess.TimeoutExpired:
            print(f"  下载超时")
            return None
        except Exception as e:
            print(f"  下载异常: {e}")
            return None

    # ---- 音频提取 ----

    def _extract_audio(self, video_path: Path, vdir: Path) -> Optional[Path]:
        """从视频中提取音频 (m4a/mp3)."""
        output = vdir / 'audio.m4a'
        if output.exists() and output.stat().st_size > 10000:
            print(f"  音频已存在: {output}")
            return output

        cmd = [
            'ffmpeg', '-y',
            '-i', str(video_path),
            '-vn',              # no video
            '-acodec', 'aac',   # AAC encoding
            '-b:a', '64k',      # 64kbps (Paraformer base64 limit: 20MB)
            '-ac', '1',         # mono
            str(output),
        ]
        r = subprocess.run(cmd, capture_output=True, timeout=60)
        return output if output.exists() and output.stat().st_size > 10000 else None

    # ---- ③ ASR 转写 ----

    def _transcribe(self, audio_path: Path, vdir: Path) -> list[TranscriptSegment]:
        """语音转文字 — DashScope Paraformer (主力) → 本地 Whisper (fallback)."""
        transcript_file = vdir / 'transcript.json'

        if transcript_file.exists():
            with open(transcript_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return [TranscriptSegment(**s) for s in data]

        # Try DashScope Paraformer first (best Chinese ASR)
        if self.qwen_key:
            try:
                segments = self._paraformer_transcribe(audio_path)
                if segments:
                    self._save_transcript(segments, transcript_file)
                    return segments
            except Exception as e:
                print(f"  Paraformer 失败: {e}")

        # Fallback to local Whisper
        try:
            segments = self._whisper_transcribe(audio_path)
            if segments:
                self._save_transcript(segments, transcript_file)
                return segments
        except Exception as e:
            print(f"  Whisper 失败: {e}")

        return []

    def _paraformer_transcribe(self, audio_path: Path) -> list[TranscriptSegment]:
        """DashScope Paraformer ASR — 阿里云, 中文最优, 带时间戳."""
        import base64, time as time_module
        import dashscope
        from dashscope.audio.asr import Transcription
        import httpx

        dashscope.api_key = self.qwen_key

        # Read and encode audio
        with open(audio_path, 'rb') as f:
            audio_b64 = base64.b64encode(f.read()).decode()

        file_size_mb = audio_path.stat().st_size / 1024 / 1024
        print(f"  音频: {file_size_mb:.1f}MB, 发送到 DashScope Paraformer...")

        # Submit async transcription
        task_resp = Transcription.async_call(
            model='paraformer-v2',
            file_urls=[f'data:audio/m4a;base64,{audio_b64}'],
            language_hints=['zh'],
        )

        if task_resp.status_code != 200:
            raise Exception(f"API error: {task_resp.message}")

        task_id = task_resp.output.get('task_id', '')
        if not task_id:
            raise Exception(f"No task_id: {task_resp.output}")

        # Poll for completion
        transcription_url = None
        for _ in range(60):  # Max 2 minutes
            time_module.sleep(2)
            status = Transcription.fetch(task_id)
            if status.output.get('task_status') == 'SUCCEEDED':
                # Get transcription URL from nested results
                results = status.output.get('results', [])
                for r in results:
                    inner = r.get('output', {})
                    url = inner.get('transcription_url', '')
                    if url:
                        transcription_url = url
                        break
                if not transcription_url:
                    inner_results = status.output.get('results', [{}])[0]
                    transcription_url = inner_results.get('transcription_url', '')
                break
            elif status.output.get('task_status') == 'FAILED':
                raise Exception(f"Task failed: {status.output}")

        if not transcription_url:
            raise Exception("Timeout waiting for transcription")

        # Download result JSON
        resp = httpx.get(transcription_url, timeout=30)
        result_data = resp.json()

        # Parse to segments
        segments = []
        for transcript in result_data.get('transcripts', []):
            for sent in transcript.get('sentences', []):
                text = sent.get('text', '').strip()
                if text:
                    segments.append(TranscriptSegment(
                        start=sent.get('begin_time', 0) / 1000.0,
                        end=sent.get('end_time', 0) / 1000.0,
                        text=text,
                    ))

        print(f"  Paraformer: {len(segments)} 片段, "
              f"{sum(len(s.text) for s in segments)} 字, "
              f"~¥{file_size_mb * 0.05:.2f}")

        return segments

    def _whisper_transcribe(self, audio_path: Path) -> list[TranscriptSegment]:
        """本地 Whisper ASR fallback (GPU加速)."""
        import whisper

        model = whisper.load_model('medium')
        result = model.transcribe(
            str(audio_path), language='zh',
            task='transcribe', verbose=False,
        )

        segments = []
        for seg in result.get('segments', []):
            text = seg.get('text', '').strip()
            if text:
                segments.append(TranscriptSegment(
                    start=seg.get('start', 0),
                    end=seg.get('end', 0),
                    text=text,
                ))
        return segments

    # ---- ④ 关键帧截取 ----

    def _capture_frames(self, video_path: Path, transcript: list[TranscriptSegment],
                        vdir: Path) -> list[FrameAnalysis]:
        """按 ASR segment 时间戳截取关键帧."""
        frames_dir = vdir / 'frames'
        frames_dir.mkdir(exist_ok=True)

        results = []
        for seg in transcript:
            # Skip very short segments (< 2 sec) — likely filler words
            if (seg.end - seg.start) < 2.0:
                continue
            # Skip segments with very little text
            if len(seg.text) < 5:
                continue

            mid_sec = (seg.start + seg.end) / 2
            frame_path = frames_dir / f'{mid_sec:.0f}s.png'

            if not frame_path.exists():
                cmd = [
                    'ffmpeg', '-y',
                    '-ss', str(mid_sec),
                    '-i', str(video_path),
                    '-vframes', '1',
                    '-q:v', '2',       # high quality
                    '-loglevel', 'error',
                    str(frame_path),
                ]
                subprocess.run(cmd, capture_output=True, timeout=10)

            if frame_path.exists():
                results.append(FrameAnalysis(
                    timestamp=mid_sec,
                    transcript=seg.text,
                    frame_path=str(frame_path),
                    chart_type='',
                    symbol='',
                    pattern='',
                    indicators='',
                    up_opinion='',
                    consistency='',
                ))

        return results

    # ---- ⑤ Vision 看图 ----

    def _vision_analyze(self, frames: list[FrameAnalysis]) -> list[FrameAnalysis]:
        """GLM-4V-Plus 分析每个关键帧 — 先分类过滤，再详细分析."""
        if not frames:
            return frames

        # Step A: Classify frames (cheap model) — chart or not?
        chart_frames, skip_frames = self._classify_frames(frames)
        print(f"  {len(frames)}帧: {len(chart_frames)}张图表 + {len(skip_frames)}张人像/其他(跳过)")

        # Step B: Deep analysis only on chart frames
        if not chart_frames:
            print("  无图表帧，跳过视觉分析")
            return frames

        print(f"  分析 {len(chart_frames)} 张图表...", end=' ', flush=True)

        for i, f in enumerate(chart_frames):
            try:
                analysis = self._analyze_chart_frame(f)
                f.chart_type = analysis.get('chart_type', '')
                f.symbol = analysis.get('symbol', '')
                f.pattern = analysis.get('pattern', '')
                f.indicators = analysis.get('indicators', '')
                f.up_opinion = analysis.get('up_opinion', '')
                f.consistency = analysis.get('consistency', '')
            except Exception as e:
                print(f"\n  ⚠ 帧{f.timestamp:.0f}s 分析失败: {e}")
                continue

            print(f"{i+1}/{len(chart_frames)}...", end=' ', flush=True)

        print(f"完成")
        return frames

    def _classify_frames(self, frames: list[FrameAnalysis]) -> tuple:
        """快速分类: 哪些帧包含K线图/技术图表.

        使用 GLM-4V-Flash (成本极低) 做二分类.
        Returns: (chart_frames, skip_frames)
        """
        import base64
        from openai import OpenAI

        if not self.zhipuai_key:
            # No key — assume all frames are charts
            return frames, []

        client = OpenAI(
            api_key=self.zhipuai_key,
            base_url='https://open.bigmodel.cn/api/paas/v4/',
        )

        chart_frames = []
        skip_frames = []

        for f in frames:
            try:
                with open(f.frame_path, 'rb') as fb:
                    img_b64 = base64.b64encode(fb.read()).decode()

                resp = client.chat.completions.create(
                    model='glm-4v-flash',  # 便宜模型做分类
                    messages=[{
                        'role': 'user',
                        'content': [
                            {'type': 'image_url',
                             'image_url': {'url': f'data:image/png;base64,{img_b64}'}},
                            {'type': 'text',
                             'text': '这张截图是K线图/技术分析图表吗? 只回复"是"或"否".'}
                        ]
                    }],
                    temperature=0, max_tokens=5,
                )
                answer = resp.choices[0].message.content.strip()
                if '是' in answer:
                    chart_frames.append(f)
                else:
                    skip_frames.append(f)
            except Exception:
                # On error, include the frame (fail open)
                chart_frames.append(f)

        return chart_frames, skip_frames

    def _analyze_chart_frame(self, frame: FrameAnalysis) -> dict:
        """调用 GLM-4V-Plus 详细分析图表帧."""
        import base64
        from openai import OpenAI

        client = OpenAI(
            api_key=self.zhipuai_key,
            base_url='https://open.bigmodel.cn/api/paas/v4/',
        )

        with open(frame.frame_path, 'rb') as f:
            img_b64 = base64.b64encode(f.read()).decode()

        prompt = f"""仔细观察这张K线图/技术分析图，结合语音内容回答。

【对应语音】{frame.transcript[:200]}

请用JSON格式回复。注意：括号里的中文是说明，请替换为你的实际观察：
{{"symbol":"品种名称如科创50ETF","chart_type":"日K还是周K还是分时","pattern":"K线形态如头肩底双底三角形均线多头","indicators":"MACD状态均线关系成交量情况","price_levels":"支撑位和压力位的具体价位","annotations":"UP主在图上画的线和文字","up_opinion":"UP主想表达的操盘观点","consistency":"语音和画面一致还是不一致"}}

只输出JSON，不要markdown包裹，不要其他文字。"""

        resp = client.chat.completions.create(
            model='glm-4v-plus',
            messages=[{
                'role': 'user',
                'content': [
                    {'type': 'image_url',
                     'image_url': {'url': f'data:image/png;base64,{img_b64}'}},
                    {'type': 'text', 'text': prompt},
                ]
            }],
            temperature=0.1, max_tokens=600,
        )

        return self._extract_json(resp.choices[0].message.content)

    # ---- ⑥ 策略合成 ----

    def _synthesize(self, result: VideoResult) -> str:
        """合成最终策略笔记 — 自动选择可用模型: DeepSeek > Qwen > GLM-4."""
        if not result.transcript:
            return ''

        # Build context from all segments
        segments_text = []
        for i, seg in enumerate(result.transcript):
            frame_info = ''
            for f in result.frames:
                if abs(f.timestamp - (seg.start + seg.end) / 2) < 5:
                    frame_info = (f'[画面: {f.symbol} {f.chart_type} '
                                  f'{f.pattern} {f.indicators}]')
                    break
            segments_text.append(
                f"## Segment {i+1} [{seg.start:.0f}s-{seg.end:.0f}s]\n"
                f"语音: {seg.text}\n"
                f"{frame_info}\n"
            )

        full_context = '\n'.join(segments_text)
        full_transcript = '\n'.join(s.text for s in result.transcript)

        # Auto-select model: Qwen > DeepSeek > GLM-4-Plus
        from openai import OpenAI

        if self.qwen_key:
            client = OpenAI(
                api_key=self.qwen_key,
                base_url='https://dashscope.aliyuncs.com/compatible-mode/v1',
            )
            model = 'qwen-max'
            print(f"  合成: Qwen3-Max", end=' ', flush=True)
        elif self.deepseek_key:
            client = OpenAI(
                api_key=self.deepseek_key,
                base_url='https://api.deepseek.com/v1',
            )
            model = 'deepseek-chat'
            print(f"  合成: DeepSeek-V3", end=' ', flush=True)
        elif self.zhipuai_key:
            client = OpenAI(
                api_key=self.zhipuai_key,
                base_url='https://open.bigmodel.cn/api/paas/v4/',
            )
            model = 'glm-4-plus'
            print(f"  合成: GLM-4-Plus", end=' ', flush=True)
        else:
            print("  合成: 无可用API key, 跳过")
            return ''

        prompt = f"""你是ETF投资策略分析师。请根据以下视频内容，生成一份结构化的策略笔记。

【视频信息】
BV号: {result.bvid}
标题: {result.title}

【完整语音转写】
{full_transcript[:8000]}

【逐段分析（含画面信息）】
{full_context[:12000]}

请用以下Markdown格式输出:

# {result.title}

## 视频信息
- BV号 | 日期 | 时长

## 今日品种观点汇总
| 品种 | 方向 | 置信度 | 关键理由 |
|------|------|--------|----------|

## 各品种详细分析
### 品种1: [名称/代码]
- **当前形态**:
- **关键位**: 支撑位/压力位
- **操作建议**: 买入/持有/减仓/观望, 入场点位, 止损位
- **画面证据**: 语音与图表是否一致

### 品种2: ...

## 宏观判断
- UP主对大盘的整体观点
- 仓位建议

## 风险提示
- 识别到的风险点

## 标签
- #品种 #方向 #形态

要求:
1. 基于语音+画面综合分析,不要编造
2. 如果语音与画面不一致,优先采信画面
3. 价格点位、均线位置等能从画面确认的数据要标注"画面确认"
4. 用中文输出,表格对齐"""

        resp = client.chat.completions.create(
            model=model,
            messages=[{'role': 'user', 'content': prompt}],
            temperature=0.2,
            max_tokens=4000,
        )

        return resp.choices[0].message.content

    # ---- Helpers ----

    def _save_transcript(self, segments: list[TranscriptSegment], path: Path):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump([asdict(s) for s in segments], f, ensure_ascii=False, indent=2)

    def _load_state(self):
        """加载视频索引和已处理列表."""
        if self._index_file.exists():
            with open(self._index_file, 'r', encoding='utf-8') as f:
                self._videos = json.load(f)

        if self._processed_file.exists():
            with open(self._processed_file, 'r', encoding='utf-8') as f:
                self._processed = json.load(f)

    def _save_state(self):
        """保存处理状态."""
        with open(self._processed_file, 'w', encoding='utf-8') as f:
            json.dump(self._processed, f, ensure_ascii=False, indent=2)

    def _init_clients(self):
        """初始化 API 客户端，验证 key."""
        # Will be lazy-initialized per-call
        pass

    @staticmethod
    def _has_gpu() -> bool:
        """检测是否有可用 GPU."""
        try:
            import torch
            return torch.cuda.is_available()
        except ImportError:
            return False

    @staticmethod
    def _extract_json(text: str) -> dict:
        """从模型输出中提取 JSON."""
        # Try direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # Try ```json ... ```
        m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass
        # Try first { ... }
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
        return {}


# ---- CLI ----

def main():
    import argparse
    parser = argparse.ArgumentParser(description='B站每日视频处理管线')
    parser.add_argument('--mid', default='1363445034', help='UP主UID')
    parser.add_argument('--cookie', required=True, help='SESSDATA cookie')
    parser.add_argument('--zhipuai-key', default='', help='智谱 API Key')
    parser.add_argument('--qwen-key', default='', help='阿里云 DashScope API Key')
    parser.add_argument('--output', default=None)
    parser.add_argument('--limit', type=int, default=2, help='每日处理上限')
    parser.add_argument('--bvid', help='处理指定视频而非每日检测')
    args = parser.parse_args()

    pipe = DailyPipeline(
        mid=args.mid,
        cookie=args.cookie,
        zhipuai_key=args.zhipuai_key,
        qwen_key=args.qwen_key,
        output_dir=args.output,
    )

    if args.bvid:
        # 单视频模式
        result = pipe.process_video({
            'bvid': args.bvid,
            'title': f'手动处理 {args.bvid}',
            'dateRelative': '',
        })
        if result.note:
            print(result.note)
        else:
            print(f"处理失败: {result.errors}")
    else:
        # 每日模式
        results = pipe.run_daily(limit=args.limit)
        for r in results:
            if r.note:
                print(f"\n{'='*60}")
                print(r.note[:500])
                print(f"...\n全文: {r.output_dir / 'note.md'}")


if __name__ == '__main__':
    main()
