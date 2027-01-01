#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -eq 0 ]]; then
  mkdir -p /data
  chown vbm:vbm /data
  exec runuser -u vbm -- /usr/bin/env \
    ELAN_HOME="/opt/elan" \
    PATH="/opt/elan/bin:${PATH}" \
    VBM_V8_SYSROOT="${VBM_V8_SYSROOT:-/opt/elan/toolchains/leanprover--lean4---v4.37.1}" \
    WITH_CSLIB="${WITH_CSLIB:-0}" \
    CSLIB_REPO_URL="${CSLIB_REPO_URL:-https://github.com/leanprover/cslib.git}" \
    CSLIB_REV="${CSLIB_REV:-96d264a41f1584f752bfc3f1542e13349eed8526}" \
    "$0" "$@"
fi

export ELAN_HOME="${ELAN_HOME:-/opt/elan}"
export PATH="/opt/elan/bin:${PATH}"
export HOME="/data/mathlib_home"
export XDG_CACHE_HOME="/data/mathlib_cache"
export TMPDIR="/data/mathlib_tmp"

ROOT="/data/mathlib_root"
DEV8_DST="${ROOT}/inference/dev8/lean"
CHAT_DST="${ROOT}/demo/vbm-chat/lean"

echo "[bootstrap_mathlib] Preparing directories on /data..."
rm -rf "${ROOT}" "${HOME}" "${XDG_CACHE_HOME}" "${TMPDIR}"
mkdir -p "${HOME}" "${XDG_CACHE_HOME}" "${TMPDIR}" "${ROOT}/inference/dev8" "${ROOT}/demo/vbm-chat"

cp -a /app/inference/dev8/lean "${DEV8_DST}"
cp -a /app/demo/vbm-chat/lean "${CHAT_DST}"
rm -rf "${DEV8_DST}/.lake" "${CHAT_DST}/.lake" "${CHAT_DST}/.lean_path"

cd "${CHAT_DST}"
cp lakefile.mathlib.toml lakefile.toml

echo "[bootstrap_mathlib] Running lake update..."
lake update

echo "[bootstrap_mathlib] Fetching Mathlib 4.37.1 prebuilt .olean cache..."
lake exe cache get

echo "[bootstrap_mathlib] Building vbm-chat-verifier..."
lake build vbm-chat-verifier
lake env printenv LEAN_PATH > .lean_path

echo "[bootstrap_mathlib] Cleaning download caches and .git metadata..."
rm -rf "${XDG_CACHE_HOME}" "${TMPDIR}" "${HOME}" "${CHAT_DST}/.lake/packages"/*/.git

sha256sum /app/demo/vbm-chat/lean/VbmChat/Verifier.lean | awk '{print $1}' > "${CHAT_DST}/.verifier_sha"
cat /app/demo/vbm-chat/lean/lean-toolchain > "${CHAT_DST}/.toolchain"
date -u +%Y-%m-%dT%H:%M:%SZ > "${CHAT_DST}/.ready"
echo "[bootstrap_mathlib] Done! Ready marker written to ${CHAT_DST}/.ready"

if [[ "${WITH_CSLIB:-0}" == "1" ]]; then
  CSLIB_DST="/data/cslib_overlay"
  IMAGE_TC="$(tr -d '[:space:]' < /app/demo/vbm-chat/lean/lean-toolchain)"
  CSLIB_PIN="${CSLIB_REV:-96d264a41f1584f752bfc3f1542e13349eed8526}"
  AVAIL_KB="$(df -Pk /data | awk 'NR==2 {print $4}')"
  if [[ -n "${AVAIL_KB}" && "${AVAIL_KB}" -lt 12582912 ]]; then
    echo "[bootstrap_mathlib] WARNING: /data has only $((AVAIL_KB / 1024)) MiB free (<12 GiB recommended for Mathlib + CSLib overlay); skipping CSLib overlay."
  else
    _cleanup_cslib() {
      cd /data 2>/dev/null || true
      rm -rf "${XDG_CACHE_HOME}" "${TMPDIR}" "${HOME}"
      if [[ -d "${CSLIB_DST}" && ! -f "${CSLIB_DST}/.ready" ]]; then
        rm -rf "${CSLIB_DST}"
      fi
    }
    trap _cleanup_cslib EXIT
    echo "[bootstrap_mathlib] WITH_CSLIB=1 — staging optional CSLib .olean overlay (${CSLIB_PIN}) at ${CSLIB_DST}..."
    cd /data
    rm -rf "${CSLIB_DST}"
    mkdir -p "${HOME}" "${XDG_CACHE_HOME}" "${TMPDIR}"
    git clone --depth 1 "${CSLIB_REPO_URL:-https://github.com/leanprover/cslib.git}" "${CSLIB_DST}"
    cd "${CSLIB_DST}"
    if [[ -n "${CSLIB_PIN}" ]]; then
      git fetch --depth 1 origin "${CSLIB_PIN}" && git checkout --detach "${CSLIB_PIN}"
    fi
    CSLIB_TC="$(tr -d '[:space:]' < "${CSLIB_DST}/lean-toolchain" 2>/dev/null || true)"
    if [[ "${CSLIB_TC}" != "${IMAGE_TC}" ]]; then
      echo "[bootstrap_mathlib] WARNING: CSLib lean-toolchain ('${CSLIB_TC:-unknown}') != image ('${IMAGE_TC}'); skipping .ready marker so Mathlib volume stays unaffected."
      cd /data
      rm -rf "${CSLIB_DST}"
    else
      lake exe cache get || true
      lake build Cslib
      rm -rf "${CSLIB_DST}/.git" "${CSLIB_DST}/.lake/packages"/*/.git
      date -u +%Y-%m-%dT%H:%M:%SZ > "${CSLIB_DST}/.ready"
      echo "[bootstrap_mathlib] CSLib overlay ready at ${CSLIB_DST}/.ready"
    fi
    cd /data
    trap - EXIT
    _cleanup_cslib
  fi
fi

df -h /data
