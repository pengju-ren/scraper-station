"""批量处理莫大韭菜 2026 年所有视频 — 下载 + ASR + 合成."""
import json, subprocess, time, sys
from pathlib import Path
from openai import OpenAI
import whisper

COOKIE = "163371a8%2C1798775032%2C66e36%2A71CjCKI2voy-wJC3pi0FSLexks4nq0v26lwI9ODZ_sfcx5TWAgj9TUjeR3DlvPoEO2V90SVnlSd2dDMDEzSFM4bXBFR0U2T3dhQkptcWVJdzZtVjR0enFUUWZHNUJKdEZzRHUtV2g1dVF1aUpSRGNfYmNKT1h1NXNwcWNXaWxGTDV2OXNPTUlrZHdnIIEC"
QWEN_KEY = "sk-ws-H.RXXYLLX.LKeh.MEUCIQCKpMLEby4_fnrOGbdsumLRlvVFSuWyYoco75ngWN-GKQIgXWA6hyg0LDOO3iX9xBTjLODFJSTS0bGe7EeSBnWhNyo"

OUTDIR = Path("moda_series")

def download_audio(bvid: str, vdir: Path) -> Path:
    """Download audio, returns path."""
    audio_path = vdir / "audio.m4a"
    if audio_path.exists() and audio_path.stat().st_size > 100000:
        print(f"    音频已存在: {audio_path.stat().st_size/1024/1024:.1f}MB")
        return audio_path

    cookie_file = vdir / "_cookies.txt"
    cookie_file.write_text(
        f'# Netscape HTTP Cookie File\n'
        f'.bilibili.com\tTRUE\t/\tFALSE\t1798775032\tSESSDATA\t{COOKIE}\n'
    )

    cmd = ['yt-dlp', '-f', 'bestaudio[ext=m4a]/bestaudio',
           '-o', str(audio_path), '--cookies', str(cookie_file),
           '--no-playlist', '--no-progress',
           f'https://www.bilibili.com/video/{bvid}']

    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    cookie_file.unlink()

    if r.returncode == 0 and audio_path.exists():
        print(f"    下载完成: {audio_path.stat().st_size/1024/1024:.1f}MB")
        return audio_path
    else:
        print(f"    下载失败")
        return None

def transcribe(audio_path: Path, vdir: Path, model) -> list:
    """Whisper ASR, returns segments."""
    transcript_file = vdir / "transcript.json"
    if transcript_file.exists():
        with open(transcript_file, 'r', encoding='utf-8') as f:
            return json.load(f)

    t0 = time.time()
    result = model.transcribe(str(audio_path), language="zh", task="transcribe", verbose=False)
    elapsed = time.time() - t0

    segs = []
    for s in result.get("segments", []):
        text = s.get("text", "").strip()
        if text:
            segs.append({"start": s["start"], "end": s["end"], "text": text})

    with open(transcript_file, 'w', encoding='utf-8') as f:
        json.dump(segs, f, ensure_ascii=False, indent=2)

    print(f"    ASR: {elapsed:.0f}s, {len(segs)}段, {sum(len(s['text']) for s in segs)}字")
    return segs

def synthesize(vdir: Path, bvid: str, title: str, segs: list, client: OpenAI):
    """Generate strategy note."""
    note_file = vdir / "note.md"
    if note_file.exists():
        return note_file.read_text(encoding='utf-8')

    full_text = '\n'.join(s['text'] for s in segs)

    prompt = f"""你是投资策略分析师。以下是莫大韭菜的直播回放完整转写。

【视频】{title}
【BV号】{bvid}

【完整转写】
{full_text[:15000]}

请提取本期直播的投资策略要点，用Markdown输出：

## 本期核心主题
[一句话概括]

## 品种/板块观点
| 品种 | 方向(多/空/观望) | 核心逻辑 |

## 关键操作建议
- 具体的买卖/持仓建议

## 风险提示
- UP主提到的风险点

## 其他亮点
- 独特的见解、金句、或值得关注的观点

要求：基于转写内容，不要编造。简洁专业。"""

    resp = client.chat.completions.create(
        model='qwen-max',
        messages=[{'role': 'user', 'content': prompt}],
        temperature=0.2, max_tokens=2000,
    )

    note = resp.choices[0].message.content
    note_file.write_text(note, encoding='utf-8')
    return note


def main():
    # Load video list
    with open(OUTDIR / "videos_2026.json", 'r', encoding='utf-8') as f:
        videos = json.load(f)

    print(f"处理 {len(videos)} 个视频\n")

    # Load Whisper once
    print("加载 Whisper medium...")
    model = whisper.load_model("medium")
    print("OK\n")

    # Load Qwen client
    client = OpenAI(api_key=QWEN_KEY, base_url='https://dashscope.aliyuncs.com/compatible-mode/v1')

    results = []
    for i, v in enumerate(videos):
        bvid = v['bvid']
        title = v.get('title', '')
        print(f"[{i+1}/{len(videos)}] [{bvid}] {title[:60]}")

        vdir = OUTDIR / bvid
        vdir.mkdir(parents=True, exist_ok=True)

        # Download
        audio = download_audio(bvid, vdir)
        if not audio:
            results.append({'bvid': bvid, 'status': 'download_failed'})
            continue

        # ASR
        try:
            segs = transcribe(audio, vdir, model)
        except Exception as e:
            print(f"    ASR失败: {e}")
            results.append({'bvid': bvid, 'status': 'asr_failed'})
            continue

        # Synthesize
        try:
            note = synthesize(vdir, bvid, title, segs, client)
            print(f"    笔记: {len(note)}字")
            results.append({'bvid': bvid, 'status': 'ok', 'note_len': len(note)})
        except Exception as e:
            print(f"    合成失败: {e}")
            results.append({'bvid': bvid, 'status': 'synthesis_failed'})

    # Summary
    ok = sum(1 for r in results if r['status'] == 'ok')
    print(f"\n===== 完成: {ok}/{len(videos)} =====")
    for r in results:
        print(f"  [{r['bvid']}] {r['status']}")


if __name__ == '__main__':
    main()
