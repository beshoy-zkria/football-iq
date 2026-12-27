#!/usr/bin/env bash
# تحديث البيانات + تثبيت توقعات الأيام القادمة + تسوية المنتهية
set -e
cd "$(dirname "$0")/.."
python -m app.ingest
python - <<'PY'
from app import db, evaluate
db.init_db()
with db.connect() as conn:
    print("locked:", evaluate.lock_upcoming(conn, days_ahead=7))
    print("settled:", evaluate.settle(conn))
    conn.commit()
PY
