"""Configuration for the podcast-to-reels pipeline.

Everything here can be overridden from the environment (.env is loaded if
python-dotenv is installed), so the same code runs on a laptop, a VPS or in
CI without edits.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

try:  # optional, nice for local dev
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass

from .lib.paths import PAGES_PATH


# Values that mean "this was never filled in". A .env copied from the
# example and left alone must read as unset, not as configured.
_PLACEHOLDERS = {
    "", "your_youtube_api_key_here", "your_anthropic_api_key_here",
    "uc_channel_id_here", "your_api_key_here", "changeme", "todo",
}


def _env(key: str, default: str = "") -> str:
    raw = os.getenv(key, "").strip()
    if raw.lower() in _PLACEHOLDERS:
        return default.strip()
    return raw


def _env_int(key: str, default: int) -> int:
    try:
        return int(_env(key) or default)
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    try:
        return float(_env(key) or default)
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    raw = _env(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


# ── Source ────────────────────────────────────────────────────────────
# The Divya Jain Podcast on YouTube.
YOUTUBE_CHANNEL_ID = _env("YOUTUBE_CHANNEL_ID", "UC8n9lvkKhI8zw8FtOz8gqGA")
YOUTUBE_API_KEY = _env("YOUTUBE_API_KEY")        # optional; yt-dlp is the fallback
MIN_EPISODE_SECONDS = _env_int("REELS_MIN_EPISODE_SECONDS", 600)  # ignore existing shorts

# ── Moment selection ──────────────────────────────────────────────────
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
CLAUDE_MODEL = _env("REELS_CLAUDE_MODEL", "claude-sonnet-4-5-20250929")
CLIPS_PER_EPISODE = _env_int("REELS_CLIPS_PER_EPISODE", 8)
CLIP_MIN_SECONDS = _env_float("REELS_CLIP_MIN_SECONDS", 22.0)
CLIP_MAX_SECONDS = _env_float("REELS_CLIP_MAX_SECONDS", 75.0)
CLIP_LEAD_IN = _env_float("REELS_CLIP_LEAD_IN", 0.35)   # start a touch early
CLIP_TAIL_OUT = _env_float("REELS_CLIP_TAIL_OUT", 0.45) # let the last word land
# Two clips may not overlap by more than this fraction of the shorter one.
MAX_MOMENT_OVERLAP = _env_float("REELS_MAX_MOMENT_OVERLAP", 0.25)

# ── Render ────────────────────────────────────────────────────────────
REEL_WIDTH = 1080
REEL_HEIGHT = 1920
REEL_FPS = _env_int("REELS_FPS", 30)
REEL_CRF = _env_int("REELS_CRF", 20)
REEL_AUDIO_BITRATE = _env("REELS_AUDIO_BITRATE", "160k")
# blur  — video centred on a blurred, zoomed copy of itself (safe default)
# crop  — centre-crop to 9:16 (tight, best for single-speaker framing)
# card  — video in the upper two-thirds, solid brand panel below
LAYOUT = _env("REELS_LAYOUT", "blur")
BURN_CAPTIONS = _env_bool("REELS_BURN_CAPTIONS", True)
SHOW_HOOK_CARD = _env_bool("REELS_SHOW_HOOK_CARD", True)
HOOK_CARD_SECONDS = _env_float("REELS_HOOK_CARD_SECONDS", 2.6)
LOUDNORM = _env_bool("REELS_LOUDNORM", True)

# Caption styling (ASS). Keep the text inside Instagram's safe area: the
# bottom ~420px is covered by the caption/CTA overlay in the Reels player.
CAPTION_FONT = _env("REELS_CAPTION_FONT", "DejaVu Sans")
# The show is largely Hinglish and YouTube returns those captions in
# Devanagari. DejaVu has no Devanagari glyphs, so captions in that script get
# a font that does. Fontconfig sometimes papers over this with a fallback,
# but the fallback differs per machine — be explicit instead.
CAPTION_FONT_DEVANAGARI = _env("REELS_CAPTION_FONT_DEVANAGARI", "Noto Sans Devanagari")
CAPTION_FONT_SIZE = _env_int("REELS_CAPTION_FONT_SIZE", 64)
CAPTION_PRIMARY = _env("REELS_CAPTION_PRIMARY", "&H00FFFFFF")      # white
CAPTION_HIGHLIGHT = _env("REELS_CAPTION_HIGHLIGHT", "&H0000E5FF")  # amber
CAPTION_OUTLINE = _env("REELS_CAPTION_OUTLINE", "&H00000000")
CAPTION_MARGIN_V = _env_int("REELS_CAPTION_MARGIN_V", 520)
CAPTION_MAX_CHARS = _env_int("REELS_CAPTION_MAX_CHARS", 30)

BRAND_NAME = _env("REELS_BRAND_NAME", "The Divya Jain Podcast")
BRAND_HANDLE = _env("REELS_BRAND_HANDLE", "@thedivyajainpodcast")
BRAND_COLOR = _env("REELS_BRAND_COLOR", "0x11141A")
BRAND_ACCENT = _env("REELS_BRAND_ACCENT", "0xFFC400")
WATERMARK = _env_bool("REELS_WATERMARK", True)

# ── Scheduling ────────────────────────────────────────────────────────
TIMEZONE = _env("REELS_TIMEZONE", "Asia/Kolkata")
# Local-time slots a reel may go out in, best-performing first.
POST_SLOTS = [s.strip() for s in _env("REELS_POST_SLOTS", "09:30,13:15,19:45").split(",") if s.strip()]
DEFAULT_MAX_PER_PAGE_PER_DAY = _env_int("REELS_MAX_PER_PAGE_PER_DAY", 2)
# Don't let two pages run the same clip within this many hours.
CROSS_PAGE_GAP_HOURS = _env_int("REELS_CROSS_PAGE_GAP_HOURS", 20)
SCHEDULE_START_OFFSET_HOURS = _env_int("REELS_SCHEDULE_START_OFFSET_HOURS", 12)

# ── Publishing ────────────────────────────────────────────────────────
# Reels must be fetched by Instagram from a public URL. Pick how clips get
# there: s3 | r2 | supabase | base_url | none
UPLOAD_BACKEND = _env("REELS_UPLOAD_BACKEND", "none")
PUBLIC_BASE_URL = _env("REELS_PUBLIC_BASE_URL")   # for backend=base_url
S3_BUCKET = _env("REELS_S3_BUCKET")
S3_PREFIX = _env("REELS_S3_PREFIX", "reels")
S3_ENDPOINT_URL = _env("REELS_S3_ENDPOINT_URL")   # set for Cloudflare R2
SUPABASE_URL = _env("SUPABASE_URL")
SUPABASE_SERVICE_KEY = _env("SUPABASE_SERVICE_KEY")
SUPABASE_BUCKET = _env("REELS_SUPABASE_BUCKET", "reels")

IG_GRAPH_VERSION = _env("REELS_IG_GRAPH_VERSION", "v21.0")
IG_POLL_SECONDS = _env_int("REELS_IG_POLL_SECONDS", 6)
IG_POLL_ATTEMPTS = _env_int("REELS_IG_POLL_ATTEMPTS", 60)
SHARE_TO_FEED = _env_bool("REELS_SHARE_TO_FEED", True)

CONTENT_PILLARS = ["Business", "Money", "Career", "Relationships",
                   "Mental Health", "Wellness", "Spirituality", "Education"]


@dataclass
class Page:
    """One Instagram destination (a fan page, or the main account)."""

    handle: str
    label: str = ""
    enabled: bool = True
    # Graph API publishing
    ig_user_id: str = ""
    token_env: str = ""
    # vidIQ publishing (alternative to Graph API)
    vidiq_account_id: str = ""
    # "api"     — we hold a token and post directly
    # "handoff" — someone else runs the page; we hand them a ready-to-post pack
    delivery: str = "handoff"
    # A stand-in for a page whose real handle isn't known yet. It plans,
    # gets captions and gets a pack like any other page, so the whole system
    # can be exercised — but it can never be published to, whatever the rest
    # of its settings say. Swap in the real handle and drop this flag.
    placeholder: bool = False
    # editorial
    persona: str = ""
    topics: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    cta: str = ""
    credit_line: str = ""
    max_per_day: int = DEFAULT_MAX_PER_PAGE_PER_DAY

    @property
    def token(self) -> str:
        return os.getenv(self.token_env, "") if self.token_env else ""

    @property
    def can_publish_graph(self) -> bool:
        if self.placeholder:
            return False
        return self.delivery == "api" and bool(self.ig_user_id and self.token)

    @property
    def is_handoff(self) -> bool:
        # a placeholder is always handoff-only, so nothing can reach Instagram
        return self.placeholder or self.delivery != "api"

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        return d


PLACEHOLDER_PREFIX = "replace-"


def load_pages(path: Any = None, enabled_only: bool = True) -> list[Page]:
    """Read the fan-page roster. Returns [] if it hasn't been created yet.

    Entries whose handle is still an unedited placeholder are dropped, so a
    template left half-filled can never be posted to.
    """
    target = path or PAGES_PATH
    try:
        raw = json.loads(open(target, encoding="utf-8").read())
    except FileNotFoundError:
        return []
    known = set(Page.__dataclass_fields__)
    pages = []
    for entry in raw.get("pages", []):
        clean = {k: v for k, v in entry.items() if k in known}
        clean["handle"] = clean.get("handle", "").lstrip("@")
        if not clean["handle"]:
            continue
        if clean["handle"].lower().startswith(PLACEHOLDER_PREFIX):
            continue
        pages.append(Page(**clean))
    return [p for p in pages if p.enabled] if enabled_only else pages
