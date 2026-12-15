#!/usr/bin/env python3
"""Step 4 — cut each approved clip to 1080x1920 and burn the captions in.

Usage:
    python step4_render_reels.py <slug>
    python step4_render_reels.py <slug> --layout blur --only 1 3
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import reels_config as cfg

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},{primary},{primary},{outline},&H64000000,-1,0,0,0,100,100,0,0,1,{ow},{shadow},2,80,80,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, Effect, Text
"""


def pick_font():
    try:
        installed = subprocess.run(["fc-list", ":", "family"], capture_output=True,
                                   text=True, timeout=20).stdout.lower()
    except Exception:  # noqa: BLE001 — no fontconfig, trust the configured name
        return cfg.CAPTION_FONT
    for name in [cfg.CAPTION_FONT, *cfg.CAPTION_FONT_FALLBACKS]:
        if name.lower() in installed:
            return name
    return cfg.CAPTION_FONT_FALLBACKS[-1]


def ass_time(seconds: float) -> str:
    seconds = max(seconds, 0)
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


def words_in_range(transcript, start, end):
    words = []
    for seg in transcript["segments"]:
        if seg["end"] < start or seg["start"] > end:
            continue
        for word in seg.get("words", []):
            if word["end"] > start and word["start"] < end:
                words.append(word)
    if words:
        return words
    # No word timestamps (e.g. a transcript from openai-whisper): fall back to
    # segment-level timing so captions still appear.
    return [{"start": s["start"], "end": s["end"], "word": s["text"]}
            for s in transcript["segments"]
            if s["end"] > start and s["start"] < end]


def build_ass(transcript, clip, path: Path):
    per_line = cfg.CAPTION_WORDS_PER_LINE
    per_cue = per_line * cfg.CAPTION_MAX_LINES
    words = words_in_range(transcript, clip["start"], clip["end"])

    events = []
    for i in range(0, len(words), per_cue):
        chunk = words[i:i + per_cue]
        if not chunk:
            continue
        start = max(chunk[0]["start"] - clip["start"], 0)
        end = min(chunk[-1]["end"] - clip["start"], clip["end"] - clip["start"])
        if end <= start:
            end = start + 0.4
        tokens = [w["word"].strip() for w in chunk if w["word"].strip()]
        lines = [" ".join(tokens[j:j + per_line]) for j in range(0, len(tokens), per_line)]
        text = r"\N".join(lines).replace("{", "(").replace("}", ")")
        # 9 ASS fields: Layer, Start, End, Style, Name, MarginL, MarginR, Effect, Text
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,,{text}")

    path.write_text(
        ASS_HEADER.format(
            w=cfg.OUT_WIDTH, h=cfg.OUT_HEIGHT, font=pick_font(),
            size=cfg.CAPTION_FONT_SIZE, primary=cfg.CAPTION_PRIMARY,
            outline=cfg.CAPTION_OUTLINE, ow=cfg.CAPTION_OUTLINE_WIDTH,
            shadow=cfg.CAPTION_SHADOW, mv=cfg.CAPTION_MARGIN_V,
        ) + "\n".join(events) + "\n"
    )
    return path, len(events)


def filter_chain(ass_path: Path, layout: str) -> str:
    w, h = cfg.OUT_WIDTH, cfg.OUT_HEIGHT
    # libass needs the filename escaped for ffmpeg's filter parser.
    escaped = str(ass_path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    subs = f"ass='{escaped}'"

    if layout == "blur":
        # Video fitted whole, over a blurred fill of itself.
        return (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},gblur=sigma=40,eq=brightness=-0.12[bgb];"
            f"[fg]scale={w}:-2:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,{subs},format=yuv420p"
        )
    # Default: centre crop, which keeps the speaker filling the frame.
    return (
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},{subs},format=yuv420p"
    )


def render_clip(video: Path, transcript, clip, layout: str, slug: str, force=False):
    out = cfg.RENDER_DIR / clip["output"]
    if out.exists() and not force:
        print(f"[step4] Already rendered: {out.name}")
        return out

    ass_path = cfg.SUBS_DIR / f"{slug}_reel{clip['index']:02d}.ass"
    _, cue_count = build_ass(transcript, clip, ass_path)

    duration = clip["end"] - clip["start"]
    print(f"[step4] Reel {clip['index']:02d} — {clip['title'][:50]} "
          f"({duration:.0f}s, {cue_count} caption cues)")

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y",
        "-ss", f"{clip['start']:.3f}", "-t", f"{duration:.3f}", "-i", str(video),
        "-filter_complex", filter_chain(ass_path, layout),
        "-c:v", "libx264", "-preset", cfg.VIDEO_PRESET, "-crf", str(cfg.VIDEO_CRF),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", cfg.AUDIO_BITRATE, "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out),
    ]
    subprocess.run(cmd, check=True)
    print(f"[step4] -> {out}")
    return out


def run(slug, layout="crop", only=None, force=False):
    cfg.ensure_dirs()
    plan_path = cfg.CLIPS_DIR / f"{slug}_clips.json"
    if not plan_path.exists():
        raise SystemExit(f"No clip plan at {plan_path}. Run step3_select_clips.py first.")
    plan = json.loads(plan_path.read_text())
    transcript = json.loads((cfg.TRANSCRIPT_DIR / f"{slug}.json").read_text())

    video = Path(plan.get("video") or transcript.get("video") or "")
    if not video.exists():
        raise SystemExit(f"Source video not found: {video}")

    clips = [c for c in plan["clips"] if c.get("approved", True)]
    if only:
        clips = [c for c in clips if c["index"] in only]
    if not clips:
        raise SystemExit("No approved clips to render.")

    outputs = []
    for clip in clips:
        outputs.append(render_clip(video, transcript, clip, layout, slug, force=force))

    print(f"\n[step4] Done — {len(outputs)} reels in {cfg.RENDER_DIR}")
    for path in outputs:
        print(f"        {path.name}")
    return outputs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("slug")
    ap.add_argument("--layout", choices=["crop", "blur"], default="crop",
                    help="crop = centre crop (default); blur = whole frame over a blurred fill")
    ap.add_argument("--only", type=int, nargs="+", help="render only these clip numbers")
    ap.add_argument("--force", action="store_true", help="re-render clips that already exist")
    args = ap.parse_args()
    try:
        run(args.slug, layout=args.layout, only=args.only, force=args.force)
    except subprocess.CalledProcessError as exc:
        print(f"[step4] ffmpeg failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
