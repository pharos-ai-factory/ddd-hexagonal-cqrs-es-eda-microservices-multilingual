#!/bin/sh
set -eu

if [ "${CAFE_PYTHON_COVERAGE:-0}" = 1 ]; then
    exec /app/.venv/bin/python -m coverage run "$@"
fi

exec "$@"
