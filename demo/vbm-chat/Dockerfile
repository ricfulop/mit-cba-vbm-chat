# syntax=docker/dockerfile:1.7
# Build from the repository root so `inference/dev8` remains the single source of truth:
#   docker build -f demo/vbm-chat/Dockerfile -t vbm-chat .
# Build without Mathlib 4 (fast Lean 4.37.1 Core / Init image):
#   docker build -f demo/vbm-chat/Dockerfile --build-arg WITH_MATHLIB=0 -t vbm-chat:core .

ARG WITH_MATHLIB=1

FROM python:3.12-slim AS base

ARG WITH_MATHLIB

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ELAN_HOME=/opt/elan \
    PATH="/opt/elan/bin:${PATH}" \
    VBM_V8_SYSROOT=/opt/elan/toolchains/leanprover--lean4---v4.37.1 \
    VBM_V9_PYTHON=/app/inference/dev10/python \
    VBM_V8_PYTHON=/app/inference/dev8/python \
    VBM_CHAT_DATA_DIR=/data \
    VBM_CHAT_HOST=0.0.0.0 \
    VBM_CHAT_PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends \
      bubblewrap \
      build-essential \
      ca-certificates \
      curl \
      git \
      libgmp-dev \
      zstd \
    && rm -rf /var/lib/apt/lists/*

# Create non-root runtime user and directories
RUN groupadd --gid 1000 vbm \
    && useradd --uid 1000 --gid vbm --create-home --shell /bin/bash vbm \
    && mkdir -p /opt/elan /app /data \
    && chown -R vbm:vbm /opt/elan /app /data

# Install elan and Lean 4.37.1 toolchain
RUN curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
      | sh -s -- -y --no-modify-path --default-toolchain leanprover/lean4:v4.37.1 \
    && elan toolchain install leanprover/lean4:v4.37.1 \
    && lean --version \
    && chown -R vbm:vbm /opt/elan

# Install SHA-256-verified turbo-lean binary (for anti-narrowing audit-spec, falsify, and bwrap receipts)
RUN TMPD=$(mktemp -d) \
    && curl -fsSL https://github.com/lfglabs-dev/turbo-lean/releases/download/turbo-lean-bin/turbo-lean-x86_64-linux.tar.gz -o "$TMPD/tl.tar.gz" \
    && curl -fsSL https://github.com/lfglabs-dev/turbo-lean/releases/download/turbo-lean-bin/turbo-lean-x86_64-linux.tar.gz.sha256 -o "$TMPD/tl.sha256" \
    && (cd "$TMPD" && awk '{print $1 "  tl.tar.gz"}' tl.sha256 | sha256sum -c -) \
    && tar -xzf "$TMPD/tl.tar.gz" -C "$TMPD" \
    && install -m 0755 "$(find "$TMPD" -type f -name turbo-lean | head -n 1)" /usr/local/bin/turbo-lean \
    && rm -rf "$TMPD" \
    && turbo-lean --version

WORKDIR /app

# Install Python dependencies first for better layer caching
COPY demo/vbm-chat/requirements.txt /app/demo/vbm-chat/requirements.txt
RUN pip install --no-cache-dir -r /app/demo/vbm-chat/requirements.txt

# Copy VBM Lean + v9/v10 Python core and standalone chat demo preserving relative paths
# (`demo/vbm-chat/lean` resolves `../../../inference/dev8/lean`)
COPY --chown=vbm:vbm inference/dev8/lean /app/inference/dev8/lean
COPY --chown=vbm:vbm inference/dev8/python /app/inference/dev8/python
COPY --chown=vbm:vbm inference/dev10/python /app/inference/dev10/python
COPY --chown=vbm:vbm demo/vbm-chat /app/demo/vbm-chat

RUN chmod +x /app/demo/vbm-chat/scripts/build_lean.sh /app/demo/vbm-chat/scripts/fly_entrypoint.sh /app/demo/vbm-chat/scripts/bootstrap_mathlib_volume.sh

# Build vbm-chat-verifier (and fetch prebuilt Mathlib 4.37.1 .olean cache when WITH_MATHLIB=1)
USER vbm
RUN rm -rf /app/demo/vbm-chat/lean/.lake /app/demo/vbm-chat/lean/.lean_path /app/inference/dev8/lean/.lake \
    && if [ "${WITH_MATHLIB}" = "1" ]; then \
      ./demo/vbm-chat/scripts/build_lean.sh --mathlib \
      && rm -rf /home/vbm/.cache/mathlib /app/demo/vbm-chat/lean/.lake/packages/*/.git; \
    else \
      ./demo/vbm-chat/scripts/build_lean.sh; \
    fi

FROM base AS variant-1
ENV VBM_CHAT_BASE_MODS=Mathlib \
    VBM_CHAT_LEAN_WORKERS=2 \
    VBM_CHAT_TRUST_PROXY_HEADERS=1

FROM base AS variant-0
ENV VBM_CHAT_BASE_MODS=Init \
    VBM_CHAT_LEAN_WORKERS=4 \
    VBM_CHAT_TRUST_PROXY_HEADERS=1

FROM variant-${WITH_MATHLIB} AS final

WORKDIR /app/demo/vbm-chat
USER root

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/api/health || exit 1

CMD ["/app/demo/vbm-chat/scripts/fly_entrypoint.sh"]
