"""نظام تقييم التوقعات: قفل قبل المباراة، تسوية بعد النتيجة، Brier و Log Loss."""
from __future__ import annotations

import json
import math
from datetime import date, timedelta

from . import db, engine


def lock_upcoming(conn, days_ahead: int = 7) -> int:
    """يحسب ويثبّت توقع لكل مباراة قادمة في النافذة (قبل بداية المباراة)."""
    today = date.today().isoformat()
    end = (date.today() + timedelta(days=days_ahead)).isoformat()
    matches = db.rows(
        conn,
        """SELECT m.*, th.name AS home_name, ta.name AS away_name
           FROM matches m JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id
           WHERE m.status='scheduled' AND m.match_date BETWEEN ? AND ?
           ORDER BY m.match_date""",
        (today, end),
    )
    model = engine.get_model()
    n = 0
    for m in matches:
        exists = conn.execute(
            "SELECT id FROM predictions WHERE match_id=? AND model_version=?", (m["id"], engine.MODEL_VERSION)
        ).fetchone()
        if exists:
            continue
        rep = engine.build_report(model, m)
        p = rep["prediction"]
        if not p.get("available"):
            continue
        conn.execute(
            """INSERT INTO predictions(match_id, model_version, created_at, kickoff_at, locked, payload,
                    p_home, p_draw, p_away, pick, confidence)
               VALUES(?,?,?,?,1,?,?,?,?,?,?)""",
            (m["id"], engine.MODEL_VERSION, db.now_iso(), f"{m['match_date']} {m.get('kickoff') or '00:00'}",
             json.dumps(rep, ensure_ascii=False), p["one_x_two"]["home"], p["one_x_two"]["draw"],
             p["one_x_two"]["away"], p["pick"], p["confidence"]),
        )
        n += 1
    return n


def settle(conn) -> int:
    """تسوية كل توقع انتهت مباراته بنتيجة حقيقية."""
    rows = db.rows(
        conn,
        """SELECT p.id, p.p_home, p.p_draw, p.p_away, p.pick, m.home_goals, m.away_goals
           FROM predictions p JOIN matches m ON m.id=p.match_id
           WHERE p.settled=0 AND m.status='finished' AND m.home_goals IS NOT NULL""",
    )
    n = 0
    for r in rows:
        hg, ag = r["home_goals"], r["away_goals"]
        actual = "HOME" if hg > ag else ("AWAY" if ag > hg else "DRAW")
        probs = {"HOME": r["p_home"], "DRAW": r["p_draw"], "AWAY": r["p_away"]}
        p_actual = max(min(probs[actual], 0.999), 0.001)
        brier = sum((probs[k] - (1.0 if k == actual else 0.0)) ** 2 for k in probs)
        logloss = -math.log(p_actual)
        conn.execute(
            """UPDATE predictions SET settled=1, settled_at=?, actual=?, home_goals=?, away_goals=?,
                   brier=?, log_loss=?, correct=? WHERE id=?""",
            (db.now_iso(), actual, hg, ag, brier, logloss, 1 if actual == r["pick"] else 0, r["id"]),
        )
        n += 1
    return n


def summary(conn) -> dict:
    row = conn.execute(
        """SELECT COUNT(*) n, SUM(correct) c, AVG(brier) b, AVG(log_loss) l, MIN(settled_at) f, MAX(settled_at) t
           FROM predictions WHERE settled=1"""
    ).fetchone()
    n = row["n"] or 0
    out = {
        "settled": n,
        "correct": row["c"] or 0,
        "accuracy": round((row["c"] or 0) / n, 4) if n else None,
        "avg_brier": round(row["b"], 4) if row["b"] is not None else None,
        "avg_log_loss": round(row["l"], 4) if row["l"] is not None else None,
        "pending": conn.execute("SELECT COUNT(*) c FROM predictions WHERE settled=0").fetchone()["c"],
        "brier_reference": {"always_0.5_3way": 0.6667, "perfect": 0.0},
        "note": "Brier أقل = أفضل. المرجعة 0.667 هي توقع ثابت 33% لكل نتيجة.",
        "by_league": db.rows(
            conn,
            """SELECT l.code, l.name_ar, COUNT(*) n, SUM(p.correct) correct,
                      ROUND(AVG(p.brier),4) brier, ROUND(AVG(p.log_loss),4) log_loss
               FROM predictions p JOIN matches m ON m.id=p.match_id JOIN leagues l ON l.id=m.league_id
               WHERE p.settled=1 GROUP BY l.code ORDER BY n DESC""",
        ),
        "recent": db.rows(
            conn,
            """SELECT p.id, m.match_date, th.name AS home, ta.name AS away, p.pick, p.actual,
                      p.correct, ROUND(p.brier,4) brier, p.home_goals, p.away_goals, p.confidence
               FROM predictions p JOIN matches m ON m.id=p.match_id
               JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id
               WHERE p.settled=1 ORDER BY p.settled_at DESC LIMIT 50""",
        ),
    }
    return out


