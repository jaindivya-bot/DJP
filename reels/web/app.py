"""The reels console — a local web UI for the whole pipeline.

    python -m reels.web

Opens on http://127.0.0.1:8777. It binds to localhost only: it holds your
Instagram tokens and can post, so it is not meant to be exposed.
"""

from __future__ import annotations

import argparse
import json
import os
import webbrowser
from pathlib import Path
from typing import Any

from flask import (Flask, abort, flash, redirect, render_template,
                   request, send_from_directory, url_for)

from .. import config
from ..lib import ledger
from ..lib.paths import (CLIPS_DIR, PAGES_PATH, REVIEW_DIR, SOURCE_DIR,
                         ensure_dirs, episode_clips_dir, episode_dir,
                         episode_work_dir)
from ..steps import s1_source, s2_moments, s3_render, s4_captions, s5_plan, s6_publish, s7_handoff
from . import jobs

app = Flask(__name__)
app.secret_key = "reels-console-local"


# ── helpers ───────────────────────────────────────────────────────────

def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def bundle(video_id: str) -> dict[str, Any]:
    ep = _read_json(episode_dir(video_id) / "episode.json", None)
    if ep is None:
        abort(404, f"no episode {video_id} — build it first")
    ep["transcript_path"] = str(episode_dir(video_id) / "transcript.json")
    work = episode_work_dir(video_id)
    return {
        "episode": ep,
        "moments": _read_json(work / "moments.json", []),
        "clips": _read_json(episode_clips_dir(video_id) / "clips.json", []),
        "captions": _read_json(work / "captions.json", {}),
        "plan": _read_json(work / "plan.json", []),
    }


