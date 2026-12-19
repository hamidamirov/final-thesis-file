#!/usr/bin/env bash
set -euo pipefail
python -m pip install -r requirements.txt
python manage.py check
python manage.py collectstatic --noinput
# Database migrations are intentionally not run by the build process.
# Back up the database and stop old application workers before migration 0023.
