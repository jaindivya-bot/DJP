"""Step 6 — publish approved reels to Instagram.

Nothing here posts without an explicit --yes. Without it the step is a
dry run that prints exactly what would go where, so a human can approve the
plan first.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config
from ..config import Page
from ..lib import hosting, instagram, ledger
from .s5_plan import _now_local


class NotPublishable(RuntimeError):
    pass


def _check_page(page: Page) -> None:
    if page.placeholder:
        raise NotPublishable(
            f"@{page.handle} is a placeholder for a page whose real handle isn't "
            "known yet. Replace the handle and remove \"placeholder\": true before "
            "anything can be posted to it."
        )
    if page.is_handoff:
        raise NotPublishable(
            f"@{page.handle} is delivery=handoff — someone else runs it. "
            "Build their pack with `reels.run pack` instead of posting."
        )
    if not page.ig_user_id:
        raise NotPublishable(
            f"@{page.handle}: no ig_user_id in reels/pages.json. Connect the page "
            "to a Facebook Page and read its Instagram Business account id."
        )
    if not page.token:
        raise NotPublishable(
            f"@{page.handle}: environment variable {page.token_env or '<token_env unset>'} "
            "holds no access token."
        )


def _public_url(clip_path: Path, video_id: str) -> str:
    if config.UPLOAD_BACKEND == "none":
        raise NotPublishable(
            "REELS_UPLOAD_BACKEND is 'none'. Instagram fetches reels from a public "
            "URL, so set it to s3, r2, supabase or base_url (see reels/README.md)."
        )
    # the supabase bucket is already named for reels, so don't repeat it in the key
    prefix = video_id if config.UPLOAD_BACKEND == "supabase" else f"{config.S3_PREFIX}/{video_id}"
    return hosting.upload(
        clip_path,
        backend=config.UPLOAD_BACKEND,
        bucket=config.SUPABASE_BUCKET if config.UPLOAD_BACKEND == "supabase" else config.S3_BUCKET,
        prefix=prefix,
        endpoint_url=config.S3_ENDPOINT_URL,
        public_base_url=config.PUBLIC_BASE_URL,
        supabase_url=config.SUPABASE_URL,
        supabase_key=config.SUPABASE_SERVICE_KEY,
    )


def publish_one(row: Any, page: Page, *, verbose: bool = True) -> dict[str, Any]:
    _check_page(page)
    clip_path = Path(row["clip_path"])
    if not clip_path.exists():
        raise NotPublishable(f"clip file is missing: {clip_path}")

    quota = instagram.quota_remaining(page.ig_user_id, page.token,
                                      version=config.IG_GRAPH_VERSION)
    if quota["remaining"] <= 0:
        raise NotPublishable(
            f"@{page.handle} has used its Instagram publishing quota "
            f"({quota['used']}/{quota['total']} in the last 24h)."
        )

    if verbose:
        print(f"    uploading {clip_path.name} …")
    video_url = _public_url(clip_path, row["video_id"])

    def on_poll(attempt: int, code: str, _status: str) -> None:
        if verbose and attempt % 5 == 1:
            print(f"    instagram is processing ({code or 'PENDING'}) …")

    result = instagram.publish_reel(
        page.ig_user_id, page.token, video_url, row["caption"] or "",
        version=config.IG_GRAPH_VERSION, share_to_feed=config.SHARE_TO_FEED,
        poll_seconds=config.IG_POLL_SECONDS, attempts=config.IG_POLL_ATTEMPTS,
        on_poll=on_poll,
    )
    return {"media_id": result.media_id, "permalink": result.permalink,
            "video_url": video_url}


def run(pages: list[Page], *, confirm: bool = False, due_only: bool = True,
        limit: int | None = None, page_filter: str = "",
        verbose: bool = True) -> dict[str, Any]:
    by_handle = {p.handle: p for p in pages}
    now_iso = _now_local().isoformat(timespec="minutes")

    with ledger.connect() as conn:
        rows = ledger.pending_posts(conn, statuses=("planned", "approved", "failed"),
                                    page=page_filter or None,
                                    due_only=due_only, now_iso=now_iso)
    if limit:
        rows = rows[:limit]

    summary = {"posted": 0, "failed": 0, "skipped": 0, "would_post": 0, "results": []}

    if not rows:
        if verbose:
            print("  nothing is due — the queue is empty or scheduled for later.")
        return summary

    for row in rows:
        page = by_handle.get(row["page"])
        label = f"@{row['page']} ← {row['hook'][:48]}"
        if page is None:
            if verbose:
                print(f"  skip  {label}: page is not in pages.json (or is disabled)")
            summary["skipped"] += 1
            continue

        if not confirm:
            when = (row["scheduled_for"] or "now")[:16]
            print(f"  would post  {when}  {label}")
            summary["would_post"] += 1
            continue

        if verbose:
            print(f"  posting  {label}")
        try:
            result = publish_one(row, page, verbose=verbose)
        except (NotPublishable, instagram.InstagramError, hosting.HostingError) as exc:
            with ledger.connect() as conn:
                ledger.mark_post(conn, row["id"], "failed", error=str(exc))
            print(f"    ✗ {exc}")
            summary["failed"] += 1
            continue

        with ledger.connect() as conn:
            ledger.mark_post(conn, row["id"], "posted",
                             ig_media_id=result["media_id"],
                             permalink=result["permalink"],
                             video_url=result["video_url"], error=None)
        summary["posted"] += 1
        summary["results"].append({"page": row["page"], **result})
        if verbose:
            print(f"    ✓ live: {result['permalink'] or result['media_id']}")

    if not confirm and verbose:
        print("\n  This was a dry run. Re-run with --yes to actually publish.")
    return summary


def approve(clip_ids: list[str] | None = None, page: str = "") -> int:
    """Flip planned posts to approved; with no arguments, approve everything planned."""
    with ledger.connect() as conn:
        sql = "UPDATE posts SET status='approved' WHERE status='planned'"
        params: list[Any] = []
        if clip_ids:
            sql += f" AND clip_id IN ({','.join('?' for _ in clip_ids)})"
            params += clip_ids
        if page:
            sql += " AND page = ?"
            params.append(page)
        cur = conn.execute(sql, params)
        return cur.rowcount


def skip(clip_ids: list[str], page: str = "") -> int:
    with ledger.connect() as conn:
        sql = f"UPDATE posts SET status='skipped' WHERE clip_id IN ({','.join('?' for _ in clip_ids)})"
        params: list[Any] = list(clip_ids)
        if page:
            sql += " AND page = ?"
            params.append(page)
        return conn.execute(sql, params).rowcount
