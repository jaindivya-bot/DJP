"""Step 5 — decide which clip goes to which page, and when.

The goal is wider distribution without any page looking like a bot: each page
gets the clips that suit its niche, the same clip never lands on two pages at
the same hour, and no page exceeds its own daily cap.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta
from typing import Any

from .. import config
from ..config import Page
from ..lib import ledger
from ..lib.paths import REVIEW_DIR, episode_work_dir

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore


def _now_local() -> datetime:
    if ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo(config.TIMEZONE))
        except Exception:
            pass
    return datetime.now()


def _slot_times(start: datetime, days: int = 21) -> list[datetime]:
    """Every posting slot from `start` forward, in order."""
    slots: list[datetime] = []
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    for offset in range(days):
        for raw in config.POST_SLOTS:
            hour, _, minute = raw.partition(":")
            try:
                when = (day + timedelta(days=offset)).replace(
                    hour=int(hour), minute=int(minute or 0))
            except ValueError:
                continue
            if when > start:
                slots.append(when)
    return sorted(slots)


def affinity(moment: dict[str, Any], page: Page) -> float:
    """How well a clip suits a page: topic match first, then raw clip quality."""
    score = float(moment.get("score") or 5.0)
    if not page.topics:
        return score
    haystack = " ".join(str(moment.get(k) or "") for k in ("topic", "pillar", "hook", "quote")).lower()
    hits = sum(1 for t in page.topics if t.lower().strip() in haystack)
    return score + hits * 3.0


def build(clips: list[dict[str, Any]], moments: list[dict[str, Any]], pages: list[Page],
          captions: dict[str, dict[str, str]], *, per_page: int | None = None,
          start: datetime | None = None, verbose: bool = True) -> list[dict[str, Any]]:
    if not pages:
        raise RuntimeError(
            "no Instagram pages configured — run `python -m reels.run init-pages` "
            "and fill in reels/pages.json."
        )
    by_id = {m["id"]: m for m in moments}
    clip_ids = {c["id"] for c in clips}
    start = start or (_now_local() + timedelta(hours=config.SCHEDULE_START_OFFSET_HOURS))
    slots = _slot_times(start)

    # what each page already has booked, so re-runs extend rather than collide
    with ledger.connect() as conn:
        already = {
            (r["clip_id"], r["page"])
            for r in conn.execute("SELECT clip_id, page FROM posts").fetchall()
        }

    # rank each page's wish list
    wishlists: dict[str, list[str]] = {}
    for page in pages:
        ranked = sorted(
            (cid for cid in clip_ids if (cid, page.handle) not in already),
            key=lambda cid: -affinity(by_id.get(cid, {}), page),
        )
        limit = per_page if per_page is not None else len(ranked)
        wishlists[page.handle] = ranked[:limit]

    plan: list[dict[str, Any]] = []
    per_day: dict[tuple[str, str], int] = {}
    clip_times: dict[str, list[datetime]] = {}
    cursors = {p.handle: 0 for p in pages}
    gap = timedelta(hours=config.CROSS_PAGE_GAP_HOURS)

    for slot in slots:
        if all(cursors[p.handle] >= len(wishlists[p.handle]) for p in pages):
            break
        day_key = slot.date().isoformat()
        for page in pages:
            queue = wishlists[page.handle]
            if cursors[page.handle] >= len(queue):
                continue
            cap = page.max_per_day or config.DEFAULT_MAX_PER_PAGE_PER_DAY
            used = per_day.get((page.handle, day_key), 0)
            used += ledger_day_count(page.handle, day_key)
            if used >= cap:
                continue

            # find the next clip this page can take at this hour
            picked = None
            for offset in range(cursors[page.handle], len(queue)):
                cid = queue[offset]
                if any(abs((slot - t).total_seconds()) < gap.total_seconds()
                       for t in clip_times.get(cid, [])):
                    continue
                picked = (offset, cid)
                break
            if picked is None:
                continue
            offset, cid = picked
            queue.pop(offset)

            plan.append({
                "clip_id": cid,
                "page": page.handle,
                "scheduled_for": slot.isoformat(timespec="minutes"),
                "hook": by_id.get(cid, {}).get("hook", ""),
                "caption": captions.get(cid, {}).get(page.handle, ""),
            })
            per_day[(page.handle, day_key)] = per_day.get((page.handle, day_key), 0) + 1
            clip_times.setdefault(cid, []).append(slot)

    plan.sort(key=lambda p: p["scheduled_for"])
    if verbose:
        print(f"  {len(plan)} posts planned across {len(pages)} page(s), "
              f"{plan[0]['scheduled_for'][:16] if plan else '-'} → "
              f"{plan[-1]['scheduled_for'][:16] if plan else '-'}")
    return plan


def ledger_day_count(page: str, day: str) -> int:
    with ledger.connect() as conn:
        return ledger.page_post_count(conn, page, day)


def write_review_sheet(episode: dict[str, Any], plan: list[dict[str, Any]],
                       clips: list[dict[str, Any]]) -> tuple[str, str]:
    """Human-readable approval sheet: a CSV to skim and a markdown to read."""
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    vid = episode["video_id"]
    by_clip = {c["id"]: c for c in clips}

    csv_path = REVIEW_DIR / f"{vid}_plan.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["scheduled_for", "page", "clip_id", "hook", "file", "caption"])
        for row in plan:
            clip = by_clip.get(row["clip_id"], {})
            writer.writerow([row["scheduled_for"], row["page"], row["clip_id"],
                             row["hook"], clip.get("path", ""), row["caption"]])

    md_path = REVIEW_DIR / f"{vid}_plan.md"
    lines = [f"# Reel plan — {episode.get('title', vid)}", "",
             f"Source: {episode.get('url', '')}", f"Posts planned: {len(plan)}", ""]
    for row in plan:
        clip = by_clip.get(row["clip_id"], {})
        lines += [
            f"## {row['scheduled_for'][:16]}  →  @{row['page']}",
            f"**{row['hook']}**  ·  `{row['clip_id']}`  ·  {clip.get('duration_s', '?')}s",
            f"`{clip.get('path', '')}`", "",
            "```", row["caption"], "```", "",
        ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return str(csv_path), str(md_path)


def run(episode: dict[str, Any], clips: list[dict[str, Any]], moments: list[dict[str, Any]],
        pages: list[Page], captions: dict[str, dict[str, str]], *,
        per_page: int | None = None, verbose: bool = True) -> list[dict[str, Any]]:
    plan = build(clips, moments, pages, captions, per_page=per_page, verbose=verbose)

    with ledger.connect() as conn:
        for row in plan:
            ledger.plan_post(conn, row["clip_id"], row["page"], row["caption"],
                             row["scheduled_for"])

    work = episode_work_dir(episode["video_id"])
    work.mkdir(parents=True, exist_ok=True)
    (work / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False),
                                    encoding="utf-8")
    csv_path, md_path = write_review_sheet(episode, plan, clips)
    if verbose:
        print(f"  review sheet  {md_path}")
        print(f"  review csv    {csv_path}")
    return plan
