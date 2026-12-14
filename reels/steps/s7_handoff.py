"""Step 7 — build a ready-to-post pack for a page you don't control.

Direct publishing only works for accounts you hold a token for. For fan pages
run by other people the pipeline stops one step earlier and produces a bundle
per page: the reels, the caption to paste, the posting date, and the credit
line they have agreed to use. One folder (or one zip) per page, which you send
to whoever runs it.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from .. import config
from ..config import Page
from ..lib import ledger
from ..lib.paths import OUT_ROOT

HANDOFF_DIR = OUT_ROOT / "handoff"


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def _post_card(row: dict[str, Any], clip: dict[str, Any], page: Page,
               episode: dict[str, Any], index: int) -> str:
    when = (row.get("scheduled_for") or "")[:16].replace("T", " ")
    lines = [
        f"REEL {index}  —  {row['hook']}",
        "=" * 60,
        "",
        f"Post on      {when or 'any time'} ({config.TIMEZONE})",
        f"File         {Path(clip['path']).name}",
        f"Length       {clip.get('duration_s', '?')}s   ·   1080x1920",
        f"From         {episode.get('title', '')}",
        f"Episode      {episode.get('url', '')}",
    ]
    if page.credit_line:
        lines += ["", f"Credit       {page.credit_line}  (please keep this in the caption)"]
    lines += [
        "",
        "Caption — paste exactly as-is:",
        "-" * 60,
        row.get("caption", ""),
        "-" * 60,
        "",
        "Notes",
        "  · Upload as a Reel, not a feed video.",
        "  · Captions are already burned into the video — don't add more on top.",
        "  · Don't trim the first 3 seconds; the hook lives there.",
    ]
    return "\n".join(lines) + "\n"


def _page_index(rows: list[dict[str, Any]], page: Page, episode: dict[str, Any]) -> str:
    lines = [
        f"# Reels for @{page.handle}",
        "",
        f"From **{episode.get('title', '')}**",
        f"{episode.get('url', '')}",
        "",
        f"{sum(1 for r in rows if '_filename' in r)} reel(s). Each has a video file "
        "and a matching `.txt` with its caption.",
        "",
        "| # | post on | hook | file |",
        "|---|---|---|---|",
    ]
    for i, row in enumerate(rows, 1):
        if "_filename" not in row:
            continue
        when = (row.get("scheduled_for") or "")[:16].replace("T", " ")
        lines.append(f"| {i} | {when} | {row['hook']} | `{row['_filename']}` |")
    if page.credit_line:
        lines += ["", f"**Please credit:** {page.credit_line}"]
    lines += [
        "",
        "---",
        "",
        "The videos are already 1080×1920 with captions burned in, so they can go",
        "up as-is. Suggested times are spaced so the same clip doesn't appear on",
        "two pages at the same hour — but they're suggestions, not requirements.",
        "",
    ]
    return "\n".join(lines)


def build_pack(episode: dict[str, Any], clips: list[dict[str, Any]],
               plan: list[dict[str, Any]], pages: list[Page], *,
               make_zip: bool = True, page_filter: str = "",
               verbose: bool = True) -> list[dict[str, Any]]:
    by_clip = {c["id"]: c for c in clips}
    by_handle = {p.handle: p for p in pages}
    vid = episode["video_id"]
    root = HANDOFF_DIR / vid
    packs: list[dict[str, Any]] = []

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in plan:
        if page_filter and row["page"] != page_filter:
            continue
        grouped.setdefault(row["page"], []).append(row)

    for handle, rows in grouped.items():
        page = by_handle.get(handle)
        if page is None:
            continue
        pdir = root / _safe(handle)
        if pdir.exists():
            shutil.rmtree(pdir)
        pdir.mkdir(parents=True, exist_ok=True)

        rows = sorted(rows, key=lambda r: r.get("scheduled_for") or "")
        for i, row in enumerate(rows, 1):
            clip = by_clip.get(row["clip_id"])
            if not clip or not Path(clip["path"]).exists():
                if verbose:
                    print(f"    ! {row['clip_id']} has no rendered file — skipped")
                continue
            stem = f"{i:02d}_{_safe(Path(clip['path']).stem)}"
            shutil.copy(clip["path"], pdir / f"{stem}.mp4")
            (pdir / f"{stem}.txt").write_text(
                _post_card(row, clip, page, episode, i), encoding="utf-8")
            if clip.get("poster") and Path(clip["poster"]).exists():
                shutil.copy(clip["poster"], pdir / f"{stem}.jpg")
            row["_filename"] = f"{stem}.mp4"

        (pdir / "README.md").write_text(_page_index(rows, page, episode), encoding="utf-8")
        (pdir / "captions.json").write_text(
            json.dumps({r["_filename"]: r.get("caption", "") for r in rows if "_filename" in r},
                       indent=2, ensure_ascii=False), encoding="utf-8")

        entry = {"page": handle, "dir": str(pdir), "reels": len(rows)}
        if make_zip:
            zip_path = root / f"{_safe(handle)}_{vid}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
                for file in sorted(pdir.rglob("*")):
                    if file.is_file():
                        zf.write(file, file.relative_to(pdir.parent))
            entry["zip"] = str(zip_path)
            entry["zip_mb"] = round(zip_path.stat().st_size / 1e6, 1)
        packs.append(entry)

        if verbose:
            size = f", {entry['zip_mb']} MB zip" if make_zip else ""
            print(f"  @{handle}: {len(rows)} reel(s) → {pdir}{size}")

    return packs


def run(episode: dict[str, Any], clips: list[dict[str, Any]], plan: list[dict[str, Any]],
        pages: list[Page], *, make_zip: bool = True, page_filter: str = "",
        mark: bool = True, verbose: bool = True) -> list[dict[str, Any]]:
    packs = build_pack(episode, clips, plan, pages, make_zip=make_zip,
                       page_filter=page_filter, verbose=verbose)
    if mark and packs:
        handles = [p["page"] for p in packs]
        with ledger.connect() as conn:
            conn.execute(
                f"""UPDATE posts SET status='handed_off'
                    WHERE status IN ('planned','approved')
                      AND page IN ({','.join('?' for _ in handles)})
                      AND clip_id IN (SELECT id FROM clips WHERE moment_id IN
                          (SELECT id FROM moments WHERE video_id = ?))""",
                [*handles, episode["video_id"]],
            )
    return packs
