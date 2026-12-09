# syntax=docker/dockerfile:1
FROM python:3.13-slim

ARG TARGETARCH
ARG TECTONIC_VERSION=0.15.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    DATABASE_PATH=/app/data/resume_tailor.db

# Install TeX Live (pdflatex/xelatex + fontawesome5/resume packages) alongside Tectonic runtime deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    fontconfig \
    fonts-dejavu-core \
    libfontconfig1 \
    libfreetype6 \
    libgraphite2-3 \
    libharfbuzz0b \
    libssl3 \
    zlib1g \
    texlive-latex-base \
    texlive-latex-recommended \
    texlive-latex-extra \
    texlive-fonts-recommended \
    texlive-fonts-extra \
    texlive-xetex \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    case "${TARGETARCH:-amd64}" in \
      amd64) TECTONIC_ARCH="x86_64-unknown-linux-musl" ;; \
      arm64) TECTONIC_ARCH="aarch64-unknown-linux-musl" ;; \
      *) echo "Unsupported arch: ${TARGETARCH}" && exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic@${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-${TECTONIC_ARCH}.tar.gz" \
      | tar -xz -C /usr/local/bin; \
    chmod +x /usr/local/bin/tectonic; \
    tectonic --version; \
    pdflatex --version | head -n 2

RUN useradd -m -u 1000 appuser
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
RUN mkdir -p /app/data /home/appuser/.cache && chown -R appuser:appuser /app /home/appuser

USER appuser
ENV HOME=/home/appuser \
    XDG_CACHE_HOME=/home/appuser/.cache

# Pre-warm Tectonic core packages and verify pdflatex compiles fontawesome5 cleanly at build time
RUN printf '%s\n' \
    '\documentclass[a4paper,11pt]{article}' \
    '\usepackage{url}' \
    '\usepackage{parskip}' \
    '\usepackage[usenames,dvipsnames]{xcolor}' \
    '\usepackage{graphicx}' \
    '\usepackage[scale=0.9]{geometry}' \
    '\usepackage[unicode,hidelinks]{hyperref}' \
    '\usepackage{enumitem}' \
    '\begin{document}Warmup\end{document}' > /tmp/warmup_tectonic.tex \
    && tectonic --outdir /tmp /tmp/warmup_tectonic.tex \
    && rm -f /tmp/warmup_tectonic.tex /tmp/warmup_tectonic.pdf \
    && printf '%s\n' \
    '\documentclass[a4paper,11pt]{article}' \
    '\usepackage{url}' \
    '\usepackage{parskip}' \
    '\RequirePackage{color}' \
    '\RequirePackage{graphicx}' \
    '\usepackage[usenames,dvipsnames]{xcolor}' \
    '\usepackage[scale=0.9]{geometry}' \
    '\usepackage[unicode,hidelinks]{hyperref}' \
    '\usepackage{fontawesome5}' \
    '\begin{document}Warmup \faGithub\end{document}' > /tmp/warmup_texlive.tex \
    && pdflatex -interaction=nonstopmode -halt-on-error -output-directory /tmp /tmp/warmup_texlive.tex \
    && rm -f /tmp/warmup_texlive.*

EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
