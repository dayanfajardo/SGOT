#!/bin/sh
set -eu

# collectstatic only on the production Gunicorn process. A shared volume hides
# files collected at image build time, and one-off commands (migrate, runserver)
# must keep working without it.
if [ "${1:-}" = "gunicorn" ]; then
    python manage.py collectstatic --noinput
fi

exec "$@"
