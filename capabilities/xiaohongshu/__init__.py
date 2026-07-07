"""小红书能力模块 — 笔记解析、搜索.

Usage:
  from capabilities.xiaohongshu import XHSParser

  parser = XHSParser()
  note = parser.parse('https://www.xiaohongshu.com/explore/xxx')
  print(note['title'], note['desc'], note['author'])
"""

from .parser import XHSParser

__all__ = ['XHSParser']
