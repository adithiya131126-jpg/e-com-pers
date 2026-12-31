#!/bin/sh
set -e

echo "Running Alembic database migrations before startup..."
alembic upgrade head
if [ $? -ne 0 ]; then
  echo "Alembic migration failed. Aborting startup." >&2
  exit 1
fi
echo "Migrations applied successfully. Starting Uvicorn..."
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips=* --no-access-log
