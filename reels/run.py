"""Podcast → Reels → Instagram fan pages.

    python -m reels.run doctor
    python -m reels.run episodes
    python -m reels.run build                 # newest episode
    python -m reels.run build <url|video_id>
    python -m reels.run status
    python -m reels.run approve
    python -m reels.run publish --yes
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from . import config
from .lib import ledger
from .lib.paths import PAGES_PATH, REVIEW_DIR, ensure_dirs
from .steps import (s1_source, s2_moments, s3_render, s4_captions, s5_plan,
                    s6_publish, s7_handoff)

PAGES_TEMPLATE = {
    "_comment": [
        "One entry per Instagram destination.",
        "ig_user_id: the Instagram *Business/Creator* account id (not the handle).",
        "token_env: name of the environment variable holding that page's long-lived token.",
        "topics: used to match clips to the page. persona/cta/hashtags steer the caption.",
        "delivery: 'api' if you hold a token for the page, 'handoff' if someone",
        "  else runs it and you send them a ready-to-post pack instead.",
        "Set enabled=false to park a page without deleting its settings.",
    ],
    "pages": [
        {
            "handle": "thedivyajainpodcast",
            "label": "Main podcast page",
            "enabled": True,
            "delivery": "api",
            "ig_user_id": "",
            "token_env": "IG_TOKEN_MAIN",
            "persona": "The show's own voice. Warm, direct, speaks to ambitious Indians in their 20s and 30s.",
            "topics": ["business", "money", "career", "mental health", "relationships"],
            "hashtags": ["divyajainpodcast", "divyajain", "podcastclips", "indianpodcast"],
            "cta": "Full episode on YouTube — search The Divya Jain Podcast.",
            "credit_line": "",
            "max_per_day": 2,
        },
        {
            "handle": "example.fanpage",
            "label": "Fan page — motivation and discipline (run by someone else)",
            "enabled": False,
            "delivery": "handoff",
            "ig_user_id": "",
            "token_env": "IG_TOKEN_FANPAGE",
            "persona": "Punchy motivational fan account. Short lines, no fluff, speaks to students and early-career hustlers.",
            "topics": ["discipline", "career", "money", "mindset"],
            "hashtags": ["motivation", "discipline", "indianyouth", "divyajainpodcast"],
            "cta": "Follow for a clip like this every day.",
            "credit_line": "🎙 @thedivyajainpodcast",
            "max_per_day": 3,
        },
    ],
}


def _font_installed(family: str) -> bool:
    import subprocess
    if shutil.which("fc-list") is None:
        return False
    try:
        out = subprocess.run(["fc-list", "--format", "%{family}\n"],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return False
    return family.lower() in out.lower()


def _load_episode_bundle(video_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    from .lib.paths import episode_clips_dir, episode_dir, episode_work_dir

    episode = json.loads((episode_dir(video_id) / "episode.json").read_text(encoding="utf-8"))
    episode["transcript_path"] = str(episode_dir(video_id) / "transcript.json")
    moments_path = episode_work_dir(video_id) / "moments.json"
    clips_path = episode_clips_dir(video_id) / "clips.json"
    moments = json.loads(moments_path.read_text(encoding="utf-8")) if moments_path.exists() else []
    clips = json.loads(clips_path.read_text(encoding="utf-8")) if clips_path.exists() else []
    return episode, moments, clips


# ── commands ──────────────────────────────────────────────────────────

def cmd_doctor(args: argparse.Namespace) -> int:
    ensure_dirs()
    ok = True
    print("Tools")
    for tool, why in (("ffmpeg", "render reels"), ("ffprobe", "inspect media"),
                      ("yt-dlp", "download episodes")):
        found = shutil.which(tool)
        print(f"  {'✓' if found else '✗'} {tool:<9} {found or 'NOT INSTALLED — needed to ' + why}")
        ok = ok and bool(found)

    # yt-dlp now needs a JavaScript runtime to solve YouTube's player
    # challenge. Without one it falls back to a path that returns 403.
    runtime = next((r for r in ("deno", "node", "bun", "qjs") if shutil.which(r)), "")
    if runtime:
        print(f"  ✓ {runtime:<9} {shutil.which(runtime)}  (yt-dlp JS runtime)")
    else:
        print("  ✗ deno      NOT INSTALLED — yt-dlp needs a JS runtime for "
              "YouTube, or downloads fail with 403")
        print("              macOS: brew install deno    Ubuntu: snap install deno")
        ok = False

    print("\nFonts")
    for family, script in ((config.CAPTION_FONT, "Latin"),
                           (config.CAPTION_FONT_DEVANAGARI, "Devanagari (Hinglish captions)")):
        found = _font_installed(family)
        print(f"  {'✓' if found else '✗'} {family:<24} {script}"
              + ("" if found else "  — not installed; fontconfig will substitute something"))

    print("\nPython packages")
    for mod, why in (("requests", "Instagram + YouTube calls"),
                     ("anthropic", "AI moment selection and captions"),
                     ("youtube_transcript_api", "transcripts without yt-dlp")):
        try:
            __import__(mod)
            print(f"  ✓ {mod}")
        except ImportError:
            print(f"  ✗ {mod:<24} missing — needed for {why}")

    print("\nConfiguration")
    print(f"  channel            {config.YOUTUBE_CHANNEL_ID}")
    print(f"  youtube api key    {'set' if config.YOUTUBE_API_KEY else 'not set (yt-dlp fallback)'}")
    print(f"  anthropic api key  {'set' if config.ANTHROPIC_API_KEY else 'NOT SET — heuristic fallback'}")
    print(f"  layout             {config.LAYOUT}")
    print(f"  clips per episode  {config.CLIPS_PER_EPISODE}")
    print(f"  timezone / slots   {config.TIMEZONE}  {', '.join(config.POST_SLOTS)}")
    if config.UPLOAD_BACKEND == "supabase":
        missing = [n for n, v in (("SUPABASE_URL", config.SUPABASE_URL),
                                  ("SUPABASE_SERVICE_KEY", config.SUPABASE_SERVICE_KEY)) if not v]
        detail = f"missing {', '.join(missing)}" if missing else f"bucket '{config.SUPABASE_BUCKET}'"
        print(f"  upload backend     supabase — {detail}")
    elif config.UPLOAD_BACKEND == "none":
        print("  upload backend     none — renders only, cannot publish via the API")
    else:
        print(f"  upload backend     {config.UPLOAD_BACKEND}")

    pages = config.load_pages(enabled_only=False)
    print(f"\nPages ({PAGES_PATH})")
    if not pages:
        print("  ✗ no roster yet — run: python -m reels.run init-pages")
        ok = False
    for p in pages:
        state = "enabled " if p.enabled else "disabled"
        if p.placeholder:
            mark, ready = "·", "placeholder — plans and packs, never posts"
        elif p.is_handoff:
            mark, ready = "✓", "handoff pack (someone else posts it)"
        elif p.can_publish_graph:
            mark, ready = "✓", "ready to publish via API"
        else:
            mark, ready = "✗", "delivery=api but no ig_user_id/token"
            ok = False
        print(f"  {mark} @{p.handle:<24} {state}  {ready}")
    return 0 if ok else 1


def cmd_init_pages(args: argparse.Namespace) -> int:
    if PAGES_PATH.exists() and not args.force:
        print(f"{PAGES_PATH} already exists — pass --force to overwrite.")
        return 1
    PAGES_PATH.parent.mkdir(parents=True, exist_ok=True)
    example = PAGES_PATH.parent / "pages.example.json"
    if example.exists():
        PAGES_PATH.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Wrote {PAGES_PATH} from pages.example.json.")
    else:
        PAGES_PATH.write_text(json.dumps(PAGES_TEMPLATE, indent=2), encoding="utf-8")
        print(f"Wrote {PAGES_PATH}.")
    print("Next: replace every REPLACE-… handle with a real one and enable it,")
    print("then fill in ig_user_id and token_env for any page set to delivery=api.")
    print("Entries still named REPLACE-… are ignored, so a half-filled roster is safe.")
    return 0


def cmd_episodes(args: argparse.Namespace) -> int:
    for ep in s1_source.list_recent_episodes(limit=args.limit):
        mins = int((ep.get("duration_s") or 0) // 60)
        print(f"{ep['video_id']}  {mins:>3}m  {(ep.get('published_at') or '')[:10]:<11} "
              f"{ep['title'][:70]}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    ensure_dirs()
    pages = config.load_pages()

    print("1/5  source")
    episode = s1_source.run(args.target, skip_download=args.no_download)

    print("\n2/5  moments")
    moments = s2_moments.run(episode, count=args.clips, force=args.force)
    if not moments:
        print("  no usable moments found — nothing to render.")
        return 1

    if args.no_render:
        print("\n3/5  render  (skipped)")
        return 0

    print("\n3/5  render")
    clips = s3_render.run(episode, moments, layout=args.layout,
                          force=args.force, dry_run=args.dry_run)
    if not clips or args.dry_run:
        return 0

    if not pages:
        print(f"\n4/5  captions  (skipped — no pages in {PAGES_PATH})")
        print(f"\n{len(clips)} reels are in {Path(clips[0]['path']).parent}")
        print("Run `python -m reels.run init-pages`, fill it in, then re-run build.")
        return 0

    print("\n4/5  captions")
    captions = s4_captions.run(episode, clips, moments, pages, force=args.force)

    print("\n5/5  plan")
    plan = s5_plan.run(episode, clips, moments, pages, captions, per_page=args.per_page)

    handoff = [p for p in pages if p.is_handoff]
    if handoff and not args.no_pack:
        print("\n6/5  handoff packs")
        s7_handoff.run(episode, clips, plan, handoff, make_zip=not args.no_zip)

    print(f"\nDone. Review {REVIEW_DIR}, then:")
    if handoff:
        print(f"  send the zips in {s7_handoff.HANDOFF_DIR / episode['video_id']} "
              "to whoever runs those pages")
    if any(not p.is_handoff for p in pages):
        print("  python -m reels.run approve")
        print("  python -m reels.run publish --yes")
    return 0


def cmd_hosting(args: argparse.Namespace) -> int:
    """Set up and verify wherever rendered clips are served from."""
    from .lib import hosting

    backend = config.UPLOAD_BACKEND
    print(f"backend: {backend}")
    if backend == "none":
        print("\nREELS_UPLOAD_BACKEND is 'none', so clips are rendered but never published.")
        print("Instagram fetches a reel from a public URL rather than accepting an upload.")
        print("Set REELS_UPLOAD_BACKEND=supabase (plus SUPABASE_URL and")
        print("SUPABASE_SERVICE_KEY) and run this again.")
        return 1

    if backend == "supabase":
        if not config.SUPABASE_URL:
            print("SUPABASE_URL is not set")
            return 1
        if not config.SUPABASE_SERVICE_KEY:
            print("SUPABASE_SERVICE_KEY is not set.")
            print("Take the service_role key from your project's API settings —")
            print("it bypasses row-level security, so keep it in .env and never commit it.")
            return 1
        print(f"project: {config.SUPABASE_URL}")
        print(f"bucket:  {config.SUPABASE_BUCKET}\n")
        try:
            hosting.supabase_selftest(config.SUPABASE_URL, config.SUPABASE_SERVICE_KEY,
                                      config.SUPABASE_BUCKET)
        except hosting.HostingError as exc:
            print(f"\n✗ {exc}")
            return 1
        if args.prune:
            print()
            _prune_hosted()
        print("\nHosting is ready — publishing can fetch clips from here.")
        return 0

    print(f"\nNo self-test for backend '{backend}'. It will be exercised on the next publish.")
    return 0


def _prune_hosted() -> int:
    """Delete clips from storage once their reel is live.

    Instagram copies the video when it publishes, so the hosted file is only
    needed during the handshake. Clearing them keeps a free-tier bucket from
    filling up after a few months of episodes.
    """
    from urllib.parse import unquote, urlparse

    from .lib import hosting

    with ledger.connect() as conn:
        rows = ledger.hosted_objects(conn)
    if not rows:
        print("  nothing to prune — no live reels have a hosted copy on record")
        return 0

    marker = f"/storage/v1/object/public/{config.SUPABASE_BUCKET}/"
    removed = 0
    for row in rows:
        path = unquote(urlparse(row["video_url"]).path)
        if marker not in path:
            continue
        key = path.split(marker, 1)[1]
        if hosting.supabase_delete(config.SUPABASE_URL, config.SUPABASE_SERVICE_KEY,
                                   config.SUPABASE_BUCKET, key):
            with ledger.connect() as conn:
                ledger.clear_hosted(conn, row["id"])
            removed += 1
    print(f"  pruned {removed} clip(s) already live on Instagram")
    return removed


def cmd_pack(args: argparse.Namespace) -> int:
    """Rebuild the ready-to-post packs for pages run by other people."""
    from .lib.paths import episode_work_dir

    episode, moments, clips = _load_episode_bundle(args.video_id)
    plan_path = episode_work_dir(args.video_id) / "plan.json"
    if not plan_path.exists():
        print(f"no plan for {args.video_id} — run `build` first")
        return 1
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    pages = [p for p in config.load_pages() if p.is_handoff or args.page == p.handle]
    if not pages:
        print("no handoff pages in the roster")
        return 1
    packs = s7_handoff.run(episode, clips, plan, pages, make_zip=not args.no_zip,
                           page_filter=args.page, mark=not args.keep_queued)
    if not packs:
        print("nothing to pack")
        return 1
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    with ledger.connect() as conn:
        st = ledger.stats(conn)
        print(f"episodes {st['episodes']}   moments {st['moments']}   clips {st['clips']}")
        print("posts:", ", ".join(f"{k}={v}" for k, v in sorted(st["posts_by_status"].items())) or "none")
        rows = ledger.pending_posts(conn, statuses=("planned", "approved", "failed"))
        if rows:
            print("\nqueue")
            for r in rows[: args.limit]:
                print(f"  {(r['scheduled_for'] or '')[:16]:<17} {r['status']:<9} "
                      f"@{r['page']:<22} {r['hook'][:44]}")
            if len(rows) > args.limit:
                print(f"  … and {len(rows) - args.limit} more")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    n = s6_publish.approve(args.clip_ids or None, args.page)
    print(f"approved {n} post(s)")
    return 0


def cmd_skip(args: argparse.Namespace) -> int:
    n = s6_publish.skip(args.clip_ids, args.page)
    print(f"skipped {n} post(s)")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    all_pages = config.load_pages()
    pages = [p for p in all_pages if not p.is_handoff]
    if not pages:
        if all_pages:
            print("every enabled page is delivery=handoff — nothing to publish via the API.")
            print("Use `python -m reels.run pack <video_id>` to build their packs instead.")
        else:
            print(f"no enabled pages in {PAGES_PATH}")
        return 1
    summary = s6_publish.run(pages, confirm=args.yes, due_only=not args.all,
                             limit=args.limit, page_filter=args.page)
    print(f"\nposted {summary['posted']}  failed {summary['failed']}  "
          f"skipped {summary['skipped']}  pending {summary['would_post']}")
    return 1 if summary["failed"] else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="reels", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check tools, keys and page roster").set_defaults(func=cmd_doctor)

    ip = sub.add_parser("init-pages", help="scaffold reels/pages.json")
    ip.add_argument("--force", action="store_true")
    ip.set_defaults(func=cmd_init_pages)

    ep = sub.add_parser("episodes", help="list recent episodes on the channel")
    ep.add_argument("--limit", type=int, default=10)
    ep.set_defaults(func=cmd_episodes)

    b = sub.add_parser("build", help="episode → moments → reels → captions → plan")
    b.add_argument("target", nargs="?", help="YouTube URL or video id (default: newest episode)")
    b.add_argument("--clips", type=int, help=f"clips to cut (default {config.CLIPS_PER_EPISODE})")
    b.add_argument("--per-page", type=int, help="cap how many of those clips each page gets")
    b.add_argument("--layout", default="", choices=["", "blur", "crop", "card"])
    b.add_argument("--force", action="store_true", help="redo steps even if cached")
    b.add_argument("--no-download", action="store_true", help="transcript only, no video")
    b.add_argument("--no-render", action="store_true", help="stop after choosing moments")
    b.add_argument("--dry-run", action="store_true", help="print ffmpeg commands, render nothing")
    b.add_argument("--no-pack", action="store_true", help="skip handoff packs")
    b.add_argument("--no-zip", action="store_true", help="leave handoff packs unzipped")
    b.set_defaults(func=cmd_build)

    hs = sub.add_parser("hosting", help="set up and verify clip hosting")
    hs.add_argument("--prune", action="store_true",
                    help="also delete clips whose reel is already live")
    hs.set_defaults(func=cmd_hosting)

    pk = sub.add_parser("pack", help="build ready-to-post packs for handoff pages")
    pk.add_argument("video_id")
    pk.add_argument("--page", default="")
    pk.add_argument("--no-zip", action="store_true")
    pk.add_argument("--keep-queued", action="store_true",
                    help="don't mark these posts as handed off")
    pk.set_defaults(func=cmd_pack)

    st = sub.add_parser("status", help="ledger summary and queue")
    st.add_argument("--limit", type=int, default=25)
    st.set_defaults(func=cmd_status)

    ap = sub.add_parser("approve", help="mark planned posts as approved")
    ap.add_argument("clip_ids", nargs="*")
    ap.add_argument("--page", default="")
    ap.set_defaults(func=cmd_approve)

    sk = sub.add_parser("skip", help="drop posts from the queue")
    sk.add_argument("clip_ids", nargs="+")
    sk.add_argument("--page", default="")
    sk.set_defaults(func=cmd_skip)

    pub = sub.add_parser("publish", help="publish due posts (dry run unless --yes)")
    pub.add_argument("--yes", action="store_true", help="actually post to Instagram")
    pub.add_argument("--all", action="store_true", help="ignore scheduled times")
    pub.add_argument("--limit", type=int)
    pub.add_argument("--page", default="")
    pub.set_defaults(func=cmd_publish)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
