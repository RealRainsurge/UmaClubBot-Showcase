FROM python:3.14-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib \
    UMACLUB_ENVIRONMENT=production \
    UMACLUB_LOG_FORMAT=json \
    UMACLUB_HEALTH_HOST=0.0.0.0 \
    UMACLUB_HEALTH_PORT=8080 \
    UMACLUB_DATABASE_ENGINE=sqlite \
    UMACLUB_DATABASE_PATH=/data/game_data.db \
    UMACLUB_GACHA_DATA_DIR=/data/gacha-data \
    UMACLUB_BACKUP_ROOT=/backups \
    UMACLUB_BACKUP_DAILY_RETENTION=30 \
    UMACLUB_BACKUP_MONTHLY_RETENTION=12

WORKDIR /app

COPY requirements.txt requirements.lock /app/
RUN apt-get update \
    && apt-get install --no-install-recommends --yes ca-certificates curl rclone \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl --fail --show-error --silent \
        --output /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install --no-install-recommends --yes postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --requirement /app/requirements.lock \
    && useradd --create-home --uid 10001 umaclubbot \
    && mkdir -p /data /backups /tmp/matplotlib \
    && chown -R umaclubbot:umaclubbot /data /backups /tmp/matplotlib

COPY --chown=umaclubbot:umaclubbot . /app

USER umaclubbot

VOLUME ["/data", "/backups"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "scripts/container_healthcheck.py"]

CMD ["python", "Discord Bot/bot.py"]
