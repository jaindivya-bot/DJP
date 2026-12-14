"""Step 2 — find the moments in an episode that deserve to be reels."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import config
from ..lib import ledger, llm
from ..lib import transcript as tx
from ..lib.paths import episode_dir, episode_work_dir

SYSTEM = (
    "You are a short-form video editor for a top Indian podcast. You find the "
    "moments in a long interview that stop a thumb mid-scroll. You reply with "
    "valid JSON and nothing else."
)

PROMPT = """Below is the timestamped transcript of one episode of {brand}, hosted by Divya Jain.

EPISODE: {title}
{guest_line}
RUNTIME: about {minutes} minutes

Your job: choose the {count} best standalone moments to cut into Instagram Reels.

What makes a moment work as a reel:
- It opens on a line that is gripping on its own — a claim, a number, a confession, a contrarian take or a sharp question. Never open mid-sentence or on filler.
- It resolves. The viewer gets the payoff inside the clip; nothing important is left hanging.
- It is understandable with zero context about the episode or the guest.
- It makes one point, not three.
- Strong candidates: counter-intuitive advice, a specific number or amount, a personal failure or turning point, a myth being broken, a disagreement, a practical how-to someone could use today.
- Weak candidates: introductions, pleasantries, sponsor reads, long setup, inside jokes, anything needing a visual you don't have.

This show is mostly Hinglish and the transcript may be auto-generated, so it
will contain transliteration, missing words and markers like [संगीत] or
[हंसी]. Judge a moment on what is being said, not on how cleanly it was
transcribed. Never choose a window whose transcript is mostly such markers,
single words or silence — there is nothing there to caption.

Rules:
- Each moment must be between {min_s:.0f} and {max_s:.0f} seconds long. Aim for 30-55s.
- Spread the picks across the whole episode; do not take them all from one stretch.
- Moments must not overlap each other.
- `start_seconds` and `end_seconds` are absolute seconds into the episode. Use the [mm:ss] markers to locate them and be precise — a clip starting two seconds late ruins the hook.
- `hook` is the on-screen title card: max 7 words, no hashtags, no emoji, written as a scroll-stopper. Write the hook in English even when the clip is spoken in Hindi or Hinglish — it has to be readable at a glance by someone scrolling.
- `quote` is the single strongest sentence actually said inside the window, copied verbatim in the language it was said in.
- `score` is 1-10, how likely this is to travel on Instagram.

Return a JSON array of exactly {count} objects, best first:
[
  {{
    "start_seconds": 912.0,
    "end_seconds": 958.0,
    "hook": "Why Your First Crore Is The Hardest",
    "quote": "...",
    "topic": "short topic, 2-4 words",
    "pillar": "one of: {pillars}",
    "score": 8.5,
    "rationale": "one sentence on why this travels"
  }}
]

