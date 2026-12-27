"""تحميل البيانات من المصادر المجانية وتخزينها في قاعدة البيانات.

المصادر:
  * football-data.co.uk  : نتائج + إحصائيات + xG (بدون مفتاح، CSV)
  * openfootball (GitHub): جداول المباريات القادمة (بدون مفتاح، JSON)

كل صف بيتسجل بمصدره، ولو المصدر ما عندوش قيمة بنسيبها NULL بدل ما نخترعها.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
from datetime import datetime, date

from . import config, db, names

LEAGUES = {
    "E0": ("Premier League", "الدوري الإنجليزي الممتاز", "إنجلترا"),
    "E1": ("Championship", "دوري البطولة الإنجليزي", "إنجلترا"),
    "D1": ("Bundesliga", "الدوري الألماني", "ألمانيا"),
    "I1": ("Serie A", "الدوري الإيطالي", "إيطاليا"),
    "SP1": ("La Liga", "الدوري الإسباني", "إسبانيا"),
    "F1": ("Ligue 1", "الدوري الفرنسي", "فرنسا"),
    "N1": ("Eredivisie", "الدوري الهولندي", "هولندا"),
    "P1": ("Primeira Liga", "الدوري البرتغالي", "البرتغال"),
}

# كود الدوري في openfootball -> كود football-data
OPENFOOTBALL_LEAGUES = {
    "en.1": "E0",
    "en.2": "E1",
    "de.1": "D1",
    "it.1": "I1",
    "es.1": "SP1",
    "fr.1": "F1",
    "nl.1": "N1",
    "pt.1": "P1",
}

SEASONS = ["2324", "2425", "2526", "2627"]
CURRENT_SEASON = "2627"
UA = {"User-Agent": "Mozilla/5.0 (FootballIQ/1.0; +local)"}


def _get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _num(v):
    if v is None:
        return None
    v = str(v).strip()
    if not v:
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


def season_of(iso_date: str) -> str:
    d = datetime.strptime(iso_date, "%Y-%m-%d").date()
    start = d.year if d.month >= 7 else d.year - 1
    return f"{str(start)[2:]}{str(start + 1)[2:]}"


# ---------------- football-data.co.uk ----------------
def download_fd(season: str, div: str) -> str | None:
    url = f"{config.FD_CSV_BASE}/{season}/{div}.csv"
    try:
        raw = _get(url).decode("utf-8-sig", errors="replace")
        if not raw.strip():
            return None
        path = config.RAW_DIR / "fd" / f"{season}_{div}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw, encoding="utf-8")
        return raw
    except Exception as exc:  # noqa: BLE001
        print(f"[fd] فشل تحميل {url}: {exc}", file=sys.stderr)
        return None


def ingest_fd_csv(conn, raw: str, season: str, div: str) -> int:
    league_id = db.upsert_league(conn, div, LEAGUES[div][1], LEAGUES[div][0], LEAGUES[div][2])
    reader = csv.DictReader(io.StringIO(raw))
    n = 0
    for row in reader:
        d = (row.get("Date") or "").strip()
        if not d:
            continue
        try:
            iso = datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d")
        except ValueError:
            try:
                iso = datetime.strptime(d, "%d/%m/%y").strftime("%Y-%m-%d")
            except ValueError:
                continue
        home_name = (row.get("HomeTeam") or "").strip()
        away_name = (row.get("AwayTeam") or "").strip()
        if not home_name or not away_name:
            continue
        home_id = db.get_or_create_team(conn, home_name, names.ARABIC.get(home_name))
        away_id = db.get_or_create_team(conn, away_name, names.ARABIC.get(away_name))
        hg, ag = _num(row.get("FTHG")), _num(row.get("FTAG"))
        status = "finished" if hg is not None and ag is not None else "scheduled"
        kickoff = (row.get("Time") or "").strip() or None
        conn.execute(
            """INSERT INTO matches(league_id, season, match_date, kickoff, home_id, away_id,
                                   status, home_goals, away_goals, ht_home, ht_away,
                                   result_source, fixture_source, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(league_id, match_date, home_id, away_id) DO UPDATE SET
                 status=excluded.status, home_goals=excluded.home_goals, away_goals=excluded.away_goals,
                 ht_home=excluded.ht_home, ht_away=excluded.ht_away,
                 result_source=excluded.result_source, kickoff=COALESCE(excluded.kickoff, kickoff),
                 updated_at=excluded.updated_at""",
            (league_id, season, iso, kickoff, home_id, away_id, status, hg, ag,
             _num(row.get("HTHG")), _num(row.get("HTAG")), "football-data.co.uk",
             "football-data.co.uk", db.now_iso()),
        )
        mid = conn.execute(
            "SELECT id FROM matches WHERE league_id=? AND match_date=? AND home_id=? AND away_id=?",
            (league_id, iso, home_id, away_id),
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO match_stats(match_id, home_shots, away_shots, home_sot, away_sot,
                    home_corners, away_corners, home_yellow, away_yellow, home_red, away_red,
                    home_xg, away_xg, source)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(match_id) DO UPDATE SET
                 home_shots=excluded.home_shots, away_shots=excluded.away_shots,
                 home_sot=excluded.home_sot, away_sot=excluded.away_sot,
                 home_corners=excluded.home_corners, away_corners=excluded.away_corners,
                 home_yellow=excluded.home_yellow, away_yellow=excluded.away_yellow,
                 home_red=excluded.home_red, away_red=excluded.away_red,
                 home_xg=excluded.home_xg, away_xg=excluded.away_xg, source=excluded.source""",
            (mid, _num(row.get("HS")), _num(row.get("AS")), _num(row.get("HST")), _num(row.get("AST")),
             _num(row.get("HC")), _num(row.get("AC")), _num(row.get("HY")), _num(row.get("AY")),
             _num(row.get("HR")), _num(row.get("AR")), _num(row.get("HxG")), _num(row.get("AxG")),
             "football-data.co.uk"),
        )
        n += 1
    return n


