# Bilibili Daily Strategy Pipeline

每日自动分析B站UP主新视频，通过 ASR + Vision 生成结构化ETF策略笔记。

## Trigger Phrases

- "跑一下今天的B站视频" / "分析B站新视频" / "B站每日笔记"
- "分析这个B站视频 BVxxxxx" / "处理B站视频"
- "B站策略笔记" / "ETF分析"

## Quick Start

```bash
# 每日模式：检测新视频并生成策略笔记
python capabilities/bilibili/run_daily.py

# 处理单个视频
python capabilities/bilibili/run_daily.py --bvid BV1aNTy6AEiJ

# 自定义处理数量
python capabilities/bilibili/run_daily.py --limit 5
```

## Pipeline Steps

```
① 增量检测 → agent-browser 打开UP主空间，对比已处理列表
② 视频下载 → yt-dlp + cookie
③ ASR 转写 → DashScope Paraformer (中文最优)
④ 关键帧截取 → ffmpeg，按 segment 时间戳
⑤ 帧分类    → GLM-4V-Flash (图表 vs 人像，¥0.001/帧)
⑥ 图表分析  → GLM-4V-Plus (分析K线形态、指标、画线)
⑦ 策略合成  → Qwen-Max (语音+画面 → 结构化Markdown笔记)
```

## Configuration

编辑 `capabilities/bilibili/config.yaml`：

```yaml
bilibili:
  mid: "1363445034"
  cookie: "SESSDATA=..."     # B站登录cookie

apis:
  zhipuai_key: "..."         # 智谱 API (https://open.bigmodel.cn)
  qwen_key: "sk-..."         # 阿里云 DashScope (https://dashscope.aliyun.com)

pipeline:
  limit: 2                   # 每日处理上限
  vision_enabled: true       # 启用图表视觉分析
```

支持环境变量覆盖：`BILI_COOKIE`, `ZHIPUAI_API_KEY`, `DASHSCOPE_API_KEY`

## Output

```
bilibili_daily_output/
├── video_index.json              # 全量视频索引
├── processed.json                # 已处理视频列表
└── BVxxxxx/
    ├── video.mp4                 # 下载的视频
    ├── audio.m4a                 # 音频
    ├── transcript.json           # ASR转写 (带时间戳)
    ├── frames/                   # 关键帧截图
    │   ├── 200s.png
    │   └── ...
    ├── vision_analysis.json      # 视觉分析结果
    └── note.md                   # ★ 最终策略笔记
```

## Notes

- SESSDATA cookie 需要定期更新（过期后重新从浏览器获取）
- GPU 加速 Whisper 用于 ASR fallback
- 充电专属视频需要有效的大会员 cookie