# ---------------- اختبار رجعي (walk-forward) ----------------
BACKTEST_VERSION = "footballiq-backtest-1.0"

SCHEMA_BT = """
CREATE TABLE IF NOT EXISTS backtest_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER UNIQUE NOT NULL,
    match_date TEXT NOT NULL,
    league_id INTEGER,
    p_home REAL, p_draw REAL, p_away REAL,
    pick TEXT, actual TEXT, correct INTEGER,
    brier REAL, log_loss REAL,
    model_version TEXT
);
"""


def backtest(conn, days: int = 150, limit: int = 800) -> dict:
    """اختبار رجعي بترتيب زمني: كل توقع بيستخدم بيانات قبل المباراة فقط.

    مفيش تسريب مستقبلي: Elo ومتوسطات الأهداف وبروفايل الفريق كلهم بيتحدّثوا
    بعد حساب توقع المباراة، مش قبلها.
    """
    from datetime import datetime as _dt
    import math as _math

    conn.executescript(SCHEMA_BT)
    rows = db.rows(
        conn,
        """SELECT m.id, m.league_id, m.match_date, m.home_id, m.away_id, m.home_goals, m.away_goals
           FROM matches m WHERE m.status='finished' AND m.home_goals IS NOT NULL
           ORDER BY m.match_date, m.id""",
    )
    if not rows:
        return {"evaluated": 0}
    cutoff = (date.today() - timedelta(days=days)).isoformat()

    elo: dict[int, float] = {}
    team_hist: dict[int, list[dict]] = {}
    league_agg: dict[int, dict] = {}
    evaluated = 0

    def strengths(team_id, venue, base, ref):
        hist = team_hist.get(team_id, [])[-20:]
        if len(hist) < 3:
            return None
        gf = ga = xgf = xga = 0.0
        wsum = 0.0
        for h in hist:
            if h["venue"] != venue:
                continue
            w = _math.exp(-max((ref - _dt.strptime(h["date"], "%Y-%m-%d")).days, 0) / engine.RECENCY_DAYS)
            gf += w * h["gf"]
            ga += w * h["ga"]
            if h.get("xgf") is not None:
                xgf += w * h["xgf"]
                xga += w * h["xga"]
            wsum += w
        if wsum < 1.5:  # أقل من مباراتين فعليتين في نفس الحالة
            return None
        att = (gf / wsum) / base
        deff = (ga / wsum) / base
        if xgf > 0:
            att = (1 - engine.XG_WEIGHT) * att + engine.XG_WEIGHT * ((xgf / wsum) / base)
            deff = (1 - engine.XG_WEIGHT) * deff + engine.XG_WEIGHT * ((xga / wsum) / base)
        f = len(hist) / (len(hist) + engine.SHRINK_K)
        return 1.0 + (att - 1.0) * f, 1.0 + (deff - 1.0) * f

    for r in rows:
        lid = r["league_id"]
        agg = league_agg.setdefault(lid, {"hg": 0.0, "ag": 0.0, "n": 0})
        base_home = agg["hg"] / agg["n"] if agg["n"] >= 30 else None
        base_away = agg["ag"] / agg["n"] if agg["n"] >= 30 else None
        if base_home and base_away and r["match_date"] >= cutoff:
            ref = _dt.strptime(r["match_date"], "%Y-%m-%d")
            ah = strengths(r["home_id"], "home", base_home, ref)
            dh = strengths(r["home_id"], "home", base_away, ref)
            aa = strengths(r["away_id"], "away", base_away, ref)
            da = strengths(r["away_id"], "away", base_home, ref)
            if None not in (ah, dh, aa, da):
                lam_h = max(0.25, min(base_home * ah[0] * da[1], 4.5))
                lam_a = max(0.2, min(base_away * aa[0] * dh[1], 4.2))
                oc = engine.outcomes(engine.score_matrix(lam_h, lam_a))
                elo_diff = (elo.get(r["home_id"], 1500.0) + engine.ELO_HOME_ADV) - elo.get(r["away_id"], 1500.0)
                elo_exp = 1.0 / (1.0 + 10 ** (-elo_diff / 400.0))
                draw = oc["draw"]
                home = (1 - engine.ELO_WEIGHT) * oc["home"] + engine.ELO_WEIGHT * elo_exp * (1 - draw)
                away = (1 - engine.ELO_WEIGHT) * oc["away"] + engine.ELO_WEIGHT * (1 - elo_exp) * (1 - draw)
                tot = home + draw + away
                home, draw, away = home / tot, draw / tot, away / tot
                hg, ag = r["home_goals"], r["away_goals"]
                actual = "HOME" if hg > ag else ("AWAY" if ag > hg else "DRAW")
                probs = {"HOME": home, "DRAW": draw, "AWAY": away}
                p_actual = max(min(probs[actual], 0.999), 0.001)
                brier = sum((probs[k] - (1.0 if k == actual else 0.0)) ** 2 for k in probs)
                pick = max(probs, key=probs.get)
                conn.execute(
                    """INSERT INTO backtest_results(match_id, match_date, league_id, p_home, p_draw, p_away,
                           pick, actual, correct, brier, log_loss, model_version)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(match_id) DO UPDATE SET p_home=excluded.p_home, p_draw=excluded.p_draw,
                           p_away=excluded.p_away, pick=excluded.pick, actual=excluded.actual,
                           correct=excluded.correct, brier=excluded.brier, log_loss=excluded.log_loss""",
                    (r["id"], r["match_date"], lid, home, draw, away, pick, actual,
                     1 if pick == actual else 0, brier, -_math.log(p_actual), BACKTEST_VERSION),
                )
                evaluated += 1
        # تحديث الحالة بعد المباراة (مفيش تسريب)
        h, a = r["home_id"], r["away_id"]
        rh, ra = elo.get(h, 1500.0), elo.get(a, 1500.0)
        exp_h = 1.0 / (1.0 + 10 ** ((ra - rh - engine.ELO_HOME_ADV) / 400.0))
        hg, ag = r["home_goals"], r["away_goals"]
        res_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        gd = abs(hg - ag)
        mult = 1.0 if gd <= 1 else (1.5 if gd == 2 else (1.75 if gd == 3 else 2.0))
        delta = engine.ELO_K * mult * (res_h - exp_h)
        elo[h], elo[a] = rh + delta, ra - delta
        xg_row = conn.execute("SELECT home_xg, away_xg FROM match_stats WHERE match_id=?", (r["id"],)).fetchone()
        hx = xg_row["home_xg"] if xg_row else None
        ax = xg_row["away_xg"] if xg_row else None
        team_hist.setdefault(h, []).append({"date": r["match_date"], "venue": "home", "gf": hg, "ga": ag, "xgf": hx, "xga": ax})
        team_hist.setdefault(a, []).append({"date": r["match_date"], "venue": "away", "gf": ag, "ga": hg, "xgf": ax, "xga": hx})
        agg["hg"] += hg
        agg["ag"] += ag
        agg["n"] += 1
    return {"evaluated": evaluated, "days": days}