# ---------------- openfootball ----------------
def download_openfootball(season_key: str, league_key: str) -> str | None:
    url = f"{config.OPENFOOTBALL_BASE}/{season_key}/{league_key}.json"
    try:
        raw = _get(url).decode("utf-8")
        path = config.RAW_DIR / f"{season_key}-{league_key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw, encoding="utf-8")
        return raw
    except Exception as exc:  # noqa: BLE001
        print(f"[openfootball] فشل تحميل {url}: {exc}", file=sys.stderr)
        return None


def _resolve_team_in_league(conn, league_id: int, long_name: str) -> int:
    canon = names.resolve_english(long_name)
    if canon:
        return db.get_or_create_team(conn, canon, names.ARABIC.get(canon), alias=long_name)
    # مطابقة داخل نفس الدوري
    rows = db.rows(
        conn,
        "SELECT DISTINCT t.id, t.name FROM matches m JOIN teams t ON t.id IN (m.home_id, m.away_id) "
        "WHERE m.league_id = ?",
        (league_id,),
    )
    target = names.norm(long_name)
    best, best_score = None, 0.0
    import difflib
    for r in rows:
        score = difflib.SequenceMatcher(None, target, names.norm(r["name"])).ratio()
        if score > best_score:
            best, best_score = r["id"], score
    if best and best_score >= 0.8:
        return best
    return db.get_or_create_team(conn, long_name, names.ARABIC.get(long_name))


