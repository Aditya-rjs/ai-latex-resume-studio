# syntax=docker/dockerfile:1
FROM python:3.13-slim

ARG TARGETARCH
ARG TECTONIC_VERSION=0.16.9

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    DATABASE_PATH=/app/data/resume_tailor.db

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    fontconfig \
    && rm -rf /var/lib/apt/lists/*

# Install static musl Tectonic binary (works on amd64 and arm64 without extra shared libs)
RUN set -eux; \
    case "${TARGETARCH:-amd64}" in \
      amd64) TECTONIC_ARCH="x86_64-unknown-linux-musl" ;; \
      arm64) TECTONIC_ARCH="aarch64-unknown-linux-musl" ;; \
      *) echo "Unsupported arch: ${TARGETARCH}" && exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic@${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-${TECTONIC_ARCH}.tar.gz" \
      | tar -xz -C /usr/local/bin; \
    chmod +x /usr/local/bin/tectonic; \
    tectonic --version

RUN useradd -m -u 1000 appuser
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
RUN mkdir -p /app/data /home/appuser/.cache && chown -R appuser:appuser /app /home/appuser

USER appuser
ENV HOME=/home/appuser \
    XDG_CACHE_HOME=/home/appuser/.cache

# Pre-warm common LaTeX resume packages into the Docker image so cold starts compile fast
RUN printf '%s\n' \
    '\documentclass[11pt,letterpaper]{article}' \
    '\usepackage[margin=0.6in]{geometry}' \
    '\usepackage{enumitem}' \
    '\usepackage[hidelinks]{hyperref}' \
    '\begin{document}Warmup\end{document}' > /tmp/warmup.tex \
    && tectonic --outdir /tmp /tmp/warmup.tex \
    && rm -f /tmp/warmup.tex /tmp/warmup.pdf

EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
