#!/usr/bin/env python3
"""Step 1 — check that every dependency the Reels pipeline needs is installed."""

import subprocess
import sys

import reels_config as cfg


def _version(binary, args=("--version",)):
    try:
        out = subprocess.run([binary, *args], capture_output=True, text=True, timeout=30)
        return (out.stdout or out.stderr).splitlines()[0].strip()
    except Exception as exc:  # noqa: BLE001
        return f"(could not read version: {exc})"


def check(verbose=True):
    problems = []
    report = []

    for binary in cfg.REQUIRED_BINARIES:
        path = cfg.which(binary)
        if path:
            report.append(f"  OK   {binary:<8} {_version(binary)}")
        else:
            report.append(f"  MISS {binary:<8} not found on PATH")
            problems.append(binary)

    # libass support in ffmpeg is what burns the captions in.
    if cfg.which("ffmpeg"):
        filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"],
                                 capture_output=True, text=True).stdout
        if " ass " in filters or "\nass " in filters or " ass  " in filters:
            report.append("  OK   ffmpeg has the 'ass' filter (libass) for burned-in captions")
        else:
            report.append("  MISS ffmpeg was built without libass — captions cannot be burned in")
            problems.append("ffmpeg+libass")

    try:
        import faster_whisper  # noqa: F401
        ver = getattr(faster_whisper, "__version__", "installed")
        report.append(f"  OK   faster-whisper {ver}")
    except ImportError:
        try:
            import whisper  # noqa: F401
            report.append("  OK   openai-whisper (fallback transcriber)")
        except ImportError:
            report.append("  MISS no transcriber — install faster-whisper (preferred) or openai-whisper")
            problems.append("faster-whisper")

    if cfg.ANTHROPIC_API_KEY:
        report.append("  OK   ANTHROPIC_API_KEY set (clip selection will use Claude)")
    else:
        report.append("  NOTE ANTHROPIC_API_KEY not set — clip selection falls back to the heuristic scorer")

    if verbose:
        print("Reels pipeline — dependency check")
        print("\n".join(report))
        if problems:
            print("\nMissing: " + ", ".join(problems))
            print("Install with:")
            print("  pip install yt-dlp faster-whisper")
            print("  # macOS:  brew install ffmpeg")
            print("  # Debian: sudo apt install ffmpeg")
        else:
            print("\nEverything the pipeline needs is installed.")

    return problems


def main():
    sys.exit(1 if check() else 0)


if __name__ == "__main__":
    main()
