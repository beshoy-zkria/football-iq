"""نقطة دخول Vercel (Python serverless) — بتعيد استخدام تطبيق FastAPI نفسه."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FOOTBALLIQ_DB", "/tmp/footballiq.db")
os.environ.setdefault("FOOTBALLIQ_JOURNAL", "delete")

from app.main import app  # noqa: E402  (ASGI app — Vercel بيلقطه تلقائيًا)

# على serverless مفيش ضمان إن startup event بيشتغل، فبنبني القاعدة عند الاستيراد (cold start)
from app import db, ingest  # noqa: E402

db.init_db()
with db.connect() as _conn:
    if not _conn.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"]:
        ingest.ingest_local(_conn, include_history=True)
    _conn.commit()

__all__ = ["app"]
