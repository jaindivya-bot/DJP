"""Filesystem layout for the reels pipeline."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Everything the pipeline produces lives under one root so it is easy to
# back up, sync to a NAS, or point a CDN at.
OUT_ROOT = Path(os.getenv("REELS_OUT_DIR", REPO_ROOT / "reels-out")).resolve()

SOURCE_DIR = OUT_ROOT / "source"      # downloaded episodes + transcripts
WORK_DIR = OUT_ROOT / "work"          # per-episode intermediates
CLIPS_DIR = OUT_ROOT / "clips"        # finished vertical MP4s
REVIEW_DIR = OUT_ROOT / "review"      # approval sheets for a human
LOG_DIR = OUT_ROOT / "logs"

LEDGER_PATH = OUT_ROOT / "ledger.sqlite"
PAGES_PATH = Path(os.getenv("REELS_PAGES_FILE", REPO_ROOT / "reels" / "pages.json"))


def episode_dir(video_id: str) -> Path:
    return SOURCE_DIR / video_id


def episode_work_dir(video_id: str) -> Path:
    return WORK_DIR / video_id


def episode_clips_dir(video_id: str) -> Path:
    return CLIPS_DIR / video_id


def ensure_dirs() -> None:
    for d in (SOURCE_DIR, WORK_DIR, CLIPS_DIR, REVIEW_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
