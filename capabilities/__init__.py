"""Scraper Station Capabilities — 可复用的数据采集能力模块.

每个 capability 是一个独立的数据采集/处理模块，有统一的接口:
  - collector: 采集器主类
  - SKILL.md: Claude Code skill 定义
  - 可独立使用，也可通过 CLI 调用

已注册的能力:
  - bilibili: B站UP主视频采集 + 内容提取
  - xiaohongshu: 小红书笔记解析
"""

from pathlib import Path

_CAPABILITIES_DIR = Path(__file__).parent


def list_capabilities():
    """列出所有可用能力."""
    caps = []
    for d in _CAPABILITIES_DIR.iterdir():
        if d.is_dir() and not d.name.startswith('_') and not d.name.startswith('.'):
            init_file = d / '__init__.py'
            if init_file.exists():
                try:
                    mod = __import__(f'capabilities.{d.name}', fromlist=['__doc__'])
                    doc = (mod.__doc__ or '').strip().split('\n')[0] if mod.__doc__ else ''
                    caps.append({'name': d.name, 'description': doc, 'path': str(d)})
                except ImportError:
                    pass
    return caps


def get_capability(name: str):
    """获取指定能力模块."""
    try:
        return __import__(f'capabilities.{name}', fromlist=['collector'])
    except ImportError:
        return None
