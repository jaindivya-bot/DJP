#!/usr/bin/env python3
"""Run the whole YouTube -> Reels pipeline, pausing at step 3 for your approval.

    python run_reels.py "https://www.youtube.com/watch?v=..."          # steps 1-3, then stop
    python run_reels.py <slug> --from 4                                # render after approving
    python run_reels.py "https://..." --yes                            # no pause, render too

Steps
    1  check dependencies
    2  download the episode and transcribe it (word-level timestamps)
    3  propose clips  -> REVIEW CHECKPOINT
    4  render 1080x1920 reels with burned-in captions
"""

import argparse
import sys

import reels_config as cfg
import step1_check_env
import step2_fetch
import step3_select_clips
import step4_render_reels


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="YouTube URL (steps 1-3) or episode slug (step 4)")
    ap.add_argument("--from", dest="start_step", type=int, default=1, choices=[1, 2, 3, 4])
    ap.add_argument("--yes", action="store_true",
                    help="skip the review checkpoint and render straight away")
    ap.add_argument("--count", type=int, help="how many clips to propose")
    ap.add_argument("--model", help="whisper model size")
    ap.add_argument("--layout", choices=["crop", "blur"], default="crop")
    ap.add_argument("--no-claude", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    slug = args.target
    if args.start_step <= 1:
        print("\n=== Step 1: dependencies ===")
        if step1_check_env.check():
            print("\nFix the missing dependencies above, then run again.")
            sys.exit(1)

    if args.start_step <= 2:
        print("\n=== Step 2: download and transcribe ===")
        data = step2_fetch.run(args.target, model=args.model, force=args.force)
        slug = data["slug"]
    else:
        if not (cfg.TRANSCRIPT_DIR / f"{slug}.json").exists():
            slug = step2_fetch.episode_slug(args.target)

    if args.start_step <= 3:
        print("\n=== Step 3: select clips ===")
        step3_select_clips.run(slug, count=args.count, use_claude=not args.no_claude)
        if not args.yes:
            print("\n" + "=" * 68)
            print("REVIEW CHECKPOINT — step 3 of 4")
            print(f"Read {cfg.CLIPS_DIR / (slug + '_clips.md')} and edit")
            print(f"     {cfg.CLIPS_DIR / (slug + '_clips.json')} if you want different times.")
            print(f"Then render with:  python run_reels.py {slug} --from 4")
            print("=" * 68)
            return

    print("\n=== Step 4: render reels ===")
    step4_render_reels.run(slug, layout=args.layout, force=args.force)


if __name__ == "__main__":
    main()
