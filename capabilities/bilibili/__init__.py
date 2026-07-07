"""B站能力模块 — UP主视频采集、字幕提取、内容分析、每日管线.

Classes:
  BilibiliCollector: 浏览器驱动的视频列表采集器
  BilibiliExtractor: 视频内容提取器 (音频下载 + ASR)
  DailyPipeline: 每日增量处理管线 (ASR + Vision + 策略合成)

Usage:
  from capabilities.bilibili import BilibiliCollector

  collector = BilibiliCollector(mid='1363445034')
  collector.collect_video_index(years=[2025, 2026])

  # 每日管线
  from capabilities.bilibili import DailyPipeline
  pipe = DailyPipeline(mid='1363445034', cookie='...', zhipuai_key='...', qwen_key='...')
  pipe.run_daily(limit=2)
"""

from .collector import BilibiliCollector
from .extractor import BilibiliExtractor
from .daily import DailyPipeline, VideoResult, TranscriptSegment, FrameAnalysis

__all__ = [
    'BilibiliCollector', 'BilibiliExtractor',
    'DailyPipeline', 'VideoResult', 'TranscriptSegment', 'FrameAnalysis',
]