def backtest_summary(conn) -> dict:
    conn.executescript(SCHEMA_BT)
    row = conn.execute(
        "SELECT COUNT(*) n, SUM(correct) c, AVG(brier) b, AVG(log_loss) l FROM backtest_results"
    ).fetchone()
    n = row["n"] or 0
    by_conf = db.rows(
        conn,
        """SELECT CASE WHEN MAX(p_home, p_draw, p_away) >= 0.6 THEN 'عالية'
                       WHEN MAX(p_home, p_draw, p_away) >= 0.45 THEN 'متوسطة' ELSE 'منخفضة' END AS band,
                  COUNT(*) n, SUM(correct) correct, ROUND(AVG(brier),4) brier
           FROM backtest_results GROUP BY band ORDER BY brier""",
    )
    return {
        "evaluated": n,
        "accuracy": round((row["c"] or 0) / n, 4) if n else None,
        "correct": row["c"] or 0,
        "avg_brier": round(row["b"], 4) if row["b"] is not None else None,
        "avg_log_loss": round(row["l"], 4) if row["l"] is not None else None,
        "by_confidence": by_conf,
        "note": "اختبار رجعي (walk-forward) على مباريات لعبت بالفعل: كل توقع بيستخدم بيانات قبل المباراة فقط.",
    }
