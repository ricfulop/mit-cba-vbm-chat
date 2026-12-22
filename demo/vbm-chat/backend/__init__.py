"""VBM v10 (vbm_v9 soundness + P0-P3 proving stack) + GigaLean split-screen math and physics chat backend."""

from __future__ import annotations

import os
from pathlib import Path
import sys

DEMO_ROOT = Path(__file__).resolve().parent.parent


def ensure_vbm_v9_on_path() -> Path | None:
    """Add `inference/dev10/python` to sys.path so `import vbm_v9` works standalone."""
    candidates: list[Path] = []
    env_dir = os.environ.get("VBM_V9_PYTHON")
    if env_dir:
        candidates.append(Path(env_dir).expanduser().resolve())
    candidates.extend(
        [
            DEMO_ROOT.parent.parent / "inference" / "dev10" / "python",
            DEMO_ROOT / "vendor" / "vbm_v9_python",
        ]
    )
    for cand in candidates:
        if (cand / "vbm_v9" / "__init__.py").is_file():
            s = str(cand)
            if s not in sys.path:
                sys.path.insert(0, s)
            return cand
    return None


def ensure_vbm_v8_on_path() -> Path | None:
    """Add `inference/dev8/python` to sys.path for backward-compatible legacy imports."""
    candidates: list[Path] = []
    env_dir = os.environ.get("VBM_V8_PYTHON")
    if env_dir:
        candidates.append(Path(env_dir).expanduser().resolve())
    candidates.extend(
        [
            DEMO_ROOT.parent.parent / "inference" / "dev8" / "python",
            DEMO_ROOT / "vendor" / "vbm_v8_python",
        ]
    )
    for cand in candidates:
        if (cand / "vbm_v8" / "__init__.py").is_file():
            s = str(cand)
            if s not in sys.path:
                sys.path.append(s)
            return cand
    return None


ensure_vbm_v9_on_path()
ensure_vbm_v8_on_path()
