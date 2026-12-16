FROM node:24.14.0-alpine AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm test && npm run build

FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY backend/requirements.lock backend/
RUN pip install --no-cache-dir -r backend/requirements.lock
COPY alembic.ini .
COPY migrations migrations
COPY fixtures fixtures
COPY backend backend

FROM base AS tests
RUN pip install --no-cache-dir -r backend/requirements-dev.lock
COPY evals evals
CMD ["python", "-m", "pytest", "-q"]

FROM base AS app
COPY --from=ui /ui/dist frontend/dist
USER 10001
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn backend.main:app --host 0.0.0.0 --no-access-log"]
