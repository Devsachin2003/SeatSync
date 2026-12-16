FROM --platform=$BUILDPLATFORM node:24.14.0-alpine@sha256:7fddd9ddeae8196abf4a3ef2de34e11f7b1a722119f91f28ddf1e99dcafdf114 AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm test && npm run build

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.lock backend/
RUN PYTHONHASHSEED=0 pip install --no-cache-dir --no-compile --only-binary=:all: --require-hashes -r backend/requirements.lock && pip check
COPY alembic.ini .
COPY migrations migrations
COPY fixtures fixtures
COPY backend/*.py backend/

FROM base AS tests
COPY backend/requirements-dev.lock backend/
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r backend/requirements-dev.lock && pip check
COPY backend/tests backend/tests
COPY evals evals
CMD ["python", "-m", "pytest", "-q"]

FROM base AS app
COPY --from=ui /ui/dist frontend/dist
USER 10001
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn backend.main:app --host 0.0.0.0 --no-access-log"]

FROM app AS release
ENV SEATSYNC_MODE=public SEATSYNC_PROVIDER=baseline PORT=8000
EXPOSE 8000
ENTRYPOINT ["python", "-m", "backend.release"]
CMD ["serve"]
