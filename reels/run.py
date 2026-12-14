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
from .steps import s1_source, s2_moments, s3_render, s4_captions, s5_plan, s6_publish

PAGES_TEMPLATE = {
    "_comment": [
        "One entry per Instagram destination.",
        "ig_user_id: the Instagram *Business/Creator* account id (not the handle).",
        "token_env: name of the environment variable holding that page's long-lived token.",
        "topics: used to match clips to the page. persona/cta/hashtags steer the caption.",
        "Set enabled=false to park a page without deleting its settings.",
    ],
    "pages": [
        {
            "handle": "thedivyajainpodcast",
            "label": "Main podcast page",
            "enabled": True,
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
            "label": "Fan page — motivation and discipline",
            "enabled": False,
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
    print(f"  upload backend     {config.UPLOAD_BACKEND}")

    pages = config.load_pages(enabled_only=False)
    print(f"\nPages ({PAGES_PATH})")
    if not pages:
        print("  ✗ no roster yet — run: python -m reels.run init-pages")
        ok = False
    for p in pages:
        state = "enabled " if p.enabled else "disabled"
        ready = "ready to publish" if p.can_publish_graph else "not publish-ready"
        print(f"  {'✓' if p.can_publish_graph else '·'} @{p.handle:<24} {state}  {ready}")
    return 0 if ok else 1


def cmd_init_pages(args: argparse.Namespace) -> int:
    if PAGES_PATH.exists() and not args.force:
        print(f"{PAGES_PATH} already exists — pass --force to overwrite.")
        return 1
    PAGES_PATH.parent.mkdir(parents=True, exist_ok=True)
    PAGES_PATH.write_text(json.dumps(PAGES_TEMPLATE, indent=2), encoding="utf-8")
    print(f"Wrote {PAGES_PATH}. Fill in ig_user_id and token_env for each page.")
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
    s5_plan.run(episode, clips, moments, pages, captions, per_page=args.per_page)

    print(f"\nDone. Review {REVIEW_DIR}, then:")
    print("  python -m reels.run approve")
    print("  python -m reels.run publish --yes")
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
    pages = config.load_pages()
    if not pages:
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
    b.set_defaults(func=cmd_build)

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
