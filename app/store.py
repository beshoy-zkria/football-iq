"""تخزين المحادثات والتحليلات المحفوظة."""
from __future__ import annotations

import json

from . import db


def create_conversation(conn, title: str) -> int:
    cur = conn.execute(
        "INSERT INTO conversations(title, created_at, updated_at) VALUES(?,?,?)",
        (title[:120], db.now_iso(), db.now_iso()),
    )
    return cur.lastrowid


def touch(conn, conversation_id: int) -> None:
    conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (db.now_iso(), conversation_id))


def add_message(conn, conversation_id: int, role: str, content: str, payload: dict | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO messages(conversation_id, role, content, payload, created_at) VALUES(?,?,?,?,?)",
        (conversation_id, role, content, json.dumps(payload, ensure_ascii=False) if payload else None, db.now_iso()),
    )
    touch(conn, conversation_id)
    return cur.lastrowid


def list_conversations(conn, limit: int = 50) -> list[dict]:
    rows = db.rows(
        conn,
        "SELECT c.id, c.title, c.created_at, c.updated_at, "
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS messages "
        "FROM conversations c ORDER BY c.updated_at DESC LIMIT ?",
        (limit,),
    )
    return rows


def get_messages(conn, conversation_id: int) -> list[dict]:
    out = []
    for r in db.rows(conn, "SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (conversation_id,)):
        out.append({
            "id": r["id"], "role": r["role"], "content": r["content"],
            "payload": json.loads(r["payload"]) if r["payload"] else None,
            "created_at": r["created_at"],
        })
    return out


def delete_conversation(conn, conversation_id: int) -> None:
    conn.execute("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))
    conn.execute("DELETE FROM conversations WHERE id=?", (conversation_id,))
