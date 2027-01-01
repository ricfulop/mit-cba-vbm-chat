"""CSLib preference resolution, inline lake-manifest serialization, and `.olean` overlay discovery.

Bridges VBM v10 (`vbm_v9` + `lean_v8`) with GigaLean's domain-aware CSLib retrieval
and pre-warmed CSLib `.olean` overlay pools:

- **Wire contract safety**: GigaLean's network MCP/REST endpoints never read server
  filesystem paths (`allow_filesystem=False`). `serialize_lake_manifest` validates and
  reads local `lake-manifest.json` files on the client side and transmits compact inline
  JSON (capped at 256 KiB), never a raw filesystem path.
- **Auto-detection with explicit override**: `resolve_prefer_cslib` honors explicit
  `True`/`False` overrides and otherwise activates on CS/verification domains, projects
  pinning `cslib` in `lake-manifest.json`, or proof context referencing `Cslib`.
- **Overlay discovery & `LEAN_PATH` assembly**: `discover_cslib_overlay` locates built
  CSLib + transitive Lake package `.olean` directories from a Lake workspace, standalone
  `cslib` checkout, direct `.olean` lib directory, or GigaLean pre-warmed pools root,
  verifying symlink integrity and Lean toolchain ABI compatibility.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from typing import Any

from .protocol import (
    DEFAULT_LEAN_TOOLCHAIN,
    normalize_lean_toolchain,
    resolve_sysroot,
    toolchain_from_sysroot,
)

CSLIB_REPO = "leanprover/cslib"
CSLIB_CORE_REPOS: frozenset[str] = frozenset({"leanprover/cslib"})
CSLIB_BOOST_DOMAINS: frozenset[str] = frozenset({"computer-science-verification"})
CSLIB_OVERLAY_ENV_VARS: tuple[str, ...] = (
    "VBM_CSLIB_OVERLAY_DIR",
    "VBM_CSLIB_POOL_DIR",
    "GIGALEAN_CSLIB_POOL_DIR",
)
MAX_INLINE_LAKE_MANIFEST_BYTES = 262_144
MAX_FILE_LAKE_MANIFEST_BYTES = 2 * 1024 * 1024

_CSLIB_SOURCE_HINT_RE = re.compile(r"(?:\bimport\s+Cslib(?:\.|\b)|\bCslib\.)", re.MULTILINE)
_CSLIB_URL_RE = re.compile(
    r"^(?:https?://|ssh://git@|git@)github\.com[:/]leanprover/cslib(?:\.git)?/?$",
    re.IGNORECASE,
)
_MATHLIB_URL_RE = re.compile(
    r"^(?:https?://|ssh://git@|git@)github\.com[:/]leanprover-community/mathlib4(?:\.git)?/?$",
    re.IGNORECASE,
)


def is_cslib_core_repo(repo: str | None) -> bool:
    """Return True when `repo` identifies canonical upstream `leanprover/cslib`."""
    return (repo or "").strip().lower() in CSLIB_CORE_REPOS


def parse_optional_bool(raw: Any) -> bool | None:
    """Parse an optional boolean (`None` / `""` / `"auto"` -> `None`)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        s = raw.strip().lower()
        if not s or s == "auto":
            return None
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"invalid optional boolean value: {raw!r} (expected true, false, or auto)")


def _read_manifest_file_bytes(path: Path, *, max_file_bytes: int = MAX_FILE_LAKE_MANIFEST_BYTES) -> bytes:
    target = path.expanduser()
    if target.is_dir():
        target = target / "lake-manifest.json"
    if not target.is_file():
        raise FileNotFoundError(f"lake-manifest.json not found at {target}")
    st = target.stat()
    if st.st_size > max_file_bytes:
        raise ValueError(
            f"lake-manifest.json at {target} is {st.st_size} bytes, exceeding limit {max_file_bytes}"
        )
    with target.open("rb") as fh:
        raw_bytes = fh.read(max_file_bytes + 1)
    if len(raw_bytes) > max_file_bytes:
        raise ValueError(
            f"lake-manifest.json at {target} exceeds maximum readable size {max_file_bytes}"
        )
    return raw_bytes


