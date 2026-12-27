"""مساعد FOOTBALL IQ: فهم السؤال (عربي/مصري/إنجليزي) ثم استدعاء المحرك.

كل رقم في الرد جاي من المحرك (نتائج حقيقية). لو مفيش بيانات، الرد بيقول كده.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import date, datetime, timedelta

from . import config, db, engine, evaluate, names, store

# ---------------- فهم اللغة ----------------
DATE_WORDS = {
    "today": ["اليوم", "النهاردة", "النهارده", "دلوقتي", "today"],
    "tomorrow": ["بكرة", "بكره", "غدا", "غدًا", "tomorrow"],
    "yesterday": ["امبارح", "أمس", "امس", "yesterday"],
}

INTENT_WORDS = {
    "analyze": ["حلل", "حلّل", "تحليل", "توقع", "توقعات", "predict", "analy", "vs", "ضد", "ماتش", "مباراة", "match"],
    "today": ["مباريات", "matches", "fixtures", "جدول"],
    "standings": ["ترتيب", "table", "standings", "الجدول"],
    "accuracy": ["دقة التوقعات", "دقة", "accuracy", "brier", "log loss", "سجل التوقعات"],
    "form": ["فورم", "فورمة", "form", "آخر مباريات", "اخر مباريات", "نتائج"],
    "compare": ["قارن", "مقارنة", "compare"],
    "help": ["مساعدة", "help", "بتعمل", "تقدر", "امكانيات", "إمكانيات"],
}

LEAGUE_WORDS = {
    "E0": ["الإنجليزي الممتاز", "الانجليزي الممتاز", "البريميرليج", "premier league", "إنجلترا", "انجلترا"],
    "E1": ["الشامبيونشيب", "championship", "البطولة الإنجليزية"],
    "SP1": ["الإسباني", "الاسباني", "لاليجا", "la liga", "إسبانيا", "اسبانيا"],
    "I1": ["الإيطالي", "الايطالي", "سيري آ", "سيريا", "serie a", "إيطاليا", "ايطاليا"],
    "D1": ["الألماني", "الالماني", "بوندسليجا", "bundesliga", "ألمانيا", "المانيا"],
    "F1": ["الفرنسي", "الفرنسي", "ligue 1", "ليج 1", "فرنسا"],
    "N1": ["الهولندي", "eredivisie", "هولندا"],
    "P1": ["البرتغالي", "primeira", "البرتغال"],
}


def _team_index(conn) -> list[tuple[str, int, str]]:
    """(نص مطبّع، team_id، نوع) — أطول الأول."""
    idx: list[tuple[str, int, str]] = []
    for r in db.rows(conn, "SELECT id, name, name_ar, aliases FROM teams"):
        variants = [r["name"]]
        if r["name_ar"]:
            variants.append(r["name_ar"])
        for a in json.loads(r["aliases"] or "[]"):
            variants.append(a)
        variants += names.EXTRA_ALIASES.get(r["name"], [])
        for v in variants:
            if not v:
                continue
            if re.search(r"[\u0600-\u06FF]", v):
                idx.append((names.norm_ar(v), r["id"], "ar"))
            else:
                idx.append((names.norm(v), r["id"], "en"))
    idx.sort(key=lambda x: -len(x[0]))
    return idx


def find_teams(conn, text: str) -> list[int]:
    ar = names.norm_ar(text)
    en = names.norm(text)
    found: list[int] = []
    taken_spans: list[tuple[int, int]] = []
    for variant, tid, kind in _team_index(conn):
        if len(variant) < 3:
            continue
        hay = ar if kind == "ar" else en
        pos = hay.find(variant)
        if pos < 0:
            continue
        span = (pos, pos + len(variant))
        if any(not (span[1] <= s or span[0] >= e) for s, e in taken_spans):
            continue
        if tid in found:
            continue
        found.append(tid)
        taken_spans.append(span)
    return found


def has_date_word(text: str) -> bool:
    ar = names.norm_ar(text)
    for words in DATE_WORDS.values():
        for w in words:
            if names.norm_ar(w) in ar or w in text.lower():
                return True
    return bool(re.search(r"\d{1,2}[/-]\d{1,2}", text))


def find_date(text: str) -> str:
    for key, words in DATE_WORDS.items():
        for w in words:
            if names.norm_ar(w) in names.norm_ar(text) or w in text.lower():
                delta = {"today": 0, "tomorrow": 1, "yesterday": -1}[key]
                return (date.today() + timedelta(days=delta)).isoformat()
    m = re.search(r"(\d{1,2})[/-](\d{1,2})", text)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        year = date.today().year
        try:
            return date(year, mo, d).isoformat()
        except ValueError:
            pass
    return date.today().isoformat()


def detect_intent(text: str) -> str:
    low = text.lower()
    for intent in ("accuracy", "standings", "compare", "form", "analyze", "today", "help"):
        for w in INTENT_WORDS[intent]:
            if w in low or names.norm_ar(w) in names.norm_ar(text):
                return intent
    return "help"


def find_league(text: str) -> str | None:
    ar = names.norm_ar(text)
    for code, words in LEAGUE_WORDS.items():
        for w in words:
            if names.norm_ar(w) in ar:
                return code
    return None


# ---------------- صياغة الردود ----------------
def _pct(x: float | None) -> str:
    return "—" if x is None else f"\u2066{round(x*100)}%\u2069"


def _team_label(t: dict) -> str:
    return t.get("name_ar") or t.get("name") or "?"


def render_analysis(report: dict) -> str:
    m = report["match"]
    p = report["prediction"]
    head = f"{_team_label(m['home'])} × {_team_label(m['away'])} — {m['league']}، {m['date']}" + (
        f" الساعة {m['kickoff']}" if m.get("kickoff") else "")
    if not p.get("available"):
        return f"{head}\nمش هقدر أطلع توقع: {p.get('reason')}"
    lines = [head, ""]
    lines.append(f"احتمالات النتيجة: فوز {_team_label(m['home'])} {_pct(p['one_x_two']['home'])} | "
                 f"تعادل {_pct(p['one_x_two']['draw'])} | فوز {_team_label(m['away'])} {_pct(p['one_x_two']['away'])}")
    lines.append(f"أكثر نتيجة محتملة: {p['top_scores'][0]['score']} ({_pct(p['top_scores'][0]['prob'])})، "
                 f"وأكثر 3 نتائج: " + "، ".join(f"{s['score']} {_pct(s['prob'])}" for s in p["top_scores"][:3]))
    lines.append(f"أهداف متوقعة: \u2066{p['expected_goals']['home']} - {p['expected_goals']['away']}\u2069 "
                 f"(إجمالي \u2066{p['expected_goals']['total']}\u2069)")
    lines.append(f"أكثر من 2.5 هدف: {_pct(p['over'].get('2.5'))} | الفريقان يسجلان: {_pct(p['btts'])} | "
                 f"الشوط الأول أكثر من 0.5: {_pct(p['first_half']['over_0_5'])}")
    if p.get("corners"):
        lines.append(f"الركنيات المتوقعة: \u2066{p['corners']['expected']}\u2069 "
                     f"(أكثر من 9.5: {_pct(p['corners']['over'].get('9.5'))})")
    else:
        lines.append("الركنيات: البيانات غير متاحة.")
    if p.get("cards"):
        lines.append(f"الكروت المتوقعة: \u2066{p['cards']['expected']}\u2069 (أكثر من 3.5: {_pct(p['cards']['over'].get('3.5'))})")
    else:
        lines.append("الكروت: البيانات غير متاحة.")
    lines.append(f"مستوى الثقة: {p['confidence']}/100 ({p['confidence_label']}) — "
                 f"مبني على {p['data_used']['home_matches']} مباراة للفريق الأول و{p['data_used']['away_matches']} للثاني.")
    lines.append("")
    lines.append("الأسباب:")
    for r in p["reasons"]:
        lines.append(f"• {r}")
    if p.get("warnings"):
        lines.append("")
        for w in p["warnings"]:
            lines.append(f"⚠️ {w}")
    lines.append("")
    lines.append("غير متاح: " + "، ".join(p["unavailable_markets"]))
    lines.append("التوقعات احتمالات إحصائية مش ضمان.")
    return "\n".join(lines)


def render_matches(rows: list[dict]) -> str:
    if not rows:
        return "مفيش مباريات مسجّلة في اليوم ده في الدوريات اللي عندي بياناتها."
    lines = [f"مباريات {rows[0]['match_date']}:"]
    for r in rows:
        ko = r.get("kickoff") or "—"
        lines.append(f"• {r.get('home_ar') or r['home']} × {r.get('away_ar') or r['away']} — "
                     f"{r.get('league_ar')} — {ko}")
    return "\n".join(lines)


def matches_for_date(conn, day: str, league_code: str | None = None) -> list[dict]:
    sql = """SELECT m.*, th.name AS home, th.name_ar AS home_ar, ta.name AS away, ta.name_ar AS away_ar,
                    l.name_ar AS league_ar, l.code AS league_code
             FROM matches m JOIN teams th ON th.id=m.home_id JOIN teams ta ON ta.id=m.away_id
             JOIN leagues l ON l.id=m.league_id
             WHERE m.match_date=?"""
    params: list = [day]
    if league_code:
        sql += " AND l.code=?"
        params.append(league_code)
    sql += " ORDER BY (m.kickoff IS NULL), m.kickoff, m.id"
    return db.rows(conn, sql, params)


def match_card(conn, model, row: dict) -> dict:
    pred = engine.predict(model, row)
    return {
        "id": row["id"], "date": row["match_date"], "kickoff": row.get("kickoff"),
        "league": row.get("league_ar"), "league_code": row.get("league_code"),
        "home": row.get("home_ar") or row["home"], "away": row.get("away_ar") or row["away"],
        "status": row.get("status"),
        "prediction": None if not pred.get("available") else {
            "home": pred["one_x_two"]["home"], "draw": pred["one_x_two"]["draw"],
            "away": pred["one_x_two"]["away"], "confidence": pred["confidence"],
            "label": pred["confidence_label"], "pick": pred["pick"],
            "score": pred["top_scores"][0]["score"], "total_goals": pred["expected_goals"]["total"],
        },
        "reason": None if pred.get("available") else pred.get("reason"),
    }


def render_table(rows: list[dict], league_name: str) -> str:
    if not rows:
        return "مفيش ترتيب متاح للدوري ده."
    lines = [f"ترتيب {league_name} (محسوب من النتائج المسجّلة):"]
    for r in rows[:12]:
        lines.append(f"{r['position']}. {r.get('name_ar') or r['name']} — {r['points']} نقطة في {r['played']} مباراة "
                     f"({r['won']}ف {r['drawn']}ت {r['lost']}خ، {r['gf']}:{r['ga']})")
    return "\n".join(lines)


# ---------------- الذكاء اللغوي الاختياري ----------------
def llm_available() -> bool:
    return bool(config.LLM_API_KEY)


def llm_polish(question: str, facts: dict, base_text: str) -> str:
    """لو فيه مفتاح LLM: يعيد صياغة التحليل بشرط عدم اختراع أرقام. لو فشل، نرجع النص الجاهز."""
    if not llm_available():
        return base_text
    system = (
        "أنت محلل كرة قدم مصري محترف داخل منصة FOOTBALL IQ. "
        "استخدم الأرقام الموجودة في facts فقط، وممنوع تمامًا اختراع أي رقم أو إحصائية أو اسم لاعب. "
        "لو رقم مش موجود، قول إنه غير متاح. اكتب بالعربي المصري البسيط، من غير مبالغة، "
        "واذكر إن التوقعات احتمالات مش ضمان. اختصر في حدود 200 كلمة."
    )
    body = {
        "model": config.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"سؤال المستخدم: {question}\n\nfacts (JSON):\n{json.dumps(facts, ensure_ascii=False)[:6000]}"},
        ],
        "temperature": 0.4,
    }
    req = urllib.request.Request(
        config.LLM_BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {config.LLM_API_KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()
    except Exception:  # noqa: BLE001
        return base_text


# ---------------- نقطة الدخول ----------------
def handle(conn, message: str, conversation_id: int | None = None) -> dict:
    message = (message or "").strip()
    if not message:
        return {"reply": "اكتب سؤال عن أي مباراة وأنا أحللها.", "payload": {"type": "text"}}
    if conversation_id is None:
        conversation_id = store.create_conversation(conn, message[:60])
    store.add_message(conn, conversation_id, "user", message)

    model = engine.get_model()
    # "حلل مباراة رقم 1234" جاي من كروت المباريات في الواجهة
    mid = re.search(r"رقم\s*(\d{3,})", message)
    if mid:
        row = conn.execute("SELECT * FROM matches WHERE id=?", (int(mid.group(1)),)).fetchone()
        if not row:
            reply = f"مفيش مباراة بالرقم {mid.group(1)} في قاعدة البيانات. جرّب تختار مباراة من صفحة «مباريات اليوم»."
            store.add_message(conn, conversation_id, "assistant", reply, {"type": "text"})
            return {"reply": reply, "payload": {"type": "text"}, "conversation_id": conversation_id, "intent": "analyze"}
        if row:
            report = engine.build_report(model, dict(row))
            reply = render_analysis(report)
            store.add_message(conn, conversation_id, "assistant", reply, {"type": "analysis", "report": report})
            return {"reply": reply, "payload": {"type": "analysis", "report": report},
                    "conversation_id": conversation_id, "intent": "analyze"}
    intent = detect_intent(message)
    teams = find_teams(conn, message)
    # لو فيه فريقين في السؤال، التحليل هو المطلوب حتى لو مفيش كلمة "حلل"
    if len(teams) >= 2 and intent in ("help", "today", "form"):
        intent = "analyze"
    day = find_date(message)
    league = find_league(message)

    payload: dict = {"type": "text"}
    reply = ""

    if intent in ("analyze", "compare") and len(teams) >= 2:
        report = _report_for_pair(conn, model, teams[0], teams[1], day)
        reply = render_analysis(report)
        payload = {"type": "analysis", "report": report}
        reply = llm_polish(message, {"report": _slim(report)}, reply)
    elif intent == "form" and teams:
        reply, payload = _form_reply(conn, model, teams[0])
    elif intent == "standings":
        code = league or (db.rows(conn, "SELECT l.code FROM matches m JOIN leagues l ON l.id=m.league_id "
                                       "WHERE m.match_date=? LIMIT 1", (day,)) or [{"code": "E0"}])[0]["code"]
        lid = conn.execute("SELECT id, name_ar FROM leagues WHERE code=?", (code,)).fetchone()
        season = _current_season(conn)
        rows = model.standings(lid["id"], season) if lid else []
        reply = render_table(rows, f"{lid['name_ar'] if lid else code} — موسم {engine.season_label(season)}")
        payload = {"type": "standings", "league": lid["name_ar"] if lid else code,
                   "season": engine.season_label(season), "rows": rows[:20]}
    elif intent == "accuracy":
        s = evaluate.summary(conn)
        if not s["settled"]:
            reply = ("سجل الدقة لسه فاضي: النظام بيثبّت التوقع قبل المباراة، وبعد ما النتيجة تيجي من المصدر "
                     "بيتحسب Brier وLog Loss. مفيش نتائج مسوّاة لحد الآن.")
        else:
            reply = (f"عدد التوقعات المسوّاة: {s['settled']}، الصحيحة: {s['correct']} "
                     f"({_pct(s['accuracy'])})، متوسط Brier: {s['avg_brier']}، "
                     f"متوسط Log Loss: {s['avg_log_loss']}.")
        payload = {"type": "accuracy", "summary": s}
    elif intent == "analyze" and not teams and not has_date_word(message):
        reply = ("الدوريات اللي عندي بياناتها حاليًا: إنجلترا (الممتاز والبطولة)، إسبانيا، إيطاليا، ألمانيا، فرنسا، "
                 "هولندا، البرتغال. الدوري المصري والعربي مش في المصادر المجانية المتاحة، فمفيش عندي أرقام "
                 "أحلل بيها المباراة دي — ومش هخترع أرقام.\n"
                 "تقدر تسألني عن أي مباراة في الدوريات دي، أو عن مباريات اليوم.")
        payload = {"type": "text"}
    elif intent in ("today", "analyze") or (len(teams) == 1 and intent != "form"):
        rows = matches_for_date(conn, day, league)
        cards = [match_card(conn, model, r) for r in rows[:40]]
        reply = render_matches(rows)
        if intent == "analyze" and len(teams) == 1:
            reply = _next_match_reply(conn, model, teams[0])
            payload = {"type": "text"}
        else:
            payload = {"type": "matches", "date": day, "matches": cards}
    else:
        reply = ("أنا FOOTBALL IQ. أقدر: أحلل مباراة معينة بالاحتمالات، أوريك مباريات اليوم/بكرة، "
                 "أطلع ترتيب دوري، أفورم فريق، أقارن فريقين، وأعرض دقة التوقعات السابقة.\n"
                 "جرّب: «حلل مباراة ليفربول ومانشستر سيتي» أو «مباريات بكرة» أو «ترتيب الدوري الإسباني».")
        payload = {"type": "text"}

    store.add_message(conn, conversation_id, "assistant", reply, payload)
    return {"reply": reply, "payload": payload, "conversation_id": conversation_id, "intent": intent}


def _current_season(conn) -> str:
    row = conn.execute("SELECT season, MAX(match_date) d FROM matches GROUP BY season ORDER BY d DESC LIMIT 1").fetchone()
    return row["season"] if row else "2627"


def _slim(report: dict) -> dict:
    p = report.get("prediction") or {}
    return {
        "match": report["match"],
        "one_x_two": p.get("one_x_two"), "expected_goals": p.get("expected_goals"),
        "top_scores": p.get("top_scores", [])[:3], "over": p.get("over"), "btts": p.get("btts"),
        "confidence": p.get("confidence"), "reasons": p.get("reasons"),
        "warnings": p.get("warnings"), "unavailable": p.get("unavailable_markets"),
    }


def _report_for_pair(conn, model, team_a: int, team_b: int, day: str) -> dict:
    row = _find_match(conn, team_a, team_b, day)
    if row:
        return engine.build_report(model, row)
    # مفيش مباراة مسجّلة: تحليل افتراضي ببيانات الفريقين
    fake = {"id": None, "league_id": 0, "season": _current_season(conn), "match_date": day,
            "kickoff": None, "home_id": team_a, "away_id": team_b, "status": "hypothetical",
            "home_goals": None, "away_goals": None}
    # دوري الفريق الأول (لتحديد متوسطات الدوري)
    lid = conn.execute("SELECT league_id FROM matches WHERE home_id=? OR away_id=? "
                       "ORDER BY match_date DESC LIMIT 1", (team_a, team_a)).fetchone()
    fake["league_id"] = lid["league_id"] if lid else 0
    rep = engine.build_report(model, fake)
    rep["match"]["hypothetical"] = True
    rep["note"] = "مفيش مباراة مجدولة بين الفريقين في الجدول المسجّل، فالتحليل ده افتراضي (مش مباراة حقيقية)."
    return rep


def _find_match(conn, team_a: int, team_b: int, day: str) -> dict | None:
    # الأفضلية للمباراة القادمة القريبة، وبعدها أقرب مباراة لعبت
    row = conn.execute(
        """SELECT * FROM matches
           WHERE ((home_id=? AND away_id=?) OR (home_id=? AND away_id=?))
           ORDER BY CASE WHEN status='scheduled' AND match_date >= date('now') THEN 0 ELSE 1 END,
                    ABS(julianday(match_date) - julianday(?)), match_date LIMIT 1""",
        (team_a, team_b, team_b, team_a, day),
    ).fetchone()
    return dict(row) if row else None


def _form_reply(conn, model, team_id: int) -> tuple[str, dict]:
    prof = model.profile(team_id)
    team = model.teams.get(team_id, {})
    label = team.get("name_ar") or team.get("name")
    if not prof:
        return f"مفيش مباريات مسجّلة لـ{label} في قاعدة البيانات.", {"type": "text"}
    lines = [f"{label}: فورمة آخر 5 مباريات {prof['form'] or '—'}."]
    lines.append(f"متوسط: {prof['gf']:.2f} هدف مسجل و{prof['ga']:.2f} مستقبل لكل مباراة "
                 f"في {prof['matches']} مباراة.")
    if prof["xgf"] is not None:
        lines.append(f"xG: {prof['xgf']:.2f} لصالحه و{prof['xga']:.2f} ضده.")
    if prof["corners_for"]:
        lines.append(f"الركنيات: {prof['corners_for']:.1f} لصالحه، {prof['corners_against']:.1f} ضده.")
    lines.append("آخر النتائج:")
    for m in prof["last"]:
        lines.append(f"• {m['date']} — {m['score']} مع {m['opponent_ar'] or m['opponent']} "
                     f"({'أرضه' if m['venue'] == 'home' else 'خارج أرضه'})")
    return "\n".join(lines), {"type": "form", "team": {"id": team_id, "name": label}, "profile": prof}


def _next_match_reply(conn, model, team_id: int) -> str:
    row = conn.execute(
        """SELECT * FROM matches WHERE (home_id=? OR away_id=?) AND status='scheduled'
           AND match_date >= date('now') ORDER BY match_date LIMIT 1""", (team_id, team_id)).fetchone()
    team = model.teams.get(team_id, {})
    label = team.get("name_ar") or team.get("name")
    if not row:
        return f"مفيش مباراة قادمة مسجّلة لـ{label} في الجدول."
    rep = engine.build_report(model, dict(row))
    return render_analysis(rep)
