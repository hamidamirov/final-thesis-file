#!/usr/bin/env bash
set -euo pipefail
# Refuse to serve against an outdated schema; do not silently migrate production.
python manage.py check
python manage.py migrate --check
exec python -m gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --access-logfile - --error-logfile -
