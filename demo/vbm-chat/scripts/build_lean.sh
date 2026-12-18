#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../lean"

if [[ $# == 1 && $1 == --mathlib ]]; then
    cp lakefile.mathlib.toml lakefile.toml
    lake update
    lake exe cache get
elif [[ $# != 0 ]]; then
    echo "usage: $0 [--mathlib]" >&2
    exit 2
fi

lake build vbm-chat-verifier
lake env printenv LEAN_PATH > .lean_path
