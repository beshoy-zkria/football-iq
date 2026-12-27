"""طبقة قاعدة البيانات (SQLite) — كل الجداول اللي المنصة محتاجاها."""
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS leagues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name_ar TEXT NOT NULL,
    name_en TEXT NOT NULL,
    country_ar TEXT
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,        -- الاسم القانوني (من football-data)
    name_ar TEXT,
    aliases TEXT DEFAULT '[]'         -- JSON list
);

CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    league_id INTEGER NOT NULL REFERENCES leagues(id),
    season TEXT NOT NULL,
    match_date TEXT NOT NULL,         -- YYYY-MM-DD
    kickoff TEXT,                     -- HH:MM (لو معروف)
    home_id INTEGER NOT NULL REFERENCES teams(id),
    away_id INTEGER NOT NULL REFERENCES teams(id),
    status TEXT NOT NULL DEFAULT 'scheduled',  -- finished | scheduled | unknown
    home_goals INTEGER,
    away_goals INTEGER,
    ht_home INTEGER,
    ht_away INTEGER,
    result_source TEXT,               -- football-data.co.uk | openfootball | manual
    fixture_source TEXT,              -- openfootball | football-data.co.uk
    updated_at TEXT,
    UNIQUE (league_id, match_date, home_id, away_id)
);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(match_date);
CREATE INDEX IF NOT EXISTS idx_matches_league ON matches(league_id, season);
CREATE INDEX IF NOT EXISTS idx_matches_status ON matches(status);

CREATE TABLE IF NOT EXISTS match_stats (
    match_id INTEGER PRIMARY KEY REFERENCES matches(id),
    home_shots INTEGER, away_shots INTEGER,
    home_sot INTEGER, away_sot INTEGER,
    home_corners INTEGER, away_corners INTEGER,
    home_yellow INTEGER, away_yellow INTEGER,
    home_red INTEGER, away_red INTEGER,
    home_xg REAL, away_xg REAL,
    source TEXT
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL REFERENCES matches(id),
    model_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    kickoff_at TEXT,
    locked INTEGER NOT NULL DEFAULT 1,   -- يتقفل قبل بداية المباراة
    payload TEXT NOT NULL,               -- JSON كامل للتقرير
    p_home REAL, p_draw REAL, p_away REAL,
    pick TEXT,                           -- HOME | DRAW | AWAY
    confidence INTEGER,
    settled INTEGER NOT NULL DEFAULT 0,
    settled_at TEXT,
    actual TEXT,                         -- HOME | DRAW | AWAY
    home_goals INTEGER,
    away_goals INTEGER,
    brier REAL,
    log_loss REAL,
    correct INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pred_match_model ON predictions(match_id, model_version);
CREATE INDEX IF NOT EXISTS idx_pred_settled ON predictions(settled);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,             -- user | assistant
    content TEXT NOT NULL,
    payload TEXT,                   -- JSON (تقرير/كروت)
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    endpoint TEXT,
    ts TEXT NOT NULL,
    ok INTEGER NOT NULL,
    note TEXT
);
CREATE INDEX IF NOT EXISTS idx_usage_provider ON api_usage(provider, ts);

CREATE TABLE IF NOT EXISTS system_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    where_at TEXT,
    message TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA journal_mode = {config.JOURNAL_MODE}")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def log_usage(conn: sqlite3.Connection, provider: str, endpoint: str, ok: bool, note: str = "") -> None:
    conn.execute(
        "INSERT INTO api_usage(provider, endpoint, ts, ok, note) VALUES(?,?,?,?,?)",
        (provider, endpoint, now_iso(), 1 if ok else 0, note),
    )


def log_error(conn: sqlite3.Connection, where_at: str, message: str) -> None:
    conn.execute(
        "INSERT INTO system_errors(ts, where_at, message) VALUES(?,?,?)",
        (now_iso(), where_at, str(message)[:2000]),
    )


def upsert_league(conn: sqlite3.Connection, code: str, name_ar: str, name_en: str, country_ar: str) -> int:
    conn.execute(
        "INSERT INTO leagues(code, name_ar, name_en, country_ar) VALUES(?,?,?,?) "
        "ON CONFLICT(code) DO UPDATE SET name_ar=excluded.name_ar, name_en=excluded.name_en, "
        "country_ar=excluded.country_ar",
        (code, name_ar, name_en, country_ar),
    )
    return conn.execute("SELECT id FROM leagues WHERE code = ?", (code,)).fetchone()["id"]


def get_or_create_team(conn: sqlite3.Connection, name: str, name_ar: str | None = None,
                       alias: str | None = None) -> int:
    row = conn.execute("SELECT id, aliases FROM teams WHERE name = ?", (name,)).fetchone()
    if row:
        if alias:
            aliases = json.loads(row["aliases"] or "[]")
            if alias not in aliases and alias != name:
                aliases.append(alias)
                conn.execute("UPDATE teams SET aliases = ? WHERE id = ?",
                             (json.dumps(aliases, ensure_ascii=False), row["id"]))
        return row["id"]
    aliases = json.dumps([alias] if alias and alias != name else [], ensure_ascii=False)
    cur = conn.execute("INSERT INTO teams(name, name_ar, aliases) VALUES(?,?,?)", (name, name_ar, aliases))
    return cur.lastrowid


def team_lookup_map(conn: sqlite3.Connection) -> dict[str, int]:
    """كل الأسماء والألقاب -> team_id."""
    out: dict[str, int] = {}
    for row in conn.execute("SELECT id, name, name_ar, aliases FROM teams"):
        out[row["name"].lower()] = row["id"]
        if row["name_ar"]:
            out[row["name_ar"]] = row["id"]
        for a in json.loads(row["aliases"] or "[]"):
            out[a.lower()] = row["id"]
    return out


def rows(conn: sqlite3.Connection, sql: str, params: Iterable = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
