#!/usr/bin/env python3
"""Step 3 — propose Reel-sized clips from the transcript, then stop for review.

This is the pipeline's checkpoint. It writes a clip plan (JSON) plus a readable
markdown summary and then exits; nothing is rendered until you approve the plan
and run step 4.

Usage:
    python step3_select_clips.py <slug-or-url>
    python step3_select_clips.py <slug> --count 8 --no-claude
"""

import argparse
import json
import re
import sys
from pathlib import Path

import reels_config as cfg
from step2_fetch import episode_slug

# Phrases that tend to open a self-contained, shareable moment.
HOOK_PATTERNS = [
    r"\bthe (?:biggest|hardest|worst|best|real|whole) \w+",
    r"\b(?:most people|everyone|nobody|no one) (?:think|thinks|believe|believes|does|gets)",
    r"\bhere'?s (?:the|why|what|how)",
    r"\bthe (?:truth|problem|mistake|secret|reason) (?:is|about|with)",
    r"\bi (?:learned|realised|realized|used to|never|always)\b",
    r"\bwhat (?:changed|nobody|most people)\b",
    r"\byou (?:have to|need to|should never|don'?t have to)\b",
    r"\bif you (?:want|are|'re)\b",
    r"\bthat'?s when i\b",
    r"\bturns out\b",
    r"\blet me (?:tell|explain)\b",
]
FILLER_WORDS = {"um", "uh", "like", "you know", "i mean", "sort of", "kind of", "right?"}
SENTENCE_END = re.compile(r"[.!?]\s*$")


def load_transcript(slug: str) -> dict:
    path = cfg.TRANSCRIPT_DIR / f"{slug}.json"
    if not path.exists():
        raise SystemExit(f"No transcript at {path}. Run step2_fetch.py first.")
    return json.loads(path.read_text())


# ── Heuristic candidate scoring ───────────────────────────────────────

def build_candidates(segments, min_s, max_s):
    """Every window of consecutive segments that lands inside the length window
    and ends on a sentence boundary."""
    candidates = []
    for i, seg in enumerate(segments):
        for j in range(i, len(segments)):
            start, end = seg["start"], segments[j]["end"]
            length = end - start
            if length < min_s:
                continue
            if length > max_s:
                break
            text = " ".join(s["text"] for s in segments[i:j + 1]).strip()
            if not SENTENCE_END.search(text):
                continue
            candidates.append({
                "start": round(start, 2),
                "end": round(end, 2),
                "duration": round(length, 2),
                "segment_range": [i, j],
                "text": text,
            })
    return candidates


def score(candidate) -> float:
    text = candidate["text"]
    lower = text.lower()
    words = lower.split()
    if not words:
        return 0.0

    points = 0.0
    points += 3.0 * sum(bool(re.search(p, lower)) for p in HOOK_PATTERNS)
    points += 1.5 * min(text.count("?"), 3)                     # questions land well
    points += 1.0 * min(len(re.findall(r"\b\d[\d,.]*\b", text)), 4)  # concrete numbers
    points += 2.0 if SENTENCE_END.search(text) else 0.0         # finishes a thought

    wps = len(words) / max(candidate["duration"], 1)
    points += 2.0 if 2.0 <= wps <= 3.6 else -1.0                # not a pause, not a ramble

    filler = sum(lower.count(f) for f in FILLER_WORDS)
    points -= 0.4 * filler

    # Mid-length clips travel best on Reels.
    if 25 <= candidate["duration"] <= 45:
        points += 1.5

    return round(points, 2)


def dedupe(candidates, want):
    """Highest scoring clips that do not overlap each other."""
    chosen = []
    for cand in sorted(candidates, key=lambda c: -c["score"]):
        if all(cand["end"] <= c["start"] or cand["start"] >= c["end"] for c in chosen):
            chosen.append(cand)
        if len(chosen) >= want:
            break
    return sorted(chosen, key=lambda c: c["start"])


def headline(text: str) -> str:
    first = re.split(r"(?<=[.!?])\s", text.strip())[0]
    return (first[:70].rstrip() + "…") if len(first) > 70 else first


# ── Optional: let Claude pick from the shortlist ──────────────────────

