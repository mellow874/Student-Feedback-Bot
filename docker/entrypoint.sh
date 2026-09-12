#!/usr/bin/env sh
# Apply migrations, then hand over to the bot (PID 1 receives SIGTERM directly,
# so the graceful-shutdown path in __main__.py runs on `docker compose stop`).
set -eu

echo "Running database migrations..."
alembic upgrade head

echo "Starting: $*"
exec "$@"
