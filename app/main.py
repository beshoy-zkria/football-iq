"""FOOTBALL IQ — تطبيق FastAPI (MVP).

تشغيل:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import chat, config, db, engine, evaluate, ingest, names, providers, store

app = FastAPI(title="FOOTBALL IQ", version="1.0.0-mvp")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"]
        if not n:
            ingest.ingest_local(conn, include_history=True)
        conn.commit()


# ---------------- نماذج الإدخال ----------------
class ChatIn(BaseModel):
    message: str
    conversation_id: int | None = None


class AnalyzeIn(BaseModel):
    match_id: int | None = None
    home: str | None = None
    away: str | None = None
    date: str | None = None


class LockIn(BaseModel):
    days_ahead: int = 7


# ---------------- أدوات ----------------
def _match_row(conn, match_id: int) -> dict:
    row = conn.execute(
        """SELECT m.*, th.name AS home_name, ta.name AS away_name FROM matches m
           JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id WHERE m.id=?""",
        (match_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "المباراة غير موجودة")
    return dict(row)


def _team_by_text(conn, text: str) -> int | None:
    canon = names.resolve_any(text)
    if canon:
        row = conn.execute("SELECT id FROM teams WHERE name=?", (canon,)).fetchone()
        if row:
            return row["id"]
    row = conn.execute("SELECT id FROM teams WHERE name LIKE ? LIMIT 1", (f"%{text}%",)).fetchone()
    return row["id"] if row else None


def _match_cards(conn, model, rows: list[dict]) -> list[dict]:
    return [chat.match_card(conn, model, r) for r in rows]


# ---------------- الحالة والمصادر ----------------
@app.get("/api/health")
def health():
    return {"ok": True, "app": "FOOTBALL IQ", "model": engine.MODEL_VERSION}


@app.get("/api/meta")
def meta():
    with db.connect() as conn:
        latest = conn.execute("SELECT MAX(match_date) d FROM matches WHERE status='finished'").fetchone()["d"]
        scheduled = conn.execute("SELECT MAX(match_date) d FROM matches WHERE status='scheduled'").fetchone()["d"]
        counts = conn.execute(
            "SELECT (SELECT COUNT(*) FROM matches) matches, (SELECT COUNT(*) FROM teams) teams,"
            " (SELECT COUNT(*) FROM leagues) leagues, (SELECT COUNT(*) FROM predictions) predictions"
        ).fetchone()
        return {
            "sources": providers.provider_status(conn),
            "data": {
                "latest_result_date": latest,
                "last_fixture_date": scheduled,
                "matches": counts["matches"], "teams": counts["teams"],
                "leagues": counts["leagues"], "predictions": counts["predictions"],
                "last_ingest": db.get_meta(conn, "last_ingest"),
                "last_download": db.get_meta(conn, "last_download"),
                "fd_org_synced_at": db.get_meta(conn, "football-data.org_synced_at"),
                "api_football_synced_at": db.get_meta(conn, "api-football_synced_at"),
            },
            "llm": {"enabled": chat.llm_available(), "model": config.LLM_MODEL if chat.llm_available() else None},
            "coverage_note": "الدوريات المغطاة حاليًا: إنجلترا (الممتاز والبطولة)، إسبانيا، إيطاليا، ألمانيا، فرنسا، هولندا، البرتغال.",
        }


# ---------------- المباريات ----------------
@app.get("/api/matches")
def matches(day: str = Query("today"), league: str | None = None, limit: int = 60):
    day_iso = date.today().isoformat() if day == "today" else (
        (date.today() + timedelta(days=1)).isoformat() if day == "tomorrow" else day)
    with db.connect() as conn:
        rows = chat.matches_for_date(conn, day_iso, league)[:limit]
        model = engine.get_model()
        cards = _match_cards(conn, model, rows)
        return {"date": day_iso, "count": len(cards), "matches": cards}


@app.get("/api/matches/{match_id}")
def match_detail(match_id: int):
    with db.connect() as conn:
        row = _match_row(conn, match_id)
        model = engine.get_model()
        return engine.build_report(model, row)


# ---------------- التحليل ----------------
@app.post("/api/analyze")
def analyze(inp: AnalyzeIn):
    with db.connect() as conn:
        model = engine.get_model()
        if inp.match_id:
            row = _match_row(conn, inp.match_id)
            return engine.build_report(model, row)
        if not inp.home or not inp.away:
            raise HTTPException(400, "لازم تحدد مباراة أو فريقين")
        hid, aid = _team_by_text(conn, inp.home), _team_by_text(conn, inp.away)
        if not hid or not aid:
            raise HTTPException(404, "مش لاقي أحد الفريقين في قاعدة البيانات. الدوريات المغطاة مذكورة في /api/meta")
        day = inp.date or date.today().isoformat()
        return chat._report_for_pair(conn, model, hid, aid, day)


# ---------------- المحادثة ----------------
@app.post("/api/chat")
def chat_endpoint(inp: ChatIn):
    with db.connect() as conn:
        result = chat.handle(conn, inp.message, inp.conversation_id)
        conn.commit()
        return result


@app.get("/api/conversations")
def conversations():
    with db.connect() as conn:
        return {"conversations": store.list_conversations(conn)}


@app.get("/api/conversations/{conversation_id}")
def conversation(conversation_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        if not row:
            raise HTTPException(404, "المحادثة غير موجودة")
        return {"id": row["id"], "title": row["title"], "messages": store.get_messages(conn, conversation_id)}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: int):
    with db.connect() as conn:
        store.delete_conversation(conn, conversation_id)
        conn.commit()
        return {"deleted": True}


# ---------------- الدوريات والفرق ----------------
@app.get("/api/leagues")
def leagues():
    with db.connect() as conn:
        rows = db.rows(
            conn,
            """SELECT l.id, l.code, l.name_ar, l.name_en, l.country_ar,
                      (SELECT COUNT(*) FROM matches m WHERE m.league_id=l.id) matches,
                      (SELECT COUNT(*) FROM matches m WHERE m.league_id=l.id AND m.status='finished') played
               FROM leagues l ORDER BY l.id""",
        )
        return {"leagues": rows}


@app.get("/api/leagues/{code}/standings")
def standings(code: str, season: str | None = None):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM leagues WHERE code=?", (code,)).fetchone()
        if not row:
            raise HTTPException(404, "الدوري غير موجود")
        model = engine.get_model()
        season = season or chat._current_season(conn)
        rows = model.standings(row["id"], season)
        recent = db.rows(
            conn,
            """SELECT m.id, m.match_date, m.kickoff, m.status, m.home_goals, m.away_goals,
                      th.name AS home, th.name_ar AS home_ar, ta.name AS away, ta.name_ar AS away_ar
               FROM matches m JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id
               WHERE m.league_id=? AND m.season=? ORDER BY m.match_date DESC LIMIT 20""",
            (row["id"], season),
        )
        return {"league": {"code": row["code"], "name_ar": row["name_ar"]}, "season": engine.season_label(season),
                "standings": rows, "recent_matches": recent}


@app.get("/api/teams")
def teams(q: str = ""):
    with db.connect() as conn:
        if q:
            rows = db.rows(
                conn,
                "SELECT id, name, name_ar FROM teams WHERE name LIKE ? OR name_ar LIKE ? OR aliases LIKE ? LIMIT 30",
                (f"%{q}%", f"%{q}%", f"%{q}%"),
            )
        else:
            rows = db.rows(conn, "SELECT id, name, name_ar FROM teams ORDER BY name LIMIT 400")
        return {"teams": rows}


@app.get("/api/teams/{team_id}")
def team_detail(team_id: int):
    with db.connect() as conn:
        team = conn.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
        if not team:
            raise HTTPException(404, "الفريق غير موجود")
        model = engine.get_model()
        prof = model.profile(team_id)
        upcoming = db.rows(
            conn,
            """SELECT m.id, m.match_date, m.kickoff, th.name AS home, th.name_ar AS home_ar,
                      ta.name AS away, ta.name_ar AS away_ar, l.name_ar AS league_ar
               FROM matches m JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id
               JOIN leagues l ON l.id=m.league_id
               WHERE (m.home_id=? OR m.away_id=?) AND m.status='scheduled'
                 AND m.match_date >= date('now')
               ORDER BY m.match_date LIMIT 5""",
            (team_id, team_id),
        )
        # ترتيب الفريق في دوري آخر موسم
        league_row = conn.execute(
            """SELECT league_id, season FROM matches WHERE home_id=? OR away_id=?
               ORDER BY match_date DESC LIMIT 1""", (team_id, team_id)).fetchone()
        table_pos = None
        if league_row:
            table = model.standings(league_row["league_id"], league_row["season"])
            for t in table:
                if t["team_id"] == team_id:
                    table_pos = t
                    break
        return {"team": dict(team), "profile": prof, "upcoming": upcoming, "table_row": table_pos}


# ---------------- التوقعات والدقة ----------------
@app.get("/api/predictions")
def predictions(day: str = Query("today"), league: str | None = None, limit: int = 60):
    day_iso = date.today().isoformat() if day == "today" else (
        (date.today() + timedelta(days=1)).isoformat() if day == "tomorrow" else day)
    with db.connect() as conn:
        model = engine.get_model()
        rows = chat.matches_for_date(conn, day_iso, league)[:limit]
        cards = [c for c in _match_cards(conn, model, rows)]
        cards.sort(key=lambda c: -(c["prediction"]["confidence"] if c["prediction"] else 0))
        return {"date": day_iso, "count": len(cards), "matches": cards}


@app.post("/api/predictions/lock")
def lock(inp: LockIn):
    with db.connect() as conn:
        n = evaluate.lock_upcoming(conn, inp.days_ahead)
        conn.commit()
        return {"locked": n}


@app.post("/api/predictions/settle")
def settle():
    with db.connect() as conn:
        n = evaluate.settle(conn)
        conn.commit()
        return {"settled": n}


@app.get("/api/accuracy")
def accuracy():
    with db.connect() as conn:
        out = evaluate.summary(conn)
        out["backtest"] = evaluate.backtest_summary(conn)
        return out


@app.post("/api/accuracy/backtest")
def run_backtest(days: int = 150):
    with db.connect() as conn:
        res = evaluate.backtest(conn, days=days)
        conn.commit()
        return res


# ---------------- الإدارة ----------------
@app.get("/api/admin/stats")
def admin_stats():
    with db.connect() as conn:
        return {
            "counts": {
                "matches": conn.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"],
                "finished": conn.execute("SELECT COUNT(*) c FROM matches WHERE status='finished'").fetchone()["c"],
                "scheduled": conn.execute("SELECT COUNT(*) c FROM matches WHERE status='scheduled'").fetchone()["c"],
                "teams": conn.execute("SELECT COUNT(*) c FROM teams").fetchone()["c"],
                "conversations": conn.execute("SELECT COUNT(*) c FROM conversations").fetchone()["c"],
                "messages": conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"],
                "predictions": conn.execute("SELECT COUNT(*) c FROM predictions").fetchone()["c"],
                "settled": conn.execute("SELECT COUNT(*) c FROM predictions WHERE settled=1").fetchone()["c"],
            },
            "providers": providers.provider_status(conn),
            "usage_by_provider": db.rows(
                conn,
                "SELECT provider, COUNT(*) calls, SUM(ok) ok_calls, MAX(ts) last_call FROM api_usage GROUP BY provider",
            ),
            "errors": db.rows(conn, "SELECT * FROM system_errors ORDER BY id DESC LIMIT 20"),
            "last_ingest": db.get_meta(conn, "last_ingest"),
            "latest_result_date": conn.execute(
                "SELECT MAX(match_date) d FROM matches WHERE status='finished'").fetchone()["d"],
        }


@app.post("/api/admin/refresh")
def admin_refresh(download: bool = True):
    with db.connect() as conn:
        stats = ingest.refresh(conn, download=download, include_history=False)
        conn.commit()
        return {"ok": True, "stats": stats}


@app.post("/api/admin/sync-providers")
def admin_sync():
    with db.connect() as conn:
        out = {"football-data.org": providers.sync_football_data_org(conn)}
        if config.API_FOOTBALL_KEY:
            out["api-football"] = providers.sync_api_football(conn)
        conn.commit()
        return out


# ---------------- الملفات الثابتة ----------------
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(config.STATIC_DIR / "icons" / "favicon.ico", media_type="image/x-icon")


# ---------------- PWA (تثبيت على الشاشة الرئيسية) ----------------
@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(
        config.STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


@app.get("/apple-touch-icon.png", include_in_schema=False)
def apple_touch_icon():
    return FileResponse(config.STATIC_DIR / "icons" / "apple-touch-icon.png", media_type="image/png")


@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
def apple_touch_icon_precomposed():
    return FileResponse(config.STATIC_DIR / "icons" / "apple-touch-icon.png", media_type="image/png")


@app.get("/service-worker.js", include_in_schema=False)
def service_worker():
    return FileResponse(config.STATIC_DIR / "sw.js", media_type="application/javascript")