def local_episodes() -> list[dict[str, Any]]:
    """Episodes already pulled onto this machine."""
    out = []
    for path in sorted(SOURCE_DIR.glob("*/episode.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True):
        ep = _read_json(path, None)
        if not ep:
            continue
        vid = ep["video_id"]
        ep["clip_count"] = len(_read_json(episode_clips_dir(vid) / "clips.json", []))
        out.append(ep)
    return out


def queue_rows(video_id: str = "") -> list[dict[str, Any]]:
    with ledger.connect() as conn:
        rows = [dict(r) for r in ledger.pending_posts(
            conn, statuses=("planned", "approved", "failed", "handed_off", "posted"))]
    return [r for r in rows if not video_id or r["video_id"] == video_id]


# The ledger's own words, said the way a person would say them.
PLAIN_STATUS = {
    "planned": "waiting for you",
    "approved": "approved",
    "posted": "posted",
    "handed_off": "in a folder to send",
    "skipped": "skipped",
    "failed": "failed",
}


@app.context_processor
def inject() -> dict[str, Any]:
    return {
        "brand": config.BRAND_NAME,
        "job_running": jobs.running(),
        "recent_jobs": jobs.recent(5),
        "pages": config.load_pages(enabled_only=False),
        "PLAIN_STATUS": PLAIN_STATUS,
    }


# ── views ─────────────────────────────────────────────────────────────

@app.route("/")
def index() -> str:
    with ledger.connect() as conn:
        stats = ledger.stats(conn)
    return render_template("index.html", episodes=local_episodes(), stats=stats,
                           queue=queue_rows()[:12], pages_path=PAGES_PATH,
                           review_dir=REVIEW_DIR)


@app.post("/fetch")
def fetch() -> Any:
    """Pull the channel's recent episodes so they can be picked from a list."""
    def work() -> None:
        for ep in s1_source.list_recent_episodes(limit=8):
            mins = int((ep.get("duration_s") or 0) // 60)
            print(f"{ep['video_id']}  {mins:>3}m  {ep['title'][:70]}")

    job_id = jobs.start("List recent episodes", work)
    return redirect(url_for("job_view", job_id=job_id))


@app.post("/build")
def build() -> Any:
    target = (request.form.get("target") or "").strip()
    clips = int(request.form.get("clips") or config.CLIPS_PER_EPISODE)
    layout = request.form.get("layout") or config.LAYOUT
    force = bool(request.form.get("force"))

    def work() -> None:
        print("1/5  source")
        episode = s1_source.run(target or None)
        print("\n2/5  moments")
        moments = s2_moments.run(episode, count=clips, force=force)
        if not moments:
            print("no usable moments — stopping")
            return
        print("\n3/5  render")
        rendered = s3_render.run(episode, moments, layout=layout, force=force)
        roster = config.load_pages()
        if not roster:
            print(f"\nno pages configured in {PAGES_PATH} — stopping after render")
            return
        print("\n4/5  captions")
        caps = s4_captions.run(episode, rendered, moments, roster, force=force)
        print("\n5/5  plan")
        plan = s5_plan.run(episode, rendered, moments, roster, caps)
        handoff = [p for p in roster if p.is_handoff]
        if handoff:
            print("\n6/5  handoff packs")
            s7_handoff.run(episode, rendered, plan, handoff)
        print(f"\ndone — {episode['video_id']}")

    job_id = jobs.start(f"Build reels{' · ' + target if target else ' · newest episode'}",
                        work, context={"kind": "build"})
    return redirect(url_for("job_view", job_id=job_id))


@app.route("/episode/<video_id>")
def episode_view(video_id: str) -> str:
    data = bundle(video_id)
    by_clip: dict[str, list[dict[str, Any]]] = {}
    for row in queue_rows(video_id):
        by_clip.setdefault(row["clip_id"], []).append(row)
    return render_template(
        "episode.html",
        video_id=video_id,
        episode=data["episode"],
        clips=data["clips"],
        captions=data["captions"],
        moments={m["id"]: m for m in data["moments"]},
        posts_by_clip=by_clip,
    )


@app.route("/clip/<video_id>/<path:filename>")
def clip_file(video_id: str, filename: str) -> Any:
    """Serve rendered reels so they can be watched in the browser."""
    directory = (CLIPS_DIR / video_id).resolve()
    target = (directory / filename).resolve()
    if not str(target).startswith(str(directory)):
        abort(403)
    return send_from_directory(directory, filename, conditional=True)


@app.post("/caption/<video_id>")
def save_caption(video_id: str) -> Any:
    clip_id = request.form["clip_id"]
    page = request.form["page"]
    text = request.form.get("caption", "").strip()

    path = episode_work_dir(video_id) / "captions.json"
    caps = _read_json(path, {})
    caps.setdefault(clip_id, {})[page] = text
    path.write_text(json.dumps(caps, indent=2, ensure_ascii=False), encoding="utf-8")

    with ledger.connect() as conn:
        conn.execute("UPDATE posts SET caption = ? WHERE clip_id = ? AND page = ?",
                     (text, clip_id, page))
    flash(f"caption saved for @{page}")
    return redirect(url_for("episode_view", video_id=video_id) + f"#clip-{clip_id}")


@app.post("/queue/<video_id>")
def queue_action(video_id: str) -> Any:
    action = request.form["action"]
    selected = request.form.getlist("post_id")
    if not selected:
        flash("nothing selected")
        return redirect(url_for("episode_view", video_id=video_id))
    status = {"approve": "approved", "skip": "skipped", "unskip": "planned"}[action]
    with ledger.connect() as conn:
        conn.execute(
            f"UPDATE posts SET status = ? WHERE id IN ({','.join('?' for _ in selected)})",
            [status, *selected])
    flash(f"{len(selected)} post(s) → {status}")
    return redirect(url_for("episode_view", video_id=video_id))


@app.post("/pack/<video_id>")
def pack(video_id: str) -> Any:
    data = bundle(video_id)
    handoff = [p for p in config.load_pages() if p.is_handoff]
    if not handoff:
        flash("no handoff pages in the roster")
        return redirect(url_for("episode_view", video_id=video_id))

    def work() -> None:
        s7_handoff.run(data["episode"], data["clips"], data["plan"], handoff)

    job_id = jobs.start(f"Handoff packs · {video_id}", work)
    return redirect(url_for("job_view", job_id=job_id))


@app.post("/publish")
def publish() -> Any:
    confirm = request.form.get("confirm") == "yes"
    due_only = request.form.get("due_only") == "yes"
    roster = [p for p in config.load_pages() if not p.is_handoff]
    if not roster:
        flash("no API-publishable pages — every enabled page is handoff")
        return redirect(url_for("index"))

    def work() -> None:
        s6_publish.run(roster, confirm=confirm, due_only=due_only)

    job_id = jobs.start("Publish" + ("" if confirm else " (dry run)"), work)
    return redirect(url_for("job_view", job_id=job_id))


# ── settings ──────────────────────────────────────────────────────────
# Keys live in .env, which is gitignored. This screen exists so nobody has
# to open a dotfile in a text editor. A key is never sent back to the
# browser: only whether one is set, and its last four characters.

ENV_PATH = Path(config.__file__).resolve().parent.parent / ".env"

SETTINGS = [
    ("ANTHROPIC_API_KEY", "Anthropic API key",
     "Lets the system read the transcript and choose moments properly, "
     "and write captions in each page's voice. Without it, clips are "
     "picked by keyword, which is much worse."),
    ("YOUTUBE_API_KEY", "YouTube API key",
     "Optional. Only speeds up finding your newest episode."),
]


def _read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            values[k.strip()] = v.strip()
    return values


def _write_env(updates: dict[str, str]) -> None:
    """Set these keys in .env, leaving every other line as it was."""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.partition("=")[0].strip()
        if key in updates:
            lines[i] = f"{key}={updates[key]}"
            seen.add(key)
    for key, value in updates.items():
        if key not in seen:
            lines.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV_PATH.chmod(0o600)   # the file holds secrets: owner only


@app.route("/settings", methods=["GET", "POST"])
def settings_view() -> Any:
    if request.method == "POST":
        updates = {}
        for key, label, _ in SETTINGS:
            value = request.form.get(key, "").strip()
            if value and not value.startswith("\u2022"):   # ignore the mask
                updates[key] = value
                os.environ[key] = value                      # live, this session
        if updates:
            _write_env(updates)
            flash(f"saved {', '.join(updates)} — restart Reels to use it everywhere")
        else:
            flash("nothing changed")
        return redirect(url_for("settings_view"))

    current = _read_env()
    fields = []
    for key, label, why in SETTINGS:
        value = current.get(key, "") or os.getenv(key, "")
        fields.append({
            "key": key, "label": label, "why": why,
            "set": bool(value),
            "masked": ("\u2022" * 8 + value[-4:]) if len(value) > 4 else "",
        })
    return render_template("settings.html", fields=fields, env_path=ENV_PATH)


@app.route("/pages", methods=["GET", "POST"])
def pages_view() -> Any:
    if request.method == "POST":
        raw = request.form.get("roster", "")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            flash(f"not valid JSON: {exc}")
            return render_template("pages.html", roster=raw, path=PAGES_PATH)
        PAGES_PATH.parent.mkdir(parents=True, exist_ok=True)
        PAGES_PATH.write_text(json.dumps(parsed, indent=2, ensure_ascii=False),
                              encoding="utf-8")
        flash("roster saved")
        return redirect(url_for("pages_view"))

    if PAGES_PATH.exists():
        roster = PAGES_PATH.read_text(encoding="utf-8")
    else:
        from ..run import PAGES_TEMPLATE
        roster = json.dumps(PAGES_TEMPLATE, indent=2)
    return render_template("pages.html", roster=roster, path=PAGES_PATH)


@app.route("/job/<job_id>")
def job_view(job_id: str) -> str:
    job = jobs.get(job_id)
    if job is None:
        abort(404)
    return render_template("job.html", job=job)


@app.route("/job/<job_id>/log")
def job_log(job_id: str) -> Any:
    """Polled by the job page so the log appears as it is written."""
    job = jobs.get(job_id)
    if job is None:
        abort(404)
    return {"status": job["status"], "log": job["log"], "error": job["error"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reels.web", description=__doc__)
    parser.add_argument("--port", type=int, default=8777)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    ensure_dirs()
    url = f"http://{args.host}:{args.port}"
    print(f"reels console → {url}")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    app.run(host=args.host, port=args.port, debug=False, threaded=True)
    return 0
