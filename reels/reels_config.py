"""Shared configuration and paths for the YouTube -> Instagram Reels pipeline."""

import os
import shutil
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # dotenv is optional for this pipeline
    pass

# ── Paths ─────────────────────────────────────────────────────────────
BASE_DIR = Path(os.getenv("REELS_BASE_DIR", Path(__file__).resolve().parent.parent / "reels-output"))
SOURCE_DIR = BASE_DIR / "source"        # downloaded episode video/audio
TRANSCRIPT_DIR = BASE_DIR / "transcripts"
CLIPS_DIR = BASE_DIR / "clips"          # clip plans (json/markdown)
RENDER_DIR = BASE_DIR / "reels"         # finished 9:16 mp4s
SUBS_DIR = BASE_DIR / "subtitles"       # generated .ass caption files


def ensure_dirs():
    for d in (SOURCE_DIR, TRANSCRIPT_DIR, CLIPS_DIR, RENDER_DIR, SUBS_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ── Transcription ─────────────────────────────────────────────────────
# tiny / base / small / medium / large-v3 — "small" is a good speed/quality
# trade-off on CPU; "medium" or "large-v3" if you have a GPU.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "")  # "" = autodetect

# ── Clip selection ────────────────────────────────────────────────────
MIN_CLIP_SECONDS = float(os.getenv("MIN_CLIP_SECONDS", 20))
MAX_CLIP_SECONDS = float(os.getenv("MAX_CLIP_SECONDS", 60))
TARGET_CLIP_COUNT = int(os.getenv("TARGET_CLIP_COUNT", 6))
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("REELS_CLAUDE_MODEL", "claude-sonnet-4-20250514")

# ── Render ────────────────────────────────────────────────────────────
OUT_WIDTH = 1080
OUT_HEIGHT = 1920
VIDEO_CRF = int(os.getenv("REELS_CRF", 18))
VIDEO_PRESET = os.getenv("REELS_PRESET", "medium")
AUDIO_BITRATE = "192k"

# Caption styling (ASS). Font falls back automatically if Inter is absent.
CAPTION_FONT = os.getenv("CAPTION_FONT", "Inter")
CAPTION_FONT_FALLBACKS = ["Inter", "Liberation Sans", "DejaVu Sans", "Arial"]
CAPTION_FONT_SIZE = int(os.getenv("CAPTION_FONT_SIZE", 76))
CAPTION_PRIMARY = "&H00FFFFFF"      # white text (ASS is &HAABBGGRR)
CAPTION_OUTLINE = "&H00000000"      # black outline
CAPTION_OUTLINE_WIDTH = 5
CAPTION_SHADOW = 2
CAPTION_MARGIN_V = int(os.getenv("CAPTION_MARGIN_V", 320))  # from bottom, in 1920px space
CAPTION_WORDS_PER_LINE = int(os.getenv("CAPTION_WORDS_PER_LINE", 4))
CAPTION_MAX_LINES = 2

REQUIRED_BINARIES = ["yt-dlp", "ffmpeg", "ffprobe"]


def which(binary: str):
    return shutil.which(binary)
