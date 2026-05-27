# --- Stage 1 : build du CSS du dashboard ---
# On reproduit la structure locale (dashboard-ui/ à côté de src/) pour que
# le content path Tailwind `../src/dashboard/templates/**/*.html` résolve.
FROM node:22-alpine AS css

WORKDIR /build/dashboard-ui

# Install deps en couche séparée pour profiter du cache Docker
COPY dashboard-ui/package.json dashboard-ui/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; \
    else npm install --no-audit --no-fund; fi

# Copie de la config + sources CSS, et des templates pour la purge
COPY dashboard-ui/ ./
COPY src/dashboard/templates /build/src/dashboard/templates

RUN npm run build && ls -la dist/

# --- Stage 2 : application Python ---
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini ./

# CSS compilé depuis le stage précédent
COPY --from=css /build/dashboard-ui/dist/app.css /app/src/dashboard/static/app.css

RUN pip install --no-cache-dir .

# Scripts ops (ex. scripts.phase6_migration_status) — copiés après l'install pip
# pour ne pas invalider le cache de la couche d'install quand un script change.
COPY scripts/ ./scripts/

EXPOSE 8000

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
