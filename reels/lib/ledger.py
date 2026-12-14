"""SQLite ledger: the pipeline's memory.

Every episode fetched, moment chosen, clip rendered and reel posted is
recorded here. This is what makes the pipeline safe to re-run: it will
never re-cut a moment it has already cut, and never post the same clip to
the same page twice.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from .paths import LEDGER_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    video_id     TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    url          TEXT NOT NULL,
    published_at TEXT,
    duration_s   REAL,
    guest        TEXT,
    fetched_at   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS moments (
    id         TEXT PRIMARY KEY,           -- "{video_id}-{idx:02d}"
    video_id   TEXT NOT NULL REFERENCES episodes(video_id),
    idx        INTEGER NOT NULL,
    start_s    REAL NOT NULL,
    end_s      REAL NOT NULL,
    hook       TEXT NOT NULL,
    topic      TEXT,
    pillar     TEXT,
    score      REAL,
    quote      TEXT,
    rationale  TEXT,
    created_at REAL NOT NULL,
    UNIQUE (video_id, idx)
);

CREATE TABLE IF NOT EXISTS clips (
    id          TEXT PRIMARY KEY,          -- same id as the moment
    moment_id   TEXT NOT NULL REFERENCES moments(id),
    path        TEXT NOT NULL,
    duration_s  REAL,
    width       INTEGER,
    height      INTEGER,
    layout      TEXT,
    rendered_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id       TEXT NOT NULL REFERENCES clips(id),
    page          TEXT NOT NULL,
    caption       TEXT,
    scheduled_for TEXT,
    status        TEXT NOT NULL,           -- planned|approved|publishing|posted|failed|skipped
    ig_media_id   TEXT,
    permalink     TEXT,
    video_url     TEXT,
    error         TEXT,
    created_at    REAL NOT NULL,
    posted_at     REAL,
    UNIQUE (clip_id, page)
);

CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);
CREATE INDEX IF NOT EXISTS idx_moments_video ON moments(video_id);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that landed after a database was first created."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(posts)")}
    for column, ddl in (("video_url", "ALTER TABLE posts ADD COLUMN video_url TEXT"),):
        if column not in have:
            conn.execute(ddl)


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = Path(path or LEDGER_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


# ── writes ────────────────────────────────────────────────────────────

def record_episode(conn: sqlite3.Connection, ep: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO episodes (video_id, title, url, published_at, duration_s, guest, fetched_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(video_id) DO UPDATE SET
             title=excluded.title, url=excluded.url, published_at=excluded.published_at,
             duration_s=excluded.duration_s, guest=excluded.guest""",
        (ep["video_id"], ep["title"], ep["url"], ep.get("published_at"),
         ep.get("duration_s"), ep.get("guest"), time.time()),
    )


def record_moment(conn: sqlite3.Connection, m: dict[str, Any]) -> str:
    mid = m["id"]
    conn.execute(
        """INSERT INTO moments (id, video_id, idx, start_s, end_s, hook, topic, pillar,
                                score, quote, rationale, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             start_s=excluded.start_s, end_s=excluded.end_s, hook=excluded.hook,
             topic=excluded.topic, pillar=excluded.pillar, score=excluded.score,
             quote=excluded.quote, rationale=excluded.rationale""",
        (mid, m["video_id"], m["idx"], m["start_s"], m["end_s"], m["hook"],
         m.get("topic"), m.get("pillar"), m.get("score"), m.get("quote"),
         m.get("rationale"), time.time()),
    )
    return mid


