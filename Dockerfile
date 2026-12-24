FROM ghcr.io/astral-sh/uv:0.13.13 AS uv
FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
WORKDIR /srv
COPY scripts/*.py scripts/
RUN mkdir data && python scripts/download_dataset.py && python scripts/seed_database.py

FROM python:3.12-slim
WORKDIR /srv/backend
ENV PATH="/srv/backend/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /srv/backend/.venv .venv
COPY --from=build /srv/data/catalogue.sqlite /srv/data/catalogue.sqlite
COPY backend/alembic.ini ./
COPY backend/db_migrations db_migrations/
COPY backend/app app/
COPY scripts/smoke.py /srv/scripts/smoke.py
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
