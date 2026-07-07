"""B站视频内容提取器 — 音频下载 + ASR 转写 + 策略提取.

依赖:
  - yt-dlp: 音频下载
  - Qwen3-ASR 或 Whisper: 语音转文字
  - ffmpeg: 音频处理

Usage:
  from capabilities.bilibili import BilibiliExtractor

  extractor = BilibiliExtractor(output_dir='output/')
  extractor.download_audio(bvid='BV1aNTy6AEiJ')
  transcript = extractor.transcribe(bvid='BV1aNTy6AEiJ')
"""

import json
import subprocess
from pathlib import Path
from typing import Optional


class BilibiliExtractor:
    """B站视频内容提取器.

    从视频中提取音频并转写为文字.
    """

    def __init__(self, output_dir: str = 'bilibili_content', cookie: Optional[str] = None):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.cookie = cookie

        self.audio_dir = self.output_dir / 'audio'
        self.transcript_dir = self.output_dir / 'transcripts'
        self.audio_dir.mkdir(exist_ok=True)
        self.transcript_dir.mkdir(exist_ok=True)

    def download_audio(self, bvid: str) -> Optional[Path]:
        """下载视频音频 (m4a).

        Args:
          bvid: 视频 BV 号

        Returns:
          音频文件路径, 失败返回 None
        """
        output_path = self.audio_dir / f'{bvid}.m4a'
        if output_path.exists() and output_path.stat().st_size > 0:
            print(f"  音频已存在: {output_path}")
            return output_path

        url = f'https://www.bilibili.com/video/{bvid}'
        cmd = [
            'yt-dlp',
            '-f', 'bestaudio[ext=m4a]',  # Best audio only
            '-o', str(output_path),
            '--no-playlist',
            '--no-progress',
        ]
        if self.cookie:
            # Write cookie to temp file for yt-dlp
            cookie_file = self.output_dir / '_cookies.txt'
            cookie_file.write_text(
                f'# Netscape HTTP Cookie File\n'
                f'.bilibili.com\tTRUE\t/\tFALSE\t1798775032\tSESSDATA\t{self.cookie}\n'
            )
            cmd.extend(['--cookies', str(cookie_file)])

        cmd.append(url)

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if result.returncode != 0:
                print(f"  yt-dlp error: {result.stderr[:200]}")
                return None
            return output_path if output_path.exists() else None
        except subprocess.TimeoutExpired:
            print(f"  下载超时: {bvid}")
            return None
        except Exception as e:
            print(f"  下载失败: {e}")
            return None

    def transcribe(self, bvid: str, engine: str = 'whisper') -> Optional[str]:
        """将视频音频转写为文字.

        Args:
          bvid: 视频 BV 号
          engine: ASR 引擎 ('whisper' 或 'qwen')

        Returns:
          转写文本, 失败返回 None
        """
        # Check if already transcribed
        transcript_file = self.transcript_dir / f'{bvid}.txt'
        if transcript_file.exists():
            return transcript_file.read_text(encoding='utf-8')

        # Download audio first
        audio_path = self.download_audio(bvid)
        if not audio_path:
            return None

        if engine == 'whisper':
            transcript = self._whisper_transcribe(audio_path)
        elif engine == 'qwen':
            transcript = self._qwen_transcribe(audio_path)
        else:
            raise ValueError(f'Unknown ASR engine: {engine}')

        if transcript:
            transcript_file.write_text(transcript, encoding='utf-8')

        return transcript

    def _whisper_transcribe(self, audio_path: Path) -> Optional[str]:
        """使用 OpenAI Whisper 转写."""
        try:
            import whisper
            model = whisper.load_model('medium')  # Good Chinese support
            result = model.transcribe(str(audio_path), language='zh')
            return result['text']
        except ImportError:
            print("  Whisper 未安装: pip install openai-whisper")
            return None
        except Exception as e:
            print(f"  Whisper 转写失败: {e}")
            return None

    def _qwen_transcribe(self, audio_path: Path) -> Optional[str]:
        """使用 Qwen3-ASR 转写 (更优的中文支持)."""
        print("  Qwen3-ASR 转写暂未实现, 请使用 dy-note 管线或手动设置")
        return None

    def batch_transcribe(self, bvids: list, engine: str = 'whisper', limit: int = None) -> dict:
        """批量转写.

        Returns:
          {bvid: transcript_text}
        """
        results = {}
        target = bvids[:limit] if limit else bvids
        for i, bvid in enumerate(target):
            print(f"[{i+1}/{len(target)}] {bvid}...")
            text = self.transcribe(bvid, engine=engine)
            results[bvid] = text
        return results
