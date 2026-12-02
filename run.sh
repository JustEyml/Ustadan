#!/usr/bin/env bash
# İşə salma: ./run.sh   (açarlar .env faylından oxunur)
set -a; [ -f .env ] && . ./.env; set +a
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
