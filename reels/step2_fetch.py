#!/usr/bin/env python3
"""Step 2 — download a YouTube episode and transcribe it with word-level timestamps.

Usage:
    python step2_fetch.py "https://www.youtube.com/watch?v=..."
    python step2_fetch.py "https://youtu.be/..." --model medium
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import reels_config as cfg


# ── Download ──────────────────────────────────────────────────────────

def episode_slug(url: str) -> str:
    """A stable per-episode id: the YouTube video id when we can find one."""
    for pattern in (r"[?&]v=([A-Za-z0-9_-]{11})",
                    r"youtu\.be/([A-Za-z0-9_-]{11})",
                    r"/shorts/([A-Za-z0-9_-]{11})"):
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return re.sub(r"[^A-Za-z0-9_-]+", "-", url)[-40:].strip("-") or "episode"


def download(url: str, slug: str, force=False) -> Path:
    """Download the episode as a single mp4. Returns the video path."""
    cfg.ensure_dirs()
    target = cfg.SOURCE_DIR / f"{slug}.mp4"
    if target.exists() and not force:
        print(f"[step2] Already downloaded: {target}")
        return target

    print(f"[step2] Downloading {url}")
    cmd = [
        "yt-dlp",
        "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "--no-playlist",
        "--write-info-json",
        "--restrict-filenames",
        "-o", str(cfg.SOURCE_DIR / f"{slug}.%(ext)s"),
        url,
    ]
    subprocess.run(cmd, check=True)

    if not target.exists():
        candidates = sorted(p for p in cfg.SOURCE_DIR.glob(f"{slug}.*")
                            if p.suffix.lower() in {".mp4", ".mkv", ".webm"})
        if not candidates:
            raise RuntimeError(f"yt-dlp finished but no video file for {slug} appeared")
        target = candidates[0]
    print(f"[step2] Video: {target}")
    return target


def extract_audio(video: Path, slug: str, force=False) -> Path:
    """16 kHz mono wav — what whisper wants, and much faster to read than mp4."""
    audio = cfg.SOURCE_DIR / f"{slug}.wav"
    if audio.exists() and not force:
        print(f"[step2] Reusing audio: {audio}")
        return audio
    print("[step2] Extracting audio")
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(audio),
    ], check=True)
    return audio


# ── Transcribe ────────────────────────────────────────────────────────

def transcribe(audio: Path, slug: str, model_name=None, force=False) -> dict:
    out_path = cfg.TRANSCRIPT_DIR / f"{slug}.json"
    if out_path.exists() and not force:
        print(f"[step2] Reusing transcript: {out_path}")
        return json.loads(out_path.read_text())

    model_name = model_name or cfg.WHISPER_MODEL
    print(f"[step2] Transcribing with faster-whisper '{model_name}' "
          f"(this is the slow step — roughly real-time on CPU)")

    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device=cfg.WHISPER_DEVICE,
                         compute_type=cfg.WHISPER_COMPUTE_TYPE)
    segments_iter, info = model.transcribe(
        str(audio),
        language=cfg.WHISPER_LANGUAGE or None,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
    )

    segments = []
    for seg in segments_iter:
        words = [
            {"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word}
            for w in (seg.words or []) if w.start is not None and w.end is not None
        ]
        segments.append({
            "id": len(segments),
            "start": round(seg.start, 3),
            "end": round(seg.end, 3),
            "text": seg.text.strip(),
            "words": words,
        })
        if len(segments) % 25 == 0:
            print(f"        … {len(segments)} segments, {seg.end/60:.1f} min in")

    data = {
        "slug": slug,
        "audio": str(audio),
        "language": info.language,
        "duration": round(info.duration, 3),
        "model": model_name,
        "segments": segments,
    }
    out_path.write_text(json.dumps(data, indent=2))
    (cfg.TRANSCRIPT_DIR / f"{slug}.txt").write_text(
        "\n".join(f"[{s['start']:>8.2f}] {s['text']}" for s in segments)
    )
    print(f"[step2] Transcript: {out_path} ({len(segments)} segments, "
          f"{data['duration']/60:.1f} min, language={info.language})")
    return data


def run(url: str, model=None, force=False) -> dict:
    cfg.ensure_dirs()
    slug = episode_slug(url)
    video = download(url, slug, force=force)
    audio = extract_audio(video, slug, force=force)
    data = transcribe(audio, slug, model_name=model, force=force)
    data["video"] = str(video)
    (cfg.TRANSCRIPT_DIR / f"{slug}.json").write_text(json.dumps(data, indent=2))
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url", help="YouTube episode URL")
    ap.add_argument("--model", help="whisper model size (default: %s)" % cfg.WHISPER_MODEL)
    ap.add_argument("--force", action="store_true", help="redo download and transcript")
    args = ap.parse_args()
    try:
        run(args.url, model=args.model, force=args.force)
    except subprocess.CalledProcessError as exc:
        print(f"[step2] Command failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
