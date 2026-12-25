#!/bin/sh
set -eu

DATA_DIR="${DATA_DIR:-/data}"
export DATA_DIR

mkdir -p "$DATA_DIR" "$DATA_DIR/media" "$DATA_DIR/backups" "$DATA_DIR/import_staging"

python manage.py migrate --noinput
python manage.py ensure_owner

exec "$@"
