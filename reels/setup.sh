#!/usr/bin/env bash
# One-shot setup for the reels pipeline on a Mac or Linux machine.
#
#   bash reels/setup.sh
#
# Installs what is missing, writes the config files, checks the setup and
# offers to open the console. Safe to re-run: it never overwrites .env or
# an existing page roster.

set -u

BOLD=$'\033[1m'; DIM=$'\033[2m'; OK=$'\033[32m'; WARN=$'\033[33m'; BAD=$'\033[31m'; OFF=$'\033[0m'
say()  { printf '%s\n' "$*"; }
good() { printf '  %s✓%s %s\n' "$OK" "$OFF" "$*"; }
warn() { printf '  %s!%s %s\n' "$WARN" "$OFF" "$*"; }
bad()  { printf '  %s✗%s %s\n' "$BAD" "$OFF" "$*"; }

cd "$(dirname "$0")/.." || exit 1
REPO=$(pwd)
say "${BOLD}Reels pipeline setup${OFF}  ${DIM}($REPO)${OFF}"
say

# ── python ────────────────────────────────────────────────────────────
PY=""
FOUND=""   # remember what we did see, so the error can name it
# Homebrew's pythons are listed first: macOS ships a 3.9 that is too old,
# and it shadows a newer one on PATH.
for candidate in python3.13 python3.12 python3.11 python3.10 python3 python; do
  command -v "$candidate" >/dev/null 2>&1 || continue
  ver=$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || continue
  [ -n "$ver" ] || continue
  if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$candidate"; break
  fi
  [ -n "$FOUND" ] || FOUND="$candidate $ver"
done
if [ -z "$PY" ]; then
  if [ -n "$FOUND" ]; then
    bad "Python 3.10 or newer is required. Found only ${FOUND% *} ${FOUND#* }."
    say "    The Python that ships with macOS is 3.9, which is too old."
  else
    bad "Python 3.10 or newer is required and was not found."
  fi
  say "    macOS:  brew install python"
  say "    Ubuntu: sudo apt install python3 python3-pip python3-venv"
  exit 1
fi
good "python: $($PY --version 2>&1)"

# ── system tools ──────────────────────────────────────────────────────
INSTALLER=""
if command -v brew >/dev/null 2>&1; then INSTALLER="brew"
elif command -v apt-get >/dev/null 2>&1; then INSTALLER="apt"; fi

need_ffmpeg=0
command -v ffmpeg >/dev/null 2>&1 && good "ffmpeg: $(command -v ffmpeg)" || { bad "ffmpeg is missing"; need_ffmpeg=1; }

if [ "$need_ffmpeg" = 1 ]; then
  case "$INSTALLER" in
    brew) say "    installing ffmpeg…"; brew install ffmpeg ;;
    apt)  say "    installing ffmpeg…"; sudo apt-get update -qq && sudo apt-get install -y ffmpeg ;;
    *)    say "    install ffmpeg, then re-run this script"; exit 1 ;;
  esac
  command -v ffmpeg >/dev/null 2>&1 && good "ffmpeg installed" || { bad "ffmpeg still missing"; exit 1; }
fi

# ── Devanagari font — the show is mostly Hinglish ─────────────────────
if command -v fc-list >/dev/null 2>&1; then
  if fc-list 2>/dev/null | grep -qi "devanagari"; then
    good "a Devanagari font is installed (captions will set correctly)"
  else
    warn "no Devanagari font — Hinglish captions will use whatever gets substituted"
    case "$INSTALLER" in
      brew) say "    brew install --cask font-noto-sans-devanagari" ;;
      apt)  say "    sudo apt install fonts-noto-devanagari" ;;
    esac
  fi
elif [ "$(uname)" = "Darwin" ]; then
  # macOS ships Devanagari MN / Kohinoor Devanagari system-wide
  good "macOS ships a Devanagari font (captions will set correctly)"
fi

# ── python packages ───────────────────────────────────────────────────
say
say "${BOLD}Installing Python packages${OFF}"
if [ -d .venv ]; then
  good "using the existing .venv"
else
  "$PY" -m venv .venv 2>/dev/null && good "created .venv" || warn "could not create a venv; installing into the current environment"
fi
if [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
  PY="python"
fi
"$PY" -m pip install -q --upgrade pip >/dev/null 2>&1
if "$PY" -m pip install -q -r requirements.txt; then
  good "requirements installed"
else
  bad "pip install failed — see the output above"; exit 1
fi
"$PY" -m pip show yt-dlp >/dev/null 2>&1 && good "yt-dlp installed" || warn "yt-dlp missing — episodes cannot be downloaded"

# A double-clickable launcher, so daily use needs no Terminal.
if [ -f "$REPO/Reels.command" ]; then
  chmod +x "$REPO/Reels.command" 2>/dev/null
  if [ -d "$HOME/Desktop" ] && [ ! -e "$HOME/Desktop/Reels.command" ]; then
    ln -s "$REPO/Reels.command" "$HOME/Desktop/Reels.command" 2>/dev/null \
      && good "put Reels on your Desktop — double-click it to start" \
      || warn "could not add the Desktop shortcut; double-click $REPO/Reels.command"
  else
    good "launcher ready — double-click Reels.command in $REPO"
  fi
fi

# yt-dlp needs a JS runtime for YouTube; without one, downloads 403.
if command -v deno >/dev/null 2>&1 || command -v node >/dev/null 2>&1; then
  good "JavaScript runtime for yt-dlp"
elif command -v brew >/dev/null 2>&1; then
  say "  installing deno (yt-dlp needs it for YouTube) ..."
  brew install deno >/dev/null 2>&1 && good "deno installed" \
    || warn "could not install deno — run: brew install deno"
else
  warn "no JavaScript runtime — YouTube downloads will fail with 403"
  say "    macOS: brew install deno    Ubuntu: snap install deno"
fi

# ── config files ──────────────────────────────────────────────────────
say
say "${BOLD}Config${OFF}"
if [ -f .env ]; then
  good ".env already exists — leaving it alone"
else
  cp .env.example .env && good "wrote .env from .env.example"
fi
if [ -f reels/pages.json ]; then
  good "reels/pages.json already exists — leaving it alone"
else
  cp reels/pages.example.json reels/pages.json && good "wrote reels/pages.json from the example roster"
fi

if ! grep -qE '^ANTHROPIC_API_KEY=.+' .env 2>/dev/null \
   || grep -qiE '^ANTHROPIC_API_KEY=(your_|changeme|todo)' .env 2>/dev/null; then
  say
  warn "ANTHROPIC_API_KEY is not set in .env"
  say "    Without it the pipeline still runs, but it picks moments with a keyword"
  say "    heuristic and writes captions from a template. The clips are fine; the"
  say "    choices and the writing are much worse. Add the key, then re-run doctor."
fi

# ── check ─────────────────────────────────────────────────────────────
say
say "${BOLD}Checking the setup${OFF}"
"$PY" -m reels.run doctor
say
say "${BOLD}Ready.${OFF}"
say "  Open the console:   ${DIM}$PY -m reels.web${OFF}"
say "  Or from the CLI:    ${DIM}$PY -m reels.run build${OFF}"
if [ -f .venv/bin/activate ]; then
  say
  say "  ${DIM}In a new terminal, activate the environment first: source .venv/bin/activate${OFF}"
fi
say

printf 'Open the console now? [Y/n] '
read -r answer || answer="n"
case "${answer:-Y}" in
  [Nn]*) say "Run '$PY -m reels.web' when you are ready." ;;
  *)     exec "$PY" -m reels.web ;;
esac