def record_clip(conn: sqlite3.Connection, c: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO clips (id, moment_id, path, duration_s, width, height, layout, rendered_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             path=excluded.path, duration_s=excluded.duration_s, width=excluded.width,
             height=excluded.height, layout=excluded.layout, rendered_at=excluded.rendered_at""",
        (c["id"], c["moment_id"], str(c["path"]), c.get("duration_s"), c.get("width"),
         c.get("height"), c.get("layout"), time.time()),
    )


def plan_post(conn: sqlite3.Connection, clip_id: str, page: str, caption: str,
              scheduled_for: str | None) -> bool:
    """Insert a planned post. Returns False if this clip was already sent to this page."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO posts (clip_id, page, caption, scheduled_for, status, created_at)
           VALUES (?, ?, ?, ?, 'planned', ?)""",
        (clip_id, page, caption, scheduled_for, time.time()),
    )
    return cur.rowcount > 0


def mark_post(conn: sqlite3.Connection, post_id: int, status: str, **fields: Any) -> None:
    cols = ["status = ?"]
    vals: list[Any] = [status]
    for key in ("ig_media_id", "permalink", "video_url", "error", "caption"):
        if key in fields:
            cols.append(f"{key} = ?")
            vals.append(fields[key])
    if status == "posted":
        cols.append("posted_at = ?")
        vals.append(time.time())
    vals.append(post_id)
    conn.execute(f"UPDATE posts SET {', '.join(cols)} WHERE id = ?", vals)


# ── reads ─────────────────────────────────────────────────────────────

def episode_exists(conn: sqlite3.Connection, video_id: str) -> bool:
    return conn.execute("SELECT 1 FROM episodes WHERE video_id = ?", (video_id,)).fetchone() is not None


def posted_moment_windows(conn: sqlite3.Connection, video_id: str) -> list[tuple[float, float]]:
    """Time windows of this episode that already became clips — used to avoid overlap."""
    rows = conn.execute(
        """SELECT m.start_s, m.end_s FROM moments m
           JOIN clips c ON c.moment_id = m.id
           WHERE m.video_id = ?""",
        (video_id,),
    ).fetchall()
    return [(r["start_s"], r["end_s"]) for r in rows]


def pending_posts(conn: sqlite3.Connection, statuses: Iterable[str] = ("planned",),
                  page: str | None = None, due_only: bool = False,
                  now_iso: str | None = None) -> list[sqlite3.Row]:
    placeholders = ",".join("?" for _ in statuses)
    sql = f"""SELECT p.*, c.path AS clip_path, m.hook, m.video_id
              FROM posts p
              JOIN clips c ON c.id = p.clip_id
              JOIN moments m ON m.id = c.moment_id
              WHERE p.status IN ({placeholders})"""
    params: list[Any] = list(statuses)
    if page:
        sql += " AND p.page = ?"
        params.append(page)
    if due_only and now_iso:
        sql += " AND (p.scheduled_for IS NULL OR p.scheduled_for <= ?)"
        params.append(now_iso)
    sql += " ORDER BY COALESCE(p.scheduled_for, '') ASC, p.id ASC"
    return conn.execute(sql, params).fetchall()


def page_post_count(conn: sqlite3.Connection, page: str, day: str) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS n FROM posts
           WHERE page = ? AND substr(COALESCE(scheduled_for, ''), 1, 10) = ?
             AND status != 'skipped'""",
        (page, day),
    ).fetchone()
    return int(row["n"])


def hosted_objects(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Posts that are live and still have a copy of the clip sitting in storage."""
    return conn.execute(
        """SELECT id, page, video_url FROM posts
           WHERE status = 'posted' AND video_url IS NOT NULL AND video_url != ''"""
    ).fetchall()


def clear_hosted(conn: sqlite3.Connection, post_id: int) -> None:
    conn.execute("UPDATE posts SET video_url = NULL WHERE id = ?", (post_id,))


def stats(conn: sqlite3.Connection) -> dict[str, Any]:
    def one(sql: str) -> int:
        return int(conn.execute(sql).fetchone()[0])

    by_status = {
        r["status"]: r["n"]
        for r in conn.execute("SELECT status, COUNT(*) AS n FROM posts GROUP BY status")
    }
    return {
        "episodes": one("SELECT COUNT(*) FROM episodes"),
        "moments": one("SELECT COUNT(*) FROM moments"),
        "clips": one("SELECT COUNT(*) FROM clips"),
        "posts_by_status": by_status,
    }


def dump_json(conn: sqlite3.Connection, table: str) -> str:
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]
    return json.dumps(rows, indent=2, default=str)
