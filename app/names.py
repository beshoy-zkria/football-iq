"""تطبيع أسماء الفرق + الأسماء العربية + مطابقة أسماء المصادر المختلفة."""
import difflib
import re
import unicodedata

# ---------- تطبيع النص ----------
_SUFFIXES = [
    "fc", "afc", "cf", "sc", "ac", "as", "ss", "ssc", "rc", "cd", "ud", "sd", "sv",
    "vfl", "vfb", "tsg", "fsv", "bsc", "calcio", "club", "de", "futbol", "football",
]
_DROP_WORDS = {"the", "club", "de", "del", "of", "1.", "04", "1899", "1900", "1846"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm(name: str) -> str:
    s = strip_accents(name).lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s\.]", " ", s)
    tokens = [t for t in s.split() if t and t not in _DROP_WORDS]
    while tokens and tokens[-1] in _SUFFIXES:
        tokens.pop()
    if tokens and tokens[0] in _SUFFIXES:
        tokens.pop(0)
    return " ".join(tokens)


def norm_ar(text: str) -> str:
    """تطبيع عربي للبحث: تشكيل، أ/إ/آ، ى/ي، ة/ه، ال التعريف."""
    t = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", text)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    t = re.sub(r"[^\w\s]", " ", t)
    words = []
    for w in t.split():
        if w.startswith("ال") and len(w) > 4:
            w = w[2:]
        words.append(w)
    return " ".join(words)


