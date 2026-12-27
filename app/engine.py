"""محرك التحليل الرياضي: Elo + Poisson + Dixon-Coles + تقديرات xG + الأسواق.

قاعدة أساسية: كل رقم هنا محسوب من نتائج حقيقية مخزّنة، ولو البيانات ناقصة
بنرجّع "غير متاح" بدل ما نخترع رقم.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from functools import lru_cache

from . import db

MODEL_VERSION = "footballiq-mvp-1.0"
RHO = -0.06              # تصحيح Dixon-Coles للنتائج الصغيرة
ELO_HOME_ADV = 62.0
ELO_K = 20.0
HALF_SHARE = 0.44        # نسبة أهداف الشوط الأول من المباراة
MAX_GOALS = 9
RECENCY_DAYS = 120.0
SHRINK_K = 20.0          # تقليص قوة الفريق نحو متوسط الدوري لما العينة صغيرة
ELO_WEIGHT = 0.65        # وزن Elo في دمج 1X2 (الباقي Poisson)
XG_WEIGHT = 0.25         # وزن xG في تقدير القوة


# ---------------- أدوات رياضية ----------------
def pois(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam) * lam ** k / math.factorial(k)


def score_matrix(lam_h: float, lam_a: float, rho: float = RHO) -> list[list[float]]:
    m = [[pois(i, lam_h) * pois(j, lam_a) for j in range(MAX_GOALS + 1)] for i in range(MAX_GOALS + 1)]
    # تصحيح Dixon-Coles للنتائج (0-0, 1-0, 0-1, 1-1)
    m[0][0] *= 1 - lam_h * lam_a * rho
    m[0][1] *= 1 + lam_h * rho
    m[1][0] *= 1 + lam_a * rho
    m[1][1] *= 1 - rho
    total = sum(sum(row) for row in m)
    return [[c / total for c in row] for row in m]


def outcomes(m: list[list[float]]) -> dict:
    home = draw = away = 0.0
    scores = []
    for i, row in enumerate(m):
        for j, p in enumerate(row):
            if i > j:
                home += p
            elif i == j:
                draw += p
            else:
                away += p
            scores.append((p, i, j))
    scores.sort(reverse=True)
    over = {}
    for line in (0.5, 1.5, 2.5, 3.5, 4.5):
        over[line] = sum(p for p, i, j in scores if i + j > line)
    btts = sum(p for p, i, j in scores if i > 0 and j > 0)
    team_home_over = {line: sum(p for p, i, j in scores if i > line) for line in (0.5, 1.5, 2.5)}
    team_away_over = {line: sum(p for p, i, j in scores if j > line) for line in (0.5, 1.5, 2.5)}
    return {
        "home": home, "draw": draw, "away": away,
        "over": over, "btts": btts,
        "team_home_over": team_home_over, "team_away_over": team_away_over,
        "top_scores": [{"score": f"{i}-{j}", "prob": p} for p, i, j in scores[:5]],
        "matrix": m,
    }


# ---------------- بناء النموذج ----------------
class Model:
    """نموذج مبني من كل المباريات المنتهية في القاعدة."""

    def __init__(self, conn):
        self.conn = conn
        self.league_avg: dict[int, dict] = {}
        self.team_matches: dict[int, list[dict]] = {}
        self.elo: dict[int, float] = {}
        self.teams = {r["id"]: r for r in db.rows(conn, "SELECT id, name, name_ar FROM teams")}
        self.leagues = {r["id"]: r for r in db.rows(conn, "SELECT * FROM leagues")}
        self._build()

    def _build(self) -> None:
        rows = db.rows(
            self.conn,
            """SELECT m.id, m.league_id, m.match_date, m.kickoff, m.home_id, m.away_id,
                      m.home_goals, m.away_goals, m.ht_home, m.ht_away,
                      s.home_xg, s.away_xg, s.home_shots, s.away_shots, s.home_sot, s.away_sot,
                      s.home_corners, s.away_corners, s.home_yellow, s.away_yellow, s.home_red, s.away_red
               FROM matches m LEFT JOIN match_stats s ON s.match_id = m.id
               WHERE m.status = 'finished' AND m.home_goals IS NOT NULL
               ORDER BY m.match_date ASC, m.id ASC""",
        )
        # متوسطات الدوريات (أهداف أرض/خارج)
        agg: dict[int, dict] = {}
        for r in rows:
            a = agg.setdefault(r["league_id"], {"hg": 0, "ag": 0, "n": 0})
            a["hg"] += r["home_goals"]
            a["ag"] += r["away_goals"]
            a["n"] += 1
        for lid, a in agg.items():
            n = max(a["n"], 1)
            self.league_avg[lid] = {"home": a["hg"] / n, "away": a["ag"] / n, "n": a["n"]}
        # Elo زمني
        for r in rows:
            h, aw = r["home_id"], r["away_id"]
            rh = self.elo.get(h, 1500.0)
            ra = self.elo.get(aw, 1500.0)
            exp_h = 1.0 / (1.0 + 10 ** ((ra - rh - ELO_HOME_ADV) / 400.0))
            gh, ga = r["home_goals"], r["away_goals"]
            res_h = 1.0 if gh > ga else (0.5 if gh == ga else 0.0)
            gd = abs(gh - ga)
            mult = 1.0 if gd <= 1 else (1.5 if gd == 2 else (1.75 if gd == 3 else 2.0))
            delta = ELO_K * mult * (res_h - exp_h)
            self.elo[h] = rh + delta
            self.elo[aw] = ra - delta
            # سجل كل فريق
            self.team_matches.setdefault(h, []).append({**r, "venue": "home", "gf": gh, "ga": ga,
                                                        "xgf": r["home_xg"], "xga": r["away_xg"]})
            self.team_matches.setdefault(aw, []).append({**r, "venue": "away", "gf": ga, "ga": gh,
                                                         "xgf": r["away_xg"], "xga": r["home_xg"]})
        self.latest_date = rows[-1]["match_date"] if rows else None

    # ---------- قوة الفريق ----------
    def profile(self, team_id: int, before: str | None = None, window: int = 20) -> dict | None:
        ms = self.team_matches.get(team_id, [])
        if before:
            ms = [m for m in ms if m["match_date"] < before]
        if not ms:
            return None
        ms = ms[-window:]
        ref = datetime.strptime(before, "%Y-%m-%d") if before else datetime.now()

        def wavg(items, key):
            num = den = 0.0
            for m in items:
                if m.get(key) is None:
                    continue
                d = (ref - datetime.strptime(m["match_date"], "%Y-%m-%d")).days
                w = math.exp(-max(d, 0) / RECENCY_DAYS)
                num += w * m[key]
                den += w
            return (num / den) if den else None

        def split(venue):
            return [m for m in ms if m["venue"] == venue]

        home_ms, away_ms = split("home"), split("away")
        prof = {
            "team_id": team_id,
            "name": self.teams.get(team_id, {}).get("name", "?"),
            "name_ar": self.teams.get(team_id, {}).get("name_ar"),
            "matches": len(ms),
            "elo": round(self.elo.get(team_id, 1500.0), 1),
            "gf": wavg(ms, "gf"), "ga": wavg(ms, "ga"),
            "xgf": wavg(ms, "xgf"), "xga": wavg(ms, "xga"),
            "home_n": len(home_ms), "away_n": len(away_ms),
            "home_gf": wavg(home_ms, "gf"), "home_ga": wavg(home_ms, "ga"),
            "away_gf": wavg(away_ms, "gf"), "away_ga": wavg(away_ms, "ga"),
            "home_xgf": wavg(home_ms, "xgf"), "home_xga": wavg(home_ms, "xga"),
            "away_xgf": wavg(away_ms, "xgf"), "away_xga": wavg(away_ms, "xga"),
            "form": self.form_string(team_id, before=before),
            "last": self.recent(team_id, 5, before=before),
        }
        # متوسط الركنيات والكروت لكل فريق (من صفوفه هو)
        corner_vals, card_vals = [], []
        for m in ms:
            hc = m.get("home_corners") if m["venue"] == "home" else m.get("away_corners")
            ac = m.get("away_corners") if m["venue"] == "home" else m.get("home_corners")
            if hc is not None:
                corner_vals.append((hc, ac))
            hy = m.get("home_yellow") if m["venue"] == "home" else m.get("away_yellow")
            ay = m.get("away_yellow") if m["venue"] == "home" else m.get("home_yellow")
            hr = m.get("home_red") if m["venue"] == "home" else m.get("away_red")
            ar = m.get("away_red") if m["venue"] == "home" else m.get("home_red")
            if hy is not None:
                card_vals.append((hy + (hr or 0), ay + (ar or 0)))
        prof["corners_for"] = sum(c[0] for c in corner_vals) / len(corner_vals) if corner_vals else None
        prof["corners_against"] = sum(c[1] for c in corner_vals) / len(corner_vals) if corner_vals else None
        prof["cards_for"] = sum(c[0] for c in card_vals) / len(card_vals) if card_vals else None
        prof["cards_against"] = sum(c[1] for c in card_vals) / len(card_vals) if card_vals else None
        prof["corner_matches"] = len(corner_vals)
        prof["card_matches"] = len(card_vals)
        return prof

    def form_string(self, team_id: int, n: int = 5, before: str | None = None) -> str:
        ms = self.team_matches.get(team_id, [])
        if before:
            ms = [m for m in ms if m["match_date"] < before]
        out = []
        for m in ms[-n:]:
            out.append("W" if m["gf"] > m["ga"] else ("D" if m["gf"] == m["ga"] else "L"))
        return "".join(out)

    def recent(self, team_id: int, n: int = 5, before: str | None = None) -> list[dict]:
        ms = self.team_matches.get(team_id, [])
        if before:
            ms = [m for m in ms if m["match_date"] < before]
        out = []
        for m in ms[-n:][::-1]:
            opp = m["away_id"] if m["venue"] == "home" else m["home_id"]
            out.append({
                "date": m["match_date"],
                "opponent": self.teams.get(opp, {}).get("name", "?"),
                "opponent_ar": self.teams.get(opp, {}).get("name_ar"),
                "venue": m["venue"],
                "score": f"{m['gf']}-{m['ga']}",
                "result": "W" if m["gf"] > m["ga"] else ("D" if m["gf"] == m["ga"] else "L"),
                "xg": m.get("xgf"), "xga": m.get("xga"),
            })
        return out

    def standings(self, league_id: int, season: str) -> list[dict]:
        rows = db.rows(
            self.conn,
            """SELECT m.home_id, m.away_id, m.home_goals, m.away_goals FROM matches m
               WHERE m.league_id=? AND m.season=? AND m.status='finished'""",
            (league_id, season),
        )
        table: dict[int, dict] = {}
        for r in rows:
            for tid, gf, ga in ((r["home_id"], r["home_goals"], r["away_goals"]),
                                (r["away_id"], r["away_goals"], r["home_goals"])):
                t = table.setdefault(tid, {"team_id": tid, "played": 0, "won": 0, "drawn": 0,
                                           "lost": 0, "gf": 0, "ga": 0, "points": 0})
                t["played"] += 1
                t["gf"] += gf
                t["ga"] += ga
                if gf > ga:
                    t["won"] += 1
                    t["points"] += 3
                elif gf == ga:
                    t["drawn"] += 1
                    t["points"] += 1
                else:
                    t["lost"] += 1
        out = sorted(table.values(), key=lambda t: (-t["points"], -(t["gf"] - t["ga"]), -t["gf"]))
        for i, t in enumerate(out, 1):
            t["position"] = i
            t["gd"] = t["gf"] - t["ga"]
            t["name"] = self.teams.get(t["team_id"], {}).get("name")
            t["name_ar"] = self.teams.get(t["team_id"], {}).get("name_ar")
        return out


@lru_cache(maxsize=8)
def _model_cached(signature: str):
    conn = db.connect()
    return Model(conn)


def get_model() -> Model:
    """نموذج مع كاش بيتجدد لو البيانات اتغيرت."""
    with db.connect() as conn:
        sig_row = conn.execute(
            "SELECT COUNT(*) AS c, MAX(updated_at) AS u, MAX(match_date) AS d FROM matches"
        ).fetchone()
        sig = f"{sig_row['c']}|{sig_row['u']}|{sig_row['d']}"
    return _model_cached(sig)


# ---------------- التوقع ----------------
def _blend(a, b, w):
    return a * w + b * (1 - w)


def predict(model: Model, match: dict) -> dict:
    """توقع مباراة واحدة. match: صف من جدول matches (فيه home_id/away_id/match_date)."""
    home_id, away_id = match["home_id"], match["away_id"]
    date = match["match_date"]
    league = model.leagues.get(match["league_id"], {})
    base = model.league_avg.get(match["league_id"])
    warnings: list[str] = []
    if not base:
        return {"available": False,
                "reason": "مفيش نتائج مسجّلة لهذا الدوري في المصادر، فمينفعش نحسب توقع.",
                "match": match}
    ph = model.profile(home_id, before=date)
    pa = model.profile(away_id, before=date)
    if not ph or not pa:
        missing = [t for t, p in ((match.get("home_name") or home_id, ph), (match.get("away_name") or away_id, pa)) if not p]
        return {"available": False,
                "reason": "مفيش تاريخ مباريات كافي لأحد الفريقين في قاعدة البيانات: " + "، ".join(map(str, missing)),
                "match": match}
    if ph["matches"] < 3 or pa["matches"] < 3:
        return {"available": False,
                "reason": "عدد المباريات المسجّلة قليل (أقل من 3 لكل فريق)، والتوقع في الحالة دي مش موثوق.",
                "match": match}

    def ratio(num, den, fallback=1.0):
        if num is None or den in (None, 0):
            return fallback
        return num / den

    # قوة الهجوم/الدفاع مقسومة أرض/خارج مع رجوع للمتوسط العام لو العينة صغيرة
    def att_def(p, venue):
        if venue == "home" and p["home_n"] >= 3:
            return (ratio(p["home_gf"], base["home"]), ratio(p["home_ga"], base["away"]),
                    ratio(p["home_xgf"], base["home"]), ratio(p["home_xga"], base["away"]))
        if venue == "away" and p["away_n"] >= 3:
            return (ratio(p["away_gf"], base["away"]), ratio(p["away_ga"], base["home"]),
                    ratio(p["away_xgf"], base["away"]), ratio(p["away_xga"], base["home"]))
        overall_gf = ratio(p["gf"], (base["home"] + base["away"]) / 2)
        overall_ga = ratio(p["ga"], (base["home"] + base["away"]) / 2)
        overall_xgf = ratio(p["xgf"], (base["home"] + base["away"]) / 2, overall_gf)
        overall_xga = ratio(p["xga"], (base["home"] + base["away"]) / 2, overall_ga)
        return (overall_gf, overall_ga, overall_xgf, overall_xga)

    att_h, def_h, xatt_h, xdef_h = att_def(ph, "home")
    att_a, def_a, xatt_a, xdef_a = att_def(pa, "away")

    have_xg = ph["xgf"] is not None and pa["xgf"] is not None and ph["matches"] >= 5 and pa["matches"] >= 5
    # تقليص نحو متوسط الدوري: العينة الصغيرة متبقاش متطرفة
    def shrink(ratio, n):
        f = n / (n + SHRINK_K)
        return 1.0 + (ratio - 1.0) * f

    n_eff = min(min(ph["matches"], pa["matches"]), 20)
    if have_xg:
        att_h = _blend(xatt_h, att_h, 1 - XG_WEIGHT)
        def_h = _blend(xdef_h, def_h, 1 - XG_WEIGHT)
        att_a = _blend(xatt_a, att_a, 1 - XG_WEIGHT)
        def_a = _blend(xdef_a, def_a, 1 - XG_WEIGHT)
    att_h, def_h = shrink(att_h, n_eff), shrink(def_h, n_eff)
    att_a, def_a = shrink(att_a, n_eff), shrink(def_a, n_eff)
    lam_h = base["home"] * att_h * def_a
    lam_a = base["away"] * att_a * def_h
    lam_h = max(0.25, min(lam_h, 4.5))
    lam_a = max(0.2, min(lam_a, 4.2))
    if not have_xg:
        warnings.append("بيانات xG مش متاحة لكل الفريقين، فالتوقع مبني على الأهداف المسجّلة فقط.")

    m = score_matrix(lam_h, lam_a)
    oc = outcomes(m)
    # دمج مع Elo (25%): Elo بيحوّل فرق التقييم لاحتمال فوز
    elo_diff = (ph["elo"] + ELO_HOME_ADV) - pa["elo"]
    elo_exp = 1.0 / (1.0 + 10 ** (-elo_diff / 400.0))
    draw = oc["draw"]
    home = _blend(oc["home"], elo_exp * (1 - draw), 1 - ELO_WEIGHT)
    away = _blend(oc["away"], (1 - elo_exp) * (1 - draw), 1 - ELO_WEIGHT)
    tot = home + draw + away
    home, draw, away = home / tot, draw / tot, away / tot

    # الشوط الأول
    m_ht = score_matrix(lam_h * HALF_SHARE, lam_a * HALF_SHARE)
    ht = outcomes(m_ht)

    # الركنيات والكروت
    corners = None
    if ph["corner_matches"] >= 5 and pa["corner_matches"] >= 5 and ph["corners_for"] and pa["corners_for"]:
        lam_c = (ph["corners_for"] + pa["corners_against"]) / 2
        lam_c_away = (pa["corners_for"] + ph["corners_against"]) / 2
        total_c = lam_c + lam_c_away
        corners = {
            "expected": round(total_c, 1),
            "home": round(lam_c, 1), "away": round(lam_c_away, 1),
            "over": {f"{line}": round(1 - sum(pois(k, total_c) for k in range(int(line) + 1)), 3)
                     for line in (8.5, 9.5, 10.5)},
            "source": "متوسط ركنيات حقيقي من football-data.co.uk",
        }
    cards = None
    if ph["card_matches"] >= 5 and pa["card_matches"] >= 5 and ph["cards_for"]:
        lam_k = (ph["cards_for"] + pa["cards_for"]) / 2 + (ph["cards_against"] + pa["cards_against"]) / 2
        cards = {
            "expected": round(lam_k, 1),
            "over": {f"{line}": round(1 - sum(pois(k, lam_k) for k in range(int(line) + 1)), 3)
                     for line in (2.5, 3.5, 4.5)},
            "source": "متوسط كروت حقيقي من football-data.co.uk",
        }

    # مستوى الثقة
    data_score = min(min(ph["matches"], pa["matches"]), 10) / 10
    ordered = sorted([home, draw, away], reverse=True)
    edge = ordered[0] - ordered[1]
    conf = int(round(100 * (0.5 * data_score + 0.5 * min(edge / 0.30, 1.0))))
    conf = max(5, min(conf, 92))
    label = "عالية" if conf >= 65 else ("متوسطة" if conf >= 40 else "منخفضة")

    pick = max((("HOME", home), ("DRAW", draw), ("AWAY", away)), key=lambda x: x[1])

    reasons = _reasons(ph, pa, home, draw, away, lam_h, lam_a, have_xg)
    return {
        "available": True,
        "model": MODEL_VERSION,
        "lambda": {"home": round(lam_h, 2), "away": round(lam_a, 2)},
        "one_x_two": {"home": round(home, 3), "draw": round(draw, 3), "away": round(away, 3)},
        "pick": pick[0],
        "confidence": conf,
        "confidence_label": label,
        "top_scores": [{"score": s["score"], "prob": round(s["prob"], 3)} for s in oc["top_scores"][:5]],
        "over": {str(k): round(v, 3) for k, v in oc["over"].items()},
        "btts": round(oc["btts"], 3),
        "team_goals": {
            "home_over_0_5": round(oc["team_home_over"][0.5], 3),
            "home_over_1_5": round(oc["team_home_over"][1.5], 3),
            "away_over_0_5": round(oc["team_away_over"][0.5], 3),
            "away_over_1_5": round(oc["team_away_over"][1.5], 3),
        },
        "first_half": {
            "home": round(ht["home"], 3), "draw": round(ht["draw"], 3), "away": round(ht["away"], 3),
            "over_0_5": round(ht["over"][0.5], 3), "over_1_5": round(ht["over"][1.5], 3),
        },
        "corners": corners,
        "cards": cards,
        "expected_goals": {"home": round(lam_h, 2), "away": round(lam_a, 2), "total": round(lam_h + lam_a, 2)},
        "elo": {"home": ph["elo"], "away": pa["elo"], "home_expectation": round(elo_exp, 3)},
        "reasons": reasons,
        "warnings": warnings,
        "unavailable_markets": _unavailable(ph, pa),
        "data_used": {
            "home_matches": ph["matches"], "away_matches": pa["matches"],
            "xg_used": have_xg, "corners_matches": min(ph["corner_matches"], pa["corner_matches"]),
            "window": "آخر 20 مباراة بوزن زمني (نصف القيمة كل ~120 يوم)",
        },
    }


def season_label(season: str | None) -> str:
    """2627 -> 2026-27"""
    if not season or len(season) != 4 or not season.isdigit():
        return season or ""
    return f"20{season[:2]}-{season[2:]}"


def _unavailable(ph, pa) -> list[str]:
    out = []
    if min(ph["corner_matches"], pa["corner_matches"]) < 5:
        out.append("الركنيات: عدد المباريات المتاحة بالركنيات قليل.")
    if min(ph["card_matches"], pa["card_matches"]) < 5:
        out.append("الكروت: عدد المباريات المتاحة بالكروت قليل.")
    out.append("التشكيلات الرسمية والإصابات والإيقافات: مش متاحة في المصادر المجانية الحالية.")
    out.append("الضغط وعدد أيام الراحة: محسوب من تواريخ المباريات فقط، مش من بيانات الأحمال.")
    return out


def iso(v) -> str:
    """عزل الأرقام اتجاهيًا (LRI…PDI) عشان الأرقام متلخبطش ترتيب الكلمات العربية."""
    return f"\u2066{v}\u2069"


def _reasons(ph, pa, home, draw, away, lam_h, lam_a, have_xg) -> list[str]:
    hn = ph["name_ar"] or ph["name"]
    an = pa["name_ar"] or pa["name"]
    f2 = lambda v: iso(f"{v:.2f}")          # noqa: E731
    pct = lambda v: iso(f"{v*100:.0f}%")    # noqa: E731
    out = []
    out.append(f"فورمة {hn}: {ph['form'] or '—'}، وفورمة {an}: {pa['form'] or '—'} (آخر {iso(5)} مباريات).")
    out.append(
        f"متوسط الأهداف: {hn} بيسجل {f2(ph['gf'])} ويستقبل {f2(ph['ga'])}، "
        f"و{an} بيسجل {f2(pa['gf'])} ويستقبل {f2(pa['ga'])}."
    )
    if have_xg and ph["xgf"] is not None and pa["xgf"] is not None:
        out.append(
            f"xG لكل مباراة: {hn} {f2(ph['xgf'])} لصالحه و{f2(ph['xga'])} ضده، "
            f"و{an} {f2(pa['xgf'])} لصالحه و{f2(pa['xga'])} ضده."
        )
    if ph["home_n"] and pa["away_n"]:
        out.append(
            f"على أرضه: {hn} {f2(ph['home_gf'])} هدف في المباراة على أرضه (من {iso(ph['home_n'])} مباراة)، "
            f"وخارج أرضه: {an} {f2(pa['away_gf'])} في المباراة (من {iso(pa['away_n'])} مباراة)."
        )
    out.append(
        f"النموذج بيطلع متوسط أهداف {f2(lam_h)} لـ{hn} و{f2(lam_a)} لـ{an}، وده اللي كل الاحتمالات مبنية عليه."
    )
    fav = max((("home", home), ("draw", draw), ("away", away)), key=lambda x: x[1])[0]
    if fav == "home":
        out.append(f"الأرجح فوز {hn} بنسبة {pct(home)}، لكن الفرق عن الاحتمال اللي بعده محدود.")
    elif fav == "away":
        out.append(f"الأرجح فوز {an} بنسبة {pct(away)}، مع أفضلية أرضية للخصم بتقلل الفرق.")
    else:
        out.append(f"التعادل أعلى احتمال ({pct(draw)})، وده بيحصل لما الفريقين متقاربين هجوميًا ودفاعيًا.")
    return out


# ---------------- تقرير كامل ----------------
def build_report(model: Model, match: dict) -> dict:
    home = model.teams.get(match["home_id"], {})
    away = model.teams.get(match["away_id"], {})
    league = model.leagues.get(match["league_id"], {})
    pred = predict(model, match)
    ph = model.profile(match["home_id"], before=match["match_date"])
    pa = model.profile(match["away_id"], before=match["match_date"])
    comparison = None
    if ph and pa:
        comparison = {
            "home": {k: ph.get(k) for k in ("elo", "gf", "ga", "xgf", "xga", "home_gf", "home_ga",
                                            "corners_for", "cards_for", "form")},
            "away": {k: pa.get(k) for k in ("elo", "gf", "ga", "xgf", "xga", "away_gf", "away_ga",
                                            "corners_for", "cards_for", "form")},
        }
    return {
        "match": {
            "id": match["id"],
            "league": league.get("name_ar") or league.get("name_en"),
            "league_code": league.get("code"),
            "season": season_label(match.get("season")),
            "date": match["match_date"],
            "kickoff": match.get("kickoff"),
            "status": match.get("status"),
            "home": {"id": match["home_id"], "name": home.get("name"), "name_ar": home.get("name_ar")},
            "away": {"id": match["away_id"], "name": away.get("name"), "name_ar": away.get("name_ar")},
            "venue": None,
            "score": (f"{match['home_goals']}-{match['away_goals']}"
                      if match.get("home_goals") is not None else None),
        },
        "prediction": pred,
        "comparison": comparison,
        "recent": {"home": model.recent(match["home_id"], 5, before=match["match_date"]),
                   "away": model.recent(match["away_id"], 5, before=match["match_date"])},
        "disclaimer": "التوقعات احتمالات إحصائية، مش ضمان. الأرقام محسوبة من نتائج حقيقية، وأي سوق بياناته ناقصة بيظهر كـ«غير متاح».",
    }