def load_lake_manifest_dict(
    lake_manifest: str | Path | Mapping[str, Any] | None,
    *,
    strict: bool = False,
) -> dict[str, Any] | None:
    """Load a `lake-manifest.json` from a mapping, inline JSON string, or local file/dir path."""
    if lake_manifest is None:
        return None
    try:
        if isinstance(lake_manifest, Mapping):
            return dict(lake_manifest)
        if isinstance(lake_manifest, Path):
            raw_bytes = _read_manifest_file_bytes(lake_manifest)
            doc = json.loads(raw_bytes.decode("utf-8"))
        elif isinstance(lake_manifest, str):
            raw_str = lake_manifest.strip()
            if not raw_str:
                return None
            if raw_str.startswith(("{", "[")):
                if len(raw_str.encode("utf-8")) > MAX_FILE_LAKE_MANIFEST_BYTES:
                    raise ValueError(
                        f"inline lake_manifest exceeds maximum parse size {MAX_FILE_LAKE_MANIFEST_BYTES}"
                    )
                doc = json.loads(raw_str)
            else:
                raw_bytes = _read_manifest_file_bytes(Path(raw_str))
                doc = json.loads(raw_bytes.decode("utf-8"))
        else:
            raise TypeError(
                f"lake_manifest must be str, Path, mapping, or None; got {type(lake_manifest).__name__}"
            )
        if not isinstance(doc, dict):
            raise ValueError("lake_manifest JSON root must be a JSON object")
        return doc
    except Exception:
        if strict:
            raise
        return None


def serialize_lake_manifest(
    lake_manifest: str | Path | Mapping[str, Any] | None,
    *,
    max_bytes: int = MAX_INLINE_LAKE_MANIFEST_BYTES,
) -> str | None:
    """Validate and compact-serialize a project `lake-manifest.json` for wire transmission.

    Reads local filesystem paths on the client side and returns a compact inline JSON
    object string (`<= max_bytes` UTF-8 bytes) so network RPCs never send raw server paths.
    """
    doc = load_lake_manifest_dict(lake_manifest, strict=True)
    if doc is None:
        return None
    compact = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    size = len(compact.encode("utf-8"))
    if size > max_bytes:
        raise ValueError(
            f"serialized lake_manifest is {size} bytes, exceeding wire limit {max_bytes}"
        )
    return compact


