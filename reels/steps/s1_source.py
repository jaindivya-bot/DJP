"""Step 1 — pick an episode, download it, get its transcript."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .. import config
from ..lib import transcript as tx
from ..lib import video
from ..lib.paths import episode_dir, episode_work_dir

_ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})")


def parse_video_id(value: str) -> str:
    value = value.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    m = _ID_RE.search(value)
    if not m:
        raise ValueError(f"could not read a YouTube video id out of {value!r}")
    return m.group(1)


def _iso8601_to_seconds(duration: str) -> float:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return 0.0
    h, mi, s = (int(g or 0) for g in m.groups())
    return h * 3600 + mi * 60 + s


def _latest_via_api(channel_id: str, api_key: str, limit: int) -> list[dict[str, Any]]:
    import requests  # type: ignore

    base = "https://www.googleapis.com/youtube/v3"
    ch = requests.get(base + "/channels", timeout=30, params={
        "part": "contentDetails", "id": channel_id, "key": api_key}).json()
    items = ch.get("items") or []
    if not items:
        raise RuntimeError(f"YouTube API returned no channel for {channel_id}")
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    pl = requests.get(base + "/playlistItems", timeout=30, params={
        "part": "contentDetails", "playlistId": uploads,
        "maxResults": min(limit * 3, 50), "key": api_key}).json()
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    if not ids:
        return []

    vids = requests.get(base + "/videos", timeout=30, params={
        "part": "snippet,contentDetails,statistics", "id": ",".join(ids),
        "key": api_key}).json()
    out = []
    for item in vids.get("items", []):
        out.append({
            "video_id": item["id"],
            "title": item["snippet"]["title"],
            "url": f"https://www.youtube.com/watch?v={item['id']}",
            "published_at": item["snippet"]["publishedAt"],
            "duration_s": _iso8601_to_seconds(item["contentDetails"].get("duration", "")),
            "description": item["snippet"].get("description", ""),
        })
    return out


def _latest_via_ytdlp(channel_id: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://www.youtube.com/channel/{channel_id}/videos"
    proc = subprocess.run(
        ["yt-dlp", "--flat-playlist", "--dump-json", "--playlist-end",
         str(min(limit * 3, 30)), url],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp could not list {url}:\n{proc.stderr.strip()[-800:]}")
    out = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        out.append({
            "video_id": item["id"],
            "title": item.get("title", ""),
            "url": item.get("url") or f"https://www.youtube.com/watch?v={item['id']}",
            "published_at": item.get("upload_date"),
            "duration_s": float(item.get("duration") or 0.0),
            "description": item.get("description", "") or "",
        })
    return out


def list_recent_episodes(limit: int = 5) -> list[dict[str, Any]]:
    """Recent full episodes (shorts filtered out by duration)."""
    if config.YOUTUBE_API_KEY:
        items = _latest_via_api(config.YOUTUBE_CHANNEL_ID, config.YOUTUBE_API_KEY, limit)
    else:
        items = _latest_via_ytdlp(config.YOUTUBE_CHANNEL_ID, limit)
    episodes = [i for i in items if (i.get("duration_s") or 0) >= config.MIN_EPISODE_SECONDS]
    return episodes[:limit] if episodes else items[:limit]


def _guest_from_title(title: str) -> str:
    for pattern in (r"\bft\.?\s+([^|#]+)", r"\bfeat\.?\s+([^|#]+)", r"\bwith\s+([^|#]+)"):
        m = re.search(pattern, title, re.I)
        if m:
            return m.group(1).strip(" -|")
    return ""


def run(target: str | None = None, *, skip_download: bool = False,
        verbose: bool = True) -> dict[str, Any]:
    """Resolve an episode and make sure its media + transcript are on disk."""
    if target:
        video_id = parse_video_id(target)
        matches = [e for e in _safe_recent() if e["video_id"] == video_id]
        episode = matches[0] if matches else {
            "video_id": video_id,
            "title": f"Episode {video_id}",
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "published_at": None,
            "duration_s": 0.0,
            "description": "",
        }
    else:
        recent = list_recent_episodes(limit=1)
        if not recent:
            raise RuntimeError("no episodes found on the channel")
        episode = recent[0]

    episode["guest"] = _guest_from_title(episode.get("title", ""))
    vid = episode["video_id"]
    src_dir = episode_dir(vid)
    src_dir.mkdir(parents=True, exist_ok=True)

    if verbose:
        print(f"  episode  {episode['title'][:70]}")
        print(f"  id       {vid}")

    # transcript
    transcript_path = src_dir / "transcript.json"
    if transcript_path.exists():
        segments = tx.load(transcript_path)
        if verbose:
            print(f"  transcript  {len(segments)} segments (cached)")
    else:
        segments = tx.fetch(vid, episode["url"], episode_work_dir(vid))
        tx.save(segments, transcript_path)
        if verbose:
            print(f"  transcript  {len(segments)} segments")
    if not episode.get("duration_s"):
        episode["duration_s"] = tx.total_duration(segments)

    # media
    existing = [p for p in src_dir.glob("episode.*")
                if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}]
    if existing:
        episode["media_path"] = str(existing[0])
        if verbose:
            print(f"  media       {existing[0].name} (cached)")
    elif skip_download:
        episode["media_path"] = ""
        if verbose:
            print("  media       skipped (--no-download)")
    else:
        path = video.download_episode(episode["url"], src_dir)
        episode["media_path"] = str(path)
        if verbose:
            print(f"  media       {path.name} ({path.stat().st_size / 1e6:.0f} MB)")

    (src_dir / "episode.json").write_text(json.dumps(episode, indent=2), encoding="utf-8")
    episode["transcript_path"] = str(transcript_path)
    episode["segment_count"] = len(segments)
    return episode


def _safe_recent() -> list[dict[str, Any]]:
    try:
        return list_recent_episodes(limit=10)
    except Exception:
        return []
