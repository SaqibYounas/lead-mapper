# Lead Mapper.
#
# One image, one process: Gunicorn with a single worker and several threads. That
# is not a simplification to be undone later -- the campaign pipeline runs as a
# daemon thread inside the web process, and `runner._running` (which enforces one
# job per campaign) is a per-process set. A second worker would let two Send
# clicks start two jobs for the same campaign. Scale with threads, not workers.
#
# Python 3.12 rather than 3.14: the project needs 3.11 or newer (`requires-python`
# in pyproject.toml) and uses no syntax beyond it, and 3.12-slim has prebuilt wheels
# for cryptography on both amd64 and arm64, which keeps the build to seconds and the
# image without a compiler.

FROM python:3.12-slim

# PYTHONUNBUFFERED so `docker compose logs -f` shows a running campaign's progress
# as it happens rather than in blocks when the buffer fills.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production \
    DJANGO_DATA_DIR=/data

# The settings module is set above rather than left to `manage.py`, which defaults to
# `config.settings.development`. An image-level ENV beats that setdefault, which is
# what makes `docker compose exec web python manage.py migrate` -- and every cron job
# built on it in DEPLOY.md section 12 -- run against the production settings without
# anything else having to remember to say so.
#
# The other side of that: it beats the setdefault for a developer too, so
# `docker-compose.override.yml.example` names the development module explicitly.

# curl for the healthcheck; sqlite3 so the entrypoint can set WAL mode and so
# `docker compose exec` can inspect or back up the database in place.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl sqlite3 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first, as their own layer: the requirements files change far less
# often than the code, so a code edit rebuilds in seconds.
#
# `production.txt`, not `development.txt`: it pulls in `base.txt` and gunicorn and
# nothing else. Linters and test tooling have no business in a served image.
COPY requirements/ requirements/
RUN pip install -r requirements/production.txt

COPY . .

# Static files are baked in at build time so the image is complete on its own and
# a fresh static volume is populated the moment it is created. The entrypoint runs
# collectstatic again on every start, because a named volume is initialised from
# the image once and never refreshed -- without that, a rebuild would serve the
# previous release's CSS against the new release's templates.
#
# SECRET_KEY is needed only for the command to run; nothing it produces depends on
# it, and the real one arrives at runtime from the environment.
RUN DJANGO_SECRET_KEY=build-only-not-a-secret python manage.py collectstatic --noinput

# A non-root user that owns /data. Created after the copy so the ownership sticks.
RUN useradd --system --create-home --home-dir /home/app app \
 && mkdir -p /data /app/staticfiles \
 && chown -R app:app /data /app/staticfiles

COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

USER app
VOLUME ["/data"]
EXPOSE 8000

# `X-Forwarded-Proto: https` so the check passes with DJANGO_SSL_REDIRECT=1 --
# without it Django correctly answers a redirect to HTTPS and the check learns
# nothing. `Host: localhost` is why localhost belongs in DJANGO_ALLOWED_HOSTS.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS -o /dev/null \
      -H "Host: localhost" -H "X-Forwarded-Proto: https" \
      http://127.0.0.1:8000/api/session || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "1", \
     "--threads", "8", \
     "--timeout", "120", \
     "--graceful-timeout", "30", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