def _iter_manifest_packages(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_pkgs = doc.get("packages")
    if not isinstance(raw_pkgs, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_pkgs:
        if not isinstance(item, Mapping):
            continue
        inner = (
            item.get("git")
            if isinstance(item.get("git"), Mapping)
            else (item.get("path") if isinstance(item.get("path"), Mapping) else item)
        )
        if not isinstance(inner, Mapping):
            continue
        merged = dict(inner)
        if not merged.get("name") and item.get("name"):
            merged["name"] = item["name"]
        out.append(merged)
    return out


def _is_cslib_pkg_entry(pkg: Mapping[str, Any]) -> bool:
    name = str(pkg.get("name") or "").strip().strip("«»").lower()
    url = str(pkg.get("url") or "").strip()
    return name == "cslib" or bool(url and _CSLIB_URL_RE.match(url))


def manifest_requires_cslib(
    lake_manifest: str | Path | Mapping[str, Any] | None,
) -> bool:
    """Return True if the given `lake-manifest.json` pins `leanprover/cslib`."""
    doc = load_lake_manifest_dict(lake_manifest, strict=False)
    if doc is None:
        return False
    return any(_is_cslib_pkg_entry(pkg) for pkg in _iter_manifest_packages(doc))


def manifest_cslib_rev(
    lake_manifest: str | Path | Mapping[str, Any] | None,
) -> str | None:
    """Return the pinned `cslib` git revision from `lake-manifest.json`, if present."""
    doc = load_lake_manifest_dict(lake_manifest, strict=False)
    if doc is None:
        return None
    for pkg in _iter_manifest_packages(doc):
        if _is_cslib_pkg_entry(pkg):
            rev = str(pkg.get("rev") or pkg.get("inputRev") or "").strip()
            return rev or None
    return None


def manifest_mathlib_rev(
    lake_manifest: str | Path | Mapping[str, Any] | None,
) -> str | None:
    """Return the pinned `mathlib` git revision from `lake-manifest.json`, if present."""
    doc = load_lake_manifest_dict(lake_manifest, strict=False)
    if doc is None:
        return None
    for pkg in _iter_manifest_packages(doc):
        name = str(pkg.get("name") or "").strip().strip("«»").lower()
        url = str(pkg.get("url") or "").strip()
        if name == "mathlib" or bool(url and _MATHLIB_URL_RE.match(url)):
            rev = str(pkg.get("rev") or pkg.get("inputRev") or "").strip()
            return rev or None
    return None


def module_hints_cslib(module_name: str | None) -> bool:
    """Return True if a Lean module name or comma-separated module list references `Cslib`."""
    raw = (module_name or "").strip()
    if not raw:
        return False
    for part in raw.split(","):
        mod = part.strip()
        if mod == "Cslib" or mod.startswith("Cslib."):
            return True
    return False


def source_hints_cslib(*texts: str | None) -> bool:
    """Return True if any Lean source snippet, statement, or diagnostic mentions `Cslib`."""
    for blob in texts:
        if blob and _CSLIB_SOURCE_HINT_RE.search(blob):
            return True
    return False


def resolve_prefer_cslib(
    prefer_cslib: bool | None = None,
    *,
    domain: str | None = None,
    lake_manifest: str | Path | Mapping[str, Any] | None = None,
    goal_statement: str = "",
    diagnostic: str = "",
    failed_code: str = "",
    base_import: str = "",
) -> bool:
    """Resolve whether CSLib should be boosted into the foundation core stack.

    Explicit `True`/`False` in `prefer_cslib` always wins. When `prefer_cslib is None`,
    auto-detects from `domain`, `lake_manifest`, `base_import`, or `Cslib` source hints.
    """
    if prefer_cslib is not None:
        return bool(prefer_cslib)
    if (domain or "").strip().lower() in CSLIB_BOOST_DOMAINS:
        return True
    if manifest_requires_cslib(lake_manifest):
        return True
    if module_hints_cslib(base_import):
        return True
    if source_hints_cslib(goal_statement, diagnostic, failed_code):
        return True
    return False


def resolve_cslib_overlay_dir(explicit: str | Path | None = None) -> Path | None:
    """Resolve an explicit or environment-configured CSLib overlay/pool directory."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    for var in CSLIB_OVERLAY_ENV_VARS:
        val = (os.environ.get(var) or "").strip()
        if val:
            return Path(val).expanduser().resolve()
    return None


def _dir_has_module_olean(lib_dir: Path, root_mod: str) -> bool:
    if (lib_dir / f"{root_mod}.olean").is_file():
        return True
    sub = lib_dir / root_mod
    if sub.is_dir():
        for _root, _dirs, files in os.walk(sub):
            if any(fn.endswith(".olean") for fn in files):
                return True
    return False


def _is_dangling_symlink(path: Path) -> bool:
    return path.is_symlink() and not path.exists()


def _overlay_links_intact(packages_dir: Path) -> bool:
    """Return False if any package or build-lib symlink inside `.lake/packages` is dangling."""
    if _is_dangling_symlink(packages_dir):
        return False
    if not packages_dir.exists():
        return True
    if not packages_dir.is_dir():
        return False
    try:
        for entry in packages_dir.iterdir():
            if _is_dangling_symlink(entry):
                return False
            if entry.is_dir():
                for child in entry.iterdir():
                    if _is_dangling_symlink(child):
                        return False
                for sub in (
                    entry / ".lake",
                    entry / ".lake" / "build",
                    entry / ".lake" / "build" / "lib",
                    entry / ".lake" / "build" / "lib" / "lean",
                ):
                    if _is_dangling_symlink(sub):
                        return False
    except OSError:
        return False
    return True


def _resolve_packages_dir(root: Path, manifest_doc: Mapping[str, Any] | None) -> tuple[Path, Path]:
    rel = ".lake/packages"
    if manifest_doc and isinstance(manifest_doc.get("packagesDir"), str):
        cand_rel = manifest_doc["packagesDir"].strip()
        if cand_rel:
            rel = cand_rel
    raw_p = root / rel
    resolved_p = raw_p.resolve()
    if not resolved_p.is_relative_to(root):
        raise ValueError(f"lake-manifest packagesDir escapes overlay root: {rel!r}")
    return raw_p, resolved_p


@dataclass(frozen=True)
class CslibOverlay:
    """Validated CSLib + transitive Lake package `.olean` overlay for Lean 4 verification."""

    root: Path
    lean_paths: tuple[Path, ...]
    cslib_lib_dir: Path | None
    has_cslib_olean: bool
    has_mathlib_olean: bool
    packages_dir: Path | None = None
    lake_manifest_path: Path | None = None
    lean_toolchain: str | None = None
    cslib_rev: str | None = None
    mathlib_rev: str | None = None
    packages: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "lean_paths": [str(p) for p in self.lean_paths],
            "cslib_lib_dir": str(self.cslib_lib_dir) if self.cslib_lib_dir else None,
            "has_cslib_olean": self.has_cslib_olean,
            "has_mathlib_olean": self.has_mathlib_olean,
            "packages_dir": str(self.packages_dir) if self.packages_dir else None,
            "lake_manifest_path": str(self.lake_manifest_path) if self.lake_manifest_path else None,
            "lean_toolchain": self.lean_toolchain,
            "cslib_rev": self.cslib_rev,
            "mathlib_rev": self.mathlib_rev,
            "packages": list(self.packages),
        }


def _inspect_overlay_candidate(root: Path) -> CslibOverlay | None:
    root = root.resolve()
    if not root.is_dir():
        return None

    manifest_path = root / "lake-manifest.json"
    manifest_doc = load_lake_manifest_dict(manifest_path, strict=False) if manifest_path.is_file() else None
    tc_file = root / "lean-toolchain"
    lean_tc = (
        normalize_lean_toolchain(tc_file.read_text(encoding="utf-8").strip())
        if tc_file.is_file()
        else None
    )

    # Case 1: Direct `.olean` lib dir (contains `Cslib.olean` or `Cslib/*.olean`)
    if _dir_has_module_olean(root, "Cslib"):
        return CslibOverlay(
            root=root,
            lean_paths=(root,),
            cslib_lib_dir=root,
            has_cslib_olean=True,
            has_mathlib_olean=_dir_has_module_olean(root, "Mathlib"),
            packages_dir=None,
            lake_manifest_path=manifest_path if manifest_doc is not None else None,
            lean_toolchain=lean_tc,
            cslib_rev=manifest_cslib_rev(manifest_doc) if manifest_doc else None,
            mathlib_rev=manifest_mathlib_rev(manifest_doc) if manifest_doc else None,
            packages=("cslib",),
        )

    # Case 2: Lake workspace or GigaLean pre-warmed CSLib pool
    for top_link in (
        root / ".lake",
        root / ".lake" / "build",
        root / ".lake" / "build" / "lib",
        root / ".lake" / "build" / "lib" / "lean",
    ):
        if _is_dangling_symlink(top_link):
            raise FileNotFoundError(
                f"CSLib overlay at {root} has dangling symlink at {top_link}"
            )

    raw_packages_dir, packages_dir = _resolve_packages_dir(root, manifest_doc)
    root_build_lib = root / ".lake" / "build" / "lib" / "lean"
    has_lake_layout = (
        root_build_lib.is_dir()
        or packages_dir.is_dir()
        or raw_packages_dir.is_symlink()
    )
    if not has_lake_layout:
        return None

    if raw_packages_dir.exists() or raw_packages_dir.is_symlink():
        if not _overlay_links_intact(raw_packages_dir):
            raise FileNotFoundError(
                f"CSLib overlay at {root} has dangling symlink(s) under {raw_packages_dir}"
            )

    ordered_paths: list[Path] = []
    seen: set[Path] = set()
    pkg_names: list[str] = []

    def _add(p: Path, pkg_name: str | None = None) -> None:
        if not p.is_dir():
            return
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            ordered_paths.append(rp)
            if pkg_name:
                pkg_names.append(pkg_name)

    if root_build_lib.is_dir():
        _add(root_build_lib)

    if packages_dir.is_dir():
        pkg_entries = [e for e in packages_dir.iterdir() if e.is_dir()]

        def _pkg_rank(entry: Path) -> tuple[int, str]:
            low = entry.name.lower()
            if low == "cslib":
                return (0, low)
            if low == "mathlib":
                return (1, low)
            return (2, low)

        for entry in sorted(pkg_entries, key=_pkg_rank):
            lib_dir = entry / ".lake" / "build" / "lib" / "lean"
            if lib_dir.is_dir():
                _add(lib_dir, entry.name)

    cslib_lib: Path | None = None
    has_mathlib = False
    for p in ordered_paths:
        if cslib_lib is None and _dir_has_module_olean(p, "Cslib"):
            cslib_lib = p
        if not has_mathlib and _dir_has_module_olean(p, "Mathlib"):
            has_mathlib = True

    if not ordered_paths:
        return None

    return CslibOverlay(
        root=root,
        lean_paths=tuple(ordered_paths),
        cslib_lib_dir=cslib_lib,
        has_cslib_olean=cslib_lib is not None,
        has_mathlib_olean=has_mathlib,
        packages_dir=packages_dir if packages_dir.is_dir() else None,
        lake_manifest_path=manifest_path if manifest_doc is not None else None,
        lean_toolchain=lean_tc,
        cslib_rev=manifest_cslib_rev(manifest_doc) if manifest_doc else None,
        mathlib_rev=manifest_mathlib_rev(manifest_doc) if manifest_doc else None,
        packages=tuple(pkg_names),
    )


def discover_cslib_overlay(
    overlay_dir: str | Path | None = None,
    *,
    lean_toolchain: str | None = DEFAULT_LEAN_TOOLCHAIN,
    cslib_rev: str | None = None,
    require_toolchain_match: bool = True,
    require_cslib_olean: bool = True,
) -> CslibOverlay:
    """Discover and validate a CSLib `.olean` overlay directory.

    Supports:
    - A Lake project workspace consuming CSLib (e.g. `cslib_demos/` or a GigaLean
      pre-warmed CSLib pool with `.lake/packages/cslib/.lake/build/lib/lean`),
    - A built standalone `leanprover/cslib` checkout (`.lake/build/lib/lean/Cslib*.olean`),
    - A direct `.olean` library directory containing `Cslib.olean` or `Cslib/`,
    - A GigaLean pools root directory containing `<toolchain>__cslib_<rev>__<hash>/` subdirs.
    """
    root = resolve_cslib_overlay_dir(overlay_dir)
    if root is None:
        raise FileNotFoundError(
            "no CSLib overlay directory provided (pass cslib_overlay_dir or set "
            f"{' / '.join(CSLIB_OVERLAY_ENV_VARS)})"
        )
    if not root.is_dir():
        raise FileNotFoundError(f"CSLib overlay directory does not exist: {root}")

    expected_tc = normalize_lean_toolchain(lean_toolchain) if lean_toolchain else None
    wanted_rev = (cslib_rev or "").strip().lower() or None

    direct = _inspect_overlay_candidate(root)
    chosen: CslibOverlay | None = None
    if direct is not None and (direct.has_cslib_olean or not require_cslib_olean):
        chosen = direct
    else:
        # Case 3: Pools root directory containing one or more `<tc>__cslib_<rev>__<hash>` pools
        candidates: list[tuple[int, float, str, CslibOverlay]] = []
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name.startswith(".tmp_"):
                continue
            if "__cslib_" not in child.name and not (child / ".lake").is_dir():
                continue
            try:
                cand = _inspect_overlay_candidate(child)
            except FileNotFoundError:
                continue
            if cand is None or (require_cslib_olean and not cand.has_cslib_olean):
                continue
            if expected_tc and require_toolchain_match:
                if not cand.lean_toolchain or cand.lean_toolchain.lower() != expected_tc.lower():
                    continue
            rev_score = 0
            if wanted_rev:
                if cand.cslib_rev and cand.cslib_rev.lower().startswith(wanted_rev):
                    rev_score = 2
                elif cand.cslib_rev is None and f"__cslib_{wanted_rev[:12]}" in child.name.lower():
                    rev_score = 1
                else:
                    continue
            try:
                mtime = child.stat().st_mtime
            except OSError:
                mtime = 0.0
            candidates.append((rev_score, mtime, child.name, cand))
        if candidates:
            candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))
            chosen = candidates[0][3]

    if chosen is None:
        if direct is not None and require_cslib_olean and not direct.has_cslib_olean:
            raise FileNotFoundError(
                f"CSLib overlay at {root} contains no compiled Cslib .olean artifacts"
            )
        raise FileNotFoundError(
            f"no valid CSLib .olean overlay found at {root}"
            + (f" matching cslib_rev={wanted_rev}" if wanted_rev else "")
        )

    if expected_tc and require_toolchain_match:
        if not chosen.lean_toolchain or chosen.lean_toolchain.lower() != expected_tc.lower():
            raise ValueError(
                f"CSLib overlay toolchain mismatch: overlay {chosen.root} is pinned to "
                f"{chosen.lean_toolchain!r}, expected {expected_tc!r}"
            )

    if wanted_rev:
        rev_matches = (
            bool(chosen.cslib_rev and chosen.cslib_rev.lower().startswith(wanted_rev))
            or (
                chosen.cslib_rev is None
                and f"__cslib_{wanted_rev[:12]}" in chosen.root.name.lower()
            )
        )
        if not rev_matches:
            raise ValueError(
                f"CSLib overlay revision mismatch: overlay {chosen.root} is pinned to "
                f"{chosen.cslib_rev!r}, expected prefix {wanted_rev!r}"
            )

    return chosen


def build_lean_paths_with_cslib(
    base_lean_paths: Sequence[str | Path],
    overlay: CslibOverlay | str | Path | None,
    *,
    sysroot: str | Path | None = None,
    include_sysroot: bool = False,
    lean_toolchain: str | None = None,
    require_toolchain_match: bool = True,
) -> tuple[Path, ...]:
    """Merge caller `lean_paths` with a CSLib overlay while keeping local paths first and sysroot last."""
    resolved_sysroot = resolve_sysroot(sysroot)
    sysroot_lib = (resolved_sysroot / "lib" / "lean").resolve()
    eff_toolchain = (
        lean_toolchain
        if lean_toolchain is not None
        else toolchain_from_sysroot(resolved_sysroot)
    )

    eff_overlay: CslibOverlay | None
    if overlay is None:
        eff_overlay = None
    elif isinstance(overlay, CslibOverlay):
        eff_overlay = overlay
    else:
        eff_overlay = discover_cslib_overlay(
            overlay,
            lean_toolchain=eff_toolchain,
            require_toolchain_match=require_toolchain_match,
        )

    head: list[Path] = []
    saw_sysroot_lib = False
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            head.append(p)

    for raw_p in base_lean_paths:
        p = Path(raw_p)
        if p.resolve() == sysroot_lib:
            saw_sysroot_lib = True
            continue
        _add(p)

    if eff_overlay is not None:
        for ov_p in eff_overlay.lean_paths:
            if ov_p.resolve() == sysroot_lib:
                saw_sysroot_lib = True
                continue
            _add(ov_p)

    if include_sysroot or saw_sysroot_lib:
        if sysroot_lib not in seen:
            head.append(resolved_sysroot / "lib" / "lean")

    return tuple(head)
