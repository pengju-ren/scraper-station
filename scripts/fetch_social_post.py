#!/usr/bin/env python3
"""
Unified social media post fetcher for Xiaohongshu and Douyin.
Usage:
  python fetch_social_post.py xhs <url>           # fetch Xiaohongshu post
  python fetch_social_post.py xhs search <kw> [-n 10]  # search Xiaohongshu
  python fetch_social_post.py dy <url>            # fetch Douyin post (lightweight)
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any


# ── Xiaohongshu ──────────────────────────────────────────────────────────────

def _get_xhs_client():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / ".venv" / "Lib" / "site-packages"))
    from xhs_cli.cookies import load_saved_cookies
    from xhs_cli.client import XhsClient

    cookies = load_saved_cookies()
    if not cookies:
        print("ERROR: xhs cookies not found. Run: .venv/Scripts/xhs login", file=sys.stderr)
        sys.exit(1)
    return XhsClient(cookies)


def _fetch_subtitle_text(url: str) -> str:
    """Download and parse SRT subtitle, return plain text."""
    import urllib.request as _req
    req = _req.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.xiaohongshu.com/",
    })
    try:
        resp = _req.urlopen(req, timeout=30)
        data = resp.read().decode("utf-8")
    except Exception:
        return ""

    lines = data.split("\n")
    text_lines = []
    for line in lines:
        line = line.strip()
        if not line or line.isdigit() or "-->" in line:
            continue
        line = re.sub(r"<[^>]+>", "", line)
        if line and not line.startswith("WEBVTT"):
            text_lines.append(line)
    return "\n".join(text_lines)


def fetch_xhs(url_or_id: str) -> dict[str, Any]:
    """Fetch a Xiaohongshu post and return structured content."""
    client = _get_xhs_client()

    # Extract note_id and xsec_token from URL
    note_id = ""
    xsec_token = ""
    if "explore/" in url_or_id:
        note_id = re.search(r"explore/([a-f0-9]+)", url_or_id)
        note_id = note_id.group(1) if note_id else url_or_id
        xt = re.search(r"xsec_token=([^&]+)", url_or_id)
        xsec_token = xt.group(1) if xt else ""
    elif "discovery/item/" in url_or_id:
        note_id = re.search(r"discovery/item/([a-f0-9]+)", url_or_id)
        note_id = note_id.group(1) if note_id else url_or_id
    else:
        note_id = url_or_id.split("?")[0].rstrip("/").split("/")[-1]

    try:
        result = client.get_note_detail(note_id, xsec_token=xsec_token, xsec_source="web")
    except Exception as e:
        client.close()
        return {"error": str(e), "note_id": note_id}

    client.close()

    # Normalize: result could be the card directly, or wrapped in items
    card = result
    if isinstance(result, dict) and "items" in result:
        items = result["items"]
        if items:
            card = items[0].get("note_card", items[0])
    if not isinstance(card, dict):
        return {"error": "unexpected response format", "raw_type": str(type(result))}

    user = card.get("user", {})
    interact = card.get("interact_info", {})
    output = {
        "platform": "xiaohongshu",
        "note_id": card.get("note_id", note_id),
        "title": card.get("title", ""),
        "desc": card.get("desc", ""),
        "type": card.get("type", "normal"),
        "author": {
            "nickname": user.get("nickname", ""),
            "user_id": user.get("user_id", ""),
        },
        "ip_location": card.get("ip_location", ""),
        "time": card.get("time", ""),
        "stats": {
            "likes": interact.get("liked_count", "0"),
            "collects": interact.get("collected_count", "0"),
            "comments": interact.get("comment_count", "0"),
            "shares": interact.get("share_count", "0"),
        },
        "tags": [t.get("name", "") for t in card.get("tag_list", [])],
    }

    # Handle video subtitles
    video = card.get("video", {})
    if video:
        media_v2 = video.get("media_v2", "")
        if media_v2:
            try:
                vd = json.loads(media_v2) if isinstance(media_v2, str) else media_v2
                vinfo = vd.get("video", {})
                output["video_duration_sec"] = vinfo.get("duration", 0)
                subtitles = vinfo.get("subtitles", {})
                # Fetch zh-CN subtitles first, fall back to source
                for lang in ["zh-CN", "source"]:
                    if lang in subtitles:
                        sdata = subtitles[lang]
                        if isinstance(sdata, list) and sdata:
                            sub_url = sdata[0].get("url", "")
                            if sub_url:
                                text = _fetch_subtitle_text(sub_url)
                                output["subtitles"] = {
                                    "language": lang,
                                    "url": sub_url,
                                    "text": text,
                                }
                                break
            except (json.JSONDecodeError, KeyError):
                pass

    return output


def search_xhs(keyword: str, count: int = 10) -> list[dict[str, Any]]:
    """Search Xiaohongshu via CLI subprocess (more reliable than SDK for search)."""
    import os as _os
    import subprocess as _sp

    env = _os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        r = _sp.run(
            [sys.executable, "-m", "xhs_cli", "search", keyword, "--json"],
            capture_output=True, timeout=30,
            cwd=str(Path(__file__).resolve().parent.parent),
            env=env,
        )
        stdout = r.stdout.decode("utf-8", errors="replace")
        data = json.loads(stdout)
    except Exception as e:
        return [{"error": str(e)}]

    if not data.get("ok"):
        return [{"error": data.get("error", {}).get("message", "search failed")}]

    inner = data.get("data", {})
    items = inner.get("items", [])
    results = []
    for item in items[:count]:
        card = item.get("note_card", item)
        user = card.get("user", {})
        interact = card.get("interact_info", {})
        # Search results use "display_title" and item-level "id"
        results.append({
            "note_id": item.get("id", card.get("note_id", "")),
            "title": card.get("display_title", card.get("title", "")),
            "desc": (card.get("desc", "") or "")[:200],
            "type": card.get("type", "normal"),
            "author": user.get("nickname", ""),
            "likes": interact.get("liked_count", "0"),
            "collected_count": interact.get("collected_count", "0"),
        })
    return results


# ── Douyin (lightweight) ─────────────────────────────────────────────────────

def fetch_dy(url: str) -> dict[str, Any]:
    """
    Lightweight Douyin fetch: returns metadata and directs to dy-note for full extraction.
    Uses dy-note check_environment to verify readiness, then extract_douyin_text for content.
    """
    scripts_dir = Path(__file__).resolve().parent.parent / "dy-note" / "scripts"
    if not scripts_dir.exists():
        return {"error": "dy-note scripts not found", "path": str(scripts_dir)}

    # Return instructions for the agent to use dy-note pipeline
    return {
        "platform": "douyin",
        "url": url,
        "status": "redirect_to_dynote",
        "scripts_dir": str(scripts_dir),
        "suggestion": (
            "For Douyin content, use dy-note pipeline:\n"
            "  1. check_environment.py — verify readiness\n"
            "  2. extract_douyin_text.py — get transcript/content\n"
            "  3. fetch_douyin_comments.py — get comments (optional)\n"
            "  4. douyin_web_ai_brief.py — AI-powered summary (optional)\n"
            "Or for quick pass: use Chrome CDP to read the share text/page."
        ),
    }


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 2:
        print("Usage: fetch_social_post.py <xhs|dy> [url|search <kw>]")
        print("  python fetch_social_post.py xhs https://www.xiaohongshu.com/explore/...")
        print("  python fetch_social_post.py xhs search 功率半导体 -n 10")
        print("  python fetch_social_post.py dy https://www.douyin.com/video/...")
        sys.exit(1)

    platform = sys.argv[1].lower()

    if platform == "xhs":
        if len(sys.argv) < 3:
            print("Usage: fetch_social_post.py xhs <url|search> [args...]")
            sys.exit(1)
        action = sys.argv[2]
        if action == "search":
            kw = sys.argv[3] if len(sys.argv) > 3 else ""
            n = 10
            if "-n" in sys.argv:
                try:
                    n = int(sys.argv[sys.argv.index("-n") + 1])
                except (IndexError, ValueError):
                    pass
            results = search_xhs(kw, n)
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            result = fetch_xhs(action)
            print(json.dumps(result, ensure_ascii=False, indent=2))

    elif platform == "dy":
        url = sys.argv[2] if len(sys.argv) > 2 else ""
        result = fetch_dy(url)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    else:
        print(f"Unknown platform: {platform}")
        sys.exit(1)


if __name__ == "__main__":
    main()
