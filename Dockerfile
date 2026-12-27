FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FOOTBALLIQ_DB=/app/data/footballiq.db

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# القاعدة بتتبني من ملفات data/raw عند أول تشغيل (القرص في الاستضافات المجانية مؤقت)
RUN python -m app.ingest --no-download || true

EXPOSE 8000
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
