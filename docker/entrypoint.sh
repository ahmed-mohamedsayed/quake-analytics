#!/bin/sh
# Wait for Postgres, apply migrations, then run whatever the command was.
set -e

attempts=0
until python -m app.migrate; do
  attempts=$((attempts + 1))
  if [ "$attempts" -ge 20 ]; then
    echo "database did not become ready in time" >&2
    exit 1
  fi
  echo "database not ready yet, retrying in 2s (attempt $attempts)..."
  sleep 2
done

exec "$@"