# ---------- أسماء عربية للفرق ----------
ARABIC = {
    # إنجلترا
    "Arsenal": "أرسنال", "Aston Villa": "أستون فيلا", "Bournemouth": "بورنموث",
    "Brentford": "برينتفورد", "Brighton": "برايتون", "Burnley": "بيرنلي",
    "Chelsea": "تشيلسي", "Coventry": "كوفنتري", "Crystal Palace": "كريستال بالاس",
    "Everton": "إيفرتون", "Fulham": "فولهام", "Hull": "هال سيتي", "Ipswich": "إبسويتش",
    "Leeds": "ليدز", "Leicester": "ليستر سيتي", "Liverpool": "ليفربول", "Luton": "لوتون",
    "Man City": "مانشستر سيتي", "Man United": "مانشستر يونايتد", "Newcastle": "نيوكاسل",
    "Nott'm Forest": "نوتينجهام فورست", "Sheffield United": "شيفيلد يونايتد",
    "Southampton": "ساوثهامبتون", "Sunderland": "سندرلاند", "Tottenham": "توتنهام",
    "West Ham": "وست هام", "Wolves": "وولفرهامبتون",
    "Birmingham": "برمنجهام", "Blackburn": "بلاكبيرن", "Bolton": "بولتون",
    "Bristol City": "بريستول سيتي", "Cardiff": "كارديف", "Charlton": "تشارلتون",
    "Derby": "ديربي", "Huddersfield": "هدرسفيلد", "Lincoln": "لينكولن",
    "Middlesbrough": "ميدلسبره", "Millwall": "ميلوول", "Norwich": "نورويتش",
    "Oxford": "أكسفورد", "Plymouth": "بليموث", "Portsmouth": "بورتسموث",
    "Preston": "بريستون", "QPR": "كوينز بارك رينجرز", "Rotherham": "روثرهام",
    "Sheffield Weds": "شيفيلد وينزدي", "Stoke": "ستوك سيتي", "Swansea": "سوانزي",
    "Watford": "واتفورد", "West Brom": "وست بروميتش", "Wrexham": "ريكسهام",
    # إسبانيا
    "Alaves": "ألافيس", "Almeria": "ألميريا", "Ath Bilbao": "أتلتيك بيلباو",
    "Ath Madrid": "أتلتيكو مدريد", "Barcelona": "برشلونة", "Betis": "ريال بيتيس",
    "Cadiz": "قادش", "Celta": "سيلتا فيجو", "Elche": "إلتشي", "Espanol": "إسبانيول",
    "Getafe": "خيتافي", "Girona": "جيرونا", "Granada": "غرناطة",
    "La Coruna": "ديبورتيفو لاكورونيا", "Las Palmas": "لاس بالماس", "Leganes": "ليجانيس",
    "Levante": "ليفانتي", "Malaga": "مالاجا", "Mallorca": "مايوركا", "Osasuna": "أوساسونا",
    "Oviedo": "أوفييدو", "Real Madrid": "ريال مدريد", "Santander": "راسينج سانتاندير",
    "Sevilla": "إشبيلية", "Sociedad": "ريال سوسيداد", "Valencia": "فالنسيا",
    "Valladolid": "بلد الوليد", "Vallecano": "رايو فاييكانو", "Villarreal": "فياريال",
    # إيطاليا
    "Atalanta": "أتالانتا", "Bologna": "بولونيا", "Cagliari": "كالياري", "Como": "كومو",
    "Cremonese": "كريمونيزي", "Empoli": "إمبولي", "Fiorentina": "فيورنتينا",
    "Frosinone": "فروزينوني", "Genoa": "جنوى", "Inter": "إنتر ميلان",
    "Juventus": "يوفنتوس", "Lazio": "لاتسيو", "Lecce": "ليتشي", "Milan": "ميلان",
    "Monza": "مونزا", "Napoli": "نابولي", "Parma": "بارما", "Pisa": "بيزا", "Roma": "روما",
    "Salernitana": "ساليرنيتانا", "Sassuolo": "ساسولو", "Torino": "تورينو",
    "Udinese": "أودينيزي", "Venezia": "فينيسيا", "Verona": "فيرونا",
    # ألمانيا
    "Augsburg": "أوجسبورج", "Bayern Munich": "بايرن ميونخ", "Bochum": "بوخوم",
    "Darmstadt": "دارمشتات", "Dortmund": "بوروسيا دورتموند",
    "Ein Frankfurt": "آينتراخت فرانكفورت", "Elversberg": "إلفرسبيرج", "FC Koln": "كولن",
    "Freiburg": "فرايبورج", "Hamburg": "هامبورج", "Heidenheim": "هايدنهايم",
    "Hoffenheim": "هوفنهايم", "Holstein Kiel": "هولشتاين كيل", "Leverkusen": "باير ليفركوزن",
    "M'gladbach": "بوروسيا مونشنغلادباخ", "Mainz": "ماينز", "Paderborn": "بادربورن",
    "RB Leipzig": "لايبزيج", "Schalke 04": "شالكه", "St Pauli": "سانت باولي",
    "Stuttgart": "شتوتجارت", "Union Berlin": "يونيون برلين", "Werder Bremen": "فيردر بريمن",
    "Wolfsburg": "فولفسبورج",
    # فرنسا
    "Angers": "أنجيه", "Auxerre": "أوكسير", "Brest": "بريست", "Clermont": "كليرمون",
    "Le Havre": "لوهافر", "Le Mans": "لو مان", "Lens": "لانس", "Lille": "ليل",
    "Lorient": "لوريان", "Lyon": "ليون", "Marseille": "مارسيليا", "Metz": "ميتز",
    "Monaco": "موناكو", "Montpellier": "مونبلييه", "Nantes": "نانت", "Nice": "نيس",
    "Paris FC": "باريس إف سي", "Paris SG": "باريس سان جيرمان", "Reims": "ريمس",
    "Rennes": "رين", "St Etienne": "سانت إتيان", "Strasbourg": "ستراسبورج",
    "Toulouse": "تولوز", "Troyes": "تروا",
    # هولندا
    "AZ Alkmaar": "أز ألكمار", "Ajax": "أياكس", "Almere City": "ألميري سيتي",
    "Cambuur": "كامبور", "Den Haag": "دن هاج", "Excelsior": "إكسلسيور",
    "Feyenoord": "فينورد", "For Sittard": "فورتونا سيتارد",
    "Go Ahead Eagles": "جو أهيد إيجلز", "Groningen": "جرونينجن", "Heerenveen": "هيرينفين",
    "Heracles": "هيراكليس", "NAC Breda": "ناك بريدا", "Nijmegen": "نيميخن",
    "PSV Eindhoven": "بي إس في أيندهوفن", "Sparta Rotterdam": "سبارتا روتردام",
    "Telstar": "تيلستار", "Twente": "تفينتي", "Utrecht": "أوتريخت", "Vitesse": "فيتيسه",
    "Volendam": "فولندام", "Waalwijk": "فالفايك", "Willem II": "فيليم الثاني",
    "Zwolle": "زفوله",
    # البرتغال
    "AVS": "أفي إس", "Academico Viseu": "أكاديميكو فيزيو", "Alverca": "ألفيركا",
    "Arouca": "أروكا", "Benfica": "بنفيكا", "Boavista": "بوافيستا", "Casa Pia": "كازا بيا",
    "Chaves": "شافيز", "Estoril": "إستوريل", "Estrela": "إستريلا", "Famalicao": "فاماليكاو",
    "Farense": "فارينسي", "Gil Vicente": "جيل فيسنتي", "Guimaraes": "فيتوريا جيماريش",
    "Maritimo": "ماريتيمو", "Moreirense": "موريرينسي", "Nacional": "ناسيونال",
    "Portimonense": "بورتيمونينسي", "Porto": "بورتو", "Rio Ave": "ريو أفي",
    "Santa Clara": "سانتا كلارا", "Sp Braga": "سبورتنج براجا", "Sp Lisbon": "سبورتنج لشبونة",
    "Tondela": "تونديلا", "Vizela": "فيزيلا",
}

