FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps kept minimal (curl useful for health/debug; ca-certificates for HTTPS lookups)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY app ./app

RUN pip install --upgrade pip \
    && pip install .

# Persist the SQLite DB
RUN mkdir -p /data

EXPOSE 8000

# Default to cloudflare mode in container (override in .env if needed)
ENV AUTH_MODE=cloudflare \
    DATABASE_URL=sqlite:////data/starving.db

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
