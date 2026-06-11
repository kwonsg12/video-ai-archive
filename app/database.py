"""SQLite 스키마 + FTS5 전문검색.

- videos / segments / scenes 본문 테이블
- segments_fts / scenes_fts : FTS5 가상 테이블 (rowid = 본문 테이블 id)
모든 결과는 파일(data/archive.db)에 영속된다.
"""
import sqlite3
import threading
from contextlib import contextmanager

from .config import get_settings

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _connect() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(
            get_settings().sqlite_path, check_same_thread=False
        )
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
    return _conn


@contextmanager
def db():
    """직렬화된 커넥션 핸들. 단일 프로세스 기준 동시성 보호."""
    conn = _connect()
    with _lock:
        yield conn


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS videos (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                filename         TEXT NOT NULL,
                stored_path      TEXT NOT NULL,
                duration         REAL,
                status           TEXT NOT NULL DEFAULT 'pending',
                error            TEXT,
                prohibited       INTEGER NOT NULL DEFAULT 0,
                prohibited_reason TEXT,
                manual_path      TEXT,
                created_at       TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS segments (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id  INTEGER NOT NULL,
                start     REAL,
                end       REAL,
                raw_text  TEXT,
                text      TEXT
            );

            CREATE TABLE IF NOT EXISTS scenes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id    INTEGER NOT NULL,
                ts          REAL,
                frame_path  TEXT,
                description TEXT,
                tags        TEXT
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(text);
            CREATE VIRTUAL TABLE IF NOT EXISTS scenes_fts USING fts5(description);
            """
        )
        conn.commit()


# ── videos ────────────────────────────────────────────────
def create_video(filename: str, stored_path: str, created_at: str) -> int:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO videos (filename, stored_path, status, created_at) "
            "VALUES (?, ?, 'processing', ?)",
            (filename, stored_path, created_at),
        )
        conn.commit()
        return cur.lastrowid


def update_video(video_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with db() as conn:
        conn.execute(
            f"UPDATE videos SET {cols} WHERE id = ?",
            (*fields.values(), video_id),
        )
        conn.commit()


def get_video(video_id: int) -> sqlite3.Row | None:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM videos WHERE id = ?", (video_id,)
        ).fetchone()


def list_videos() -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM videos ORDER BY id DESC"
        ).fetchall()


# ── segments ──────────────────────────────────────────────
def add_segment(video_id: int, start, end, raw_text, text) -> int:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO segments (video_id, start, end, raw_text, text) "
            "VALUES (?, ?, ?, ?, ?)",
            (video_id, start, end, raw_text, text),
        )
        seg_id = cur.lastrowid
        conn.execute(
            "INSERT INTO segments_fts (rowid, text) VALUES (?, ?)",
            (seg_id, text or ""),
        )
        conn.commit()
        return seg_id


# ── scenes ────────────────────────────────────────────────
def add_scene(video_id: int, ts, frame_path, description, tags) -> int:
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO scenes (video_id, ts, frame_path, description, tags) "
            "VALUES (?, ?, ?, ?, ?)",
            (video_id, ts, frame_path, description, tags),
        )
        scene_id = cur.lastrowid
        # 설명 + 태그를 함께 전문색인(태그도 키워드 검색 대상이 되도록)
        fts_text = ((description or "") + " " + (tags or "")).strip()
        conn.execute(
            "INSERT INTO scenes_fts (rowid, description) VALUES (?, ?)",
            (scene_id, fts_text),
        )
        conn.commit()
        return scene_id


def segments_for(video_id: int) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM segments WHERE video_id = ? ORDER BY start", (video_id,)
        ).fetchall()


def scenes_for(video_id: int) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM scenes WHERE video_id = ? ORDER BY ts", (video_id,)
        ).fetchall()


# ── 검색 보조 ─────────────────────────────────────────────
def fts_segments(match: str, limit: int) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(
            "SELECT s.id, s.video_id, s.start, s.end, s.text, "
            "       bm25(segments_fts) AS score "
            "FROM segments_fts JOIN segments s ON s.id = segments_fts.rowid "
            "WHERE segments_fts MATCH ? ORDER BY score LIMIT ?",
            (match, limit),
        ).fetchall()


def fts_scenes(match: str, limit: int) -> list[sqlite3.Row]:
    with db() as conn:
        return conn.execute(
            "SELECT s.id, s.video_id, s.ts, s.description, s.tags, "
            "       bm25(scenes_fts) AS score "
            "FROM scenes_fts JOIN scenes s ON s.id = scenes_fts.rowid "
            "WHERE scenes_fts MATCH ? ORDER BY score LIMIT ?",
            (match, limit),
        ).fetchall()


def get_segment(seg_id: int) -> sqlite3.Row | None:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM segments WHERE id = ?", (seg_id,)
        ).fetchone()


def get_scene(scene_id: int) -> sqlite3.Row | None:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM scenes WHERE id = ?", (scene_id,)
        ).fetchone()
