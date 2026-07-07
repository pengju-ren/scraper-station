# DyNote — 抖音视频分析报告

## 基本信息

| 字段 | 值 |
|------|-----|
| 作品 ID | `7655929547254294011` |
| 来源 | [https://www.douyin.com/video/7655929547254294011](https://www.douyin.com/video/7655929547254294011) |
| 分享链接 | `https://v.douyin.com/qtUCUGvdQco/` |
| 描述 | 我是怎么扭亏之《一站式详解量价关系》第5集，卖点判断。 |
| 话题标签 | #炒股卖点怎么看 #量价关系精讲 #股民交流 #背个竹筐 #理财有风险投资要谨慎 |
| 处理时间 | 2026-06-30T23:00:00+08:00 |
| **证据等级** | ⛔ **blocked** — 所有数据路线被拦截 |
| **状态** | blocked — 无法获取字幕/转写/画面分析 |

---

## 阻塞诊断

### 当前环境

| 路线 | 状态 | 原因 |
|------|------|------|
| 独立字幕轨 | ❌ 未找到 | 页面无 VTT/SRT 字幕 — 该视频大概率是画面内嵌文字型，字幕/讲解文字已焊在画面中 |
| 本地 ASR 转写 | ❌ 不可用 | 缺少 **ffmpeg** + **whisper/Qwen3-ASR** |
| 抖音内置 AI（章节要点） | ❌ 不可用 | `web-access` CDP 代理 (localhost:3456) 未运行 |
| F2 API 直连 | ❌ 被拦截 | 本地 Chrome/Edge 中未找到 douyin.com 登录 cookie |
| yt-dlp 提取 | ❌ 被拦截 | 需要 s_v_web_id cookie 绕过签名校验 |
| Scrapling 隐身 | ❌ 不可用 | 缺少 `curl_cffi` 依赖 |

### 根因

**抖音对未登录状态的访问施加了多层反爬保护：**
1. 页面完全客户端渲染 — 静态 HTTP 只能拿到空壳
2. API 请求需要 X-Bogus / msToken 签名（F2 内置了算法，但仍需要 cookie）
3. 视频内容为画面内嵌文字 — 没有独立字幕文件

---

## 从分享文本分析（仅有的可用材料）

### 内容推断

根据分享文案和标签，这是一条**股票投资教育类**视频：

- **系列**："我是怎么扭亏之《一站式详解量价关系》" — 这是一个系列教程
- **当前集数**：第 5 集
- **主题**：卖点判断（如何判断股票卖出时机）
- **目标受众**：散户/股民，关注技术分析中的量价关系
- **作者标签**：#背个竹筐（可能是作者 ID 或 IP 名）
- **风险提示**：已标注 #理财有风险投资要谨慎

### 话题覆盖范围

| 话题 | 方向 |
|------|------|
| #炒股卖点怎么看 | 卖点/止盈止损判断 |
| #量价关系精讲 | 量价分析教学 |
| #股民交流 | 社区/互动属性 |
| #背个竹筐 | 作者/IP 标识 |
| #理财有风险投资要谨慎 | 合规风险提示 |

---

## 解锁步骤（按 DyNote 从轻到重）

### 方式 1：最小成本 — 提供 Cookie（推荐）

在 Chrome 中访问一次 [douyin.com](https://www.douyin.com)（无需登录），然后运行：

```bash
cd e:/work/scraper-station && . .venv/Scripts/activate
python -c "
import browser_cookie3
cj = browser_cookie3.chrome(domain_name='douyin.com')
for c in cj:
    if c.name == 's_v_web_id':
        print(f's_v_web_id={c.value}')
"
```

拿到 s_v_web_id 后，即可用 F2 API 获取完整视频元数据和下载链接。

### 方式 2：安装本地 ASR 环境

```bash
cd e:/work/scraper-station
. .venv/Scripts/activate
python dy-note/scripts/setup_qwen_asr_env.py
```

这会安装 Qwen3-ASR（中文语音识别），然后可以用 `extract_douyin_text.py` 下载视频并做完整转写。

### 方式 3：启动 web-access CDP 代理（需 Chrome 已登录抖音）

```bash
# 启动 web-access CDP 代理
# （具体启动命令见 web-access 项目文档）
python dy-note/scripts/douyin_web_ai_brief.py "https://v.douyin.com/qtUCUGvdQco/"
```

---

## 局限

- ⚠️ 本报告**没有视频实际内容** — 所有分析仅基于分享文案和标签
- ⚠️ 无法确认视频时长、画面内容、讲解深度、数据准确性
- ⚠️ 作为股票投资类内容，**事实核查未执行** — 视频中的交易策略未经独立验证
- ⚠️ 标签表明有风险提示，但无法判断内容是否存在误导性或投资建议合规问题
- ⚠️ `visual_dependency.risk` 评估为 **high** — 该视频的字幕/数据大概率以画面内嵌方式呈现，单纯音频转写可能遗漏关键图表和数据

---

## 下一步

1. 按上述任一方式解锁数据路线后，重新运行分析
2. 如视频中有逐句字幕（画面内嵌 OCR），需补充关键帧截图 + OCR 提取
3. 对投资建议类内容，建议进行 fact-check 模式：将视频观点与独立市场数据交叉验证
4. 如果这是系列第 5 集，可考虑批量采集该系列所有视频做 topic-research

---
*DyNote v1 | evidence: blocked | 2026-06-30*
