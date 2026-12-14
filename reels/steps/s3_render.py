"""Step 3 — render each chosen moment into a 1080x1920 reel."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .. import config
from ..lib import ledger, subtitles
from ..lib import transcript as tx
from ..lib import video
from ..lib.paths import episode_clips_dir, episode_work_dir


def _slug(text: str, limit: int = 46) -> str:
    keep = [c.lower() if c.isalnum() else "-" for c in text]
    out = "".join(keep)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")[:limit] or "clip"


def _poster(clip: Path, out: Path, at: float = 1.2) -> Path | None:
    """Grab a still from the finished reel for review sheets and IG covers."""
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-ss", f"{at:.2f}", "-i", str(clip), "-frames:v", "1", "-q:v", "3", str(out)],
        capture_output=True, text=True,
    )
    return out if proc.returncode == 0 and out.exists() else None


def render_one(moment: dict[str, Any], source: Path, segments: list[tx.Segment],
               out_dir: Path, work_dir: Path, *, layout: str = "",
               dry_run: bool = False, verbose: bool = True) -> dict[str, Any]:
    layout = layout or config.LAYOUT
    clip_id = moment["id"]
    name = f"{clip_id}_{_slug(moment['hook'])}.mp4"
    out_path = out_dir / name

    ass_path = None
    if config.BURN_CAPTIONS:
        window = tx.window(segments, moment["start_s"], moment["end_s"])
        ass = subtitles.build_ass(
            window, moment["start_s"], moment["end_s"],
            width=config.REEL_WIDTH, height=config.REEL_HEIGHT,
            font=config.CAPTION_FONT, devanagari_font=config.CAPTION_FONT_DEVANAGARI,
            size=config.CAPTION_FONT_SIZE,
            primary=config.CAPTION_PRIMARY, highlight=config.CAPTION_HIGHLIGHT,
            outline=config.CAPTION_OUTLINE, margin_v=config.CAPTION_MARGIN_V,
            max_chars=config.CAPTION_MAX_CHARS,
            hook=moment["hook"] if config.SHOW_HOOK_CARD else "",
            hook_seconds=config.HOOK_CARD_SECONDS if config.SHOW_HOOK_CARD else 0.0,
            brand=config.BRAND_HANDLE if config.WATERMARK else "",
        )
        ass_path = subtitles.write_ass(work_dir / f"{clip_id}.ass", ass)

    video.render_clip(
        source, out_path,
        start=moment["start_s"], end=moment["end_s"], ass_path=ass_path,
        layout=layout, width=config.REEL_WIDTH, height=config.REEL_HEIGHT,
        fps=config.REEL_FPS, crf=config.REEL_CRF,
        audio_bitrate=config.REEL_AUDIO_BITRATE, brand_color=config.BRAND_COLOR,
        loudnorm=config.LOUDNORM, dry_run=dry_run,
    )
    if dry_run:
        return {"id": clip_id, "moment_id": clip_id, "path": str(out_path), "layout": layout}

    info = video.probe(out_path)
    poster = _poster(out_path, out_dir / f"{clip_id}.jpg")
    record = {
        "id": clip_id,
        "moment_id": clip_id,
        "path": str(out_path),
        "poster": str(poster) if poster else "",
        "duration_s": round(info["duration"], 2),
        "width": info["width"],
        "height": info["height"],
        "layout": layout,
        "size_mb": round(out_path.stat().st_size / 1e6, 1),
        "hook": moment["hook"],
    }
    if verbose:
        print(f"    ✓ {name}  ({record['duration_s']:.0f}s, {record['size_mb']} MB)")
    return record


def run(episode: dict[str, Any], moments: list[dict[str, Any]], *,
        layout: str = "", force: bool = False, dry_run: bool = False,
        verbose: bool = True) -> list[dict[str, Any]]:
    source = Path(episode.get("media_path") or "")
    if not source.exists():
        raise RuntimeError(
            "the episode video is not on disk — run the fetch step without "
            "--no-download before rendering."
        )
    vid = episode["video_id"]
    out_dir = episode_clips_dir(vid)
    work_dir = episode_work_dir(vid)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    segments = tx.load(Path(episode["transcript_path"]))

    manifest_path = out_dir / "clips.json"
    # always read the manifest: `force` means re-render, not forget the rest
    on_disk: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        on_disk = {c["id"]: c for c in json.loads(manifest_path.read_text(encoding="utf-8"))}
    existing = {} if force else dict(on_disk)

    clips: list[dict[str, Any]] = []
    for moment in moments:
        cached = existing.get(moment["id"])
        if cached and Path(cached["path"]).exists():
            if verbose:
                print(f"    · {Path(cached['path']).name} (cached)")
            clips.append(cached)
            continue
        try:
            clips.append(render_one(moment, source, segments, out_dir, work_dir,
                                    layout=layout, dry_run=dry_run, verbose=verbose))
        except video.FFmpegError as exc:
            print(f"    ✗ {moment['id']}: {exc}")

    if not dry_run:
        merged = dict(on_disk)
        merged.update({c["id"]: c for c in clips})
        merged = {k: v for k, v in merged.items() if Path(v["path"]).exists()}
        manifest_path.write_text(
            json.dumps(sorted(merged.values(), key=lambda c: c["id"]), indent=2),
            encoding="utf-8")
        with ledger.connect() as conn:
            for clip in merged.values():
                ledger.record_clip(conn, clip)
    return clips