# ألقاب إضافية للمحادثة (عربي/إنجليزي)
EXTRA_ALIASES = {
    "Man United": ["manchester united", "مانشستر يونايتد", "اليونايتد", "مان يونايتد", "الشياطين الحمر"],
    "Man City": ["manchester city", "مانشستر سيتي", "السيتي", "مان سيتي", "السيتيزن"],
    "Nott'm Forest": ["nottingham forest", "نوتنجهام", "نوتينجهام", "فورست"],
    "Wolves": ["wolverhampton", "وولفرهامبتون", "ولفرهامبتون", "الذئاب"],
    "Tottenham": ["tottenham hotspur", "توتنهام هوتسبير", "توتنهام", "السبيرز"],
    "Brighton": ["brighton and hove albion", "برايتون"],
    "Bournemouth": ["afc bournemouth", "بورنموث"],
    "Inter": ["inter milan", "إنتر", "انتر", "الإنتر", "النيراتزوري"],
    "Milan": ["ac milan", "الميلان", "ميلان"],
    "Juventus": ["يوفي", "البيانكونيري", "يوفنتوس"],
    "Roma": ["as roma", "روما", "الذئاب"],
    "Napoli": ["نابولي", "البارتينوبي"],
    "Lazio": ["لاتسيو"],
    "Atalanta": ["أتالانتا"],
    "Fiorentina": ["فيورنتينا"],
    "Barcelona": ["برشلونه", "بارسا", "البرسا", "البارسا", "barca"],
    "Real Madrid": ["ريال مدريد", "الريال", "الملكي", "real"],
    "Ath Madrid": ["atletico madrid", "أتلتيكو", "اتلتيكو", "الأتلتيكو"],
    "Sevilla": ["إشبيلية", "اشبيليه"],
    "Betis": ["بيتيس", "ريال بيتيس"],
    "Sociedad": ["real sociedad", "سوسيداد", "ريال سوسيداد"],
    "Ath Bilbao": ["athletic bilbao", "أتلتيك بيلباو", "بيلباو"],
    "Valencia": ["فالنسيا"],
    "Villarreal": ["فياريال", "الغواصات الصفراء"],
    "Bayern Munich": ["bayern munich", "bayern", "بايرن", "البايرن", "بايرن ميونيخ"],
    "Dortmund": ["borussia dortmund", "دورتموند", "بي في بي"],
    "Leverkusen": ["bayer leverkusen", "ليفركوزن", "الصيادلة"],
    "RB Leipzig": ["لايبزيج", "leipzig"],
    "Ein Frankfurt": ["eintracht frankfurt", "فرانكفورت", "آينتراخت"],
    "Paris SG": ["psg", "باريس سان جيرمان", "باريس", "بي إس جي"],
    "Marseille": ["مارسيليا", "مرسيليا"],
    "Lyon": ["ليون"],
    "Monaco": ["موناكو"],
    "Lille": ["ليل"],
    "Benfica": ["بنفيكا", "بنفيك"],
    "Porto": ["بورتو", "الدراجونز"],
    "Sp Lisbon": ["sporting cp", "sporting lisbon", "سبورتنج لشبونة", "سبورتينج لشبونة"],
    "Sp Braga": ["sporting braga", "braga", "براجا"],
    "Ajax": ["أياكس", "اياكس"],
    "PSV Eindhoven": ["psv", "بي إس في", "أيندهوفن"],
    "Feyenoord": ["فينورد", "فينوورد"],
    "Arsenal": ["أرسنال", "ارسنال", "المدفعجية"],
    "Liverpool": ["ليفربول", "الريدز"],
    "Chelsea": ["تشيلسي", "تشلسي", "البلوز"],
    "Everton": ["إيفرتون", "ايفرتون"],
    "Newcastle": ["نيوكاسل", "نيوكاسل يونايتد"],
    "Aston Villa": ["أستون فيلا", "استون فيلا", "الفيلانز"],
    "West Ham": ["وست هام", "وستهام", "الهامرز"],
    "Leicester": ["ليستر", "ليستر سيتي"],
    "Leeds": ["ليدز", "ليدز يونايتد"],
    "Crystal Palace": ["كريستال بالاس", "بالاس"],
    "Fulham": ["فولهام"],
    "Brentford": ["برينتفورد"],
    "Sunderland": ["سندرلاند"],
    "Southampton": ["ساوثهامبتون"],
    "QPR": ["queens park rangers", "كوينز بارك رينجرز"],
    "Sheffield Weds": ["sheffield wednesday", "شيفيلد وينزداي"],
    "Sheffield United": ["شيفيلد يونايتد", "يونايتد شيفيلد"],
    "Derby": ["ديربي كاونتي", "ديربي"],
    "Stoke": ["ستوك", "ستوك سيتي"],
    "Norwich": ["نوريتش", "نورويتش"],
    "Watford": ["واتفورد"],
    "Swansea": ["سوانزي", "سوانسي"],
    "Cardiff": ["كارديف"],
    "Middlesbrough": ["ميدلسبره", "ميدلزبره"],
    "West Brom": ["west bromwich albion", "وست بروميتش"],
    "Wrexham": ["ريكسهام", "وريكسهام"],
    "AZ Alkmaar": ["az", "az alkmaar", "الكمار"],
    "Nijmegen": ["nec", "nec nijmegen", "nec nijmegen"],
    "Hamburg": ["hamburger sv", "هامبورجر"],
    "Schalke 04": ["schalke", "شالكه 04"],
    "Den Haag": ["ado den haag"],
    "Willem II": ["willem ii tilburg"],
}