def refine_with_claude(candidates, want, duration):
    """Ask Claude to pick and title the clips. Returns None if unavailable."""
    if not cfg.ANTHROPIC_API_KEY:
        return None
    try:
        import anthropic
    except ImportError:
        print("[step3] anthropic package not installed — using heuristic picks")
        return None

    shortlist = sorted(candidates, key=lambda c: -c["score"])[:40]
    payload = [
        {"id": n, "start": c["start"], "duration": c["duration"], "text": c["text"]}
        for n, c in enumerate(shortlist)
    ]
    prompt = (
        f"These are candidate clips from a {duration/60:.0f}-minute podcast episode, "
        f"already filtered to {cfg.MIN_CLIP_SECONDS:.0f}-{cfg.MAX_CLIP_SECONDS:.0f} seconds each.\n\n"
        f"Pick the {want} that would work best as standalone Instagram Reels. A good pick "
        "makes sense with no context, opens with a hook in its first sentence, and finishes "
        "its thought. Prefer clips that do not overlap.\n\n"
        "Reply with JSON only: a list of objects with keys \"id\", \"title\" (max 8 words), "
        "\"hook\" (the opening line as it will be read on screen), and \"why\" (one sentence).\n\n"
        + json.dumps(payload, indent=1)
    )

    client = anthropic.Anthropic(api_key=cfg.ANTHROPIC_API_KEY)
    message = client.messages.create(
        model=cfg.CLAUDE_MODEL,
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = "".join(b.text for b in message.content if b.type == "text")
    match = re.search(r"\[.*\]", raw, re.S)
    if not match:
        print("[step3] Could not parse Claude's reply — using heuristic picks")
        return None

    picks = []
    for item in json.loads(match.group(0)):
        idx = item.get("id")
        if not isinstance(idx, int) or not 0 <= idx < len(shortlist):
            continue
        clip = dict(shortlist[idx])
        clip["title"] = item.get("title") or headline(clip["text"])
        clip["why"] = item.get("why", "")
        clip["picked_by"] = "claude"
        picks.append(clip)
    return sorted(picks, key=lambda c: c["start"]) or None


# ── Main ──────────────────────────────────────────────────────────────

def run(slug, count=None, use_claude=True, min_s=None, max_s=None):
    cfg.ensure_dirs()
    want = count or cfg.TARGET_CLIP_COUNT
    min_s = min_s or cfg.MIN_CLIP_SECONDS
    max_s = max_s or cfg.MAX_CLIP_SECONDS

    data = load_transcript(slug)
    segments = data["segments"]
    print(f"[step3] {len(segments)} segments, {data['duration']/60:.1f} min")

    candidates = build_candidates(segments, min_s, max_s)
    if not candidates:
        raise SystemExit(
            f"No candidate windows between {min_s:.0f}s and {max_s:.0f}s. "
            "Try widening --min/--max."
        )
    for cand in candidates:
        cand["score"] = score(cand)
    print(f"[step3] {len(candidates)} candidate windows scored")

    clips = refine_with_claude(candidates, want, data["duration"]) if use_claude else None
    if clips is None:
        clips = dedupe(candidates, want)
        for clip in clips:
            clip["title"] = headline(clip["text"])
            clip["why"] = f"heuristic score {clip['score']}"
            clip["picked_by"] = "heuristic"

    for n, clip in enumerate(clips, 1):
        clip["index"] = n
        clip["output"] = f"{slug}_reel{n:02d}.mp4"
        clip["approved"] = True   # set false to skip a clip in step 4

    plan = {
        "slug": slug,
        "video": data.get("video"),
        "episode_duration": data["duration"],
        "selected_by": clips[0]["picked_by"],
        "clips": clips,
    }
    plan_path = cfg.CLIPS_DIR / f"{slug}_clips.json"
    plan_path.write_text(json.dumps(plan, indent=2))

    lines = [f"# Clip plan — {slug}", "",
             f"Episode length: {data['duration']/60:.1f} min · "
             f"{len(clips)} clips selected by {plan['selected_by']}", "",
             "Edit `%s` to change times, titles, or set `\"approved\": false` "
             "on a clip you don't want, then run step 4." % plan_path.name, ""]
    for clip in clips:
        m, s = divmod(int(clip["start"]), 60)
        em, es = divmod(int(clip["end"]), 60)
        lines += [f"## {clip['index']}. {clip['title']}",
                  f"**{m}:{s:02d} – {em}:{es:02d}** ({clip['duration']:.0f}s) · {clip['why']}",
                  "", f"> {clip['text']}", ""]
    review_path = cfg.CLIPS_DIR / f"{slug}_clips.md"
    review_path.write_text("\n".join(lines))

    print(f"\n[step3] Clip plan:   {plan_path}")
    print(f"[step3] For review:  {review_path}")
    print("\n[step3] Stopping here for review. Nothing has been rendered yet.")
    print("        When the plan looks right:  python step4_render_reels.py " + slug)
    return plan


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("slug", help="episode slug or the original YouTube URL")
    ap.add_argument("--count", type=int, help="how many clips to propose")
    ap.add_argument("--min", type=float, dest="min_s", help="minimum clip seconds")
    ap.add_argument("--max", type=float, dest="max_s", help="maximum clip seconds")
    ap.add_argument("--no-claude", action="store_true", help="heuristic selection only")
    args = ap.parse_args()
    slug = args.slug if (cfg.TRANSCRIPT_DIR / f"{args.slug}.json").exists() else episode_slug(args.slug)
    run(slug, count=args.count, use_claude=not args.no_claude,
        min_s=args.min_s, max_s=args.max_s)


if __name__ == "__main__":
    main()
