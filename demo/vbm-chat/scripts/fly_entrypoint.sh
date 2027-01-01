#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -eq 0 ]]; then
  mkdir -p /data
  chown vbm:vbm /data
  chown -R vbm:vbm /data/sessions /data/global 2>/dev/null || true
  chown vbm:vbm /data/autoresearch_jobs.db* 2>/dev/null || true
  chown vbm:vbm /data/workspace.db* 2>/dev/null || true
  exec runuser -u vbm -- /usr/bin/env \
    ELAN_HOME="${ELAN_HOME:-/opt/elan}" \
    PATH="${PATH}" \
    VBM_V8_SYSROOT="${VBM_V8_SYSROOT:-/opt/elan/toolchains/leanprover--lean4---v4.37.1}" \
    VBM_V9_PYTHON="${VBM_V9_PYTHON:-/app/inference/dev10/python}" \
    VBM_V8_PYTHON="${VBM_V8_PYTHON:-/app/inference/dev8/python}" \
    VBM_CHAT_DATA_DIR="${VBM_CHAT_DATA_DIR:-/data}" \
    VBM_CHAT_HOST="${VBM_CHAT_HOST:-0.0.0.0}" \
    VBM_CHAT_PORT="${VBM_CHAT_PORT:-8080}" \
    VBM_CHAT_BASE_MODS="${VBM_CHAT_BASE_MODS:-Init}" \
    VBM_CSLIB_OVERLAY_DIR="${VBM_CSLIB_OVERLAY_DIR:-}" \
    VBM_CHAT_LEAN_WORKERS="${VBM_CHAT_LEAN_WORKERS:-4}" \
    VBM_CHAT_LEAN_STARTUP_TIMEOUT_S="${VBM_CHAT_LEAN_STARTUP_TIMEOUT_S:-240}" \
    VBM_CHAT_LEAN_HEALTH_TTL_S="${VBM_CHAT_LEAN_HEALTH_TTL_S:-60}" \
    VBM_CHAT_RSS_LIMIT_GIB="${VBM_CHAT_RSS_LIMIT_GIB:-22}" \
    VBM_CHAT_RATE_LIMIT_RPM="${VBM_CHAT_RATE_LIMIT_RPM:-240}" \
    VBM_CHAT_STATS_TTL_S="${VBM_CHAT_STATS_TTL_S:-300}" \
    VBM_CHAT_SEARCH_CACHE_TTL_S="${VBM_CHAT_SEARCH_CACHE_TTL_S:-300}" \
    VBM_CHAT_TRUST_PROXY_HEADERS="${VBM_CHAT_TRUST_PROXY_HEADERS:-1}" \
    VBM_CHAT_USE_GLOBAL_CACHE="${VBM_CHAT_USE_GLOBAL_CACHE:-1}" \
    VBM_GIGALEAN_KEY="${VBM_GIGALEAN_KEY:-}" \
    GIGALEAN_API_KEY="${GIGALEAN_API_KEY:-}" \
    TURBO_LEAN_RECEIPT_SIGNING_KEY="${TURBO_LEAN_RECEIPT_SIGNING_KEY:-}" \
    GEMINI_API_KEY="${GEMINI_API_KEY:-}" \
    ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-}" \
    OPENAI_API_KEY="${OPENAI_API_KEY:-}" \
    "$0" "$@"
fi

MATHLIB_LEAN_DIR="/data/mathlib_root/demo/vbm-chat/lean"
IMAGE_VERIFIER="/app/demo/vbm-chat/lean/.lake/build/bin/vbm-chat-verifier"
IMAGE_TOOLCHAIN="$(tr -d '[:space:]' < /app/demo/vbm-chat/lean/lean-toolchain 2>/dev/null || true)"
VOL_TOOLCHAIN=""
if [[ -f "${MATHLIB_LEAN_DIR}/.toolchain" ]]; then
  VOL_TOOLCHAIN="$(tr -d '[:space:]' < "${MATHLIB_LEAN_DIR}/.toolchain" 2>/dev/null || true)"
fi
if [[ -f "${MATHLIB_LEAN_DIR}/.ready" && -f "${MATHLIB_LEAN_DIR}/.lean_path" && -n "${IMAGE_TOOLCHAIN}" && "${VOL_TOOLCHAIN}" == "${IMAGE_TOOLCHAIN}" ]]; then
  echo "[fly_entrypoint] Activating Mathlib 4 (${IMAGE_TOOLCHAIN}) from /data/mathlib_root"
  export VBM_CHAT_LEAN_DIR="${MATHLIB_LEAN_DIR}"
  if [[ -x "${IMAGE_VERIFIER}" ]]; then
    export VBM_CHAT_LEAN_BIN="${IMAGE_VERIFIER}"
  else
    export VBM_CHAT_LEAN_BIN="${MATHLIB_LEAN_DIR}/.lake/build/bin/vbm-chat-verifier"
  fi
  if [[ -z "${VBM_CHAT_BASE_MODS:-}" || "${VBM_CHAT_BASE_MODS}" == "Init" ]]; then
    export VBM_CHAT_BASE_MODS="Mathlib"
  fi
else
  if [[ -f "${MATHLIB_LEAN_DIR}/.ready" && "${VOL_TOOLCHAIN}" != "${IMAGE_TOOLCHAIN}" ]]; then
    echo "[fly_entrypoint] Mathlib volume toolchain mismatch (vol='${VOL_TOOLCHAIN:-unknown}', image='${IMAGE_TOOLCHAIN}'); falling back to Core until bootstrap_mathlib_volume.sh is re-run"
  else
    echo "[fly_entrypoint] Mathlib volume not ready; booting with VBM_CHAT_BASE_MODS=${VBM_CHAT_BASE_MODS:-Init}"
  fi
  export VBM_CHAT_BASE_MODS="${VBM_CHAT_BASE_MODS:-Init}"
fi

CSLIB_OVERLAY_DIR="/data/cslib_overlay"
if [[ -z "${VBM_CSLIB_OVERLAY_DIR:-}" && -f "${CSLIB_OVERLAY_DIR}/.ready" ]]; then
  CSLIB_TOOLCHAIN=""
  if [[ -f "${CSLIB_OVERLAY_DIR}/lean-toolchain" ]]; then
    CSLIB_TOOLCHAIN="$(tr -d '[:space:]' < "${CSLIB_OVERLAY_DIR}/lean-toolchain" 2>/dev/null || true)"
  fi
  if [[ -n "${IMAGE_TOOLCHAIN}" && "${CSLIB_TOOLCHAIN}" == "${IMAGE_TOOLCHAIN}" ]]; then
    echo "[fly_entrypoint] Activating CSLib .olean overlay (${IMAGE_TOOLCHAIN}) from ${CSLIB_OVERLAY_DIR}"
    export VBM_CSLIB_OVERLAY_DIR="${CSLIB_OVERLAY_DIR}"
  else
    echo "[fly_entrypoint] CSLib overlay toolchain mismatch (vol='${CSLIB_TOOLCHAIN:-unknown}', image='${IMAGE_TOOLCHAIN:-unknown}'); skipping overlay"
  fi
fi

cd /app/demo/vbm-chat
exec uvicorn backend.app:app \
  --host 0.0.0.0 \
  --port "${VBM_CHAT_PORT:-8080}" \
  --proxy-headers \
  --forwarded-allow-ips="*" \
  --timeout-keep-alive 30 \
  --backlog 2048
