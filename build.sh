#!/usr/bin/env bash
# Build step for Render: install, collect CSS/JS, update the hosted database.
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
