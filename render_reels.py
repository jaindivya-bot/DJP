#!/usr/bin/env python3
"""
Render 9:16 Instagram Reels with burned-in captions from a long-form podcast episode.

Pipeline per clip:
    trim -> strip letterbox -> crop to 9:16 on the speaker -> scale to 1080x1920
         -> burn styled .ass subtitles -> loudnorm audio -> H.264/AAC MP4

Captions come from the episode transcript's word-level timings, sliced to the clip
and rebased to clip-relative time, so they stay in sync without re-transcribing.

Usage:
    .venv/bin/python render_reels.py                     # render every clip
    .venv/bin/python render_reels.py --only 01 03        # render specific slugs
    .venv/bin/python render_reels.py --preview           # 6s proof renders, fast
    .venv/bin/python render_reels.py --ass-only          # just write .ass files
    .venv/bin/python render_reels.py --crop-x 2180       # override the crop window
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

# Homebrew's plain `ffmpeg` formula is built WITHOUT libass, so `ass`/`subtitles`
# are unknown filters there and burn-in silently becomes impossible. ffmpeg@7 is
# keg-only and does carry libass, so address it by full path.
FFMPEG = os.environ.get("FFMPEG_BIN", "/opt/homebrew/opt/ffmpeg@7/bin/ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BIN", "ffprobe")

# --- caption styling -------------------------------------------------------

FONT = os.environ.get("REEL_FONT", "Kohinoor Devanagari")
FONT_SIZE = 76
OUTLINE = 6
SHADOW = 3
# Alignment 2 = bottom-centre; MarginV lifts the text off the bottom edge into
# the lower-middle third, clear of Instagram's own UI overlay.
MARGIN_V = 470
MARGIN_H = 90

# Cue grouping: short bursts read far better on a phone than full sentences.
MAX_WORDS_PER_CUE = 5
MAX_CUE_SECONDS = 2.0
MAX_CUE_CHARS = 42
CUE_GAP_SECONDS = 0.55
SENTENCE_ENDS = ("।", ".", "?", "!")


def run(cmd: list[str], *, label: str) -> None:
    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-15:]
        print(f"\n[{label}] ffmpeg failed:", file=sys.stderr)
        print("  " + " ".join(shlex.quote(c) for c in cmd), file=sys.stderr)
        print("\n".join("  " + line for line in tail), file=sys.stderr)
        raise SystemExit(1)
    print(f"[{label}] done in {time.time() - started:.1f}s")


def ass_time(seconds: float) -> str:
    """ASS wants H:MM:SS.cc with centisecond precision."""
    if seconds < 0:
        seconds = 0.0
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def ass_escape(text: str) -> str:
    # Braces open override blocks in ASS, and a leading space is swallowed.
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").strip()


def collect_words(transcript: dict, start: float, end: float) -> list[dict]:
    """Words inside [start, end), rebased so the clip begins at t=0."""
    words: list[dict] = []
    for seg in transcript["segments"]:
        if seg["end"] <= start or seg["start"] >= end:
            continue
        for w in seg.get("words") or []:
            if w["end"] <= start or w["start"] >= end:
                continue
            words.append({
                "start": max(0.0, w["start"] - start),
                "end": min(end - start, w["end"] - start),
                "word": w["word"],
            })
    words.sort(key=lambda w: w["start"])
    return words


def group_cues(words: list[dict]) -> list[dict]:
    cues: list[dict] = []
    cur: list[dict] = []

    def flush() -> None:
        if not cur:
            return
        text = " ".join(w["word"] for w in cur).strip()
        if text:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": text})
        cur.clear()

    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            span = w["end"] - cur[0]["start"]
            chars = sum(len(x["word"]) + 1 for x in cur)
            if (
                gap > CUE_GAP_SECONDS
                or span > MAX_CUE_SECONDS
                or len(cur) >= MAX_WORDS_PER_CUE
                or chars > MAX_CUE_CHARS
                or cur[-1]["word"].endswith(SENTENCE_ENDS)
            ):
                flush()
        cur.append(w)
    flush()

    # A cue that ends exactly when the next begins can flicker; also enforce a
    # readable minimum on very short bursts.
    for i, cue in enumerate(cues):
        if cue["end"] - cue["start"] < 0.45:
            cue["end"] = cue["start"] + 0.45
        if i + 1 < len(cues):
            cue["end"] = min(cue["end"], cues[i + 1]["start"] - 0.02)
    return [c for c in cues if c["end"] > c["start"]]


def write_ass(cues: list[dict], path: Path, out_w: int, out_h: int) -> None:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {out_w}
PlayResY: {out_h}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Reel,{FONT},{FONT_SIZE},&H00FFFFFF,&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,1,{OUTLINE},{SHADOW},2,{MARGIN_H},{MARGIN_H},{MARGIN_V},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for cue in cues:
        text = ass_escape(cue["text"])
        lines.append(
            f"Dialogue: 0,{ass_time(cue['start'])},{ass_time(cue['end'])},Reel,,0,0,0,,{text}\n"
        )
    path.write_text("".join(lines), encoding="utf-8")


def build_filter(geom: dict, ass_path: Path, crop_x: int) -> str:
    lb = geom["letterbox_crop"]
    w, h = geom["window_w"], geom["window_h"]
    out_w, out_h = geom["out_w"], geom["out_h"]
    # libass resolves the path itself, so colons and backslashes need escaping
    # for ffmpeg's filtergraph parser.
    escaped = str(ass_path).replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'")
    return (
        f"crop={lb},"
        f"crop={w}:{h}:{crop_x}:0,"
        f"scale={out_w}:{out_h}:flags=lanczos,"
        f"setsar=1,"
        f"ass='{escaped}'"
    )


def render(clip: dict, cfg: dict, args: argparse.Namespace, root: Path) -> Path | None:
    geom = cfg["geometry"]
    slug = clip["slug"]
    start, end = float(clip["start"]), float(clip["end"])
    duration = end - start
    if args.preview:
        duration = min(duration, 6.0)

    out_dir = root / "output"
    ass_dir = root / "clips"
    out_dir.mkdir(exist_ok=True)
    ass_dir.mkdir(exist_ok=True)

    transcript = json.loads((root / cfg["transcript"]).read_text(encoding="utf-8"))
    words = collect_words(transcript, start, end)
    cues = group_cues(words)
    ass_path = ass_dir / f"{slug}.ass"
    write_ass(cues, ass_path, geom["out_w"], geom["out_h"])
    print(f"[{slug}] {len(words)} words -> {len(cues)} caption cues, {duration:.1f}s")

    if args.ass_only:
        return None

    crop_x = args.crop_x if args.crop_x is not None else geom["crop_x"]
    out_path = out_dir / (f"{slug}-preview.mp4" if args.preview else f"{slug}.mp4")

    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        # -ss before -i seeks fast; -copyts would misalign the rebased captions,
        # so timestamps are reset and the .ass is already clip-relative.
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(root / cfg["source"]),
        "-vf", build_filter(geom, ass_path, crop_x),
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v", "libx264",
        "-preset", "veryfast" if args.preview else "slow",
        "-crf", "23" if args.preview else "19",
        "-pix_fmt", "yuv420p",
        "-profile:v", "high",
        "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out_path),
    ]
    run(cmd, label=slug)
    return out_path


def write_captions_md(cfg: dict, clips: list[dict], root: Path) -> Path:
    lines = [
        "# Instagram Captions\n",
        f"\n**Episode:** {cfg['episode']}  ",
        f"\n**Guest:** {cfg['guest']} · **Host:** {cfg['host']}  ",
        f"\n**Full episode:** {cfg['youtube_url']}\n",
        "\nEach block below is ready to paste into Instagram.\n",
        "\n---\n",
    ]
    for i, clip in enumerate(clips, 1):
        length = float(clip["end"]) - float(clip["start"])
        lines.append(f"\n## {i}. {clip['title']}\n")
        lines.append(f"\n`output/{clip['slug']}.mp4` · {length:.1f}s\n")
        lines.append("\n```\n")
        lines.append(clip["caption"].strip() + "\n\n" + clip["hashtags"].strip() + "\n")
        lines.append("```\n")
        lines.append("\n---\n")

    path = root / "output" / "captions.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")
    return path


def preflight(root: Path, cfg: dict) -> None:
    """Fail early and clearly rather than part-way through a long render."""
    problems = []
    if not Path(FFMPEG).exists():
        problems.append(f"ffmpeg not found at {FFMPEG} (set FFMPEG_BIN)")
    else:
        caps = subprocess.run([FFMPEG, "-hide_banner", "-filters"],
                              capture_output=True, text=True).stdout
        if " ass " not in caps:
            problems.append(f"{FFMPEG} has no 'ass' filter — it was built without libass")
        if " loudnorm " not in caps:
            problems.append(f"{FFMPEG} has no 'loudnorm' filter")
    for key in ("source", "transcript"):
        if not (root / cfg[key]).exists():
            problems.append(f"missing {key}: {cfg[key]}")
    if problems:
        for p in problems:
            print(f"error: {p}", file=sys.stderr)
        raise SystemExit(1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=Path("clips.json"))
    ap.add_argument("--only", nargs="*", default=None,
                    help="render only clips whose slug contains one of these")
    ap.add_argument("--preview", action="store_true", help="6-second proof renders")
    ap.add_argument("--ass-only", action="store_true", help="write .ass files, skip encoding")
    ap.add_argument("--crop-x", type=int, default=None, help="override crop window left edge")
    args = ap.parse_args()

    root = args.config.resolve().parent
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    preflight(root, cfg)

    clips = cfg["clips"]
    if args.only:
        clips = [c for c in clips if any(token in c["slug"] for token in args.only)]
        if not clips:
            print("error: --only matched no clips", file=sys.stderr)
            return 1

    rendered = []
    for clip in clips:
        out = render(clip, cfg, args, root)
        if out:
            rendered.append(out)

    if not args.ass_only and not args.preview:
        md = write_captions_md(cfg, cfg["clips"], root)
        print(f"\nwrote {md.relative_to(root)}")

    if rendered:
        print(f"\n{len(rendered)} file(s) in output/:")
        for path in rendered:
            size = path.stat().st_size / 1e6
            print(f"  {path.name}  {size:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
