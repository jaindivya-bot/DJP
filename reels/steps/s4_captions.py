"""Step 4 — write an Instagram caption per clip, in each fan page's voice."""

from __future__ import annotations

import json
import re
from typing import Any

from .. import config
from ..config import Page
from ..lib import llm
from ..lib.paths import episode_work_dir

SYSTEM = ("You write Instagram captions for Indian audiences aged 18-35. You reply "
          "with valid JSON and nothing else.")

PROMPT = """Write one Instagram Reel caption for each page listed below. All pages are
posting the SAME clip from {brand}.

CLIP
Hook on screen: {hook}
Topic: {topic}
Best line in the clip: "{quote}"
From the episode: {title}
{guest_line}

PAGES
{pages_block}

Rules for every caption:
- First line is the scroll-stopper and must work alone in the collapsed preview. Under 90 characters.
- Then 2-4 short lines of value. Give away the insight; do not tease it.
- Then the page's own call to action, in that page's voice.
- Then the page's hashtags on their own final line, nothing else after.
- Write in that page's register. The pages must not sound like copies of each other — change the angle, the opening and the example, not just the words.
- Natural Indian English. Hinglish is fine where the page's voice calls for it.
- No clickbait that the clip does not deliver. No "link in bio" unless the page's CTA says so.
- At most 2 emoji in the whole caption. No emoji in the first line.
- Under 1800 characters.

Return JSON mapping each page handle to its caption:
{{"handle_one": "caption text...", "handle_two": "caption text..."}}
"""


def _fallback(clip: dict[str, Any], moment: dict[str, Any], page: Page,
              episode: dict[str, Any]) -> str:
    """Deterministic caption used when no API key is configured."""
    quote = (moment.get("quote") or "").strip().strip('"')
    if len(quote) > 180:
        quote = quote[:177].rsplit(" ", 1)[0] + "..."
    lines = [moment["hook"].rstrip(".")]
    if quote:
        lines += ["", f'"{quote}"']
    lines += ["", f"From {episode.get('title', config.BRAND_NAME)}"]
    if page.credit_line:
        lines.append(page.credit_line)
    if page.cta:
        lines += ["", page.cta]
    tags = page.hashtags or ["divyajainpodcast", "podcastclips", "indianpodcast"]
    lines += ["", " ".join("#" + t.lstrip("#") for t in tags)]
    return "\n".join(lines)


def _page_block(pages: list[Page]) -> str:
    out = []
    for p in pages:
        bits = [f"- handle: {p.handle}"]
        if p.label:
            bits.append(f"  what it is: {p.label}")
        if p.persona:
            bits.append(f"  voice: {p.persona}")
        if p.topics:
            bits.append(f"  it posts about: {', '.join(p.topics)}")
        if p.cta:
            bits.append(f"  call to action: {p.cta}")
        if p.credit_line:
            bits.append(f"  must credit: {p.credit_line}")
        tags = p.hashtags or []
        bits.append(f"  hashtags to end with: {' '.join('#' + t.lstrip('#') for t in tags)}"
                    if tags else "  hashtags: pick 8-12 relevant ones")
        out.append("\n".join(bits))
    return "\n\n".join(out)


def _tidy(caption: str, page: Page) -> str:
    caption = re.sub(r"\n{3,}", "\n\n", str(caption or "").strip())
    if page.hashtags:
        wanted = {t.lstrip("#").lower() for t in page.hashtags}
        present = {t.lstrip("#").lower() for t in re.findall(r"#\w+", caption)}
        missing = [t for t in page.hashtags if t.lstrip("#").lower() not in present]
        if missing and len(present) < 4:
            caption += "\n" + " ".join("#" + t.lstrip("#") for t in missing)
    return caption[:2200]


def for_clip(clip: dict[str, Any], moment: dict[str, Any], episode: dict[str, Any],
             pages: list[Page], *, verbose: bool = True) -> dict[str, str]:
    guest = episode.get("guest") or ""
    prompt = PROMPT.format(
        brand=config.BRAND_NAME,
        hook=moment["hook"],
        topic=moment.get("topic") or moment.get("pillar") or "general",
        quote=(moment.get("quote") or "")[:400],
        title=episode.get("title", ""),
        guest_line=f"Guest: {guest}" if guest else "",
        pages_block=_page_block(pages),
    )
    try:
        raw = llm.ask_json(prompt, system=SYSTEM, api_key=config.ANTHROPIC_API_KEY,
                           model=config.CLAUDE_MODEL, max_tokens=4000, temperature=0.8)
    except (llm.LLMUnavailable, ValueError) as exc:
        if verbose:
            print(f"    ! caption model unavailable ({exc}) — using templates")
        return {p.handle: _fallback(clip, moment, p, episode) for p in pages}

    out: dict[str, str] = {}
    for p in pages:
        caption = raw.get(p.handle) or raw.get("@" + p.handle) or ""
        out[p.handle] = _tidy(caption, p) if caption else _fallback(clip, moment, p, episode)
    return out


def run(episode: dict[str, Any], clips: list[dict[str, Any]],
        moments: list[dict[str, Any]], pages: list[Page], *,
        force: bool = False, verbose: bool = True) -> dict[str, dict[str, str]]:
    work = episode_work_dir(episode["video_id"])
    work.mkdir(parents=True, exist_ok=True)
    path = work / "captions.json"
    cache: dict[str, dict[str, str]] = {}
    if path.exists() and not force:
        cache = json.loads(path.read_text(encoding="utf-8"))

    by_id = {m["id"]: m for m in moments}
    for clip in clips:
        have = cache.get(clip["id"], {})
        if all(p.handle in have for p in pages):
            continue
        moment = by_id.get(clip["id"])
        if not moment:
            continue
        cache[clip["id"]] = for_clip(clip, moment, episode, pages, verbose=verbose)
        if verbose:
            print(f"    ✓ captions for {clip['id']} × {len(pages)} page(s)")

    path.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    return cache
