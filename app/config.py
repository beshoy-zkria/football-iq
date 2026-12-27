"""إعدادات FOOTBALL IQ — كل المفاتيح تتحفظ على السيرفر فقط (ملف .env)."""
import os
from pathlib import Path

# على Vercel (serverless) القرص للقراءة فقط ما عدا /tmp، والقاعدة بتتبني عند الإقلاع
if os.environ.get("VERCEL") and "FOOTBALLIQ_DB" not in os.environ:
    os.environ["FOOTBALLIQ_DB"] = "/tmp/footballiq.db"
    os.environ.setdefault("FOOTBALLIQ_JOURNAL", "delete")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = Path(os.environ.get("FOOTBALLIQ_DB", DATA_DIR / "footballiq.db"))
STATIC_DIR = BASE_DIR / "static"


def _load_env():
    """قراءة .env يدويًا بدون أي مكتبة خارجية."""
    for name in (BASE_DIR / ".env", BASE_DIR / ".env.local"):
        if not name.exists():
            continue
        for line in name.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

# ---- مزوّدو البيانات (كلهم طبقات مجانية بدون كارت) ----
# 1) football-data.co.uk : CSV نتائج + إحصائيات + xG، بدون مفتاح وبدون تسجيل.
FD_CSV_BASE = os.environ.get("FD_CSV_BASE", "https://football-data.co.uk/mmz4281")
# 2) openfootball (GitHub) : جداول المباريات القادمة، بدون مفتاح.
OPENFOOTBALL_BASE = os.environ.get(
    "OPENFOOTBALL_BASE", "https://raw.githubusercontent.com/openfootball/football.json/master"
)
# 3) football-data.org : طبقة مجانية بمفتاح (تسجيل بإيميل، بدون كارت).
FOOTBALL_DATA_ORG_KEY = os.environ.get("FOOTBALL_DATA_ORG_KEY", "")
FOOTBALL_DATA_ORG_BASE = "https://api.football-data.org/v4"
# 4) API-Football (api-sports.io) : طبقة مجانية بمفتاح، سقف طلبات يومي.
API_FOOTBALL_KEY = os.environ.get("API_FOOTBALL_KEY", "")
API_FOOTBALL_BASE = "https://v3.football.api-sports.io"

# ---- طبقة الذكاء اللغوي (اختياري) ----
LLM_API_KEY = os.environ.get("LLM_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "gpt-4o-mini")

# ---- حدود التشغيل ----
MAX_REQUESTS_PER_PROVIDER_PER_DAY = int(os.environ.get("PROVIDER_DAILY_CAP", "100"))
MODEL_VERSION = "footballiq-mvp-1.0"
TIMEZONE = os.environ.get("FOOTBALLIQ_TZ", "Africa/Cairo")
# WAL أسرع، لكن على قرص شبكي (NAS) بيتعب؛ غيّره لـ delete لو ظهرت أخطاء قرص.
JOURNAL_MODE = os.environ.get("FOOTBALLIQ_JOURNAL", "WAL")

# حدود الدوري: متوسط أهداف الأرض/الخارج الافتراضي لو البيانات قليلة
DEFAULT_HOME_GOALS = 1.45
DEFAULT_AWAY_GOALS = 1.15