# أسماء رسمية طويلة بتحتاج ربط صريح (تفاديًا لأي مطابقة غلط)
EXPLICIT = {
    "athletic club": "Ath Bilbao",
    "athletic bilbao": "Ath Bilbao",
    "borussia monchengladbach": "M'gladbach",
    "monchengladbach": "M'gladbach",
    "bayern munchen": "Bayern Munich",
    "fc internazionale milano": "Inter",
    "internazionale": "Inter",
    "fortuna sittard": "For Sittard",
    "paris saint germain": "Paris SG",
    "paris saint-germain": "Paris SG",
    "rcd espanyol barcelona": "Espanol",
    "espanyol": "Espanol",
    "sporting clube de portugal": "Sp Lisbon",
    "sporting lisbon": "Sp Lisbon",
    "sporting clube de braga": "Sp Braga",
    "stade rennais": "Rennes",
    "stade brestois": "Brest",
    "stade brestois 29": "Brest",
    "olympique lyonnais": "Lyon",
    "racing club de lens": "Lens",
    "hamburger sv": "Hamburg",
    "wolverhampton wanderers": "Wolves",
    "sheffield wednesday": "Sheffield Weds",
    "west bromwich albion": "West Brom",
    "borussia dortmund": "Dortmund",
    "eintracht frankfurt": "Ein Frankfurt",
    "rasenballsport leipzig": "RB Leipzig",
    "paris fc": "Paris FC",
}


def canonical_norm_map() -> dict[str, str]:
    """norm(alias) -> الاسم القانوني (بدون أي مفتاح فاضي)."""
    m: dict[str, str] = {}
    for canon in set(ARABIC) | set(EXTRA_ALIASES):
        k = norm(canon)
        if k:
            m[k] = canon
    for canon, aliases in EXTRA_ALIASES.items():
        for a in aliases:
            k = norm(a)
            if k:
                m[k] = canon
    for k, canon in EXPLICIT.items():
        nk = norm(k)
        if nk:
            m[nk] = canon
    return m


_CANON = canonical_norm_map()
_CANON_KEYS = [k for k in _CANON if k]


def resolve_english(name: str) -> str | None:
    """اسم إنجليزي (طويل أو قصير) -> الاسم القانوني، أو None."""
    n = norm(name)
    if not n:
        return None
    if n in _CANON:
        return _CANON[n]
    ntok = set(n.split())
    best, best_score = None, 0.0
    for key in _CANON_KEYS:
        ktok = set(key.split())
        if ntok <= ktok or ktok <= ntok:
            # نفضّل الاسم اللي بيغطي أكبر عدد من كلمات الاسم الأصلي
            cover = len(ntok & ktok) / max(len(ntok), len(ktok))
            score = cover * 10 + len(ktok) * 0.01
            if score > best_score:
                best, best_score = _CANON[key], score
    if best:
        return best
    close = difflib.get_close_matches(n, _CANON_KEYS, n=1, cutoff=0.9)
    if close:
        return _CANON[close[0]]
    return None


def resolve_arabic(text: str) -> str | None:
    """اسم عربي (أو خليط) -> الاسم القانوني."""
    t = norm_ar(text)
    if not t:
        return None
    best = None
    best_len = 0
    for canon, ar in ARABIC.items():
        a = norm_ar(ar)
        if a and (a in t or t in a):
            if len(a) > best_len:
                best, best_len = canon, len(a)
    for canon, aliases in EXTRA_ALIASES.items():
        for alias in aliases:
            a = norm_ar(alias)
            if a and len(a) >= 4 and (a in t or t in a):
                if len(a) > best_len:
                    best, best_len = canon, len(a)
    return best


def resolve_any(text: str) -> str | None:
    return resolve_arabic(text) or resolve_english(text)


def all_names_for(canon: str) -> list[str]:
    out = {canon}
    if canon in ARABIC:
        out.add(ARABIC[canon])
    for a in EXTRA_ALIASES.get(canon, []):
        out.add(a)
    return sorted(out, key=len, reverse=True)