TRANSCRIPT:
{transcript}
"""


# ── validation ────────────────────────────────────────────────────────

def _overlaps(a: tuple[float, float], b: tuple[float, float], max_frac: float) -> bool:
    overlap = min(a[1], b[1]) - max(a[0], b[0])
    if overlap <= 0:
        return False
    shorter = min(a[1] - a[0], b[1] - b[0]) or 1.0
    return (overlap / shorter) > max_frac


def _clean_hook(raw: str) -> str:
    hook = re.sub(r"[#*_`]+", "", str(raw or "")).strip().strip('"')
    hook = re.sub(r"\s+", " ", hook)
    words = hook.split()
    return " ".join(words[:9])


def validate(candidates: list[dict[str, Any]], segments: list[tx.Segment],
             episode_duration: float, *, taken: list[tuple[float, float]] | None = None,
             verbose: bool = True) -> list[dict[str, Any]]:
    """Clamp, snap, de-overlap and drop anything unusable."""
    taken = list(taken or [])
    accepted: list[dict[str, Any]] = []
    for cand in sorted(candidates, key=lambda c: -float(c.get("score") or 0)):
        try:
            start = float(cand["start_seconds"])
            end = float(cand["end_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue

        start, end = tx.snap_to_segments(segments, start, end)
        start = max(0.0, start - config.CLIP_LEAD_IN)
        end = end + config.CLIP_TAIL_OUT
        if episode_duration:
            end = min(end, episode_duration)
        length = end - start

        if length < config.CLIP_MIN_SECONDS:
            if verbose:
                print(f"    drop  {_clean_hook(cand.get('hook'))!r}: {length:.0f}s is too short")
            continue
        if length > config.CLIP_MAX_SECONDS:
            end = start + config.CLIP_MAX_SECONDS
            length = config.CLIP_MAX_SECONDS
        if not tx.text_between(segments, start, end):
            if verbose:
                print(f"    drop  {_clean_hook(cand.get('hook'))!r}: no transcript in that window")
            continue
        if any(_overlaps((start, end), w, config.MAX_MOMENT_OVERLAP)
               for w in taken + [(a["start_s"], a["end_s"]) for a in accepted]):
            if verbose:
                print(f"    drop  {_clean_hook(cand.get('hook'))!r}: overlaps a clip we already have")
            continue

        accepted.append({
            "start_s": round(start, 2),
            "end_s": round(end, 2),
            "duration_s": round(length, 2),
            "hook": _clean_hook(cand.get("hook")) or "Watch this",
            "quote": str(cand.get("quote") or "").strip(),
            "topic": str(cand.get("topic") or "").strip(),
            "pillar": str(cand.get("pillar") or "").strip(),
            "score": float(cand.get("score") or 5.0),
            "rationale": str(cand.get("rationale") or "").strip(),
        })
    accepted.sort(key=lambda m: m["start_s"])
    return accepted


# ── selection ─────────────────────────────────────────────────────────

def _heuristic(segments: list[tx.Segment], count: int,
               episode_duration: float) -> list[dict[str, Any]]:
    """Offline fallback: score windows on signal words so the pipeline still runs."""
    strong = re.compile(
        r"\b(crore|lakh|percent|%|rupees|never|always|biggest|mistake|secret|truth|"
        r"nobody|everyone|the reason|i failed|i lost|i learned|most people|"
        r"the problem|here's|first thing|number one)\b", re.I)
    windows: list[dict[str, Any]] = []
    target = (config.CLIP_MIN_SECONDS + config.CLIP_MAX_SECONDS) / 2
    step = max(target / 2, 10.0)
    t = 0.0
    while t + target <= (episode_duration or tx.total_duration(segments)):
        text = tx.text_between(segments, t, t + target)
        if text:
            hits = len(strong.findall(text))
            windows.append({
                "start_seconds": t, "end_seconds": t + target,
                "hook": " ".join(text.split()[:7]),
                "quote": text[:240], "topic": "", "pillar": "",
                "score": hits + len(text) / 2000.0,
                "rationale": "heuristic pick (no ANTHROPIC_API_KEY set)",
            })
        t += step
    windows.sort(key=lambda w: -w["score"])
    return windows[: count * 3]


def select(episode: dict[str, Any], segments: list[tx.Segment], count: int,
           *, taken: list[tuple[float, float]] | None = None,
           verbose: bool = True) -> list[dict[str, Any]]:
    duration = float(episode.get("duration_s") or tx.total_duration(segments))
    guest = episode.get("guest") or ""
    prompt = PROMPT.format(
        brand=config.BRAND_NAME,
        title=episode.get("title", ""),
        guest_line=f"GUEST: {guest}" if guest else "",
        minutes=int(duration // 60),
        count=count,
        min_s=config.CLIP_MIN_SECONDS,
        max_s=config.CLIP_MAX_SECONDS,
        pillars=", ".join(config.CONTENT_PILLARS),
        transcript=tx.to_timestamped_text(segments),
    )
    try:
        raw = llm.ask_json(prompt, system=SYSTEM, api_key=config.ANTHROPIC_API_KEY,
                           model=config.CLAUDE_MODEL)
        candidates = raw if isinstance(raw, list) else raw.get("moments", [])
        source = "claude"
    except llm.LLMUnavailable as exc:
        if verbose:
            print(f"  ! {exc}")
            print("  ! falling back to heuristic selection")
        candidates = _heuristic(segments, count, duration)
        source = "heuristic"

    moments = validate(candidates, segments, duration, taken=taken, verbose=verbose)
    for m in moments:
        m["selected_by"] = source
    return moments[:count]


def run(episode: dict[str, Any], *, count: int | None = None,
        force: bool = False, verbose: bool = True) -> list[dict[str, Any]]:
    vid = episode["video_id"]
    count = count or config.CLIPS_PER_EPISODE
    work = episode_work_dir(vid)
    work.mkdir(parents=True, exist_ok=True)
    moments_path = work / "moments.json"

    if moments_path.exists() and not force:
        moments = json.loads(moments_path.read_text(encoding="utf-8"))
        if verbose:
            print(f"  {len(moments)} moments (cached — use --force to re-select)")
        return moments

    segments = tx.load(Path(episode["transcript_path"]))
    with ledger.connect() as conn:
        taken = ledger.posted_moment_windows(conn, vid)
    moments = select(episode, segments, count, taken=taken, verbose=verbose)

    for idx, m in enumerate(moments, start=1):
        m["id"] = f"{vid}-{idx:02d}"
        m["idx"] = idx
        m["video_id"] = vid

    with ledger.connect() as conn:
        ledger.record_episode(conn, episode)
        for m in moments:
            ledger.record_moment(conn, m)

    moments_path.write_text(json.dumps(moments, indent=2), encoding="utf-8")
    if verbose:
        for m in moments:
            mins, secs = divmod(int(m["start_s"]), 60)
            print(f"  [{mins:02d}:{secs:02d}] {m['duration_s']:>5.1f}s  "
                  f"score {m['score']:>4.1f}  {m['hook']}")
    return moments
