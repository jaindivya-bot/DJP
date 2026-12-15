"""Build burned-in captions (ASS) for a vertical reel.

Captions are generated from the episode transcript, re-flowed into short
two-line chunks and re-timed proportionally, so they read like hand-made
reel subtitles rather than a dump of YouTube's caption cues.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

Segment = dict[str, Any]

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},{primary},{highlight},{outline},&H64000000,-1,0,0,0,100,100,0,0,1,6,3,2,80,80,{margin_v},1
Style: Hook,{font},{hook_size},{primary},{primary},{outline},&HB4000000,-1,0,0,0,100,100,0,0,3,14,0,5,90,90,0,1
Style: Brand,{font},44,{highlight},{highlight},{outline},&H64000000,-1,0,0,0,100,100,2,0,1,4,2,8,60,60,110,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


def pick_font(text: str, latin_font: str, devanagari_font: str) -> str:
    """Devanagari needs a font that actually has the glyphs."""
    return devanagari_font if has_devanagari(text) else latin_font


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def flow(text: str, max_chars: int, max_lines: int = 2) -> list[str]:
    """Break a line of speech into chunks of at most `max_lines` short lines."""
    if has_devanagari(text):
        # Devanagari sets wider per character than Latin at the same size.
        max_chars = max(16, int(max_chars * 0.8))
    words = text.split()
    chunks: list[str] = []
    line_budget = max_chars * max_lines
    current: list[str] = []
    length = 0
    for word in words:
        extra = len(word) + (1 if current else 0)
        if current and length + extra > line_budget:
            chunks.append(" ".join(current))
            current, length = [word], len(word)
        else:
            current.append(word)
            length += extra
    if current:
        chunks.append(" ".join(current))
    return chunks or [text]


def _wrap(chunk: str, max_chars: int) -> str:
    """Insert ASS line breaks so a chunk sits on balanced lines."""
    if has_devanagari(chunk):
        max_chars = max(16, int(max_chars * 0.8))
    words = chunk.split()
    lines: list[str] = []
    current: list[str] = []
    for word in words:
        if current and len(" ".join(current + [word])) > max_chars:
            lines.append(" ".join(current))
            current = [word]
        else:
            current.append(word)
    if current:
        lines.append(" ".join(current))
    return "\\N".join(lines)


def caption_events(segments: list[Segment], clip_start: float, clip_end: float,
                   max_chars: int = 42) -> list[tuple[float, float, str]]:
    """(start, end, text) relative to the clip, re-flowed into readable chunks."""
    events: list[tuple[float, float, str]] = []
    for seg in segments:
        s = max(seg["start"], clip_start) - clip_start
        e = min(seg["end"], clip_end) - clip_start
        if e <= s:
            continue
        text = re.sub(r"\s+", " ", seg["text"]).strip()
        if not text:
            continue
        chunks = flow(text, max_chars)
        total_chars = sum(len(c) for c in chunks) or 1
        cursor = s
        span = e - s
        for chunk in chunks:
            share = span * (len(chunk) / total_chars)
            # a chunk needs long enough on screen to be readable
            share = max(share, 0.45)
            events.append((cursor, min(cursor + share, e if len(chunks) == 1 else cursor + share), chunk))
            cursor += share
    # keep events inside the clip and non-overlapping
    cleaned: list[tuple[float, float, str]] = []
    clip_len = clip_end - clip_start
    for start, end, text in events:
        start = max(0.0, min(start, clip_len))
        end = max(start + 0.3, min(end, clip_len))
        if cleaned and start < cleaned[-1][1]:
            prev_s, _, prev_t = cleaned[-1]
            cleaned[-1] = (prev_s, start, prev_t)
        cleaned.append((start, end, text))
    return [e for e in cleaned if e[1] > e[0]]


def build_ass(segments: list[Segment], clip_start: float, clip_end: float, *,
              width: int, height: int, font: str, size: int, primary: str,
              highlight: str, outline: str, margin_v: int, max_chars: int,
              hook: str = "", hook_seconds: float = 0.0,
              brand: str = "", devanagari_font: str = "") -> str:
    """Full ASS document for one clip."""
    if devanagari_font:
        spoken = " ".join(s["text"] for s in segments) + " " + hook
        font = pick_font(spoken, font, devanagari_font)
    head = ASS_HEADER.format(
        width=width, height=height, font=font, size=size,
        hook_size=int(size * 1.08), primary=primary, highlight=highlight,
        outline=outline, margin_v=margin_v,
    )
    lines = [head]

    if hook and hook_seconds > 0:
        hook_text = _wrap(_escape(hook.upper()), 24)
        # pinned in the upper third, above where captions sit
        lines.append(
            f"Dialogue: 1,{_ass_time(0)},{_ass_time(hook_seconds)},Hook,,0,0,0,"
            f",{{\\an5\\pos({width // 2},{int(height * 0.27)})\\fad(220,260)}}{hook_text}"
        )

    caption_start = hook_seconds if hook and hook_seconds > 0 else 0.0
    for start, end, text in caption_events(segments, clip_start, clip_end, max_chars):
        if end <= caption_start:
            continue
        start = max(start, caption_start)
        body = _wrap(_escape(text), max_chars)
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Caption,,0,0,0,,{body}"
        )

    if brand:
        lines.append(
            f"Dialogue: 2,{_ass_time(0)},{_ass_time(clip_end - clip_start)},Brand,,0,0,0,"
            f",{{\\alpha&H50&}}{_escape(brand)}"
        )
    return "\n".join(lines) + "\n"


def write_ass(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path
