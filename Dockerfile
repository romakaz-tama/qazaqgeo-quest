# QazaqGeo Quest в Docker: одинаковый запуск на любом сервере и любой ОС.
#   docker build -t qazaqgeo .
#   docker run -p 8000:8000 -e QAZAQGEO_ADMIN_KEY=секрет -v qazaqgeo-data:/data qazaqgeo
# Программе не нужны библиотеки — только Python, поэтому образ маленький.
# Базовый образ можно заменить:  docker build --build-arg BASE=python:3.12-slim .
ARG BASE=python:3.13-slim
FROM ${BASE}

# TZ: время Казахстана (с 1 марта 2024 года вся страна живёт по UTC+5). Без этого сервер
# (Render, Docker) считает время по Гринвичу: в истории игр время на 5 часов меньше,
# а «Ежедневный челлендж» и серия дней меняются в 5 утра. Запись «<+05>-5» работает без базы часовых поясов.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ="<+05>-5" \
    QAZAQGEO_HOME=/data \
    PORT=8000

WORKDIR /app
# Программа работает не от root: даже при ошибке в коде она не сможет менять систему
RUN useradd --create-home --uid 10001 qazaqgeo && mkdir -p /data && chown qazaqgeo:qazaqgeo /data

COPY main.py ./
COPY core core
COPY web web
COPY data data

USER qazaqgeo
# Статистика (stats.db) и загруженные фото — в томе /data: переживают обновление образа
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8000'), timeout=4)" || exit 1

CMD ["python", "main.py", "--server"]
