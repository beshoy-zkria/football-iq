#!/usr/bin/env sh
# تشغيل محلي أو على أي استضافة: بيبني القاعدة لو مش موجودة، وبعدها يشغّل السيرفر
set -e
if [ ! -f "${FOOTBALLIQ_DB:-data/footballiq.db}" ]; then
  echo "بناء قاعدة البيانات من الملفات المرفقة…"
  python -m app.ingest --no-download
fi
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
