"""ffmpeg rendering: cut a moment out of an episode and make it a 9:16 reel."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


class FFmpegError(RuntimeError):
    pass


def require_tools(*names: str) -> None:
    missing = [n for n in names if shutil.which(n) is None]
    if missing:
        raise FFmpegError(
            f"missing required tool(s): {', '.join(missing)}. "
            "Install ffmpeg (brew install ffmpeg / apt install ffmpeg) and yt-dlp (pip install yt-dlp)."
        )


def probe(path: Path) -> dict[str, Any]:
    require_tools("ffprobe")
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe failed on {path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "duration": float(data.get("format", {}).get("duration", 0.0) or 0.0),
        "width": int(video.get("width", 0) or 0),
        "height": int(video.get("height", 0) or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
    }


def _video_chain(layout: str, width: int, height: int, duration: float) -> tuple[list[str], str]:
    """Return (extra inputs, filtergraph producing [vout]) for a layout."""
    if layout == "crop":
        chain = (
            f"[0:v]scale=-2:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1[vout]"
        )
        return [], chain

    if layout == "card":
        chain = (
            f"[1:v]scale={width}:{height}[bg];"
            f"[0:v]scale={width}:-2,setsar=1[fg];"
            f"[bg][fg]overlay=0:(H-h)/2-200[vout]"
        )
        return ["-f", "lavfi", "-t", f"{duration:.3f}", "-i",
                f"color=c=BRANDCOLOR:s={width}x{height}:r=30"], chain

    # default: blurred, zoomed copy of the frame behind a centred video
    chain = (
        f"[0:v]split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},gblur=sigma=28,eq=brightness=-0.14:saturation=0.85[bgb];"
        f"[fg]scale={width}:-2,setsar=1[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2[vout]"
    )
    return [], chain


def render_clip(
    source: Path,
    out_path: Path,
    *,
    start: float,
    end: float,
    ass_path: Path | None = None,
    layout: str = "blur",
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    crf: int = 20,
    audio_bitrate: str = "160k",
    brand_color: str = "0x11141A",
    loudnorm: bool = True,
    fade: float = 0.25,
    dry_run: bool = False,
) -> Path:
    """Cut [start, end) from `source` and write a vertical reel to `out_path`."""
    require_tools("ffmpeg")
    duration = round(end - start, 3)
    if duration <= 0:
        raise FFmpegError(f"non-positive clip duration for {out_path.name}: {duration}")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    extra_inputs, chain = _video_chain(layout, width, height, duration)
    extra_inputs = [a.replace("BRANDCOLOR", brand_color) for a in extra_inputs]

    if ass_path is not None:
        # run from the subtitle's directory so the filter path needs no escaping
        chain = chain.replace("[vout]", "[vpre]") + f";[vpre]ass={ass_path.name}[vout]"
    chain += (
        f";[vout]fps={fps},format=yuv420p,"
        f"fade=t=in:st=0:d={fade},fade=t=out:st={max(duration - fade, 0):.3f}:d={fade}[v]"
    )

    afilters = [f"afade=t=in:st=0:d={fade}", f"afade=t=out:st={max(duration - fade, 0):.3f}:d={fade}"]
    if loudnorm:
        afilters.insert(0, "loudnorm=I=-14:TP=-1.5:LRA=11")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-accurate_seek", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source.resolve()),
        *extra_inputs,
        "-filter_complex", chain,
        "-af", ",".join(afilters),
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
        "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", audio_bitrate, "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        "-t", f"{duration:.3f}",
        str(out_path.resolve()),
    ]
    if dry_run:
        print(" ".join(cmd))
        return out_path

    cwd = ass_path.parent if ass_path is not None else None
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg failed for {out_path.name}:\n{proc.stderr.strip()[-2000:]}")
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise FFmpegError(f"ffmpeg produced no output for {out_path.name}")
    return out_path


def download_episode(video_url: str, out_dir: Path, max_height: int = 1080) -> Path:
    """Download the episode with yt-dlp, preferring an mp4 we can cut quickly."""
    require_tools("yt-dlp")
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "episode.%(ext)s")
    fmt = (f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/"
           f"best[height<={max_height}][ext=mp4]/best[height<={max_height}]/best")
    proc = subprocess.run(
        ["yt-dlp", "-f", fmt, "--merge-output-format", "mp4",
         "--no-playlist", "-o", template, video_url],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip()
        hint = ""
        if "JavaScript runtime" in err or "js runtime" in err.lower():
            hint = ("\n\nyt-dlp needs a JavaScript runtime to get past YouTube's "
                    "player challenge.\n  macOS:  brew install deno"
                    "\n  Ubuntu: snap install deno"
                    "\nThen:    pip install -U yt-dlp")
        elif "403" in err or "Forbidden" in err:
            hint = ("\n\nYouTube refused the download. Usually this means yt-dlp is "
                    "out of date:\n  pip install -U yt-dlp"
                    "\nIf it persists, the host IP may be blocked — cloud servers "
                    "and VPNs often are.")
        raise FFmpegError(f"yt-dlp failed for {video_url}:\n{err[-2000:]}{hint}")
    files = sorted(out_dir.glob("episode.*"), key=lambda p: p.stat().st_size, reverse=True)
    files = [f for f in files if f.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}]
    if not files:
        raise FFmpegError(f"yt-dlp wrote no video file into {out_dir}")
    return files[0]
