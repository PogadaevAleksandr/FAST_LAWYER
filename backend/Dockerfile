# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 gosu \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# Кэш pip живёт между сборками, но не попадает в образ.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY . .

RUN chmod +x /app/entrypoint.sh \
    && mkdir -p /app/staticfiles /app/media \
    && addgroup --system app \
    && adduser --system --ingroup app app \
    && chown -R app:app /app

# Контейнер стартует от root, entrypoint чинит права на volume
# и через gosu перезапускается от непривилегированного app.
EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]
