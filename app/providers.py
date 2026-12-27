"""طبقة المزوّدين القابلين للتبديل (كلهم خطط مجانية بدون كارت).

المزوّدون المدعومون:
  * football-data.co.uk — بدون مفتاح، CSV (المصدر الافتراضي للنتائج والإحصائيات)
  * openfootball       — بدون مفتاح، JSON (جداول المباريات القادمة)
  * football-data.org  — مفتاح مجاني بالتسجيل (10 طلبات/دقيقة، دوريات محدودة)
  * API-Football       — مفتاح مجاني بالتسجيل (سقف يومي للطلبات)

أي مزوّد بيعدّي سقفه بيرجع سبب واضح، والتطبيق بيقول "البيانات غير متاحة" مش بيخترع.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

from . import config, db, ingest, names

PROVIDERS = {
    "football-data.co.uk": {
        "needs_key": False,
        "free": "مجاني بالكامل، بدون تسجيل وبدون مفتاح (ملفات CSV).",
        "cap": "مفيش سقف معلن؛ التحميل بيتم مرة أو مرتين في اليوم.",
        "gives": "نتائج + إحصائيات (تسديدات، ركنيات، كروت) + xG للدوريات الكبرى.",
        "live": False,
    },
    "openfootball": {
        "needs_key": False,
        "free": "مجاني بالكامل (مستودع GitHub مفتوح، بيانات بترخيص حر).",
        "cap": "مفيش سقف معلن؛ تحميل ملفات JSON.",
        "gives": "جداول المباريات القادمة لكل الموسم (بدون إحصائيات).",
        "live": False,
    },
    "football-data.org": {
        "needs_key": True,
        "free": "طبقة مجانية بالتسجيل بإيميل (بدون كارت).",
        "cap": "10 طلبات في الدقيقة على الطبقة المجانية، ومجموعة دوريات محدودة (حوالي 12 مسابقة).",
        "gives": "جداول ونتائج وترتيب للمسابقات المغطاة في الطبقة المجانية.",
        "live": True,
    },
    "api-football": {
        "needs_key": True,
        "free": "طبقة مجانية بالتسجيل بإيميل (بدون كارت).",
        "cap": "سقف يومي للطلبات على الطبقة المجانية (حوالي 100 طلب/يوم)، وكل endpoint بيعتمد على نفس السقف.",
        "gives": "جداول، تشكيلات، إصابات، إحصائيات أكتر تفصيلًا (حسب الخطة).",
        "live": True,
    },
}


def _call(conn, provider: str, url: str, headers: dict | None = None, timeout: int = 25) -> tuple[int, str]:
    if quota_used_today(conn, provider) >= config.MAX_REQUESTS_PER_PROVIDER_PER_DAY:
        raise RuntimeError(f"تم الوصول لسقف الطلبات اليومي المحلي لمزوّد {provider}. البيانات غير متاحة الآن.")
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            db.log_usage(conn, provider, url, True)
            return resp.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        db.log_usage(conn, provider, url, False, f"HTTP {exc.code}: {body}")
        raise RuntimeError(f"{provider} رجّع خطأ {exc.code}: {body}") from exc
    except Exception as exc:  # noqa: BLE001
        db.log_usage(conn, provider, url, False, str(exc))
        raise RuntimeError(f"فشل الاتصال بـ{provider}: {exc}") from exc


def quota_used_today(conn, provider: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) c FROM api_usage WHERE provider=? AND ts >= ?",
        (provider, date.today().isoformat()),
    ).fetchone()
    return row["c"] or 0


def provider_status(conn) -> list[dict]:
    out = []
    for name, meta in PROVIDERS.items():
        used = quota_used_today(conn, name)
        if name == "football-data.org":
            configured = bool(config.FOOTBALL_DATA_ORG_KEY)
        elif name == "api-football":
            configured = bool(config.API_FOOTBALL_KEY)
        else:
            configured = True
        out.append({
            "name": name, **meta, "configured": configured,
            "requests_today": used, "local_cap": config.MAX_REQUESTS_PER_PROVIDER_PER_DAY,
            "status": "جاهز" if configured else "محتاج مفتاح مجاني (تسجيل بإيميل)",
        })
    return out


# ---------------- football-data.org ----------------
FD_ORG_COMPETITIONS = {"PL": "E0", "ELC": "E1", "PD": "SP1", "SA": "I1", "BL1": "D1", "FL1": "F1",
                       "DED": "N1", "PPL": "P1"}


def sync_football_data_org(conn, days_ahead: int = 10) -> dict:
    if not config.FOOTBALL_DATA_ORG_KEY:
        return {"ok": False, "reason": "مفيش مفتاح football-data.org. سجّل مجانًا وحط FOOTBALL_DATA_ORG_KEY في .env."}
    today = date.today()
    end = today + timedelta(days=days_ahead)
    out = {"ok": True, "competitions": 0, "fixtures": 0, "unmapped": 0}
    for comp, div in FD_ORG_COMPETITIONS.items():
        url = (f"{config.FOOTBALL_DATA_ORG_BASE}/competitions/{comp}/matches"
               f"?dateFrom={today.isoformat()}&dateTo={end.isoformat()}")
        try:
            _, body = _call(conn, "football-data.org", url, {"X-Auth-Token": config.FOOTBALL_DATA_ORG_KEY})
        except RuntimeError as exc:
            out["ok"] = False
            out["reason"] = str(exc)
            continue
        data = json.loads(body)
        league = conn.execute("SELECT id FROM leagues WHERE code=?", (div,)).fetchone()
        if not league:
            continue
        out["competitions"] += 1
        for m in data.get("matches", []):
            home = names.resolve_english(m["homeTeam"].get("name") or m["homeTeam"].get("shortName") or "")
            away = names.resolve_english(m["awayTeam"].get("name") or m["awayTeam"].get("shortName") or "")
            if not home or not away:
                out["unmapped"] += 1
                continue
            hid = db.get_or_create_team(conn, home, names.ARABIC.get(home))
            aid = db.get_or_create_team(conn, away, names.ARABIC.get(away))
            iso = (m.get("utcDate") or "")[:10]
            kickoff = (m.get("utcDate") or "")[11:16] or None
            ft = (m.get("score") or {}).get("fullTime") or {}
            finished = m.get("status") == "FINISHED"
            conn.execute(
                """INSERT INTO matches(league_id, season, match_date, kickoff, home_id, away_id, status,
                        home_goals, away_goals, result_source, fixture_source, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(league_id, match_date, home_id, away_id) DO UPDATE SET
                     kickoff=COALESCE(excluded.kickoff, kickoff), updated_at=excluded.updated_at,
                     status=CASE WHEN excluded.status='finished' THEN 'finished' ELSE status END,
                     home_goals=COALESCE(excluded.home_goals, home_goals),
                     away_goals=COALESCE(excluded.away_goals, away_goals)""",
                (league["id"], ingest.season_of(iso), iso, kickoff, hid, aid,
                 "finished" if finished else "scheduled",
                 ft.get("home") if finished else None, ft.get("away") if finished else None,
                 "football-data.org" if finished else None, "football-data.org", db.now_iso()),
            )
            out["fixtures"] += 1
    db.set_meta(conn, "football-data.org_synced_at", db.now_iso())
    return out


# ---------------- API-Football ----------------
API_FOOTBALL_LEAGUES = {39: "E0", 40: "E1", 140: "SP1", 135: "I1", 78: "D1", 61: "F1", 88: "N1", 94: "P1"}


def sync_api_football(conn, days_ahead: int = 7) -> dict:
    if not config.API_FOOTBALL_KEY:
        return {"ok": False, "reason": "مفيش مفتاح API-Football. سجّل مجانًا وحط API_FOOTBALL_KEY في .env."}
    out = {"ok": True, "fixtures": 0, "unmapped": 0, "leagues": 0}
    for lid, div in API_FOOTBALL_LEAGUES.items():
        league = conn.execute("SELECT id FROM leagues WHERE code=?", (div,)).fetchone()
        if not league:
            continue
        season = date.today().year if date.today().month >= 7 else date.today().year - 1
        url = f"{config.API_FOOTBALL_BASE}/fixtures?league={lid}&season={season}&next=20"
        try:
            _, body = _call(conn, "api-football", url, {"x-apisports-key": config.API_FOOTBALL_KEY})
        except RuntimeError as exc:
            out["ok"] = False
            out["reason"] = str(exc)
            break
        data = json.loads(body)
        out["leagues"] += 1
        for f in data.get("response", []):
            home = names.resolve_english(f["teams"]["home"]["name"])
            away = names.resolve_english(f["teams"]["away"]["name"])
            if not home or not away:
                out["unmapped"] += 1
                continue
            hid = db.get_or_create_team(conn, home, names.ARABIC.get(home))
            aid = db.get_or_create_team(conn, away, names.ARABIC.get(away))
            iso = (f["fixture"]["date"] or "")[:10]
            kickoff = (f["fixture"]["date"] or "")[11:16] or None
            status_short = (f["fixture"]["status"] or {}).get("short")
            finished = status_short in ("FT", "AET", "PEN")
            goals = f.get("goals") or {}
            conn.execute(
                """INSERT INTO matches(league_id, season, match_date, kickoff, home_id, away_id, status,
                        home_goals, away_goals, result_source, fixture_source, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(league_id, match_date, home_id, away_id) DO UPDATE SET
                     kickoff=COALESCE(excluded.kickoff, kickoff), updated_at=excluded.updated_at,
                     status=CASE WHEN excluded.status='finished' THEN 'finished' ELSE status END,
                     home_goals=COALESCE(excluded.home_goals, home_goals),
                     away_goals=COALESCE(excluded.away_goals, away_goals)""",
                (league["id"], ingest.season_of(iso), iso, kickoff, hid, aid,
                 "finished" if finished else "scheduled",
                 goals.get("home") if finished else None, goals.get("away") if finished else None,
                 "api-football" if finished else None, "api-football", db.now_iso()),
            )
            out["fixtures"] += 1
    db.set_meta(conn, "api-football_synced_at", db.now_iso())
    return out