def ingest_openfootball_json(conn, raw: str, league_key: str, season_key: str) -> int:
    data = json.loads(raw)
    div = OPENFOOTBALL_LEAGUES[league_key]
    league_id = db.upsert_league(conn, div, LEAGUES[div][1], LEAGUES[div][0], LEAGUES[div][2])
    season = season_key.replace("-", "")[2:]  # 2026-27 -> 2627
    n = 0
    for m in data.get("matches", []):
        iso = (m.get("date") or "").strip()
        if not iso:
            continue
        home_id = _resolve_team_in_league(conn, league_id, m.get("team1", ""))
        away_id = _resolve_team_in_league(conn, league_id, m.get("team2", ""))
        score = m.get("score") or {}
        if isinstance(score, list):          # بعض الملفات بتخزّن score كـ [h, a]
            ft, ht = score, None
        elif isinstance(score, dict):
            ft, ht = score.get("ft"), score.get("ht")
        else:
            ft, ht = None, None
        # هل فيه صف موجود بالفعل (من CSV) في نفس اليوم أو ±يوم؟
        existing = None
        d = datetime.strptime(iso, "%Y-%m-%d").date()
        for delta in (0, 1, -1):
            probe = date.fromordinal(d.toordinal() + delta).isoformat()
            existing = conn.execute(
                "SELECT id, status FROM matches WHERE league_id=? AND match_date=? AND home_id=? AND away_id=?",
                (league_id, probe, home_id, away_id),
            ).fetchone()
            if existing:
                break
        kickoff = (m.get("time") or "").strip() or None
        if existing:
            if existing["status"] != "finished" and ft:
                conn.execute(
                    "UPDATE matches SET status='finished', home_goals=?, away_goals=?, ht_home=?, ht_away=?, "
                    "result_source='openfootball', updated_at=? WHERE id=?",
                    (ft[0], ft[1], (ht or [None, None])[0], (ht or [None, None])[1], db.now_iso(), existing["id"]),
                )
            else:
                conn.execute(
                    "UPDATE matches SET kickoff=COALESCE(kickoff, ?), updated_at=? WHERE id=?",
                    (kickoff, db.now_iso(), existing["id"]),
                )
            continue
        status = "finished" if ft else "scheduled"
        conn.execute(
            """INSERT INTO matches(league_id, season, match_date, kickoff, home_id, away_id, status,
                    home_goals, away_goals, ht_home, ht_away, result_source, fixture_source, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (league_id, season, iso, kickoff, home_id, away_id, status,
             ft[0] if ft else None, ft[1] if ft else None,
             (ht or [None, None])[0], (ht or [None, None])[1],
             "openfootball" if ft else None, "openfootball", db.now_iso()),
        )
        n += 1
    return n


# ---------------- خط التشغيل الكامل ----------------
def ingest_local(conn, include_history: bool = True) -> dict:
    """يقرأ الملفات المحمّلة في data/raw (بدون إنترنت)."""
    stats = {"fd_rows": 0, "of_rows": 0, "files": 0}
    seasons = SEASONS if include_history else [CURRENT_SEASON]
    for season in seasons:
        for div in LEAGUES:
            path = config.RAW_DIR / "fd" / f"{season}_{div}.csv"
            if path.exists():
                stats["fd_rows"] += ingest_fd_csv(conn, path.read_text(encoding="utf-8-sig"), season, div)
                stats["files"] += 1
    for league_key in OPENFOOTBALL_LEAGUES:
        path = config.RAW_DIR / f"{CURRENT_SEASON[:2]}{CURRENT_SEASON[2:]}-{league_key}.json"
        alt = config.RAW_DIR / f"2026-27-{league_key}.json"
        p = path if path.exists() else alt
        if p.exists():
            stats["of_rows"] += ingest_openfootball_json(conn, p.read_text(encoding="utf-8"), league_key, "2026-27")
            stats["files"] += 1
    db.set_meta(conn, "last_ingest", db.now_iso())
    return stats


def download_all() -> dict:
    out = {"fd": 0, "of": 0}
    for season in SEASONS:
        for div in LEAGUES:
            if download_fd(season, div):
                out["fd"] += 1
    for league_key in OPENFOOTBALL_LEAGUES:
        if download_openfootball("2026-27", league_key):
            out["of"] += 1
    return out


def refresh(conn, download: bool = True, include_history: bool = False) -> dict:
    if download:
        downloaded = download_all()
        db.set_meta(conn, "last_download", db.now_iso())
        db.set_meta(conn, "last_download_counts", downloaded)
    stats = ingest_local(conn, include_history=include_history)
    # آخر تاريخ نتيجة حقيقية في القاعدة (مؤشر حداثة البيانات)
    row = conn.execute("SELECT MAX(match_date) AS d FROM matches WHERE status='finished'").fetchone()
    db.set_meta(conn, "latest_result_date", row["d"] or "")
    db.set_meta(conn, "fd_updated_at", db.now_iso() if download else (db.get_meta(conn, "fd_updated_at") or ""))
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="تحميل بيانات FOOTBALL IQ")
    ap.add_argument("--no-download", action="store_true", help="استخدم الملفات المحلية فقط")
    ap.add_argument("--history", action="store_true", help="حمّل المواسم القديمة كذلك")
    args = ap.parse_args()
    db.init_db()
    with db.connect() as conn:
        stats = refresh(conn, download=not args.no_download, include_history=args.history or True)
        print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
