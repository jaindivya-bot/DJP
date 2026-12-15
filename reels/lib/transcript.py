"""Transcript fetching, parsing and windowing."""

from __future__ import annotations

import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

Segment = dict[str, Any]  # {"start": float, "end": float, "text": str}


# ── parsing ───────────────────────────────────────────────────────────

_TS = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[.,](?P<ms>\d{1,3})"
)


def _ts_to_seconds(ts: str) -> float:
    m = _TS.search(ts)
    if not m:
        raise ValueError(f"unparseable timestamp: {ts!r}")
    ms = m.group("ms").ljust(3, "0")
    return (int(m.group("h")) * 3600 + int(m.group("m")) * 60
            + int(m.group("s")) + int(ms) / 1000.0)


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)          # vtt inline karaoke tags
    text = html.unescape(text)
    text = text.replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_vtt(content: str) -> list[Segment]:
    """Parse WebVTT or SRT into segments, dropping YouTube's rolling duplicates."""
    segments: list[Segment] = []
    blocks = re.split(r"\n\s*\n", content.replace("\r\n", "\n"))
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        cue = next((ln for ln in lines if "-->" in ln), None)
        if cue is None:
            continue
        start_raw, _, end_raw = cue.partition("-->")
        try:
            start = _ts_to_seconds(start_raw)
            end = _ts_to_seconds(end_raw)
        except ValueError:
            continue
        body = _clean(" ".join(lines[lines.index(cue) + 1:]))
        if not body:
            continue
        # YouTube auto-captions repeat the previous line as a scroll-up.
        if segments and body == segments[-1]["text"]:
            segments[-1]["end"] = max(segments[-1]["end"], end)
            continue
        if segments and body.startswith(segments[-1]["text"]):
            segments[-1]["end"] = start
            body = body[len(segments[-1]["text"]):].strip()
            if not body:
                continue
        segments.append({"start": start, "end": end, "text": body})
    return [s for s in segments if s["end"] > s["start"]]


def from_transcript_api(video_id: str, languages: list[str] | None = None) -> list[Segment]:
    """Use youtube-transcript-api when it is installed."""
    from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

    langs = languages or ["en", "en-IN", "hi"]
    try:  # library >= 1.0
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=langs)
        raw = [{"start": s.start, "duration": s.duration, "text": s.text} for s in fetched]
    except AttributeError:  # library < 1.0
        raw = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)
    out: list[Segment] = []
    for item in raw:
        text = _clean(item["text"])
        if not text or text.startswith("[") and text.endswith("]"):
            continue
        start = float(item["start"])
        out.append({"start": start, "end": start + float(item.get("duration", 2.0)), "text": text})
    return out


def from_ytdlp(video_url: str, workdir: Path, lang: str = "en") -> list[Segment]:
    """Fallback: let yt-dlp pull the subtitle track."""
    workdir.mkdir(parents=True, exist_ok=True)
    stem = workdir / "subs"
    subprocess.run(
        ["yt-dlp", "--skip-download", "--write-auto-subs", "--write-subs",
         "--sub-langs", f"{lang}.*,{lang}", "--sub-format", "vtt",
         "-o", str(stem), video_url],
        check=True, capture_output=True, text=True,
    )
    files = sorted(workdir.glob("subs*.vtt"))
    if not files:
        raise RuntimeError(f"yt-dlp produced no subtitles for {video_url}")
    return parse_vtt(files[0].read_text(encoding="utf-8", errors="replace"))


def fetch(video_id: str, video_url: str, workdir: Path) -> list[Segment]:
    """Best available transcript, API first then yt-dlp."""
    errors = []
    try:
        segments = from_transcript_api(video_id)
        if segments:
            return segments
        errors.append("transcript-api returned nothing")
    except Exception as exc:  # noqa: BLE001 - fall through to yt-dlp
        errors.append(f"transcript-api: {exc}")
    try:
        return from_ytdlp(video_url, workdir)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"yt-dlp: {exc}")
    raise RuntimeError("could not fetch a transcript — " + "; ".join(errors))


# ── views over a transcript ───────────────────────────────────────────

def save(segments: list[Segment], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(segments, indent=1), encoding="utf-8")


def load(path: Path) -> list[Segment]:
    return json.loads(path.read_text(encoding="utf-8"))


def window(segments: list[Segment], start: float, end: float) -> list[Segment]:
    """Segments overlapping [start, end), clamped to the window."""
    out: list[Segment] = []
    for s in segments:
        if s["end"] <= start or s["start"] >= end:
            continue
        out.append({
            "start": max(s["start"], start),
            "end": min(s["end"], end),
            "text": s["text"],
        })
    return out


def snap_to_segments(segments: list[Segment], start: float, end: float) -> tuple[float, float]:
    """Nudge a cut onto the nearest segment boundaries so it starts and ends on a sentence."""
    if not segments:
        return start, end
    starts = [s["start"] for s in segments]
    ends = [s["end"] for s in segments]
    best_start = min(starts, key=lambda v: abs(v - start))
    best_end = min(ends, key=lambda v: abs(v - end))
    if abs(best_start - start) > 2.5:
        best_start = start
    if abs(best_end - end) > 2.5:
        best_end = end
    return (best_start, best_end) if best_end > best_start else (start, end)


def to_timestamped_text(segments: list[Segment], every: float = 15.0) -> str:
    """Compact transcript with periodic [mm:ss] markers, for the model to read."""
    lines: list[str] = []
    next_mark = 0.0
    buf: list[str] = []
    for s in segments:
        if s["start"] >= next_mark:
            if buf:
                lines.append(" ".join(buf))
                buf = []
            mins, secs = divmod(int(s["start"]), 60)
            buf.append(f"[{mins:02d}:{secs:02d}]")
            next_mark = s["start"] + every
        buf.append(s["text"])
    if buf:
        lines.append(" ".join(buf))
    return "\n".join(lines)


def text_between(segments: list[Segment], start: float, end: float) -> str:
    return " ".join(s["text"] for s in window(segments, start, end)).strip()


def total_duration(segments: list[Segment]) -> float:
    return max((s["end"] for s in segments), default=0.0)
