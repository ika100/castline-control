# syntax=docker/dockerfile:1.7

FROM python:3.15-slim AS builder

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=netrc,target=/root/.netrc,required=false uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY README.md ./
RUN --mount=type=secret,id=netrc,target=/root/.netrc,required=false uv sync --locked --no-dev


FROM python:3.15-slim AS runtime
# Links the GHCR package to this repository, so CI's GITHUB_TOKEN can push to it (no manual "Manage Actions access" step).
LABEL org.opencontainers.image.source="https://github.com/ika100/castline-control" \
      org.opencontainers.image.description="Control service: runs the sdlc-foundry dispatcher as a service, sign-in and roles, API"

# Debian security updates published after the base image was built (e.g. apt 2.6.1 → 2.6.2, CVE-2026-109518): the release
# image scan blocks fixable HIGH/CRITICAL findings, and a rebuild of the same base tag would not pick them up.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

# Tooling the pinned dispatcher's verbs need: git, ps (procps: is a landing still running?), gh (GitHub apt repo, pinned major), node + Claude CLI, uv.
ARG GH_VERSION_GLOB="2.*"
ARG CLAUDE_CODE_VERSION=2.1.311
ARG SDLC_FOUNDRY_REF=v6.0.0
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg git procps nodejs npm \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends "gh=${GH_VERSION_GLOB}" \
    && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" && npm cache clean --force \
    && pip install --no-cache-dir uv \
    && rm -rf /var/lib/apt/lists/*

# Pinned sdlc-foundry release: the dispatcher (cplat) runs from this checkout, with its two dependencies
# (cplat.py's PEP 723 block) in a venv of its own: no `uv run` at runtime, because uv locks its cache and the
# root filesystem is read-only (`error: Could not acquire lock` on every call).
RUN git clone --depth 1 --branch "${SDLC_FOUNDRY_REF}" https://github.com/ika100/sdlc-foundry /opt/sdlc-foundry \
    && rm -rf /opt/sdlc-foundry/.git \
    && uv venv --python /usr/local/bin/python3 /opt/cplat-venv \
    && uv pip install --no-cache --python /opt/cplat-venv/bin/python pyyaml ruamel.yaml \
    && printf '#!/bin/sh\nexec /opt/cplat-venv/bin/python /opt/sdlc-foundry/scripts/cplat/cplat.py "$@"\n' > /usr/local/bin/cplat \
    && chmod 0755 /usr/local/bin/cplat

# Fixed numeric IDs: Kubernetes cannot verify runAsNonRoot for a named user.
RUN groupadd -r -g 10001 app && useradd -r -u 10001 -g app -d /app -s /usr/sbin/nologin app

WORKDIR /app

COPY --from=builder --chown=app:app /app/.venv /app/.venv
COPY --from=builder --chown=app:app /app/src /app/src

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

ENV TZ=UTC \
    CPLAT_PLATFORM=/opt/sdlc-foundry \
    CASTLINE_STATE_DIR=/var/lib/castline

RUN mkdir -p /var/lib/castline && chown 10001:10001 /var/lib/castline \
    && chmod -R a+rX /opt/sdlc-foundry /opt/cplat-venv

# cplat starts without uv or a network: fails the build otherwise.
RUN cplat dispatch claim --help >/dev/null && ps -ww -o command= -p 1 >/dev/null

USER 10001:10001

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request, sys; urllib.request.urlopen('http://localhost:8080/health', timeout=3); sys.exit(0)" || exit 1

CMD ["uvicorn", "castline_control.main:app", "--host", "0.0.0.0", "--port", "8080"]
