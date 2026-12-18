#!/bin/sh
set -e

# Если контейнер запущен от root (обычный `docker compose up`), чиним права
# на именованные volume и дальше работаем от непривилегированного app.
# Это важно при обновлении существующего тома media_data, созданного ранее.
if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/staticfiles /app/media
    chown -R app:app /app/staticfiles /app/media
    exec gosu app "$0" "$@"
fi

echo "Ждём PostgreSQL..."
python - <<'PY'
import os, time
import psycopg2

for attempt in range(30):
    try:
        psycopg2.connect(
            dbname=os.getenv('POSTGRES_DB', 'urist'),
            user=os.getenv('POSTGRES_USER', 'postgres'),
            password=os.getenv('POSTGRES_PASSWORD', 'postgres'),
            host=os.getenv('POSTGRES_HOST', 'db'),
            port=os.getenv('POSTGRES_PORT', '5432'),
        ).close()
        print('PostgreSQL готов.')
        break
    except psycopg2.OperationalError:
        print(f'Попытка {attempt + 1}/30...')
        time.sleep(2)
else:
    raise SystemExit('PostgreSQL недоступен')
PY

python manage.py migrate --noinput
python manage.py collectstatic --noinput

if [ "${SEED_DEMO:-false}" = "true" ]; then
    echo "Создаём демо-данные..."
    python manage.py seed_demo || true
fi

# Автопросрочка неподтверждённых записей старше 24 часов: раз в минуту.
python manage.py expire_appointments || true
if [ "${EXPIRE_APPOINTMENTS_LOOP:-true}" = "true" ]; then
    (
        while true; do
            sleep 60
            python manage.py expire_appointments || true
        done
    ) &
fi

exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-3}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --access-logfile - \
    --error-logfile -
