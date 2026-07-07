#!/usr/bin/env python
"""B站每日策略笔记管线 — 一键运行.

用法:
  python capabilities/bilibili/run_daily.py              # 每日模式: 检测新视频
  python capabilities/bilibili/run_daily.py --bvid BVxxx  # 单视频模式
  python capabilities/bilibili/run_daily.py --limit 5     # 每日最多5个

配置:
  1. 复制 config.yaml.example 为 config.yaml
  2. 填入 B站 cookie 和 API keys
  3. 或设置环境变量: BILI_COOKIE, ZHIPUAI_API_KEY, DASHSCOPE_API_KEY
"""
import os, sys, yaml, argparse
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from capabilities.bilibili.daily import DailyPipeline


def load_config():
    """加载配置: config.yaml → 环境变量覆盖."""
    config_file = Path(__file__).parent / 'config.yaml'

    config = {
        'mid': '1363445034',
        'cookie': '',
        'zhipuai_key': '',
        'qwen_key': '',
        'limit': 2,
        'output_dir': 'bilibili_daily_output',
        'vision_enabled': True,
    }

    # Load from yaml
    if config_file.exists():
        with open(config_file, 'r', encoding='utf-8') as f:
            yaml_config = yaml.safe_load(f) or {}

        config['mid'] = yaml_config.get('bilibili', {}).get('mid', config['mid'])
        config['cookie'] = yaml_config.get('bilibili', {}).get('cookie', '')
        config['zhipuai_key'] = yaml_config.get('apis', {}).get('zhipuai_key', '')
        config['qwen_key'] = yaml_config.get('apis', {}).get('qwen_key', '')
        config['limit'] = yaml_config.get('pipeline', {}).get('limit', 2)
        config['output_dir'] = yaml_config.get('pipeline', {}).get('output_dir', config['output_dir'])
        config['vision_enabled'] = yaml_config.get('pipeline', {}).get('vision_enabled', True)

    # Env var overrides
    config['cookie'] = os.environ.get('BILI_COOKIE', config['cookie'])
    config['zhipuai_key'] = os.environ.get('ZHIPUAI_API_KEY', config['zhipuai_key'])
    config['qwen_key'] = os.environ.get('DASHSCOPE_API_KEY', config['qwen_key'])
    config['mid'] = os.environ.get('BILI_MID', config['mid'])

    return config


def main():
    parser = argparse.ArgumentParser(description='B站每日策略笔记')
    parser.add_argument('--bvid', help='处理指定视频（而非每日检测）')
    parser.add_argument('--limit', type=int, help='每日处理上限')
    parser.add_argument('--mid', help='UP主UID')
    parser.add_argument('--no-vision', action='store_true', help='跳过视觉分析')
    args = parser.parse_args()

    # Load config
    config = load_config()

    # CLI overrides
    mid = args.mid or config['mid']
    limit = args.limit or config['limit']

    # Validate
    if not config['cookie']:
        print("ERROR: 缺少 B站 cookie。设置方法:")
        print("  1. 在 config.yaml 中填入 bilibili.cookie")
        print("  2. 或设置环境变量 BILI_COOKIE")
        sys.exit(1)

    if not config['zhipuai_key']:
        print("WARNING: 缺少智谱 API Key，视觉分析将跳过")
        config['vision_enabled'] = False

    if not config['qwen_key']:
        print("WARNING: 缺少 DashScope API Key，ASR 和合成将使用本地模型")

    if args.no_vision:
        config['vision_enabled'] = False

    # Create pipeline
    pipe = DailyPipeline(
        mid=mid,
        cookie=config['cookie'],
        zhipuai_key=config['zhipuai_key'],
        qwen_key=config['qwen_key'],
        output_dir=config['output_dir'],
    )

    # Disable vision if requested
    if not config['vision_enabled']:
        pipe._vision_analyze = lambda frames: frames
        pipe._classify_frames = lambda frames: ([], frames)

    # Run
    if args.bvid:
        result = pipe.process_video({
            'bvid': args.bvid,
            'title': f'手动处理 {args.bvid}',
            'dateRelative': '',
        })
        if result.note:
            print(f"\n{'='*60}")
            print(result.note)
            print(f"\n笔记已保存: {result.output_dir / 'note.md'}")
        else:
            print(f"处理失败: {result.errors}")
    else:
        results = pipe.run_daily(limit=limit)
        print(f"\n今日完成 {len(results)} 个视频")
        for r in results:
            if r.note:
                print(f"  [{r.bvid}] {r.title[:50]} → {r.output_dir / 'note.md'}")
            else:
                print(f"  [{r.bvid}] 失败: {r.errors}")


if __name__ == '__main__':
    main()
