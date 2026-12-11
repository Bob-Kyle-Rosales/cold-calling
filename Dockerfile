ARG BASE_IMAGE=python:3.13-slim-bookworm
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_HOST=0.0.0.0 PORT=8080 OUTREACH_DB_PATH=/app/data/outreach.sqlite3
WORKDIR /app
COPY app.py providers.py outreach.py search_store.py gmail.py campaign_defaults.json ./
COPY public/ ./public/
RUN mkdir /app/data && chown 65532:65532 /app/data
USER 65532:65532
EXPOSE 8080
CMD ["python", "app.py"]
