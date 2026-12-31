"""Local-first authoritative proof state, version-controlled repo export & offline recheck.

Implements the VBM operational architecture for moving toolchains and hosted registries:
- **Hosted block registries** (e.g. GigaLean Layer 3) are treated strictly as a
  *convenience cache* (``T5_HOSTED_CONVENIENCE`` — untrusted until locally kernel-checked).
- **Authoritative proof state** lives in a local HMAC-sealed ``IncrementalVbmStore`` or a
  version-controlled local Lean 4 repository (``lean-toolchain``, ``lakefile.toml``,
  ``turbo-lean.toml``, ``Blocks/*.lean``, ``vbm_manifest.json``, ``recheck_local.sh``).
- **Toolchain changes** (e.g., Lean 4.36.0 → 4.37.1) are explicit upstream changes:
  mismatched blocks are flagged/rejected on import and must be rechecked locally.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

from .protocol import (
    DEFAULT_LEAN_TOOLCHAIN,
    LEAN_COMMIT,
    file_sha256,
    normalize_lean_toolchain,
)
from .store import IncrementalVbmStore, StoredBlock
from .turbo_lean import TurboLeanGate, _build_env

HOSTED_REGISTRY_POLICY: dict[str, Any] = {
    "hosted_registry_role": "convenience_cache",
    "trust_tier": "T5_HOSTED_CONVENIENCE",
    "authoritative": False,
    "requires_local_kernel_recheck": True,
    "guidance": (
        "Keep authoritative proof state in a local VBM store or version-controlled Git "
        "repository pinned to lean-toolchain, and recheck final proofs locally."
    ),
}

_STRICT_TOML = (
    "[axioms]\n"
    'allow = ["propext", "Classical.choice", "Quot.sound"]\n\n'
    "[unsafe]\n"
    "allow = []\n"
)


@dataclass(frozen=True)
class LocalRepoExport:
    out_dir: str
    lean_toolchain: str
    lean_commit: str
    scope_sha256: str
    block_count: int
    manifest_path: str
    manifest_sha256: str
    files_written: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HostedImportPlan:
    trust_tier: str
    requires_local_kernel_recheck: bool
    expected_toolchain: str
    bundle_toolchain: str
    toolchain_match: bool
    checksums_valid: bool
    accepted_for_local_recheck: list[dict[str, Any]] = field(default_factory=list)
    rejected_blocks: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LocalRecheckReport:
    ok: bool
    verified_locally: bool
    manifest_intact: bool
    toolchain_matches_manifest: bool
    lean_toolchain: str
    engine: str  # "turbo-lean" | "lake" | "manifest_only" | "error"
    checked_files: list[str] = field(default_factory=list)
    tampered_files: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    receipt: dict[str, Any] | None = None
    error: str | None = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_module_slug(name: str, fallback: str) -> str:
    raw = name.removeprefix("Stored.")
    slug = re.sub(r"[^A-Za-z0-9_]", "_", raw).strip("_") or fallback
    if not slug[0].isalpha():
        slug = f"B_{slug}"
    return slug[:64]


def _topo_sort_blocks(blocks: Sequence[StoredBlock]) -> list[StoredBlock]:
    by_id = {b.block_id: b for b in blocks}
    indeg = {b.block_id: 0 for b in blocks}
    children: dict[str, list[str]] = {b.block_id: [] for b in blocks}
    for b in blocks:
        for pid in b.direct_dep_ids:
            if pid in by_id:
                children[pid].append(b.block_id)
                indeg[b.block_id] += 1
    ready = sorted(
        (b for b in blocks if indeg[b.block_id] == 0),
        key=lambda b: (b.family_id, b.slot, b.const_name, b.block_id),
    )
    out: list[StoredBlock] = []
    seen: set[str] = set()
    while ready:
        cur = ready.pop(0)
        if cur.block_id in seen:
            continue
        seen.add(cur.block_id)
        out.append(cur)
        for cid in children.get(cur.block_id, ()):
            indeg[cid] -= 1
            if indeg[cid] == 0:
                ready.append(by_id[cid])
                ready.sort(key=lambda b: (b.family_id, b.slot, b.const_name, b.block_id))
    for b in sorted(blocks, key=lambda x: (x.family_id, x.slot, x.const_name, x.block_id)):
        if b.block_id not in seen:
            out.append(b)
    return out


def _render_block_lean_source(blk: StoredBlock, *, lean_toolchain: str) -> str:
    lean_code = str(blk.recipe.get("lean_code") or "").strip()
    if not lean_code:
        # Construct declaration from statement + tactic script when recipe holds script form
        script = str(blk.recipe.get("script") or "").strip()
        stmt = (blk.statement or "").strip()
        if script:
            lean_code = f"theorem {blk.const_name} : {stmt} := by\n  {script}"
        else:
            lean_code = f"-- Statement-only export (original proof recipe did not store lean_code)\n-- {blk.const_name} : {stmt}"
    header = (
        f"-- Authoritative local VBM block export\n"
        f"-- block_id: {blk.block_id}\n"
        f"-- const_name: {blk.const_name}\n"
        f"-- lean_toolchain: {lean_toolchain}\n"
        f"-- lean_commit: {blk.lean_commit}\n"
        f"-- olean_sha256: {blk.olean_sha256}\n\n"
    )
    return header + lean_code.rstrip() + "\n"


def export_authoritative_repo(
    store: IncrementalVbmStore,
    out_dir: str | Path,
    *,
    family_id: str | None = None,
    lean_toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
    verify_receipts: bool = True,
) -> LocalRepoExport:
    """Export active HMAC-verified VBM blocks into a version-controlled local Lean 4 repository."""
    if verify_receipts:
        store.verify_all_receipts(verify_olean_on_disk=False)

    root = Path(out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    blocks_dir = root / "Blocks"
    blocks_dir.mkdir(parents=True, exist_ok=True)

    norm_tc = normalize_lean_toolchain(lean_toolchain)
    active_blocks = _topo_sort_blocks(store.list_active(family_id=family_id))
    scope_sha = store.scope_sha256(family_id=family_id)

    written: list[str] = []
    file_sha256s: dict[str, str] = {}
    manifest_blocks: list[dict[str, Any]] = []
    imports_root: list[str] = []

    used_slugs: set[str] = set()
    for idx, blk in enumerate(active_blocks, 1):
        base_slug = _safe_module_slug(blk.const_name, f"Block_{idx}")
        slug = base_slug
        n = 1
        while slug in used_slugs:
            n += 1
            slug = f"{base_slug}_{n}"
        used_slugs.add(slug)

        rel = f"Blocks/{slug}.lean"
        body = _render_block_lean_source(blk, lean_toolchain=norm_tc)
        fpath = root / rel
        fpath.write_text(body, encoding="utf-8")
        fsha = file_sha256(fpath)
        file_sha256s[rel] = fsha
        written.append(rel)
        imports_root.append(f"import Blocks.{slug}")

        manifest_blocks.append(
            {
                "block_id": blk.block_id,
                "const_name": blk.const_name,
                "mod_name": blk.mod_name,
                "family_id": blk.family_id,
                "slot": blk.slot,
                "module_file": rel,
                "file_sha256": fsha,
                "statement": blk.statement,
                "statement_sha256": blk.statement_sha256,
                "olean_sha256": blk.olean_sha256,
                "direct_dep_ids": list(blk.direct_dep_ids),
                "axioms": list(blk.axioms),
                "lean_commit": blk.lean_commit,
                "lean_toolchain": normalize_lean_toolchain(
                    str(blk.recipe.get("lean_toolchain") or norm_tc)
                ),
                "status": blk.status,
            }
        )

    # Write root Blocks.lean importing all exported block modules
    blocks_root_body = (
        "\n".join(imports_root) + "\n"
        if imports_root
        else "-- No active VBM blocks exported.\n"
    )
    (root / "Blocks.lean").write_text(blocks_root_body, encoding="utf-8")
    file_sha256s["Blocks.lean"] = file_sha256(root / "Blocks.lean")
    written.append("Blocks.lean")

    (root / "lean-toolchain").write_text(f"{norm_tc}\n", encoding="utf-8")
    file_sha256s["lean-toolchain"] = file_sha256(root / "lean-toolchain")
    written.append("lean-toolchain")

    (root / "lakefile.toml").write_text(
        'name = "vbm_local_authority"\n'
        'defaultTargets = ["Blocks"]\n\n'
        "[[lean_lib]]\n"
        'name = "Blocks"\n',
        encoding="utf-8",
    )
    file_sha256s["lakefile.toml"] = file_sha256(root / "lakefile.toml")
    written.append("lakefile.toml")

    (root / "turbo-lean.toml").write_text(_STRICT_TOML, encoding="utf-8")
    file_sha256s["turbo-lean.toml"] = file_sha256(root / "turbo-lean.toml")
    written.append("turbo-lean.toml")

    recheck_script = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'echo "Rechecking authoritative local VBM repository against $(cat lean-toolchain)..."\n'
        "if command -v turbo-lean >/dev/null 2>&1; then\n"
        "  turbo-lean --no-telemetry ci-verify --mode trusted --project-dir .\n"
        "else\n"
        "  lake build\n"
        "fi\n"
    )
    recheck_path = root / "recheck_local.sh"
    recheck_path.write_text(recheck_script, encoding="utf-8")
    try:
        os.chmod(recheck_path, 0o755)
    except OSError:
        pass
    file_sha256s["recheck_local.sh"] = file_sha256(recheck_path)
    written.append("recheck_local.sh")

    manifest = {
        "format_version": "vbm-local-authority-v1",
        "exported_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lean_toolchain": norm_tc,
        "lean_commit": store.lean_commit,
        "scope_sha256": scope_sha,
        "block_count": len(manifest_blocks),
        "authority_policy": HOSTED_REGISTRY_POLICY,
        "blocks": manifest_blocks,
        "file_sha256s": file_sha256s,
    }
    manifest_path = root / "vbm_manifest.json"
    manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    manifest_path.write_text(manifest_text, encoding="utf-8")
    written.append("vbm_manifest.json")

    return LocalRepoExport(
        out_dir=str(root),
        lean_toolchain=norm_tc,
        lean_commit=store.lean_commit,
        scope_sha256=scope_sha,
        block_count=len(manifest_blocks),
        manifest_path=str(manifest_path),
        manifest_sha256=hashlib.sha256(manifest_text.encode("utf-8")).hexdigest(),
        files_written=tuple(sorted(written)),
    )


def import_hosted_bundle_as_untrusted(
    bundle: Mapping[str, Any],
    *,
    expected_toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
    require_toolchain_match: bool = True,
) -> HostedImportPlan:
    """Validate a hosted GigaLean VBM export bundle as untrusted T5 convenience candidates.

    Never auto-trusts hosted receipts: checks file SHA-256 integrity, flags any block
    whose pinned ``lean_toolchain`` differs from ``expected_toolchain`` (treating a
    toolchain move as an upstream change), and emits an ordered local kernel recheck plan.
    """
    exp_tc = normalize_lean_toolchain(expected_toolchain)
    manifest = bundle.get("manifest") if isinstance(bundle.get("manifest"), Mapping) else bundle
    files = bundle.get("files") if isinstance(bundle.get("files"), Mapping) else {}
    bundle_tc = normalize_lean_toolchain(str(manifest.get("lean_toolchain") or ""))
    file_shas = manifest.get("file_sha256s") if isinstance(manifest.get("file_sha256s"), Mapping) else {}

    warnings: list[str] = [
        "Hosted registry blocks are imported at trust tier T5_HOSTED_CONVENIENCE and must be "
        "locally kernel-verified before admission to an authoritative local store."
    ]
    checksums_valid = True
    for rel, expected_sha in file_shas.items():
        if rel in files:
            actual_sha = hashlib.sha256(str(files[rel]).encode("utf-8")).hexdigest()
            if actual_sha != str(expected_sha):
                checksums_valid = False
                warnings.append(f"Checksum mismatch for hosted bundle file `{rel}`.")

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    raw_blocks = manifest.get("blocks") if isinstance(manifest.get("blocks"), Sequence) else []
    for blk in raw_blocks:
        if not isinstance(blk, Mapping):
            continue
        bid = str(blk.get("block_id") or "")
        status = str(blk.get("status") or "ACTIVE").upper()
        blk_tc = normalize_lean_toolchain(str(blk.get("lean_toolchain") or bundle_tc))
        mod_file = str(blk.get("module_file") or "")
        expected_fsha = str(blk.get("file_sha256") or "")

        reasons: list[str] = []
        if status not in ("ACTIVE",):
            reasons.append(f"block status is {status}, not ACTIVE")
        if require_toolchain_match and blk_tc.lower() != exp_tc.lower():
            reasons.append(
                f"toolchain mismatch (block pinned to {blk_tc}, local expected {exp_tc}; "
                "toolchain change is an upstream change)"
            )
        if mod_file and mod_file in files and expected_fsha:
            actual_fsha = hashlib.sha256(str(files[mod_file]).encode("utf-8")).hexdigest()
            if actual_fsha != expected_fsha:
                checksums_valid = False
                reasons.append(f"file SHA-256 mismatch on {mod_file}")

        if reasons:
            rejected.append(
                {
                    "block_id": bid,
                    "lean_toolchain": blk_tc,
                    "reasons": reasons,
                }
            )
        else:
            accepted.append(
                {
                    "block_id": bid,
                    "module_file": mod_file,
                    "lean_toolchain": blk_tc,
                    "trust_tier": "T5_HOSTED_CONVENIENCE",
                    "requires_local_kernel_recheck": True,
                    "statement_hash": blk.get("statement_hash"),
                }
            )

    tc_match = bundle_tc.lower() == exp_tc.lower() and not any(
        any("toolchain mismatch" in r for r in rej["reasons"]) for rej in rejected
    )
    return HostedImportPlan(
        trust_tier="T5_HOSTED_CONVENIENCE",
        requires_local_kernel_recheck=True,
        expected_toolchain=exp_tc,
        bundle_toolchain=bundle_tc,
        toolchain_match=tc_match,
        checksums_valid=checksums_valid,
        accepted_for_local_recheck=accepted,
        rejected_blocks=rejected,
        warnings=warnings,
    )


def recheck_local_repo(
    repo_dir: str | Path,
    *,
    use_turbo_lean: bool = True,
    signing_key: str | None = None,
    timeout_s: float = 120.0,
) -> LocalRecheckReport:
    """Verify manifest integrity + locally kernel-recheck an exported VBM Lean 4 repository."""
    t0 = time.perf_counter()
    root = Path(repo_dir).resolve()
    manifest_path = root / "vbm_manifest.json"
    if not manifest_path.is_file():
        return LocalRecheckReport(
            ok=False,
            verified_locally=False,
            manifest_intact=False,
            toolchain_matches_manifest=False,
            lean_toolchain="",
            engine="error",
            error=f"Missing vbm_manifest.json in {root}",
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_tc = normalize_lean_toolchain(str(manifest.get("lean_toolchain") or DEFAULT_LEAN_TOOLCHAIN))
    tc_file = root / "lean-toolchain"
    disk_tc = normalize_lean_toolchain(tc_file.read_text(encoding="utf-8").strip()) if tc_file.is_file() else ""
    tc_matches = bool(disk_tc) and disk_tc.lower() == manifest_tc.lower()

    file_shas = manifest.get("file_sha256s") if isinstance(manifest.get("file_sha256s"), Mapping) else {}
    checked: list[str] = []
    tampered: list[str] = []
    missing: list[str] = []

    for rel, expected_sha in sorted(file_shas.items()):
        p = (root / rel).resolve()
        if not p.is_relative_to(root):
            tampered.append(rel)
            continue
        if not p.is_file():
            missing.append(rel)
            continue
        actual_sha = file_sha256(p)
        if actual_sha != str(expected_sha):
            tampered.append(rel)
        else:
            checked.append(rel)

    manifest_intact = not tampered and not missing and tc_matches
    if not manifest_intact:
        errs: list[str] = []
        if missing:
            errs.append(f"missing files: {', '.join(missing)}")
        if tampered:
            errs.append(f"tampered SHA-256 on: {', '.join(tampered)}")
        if not tc_matches:
            errs.append(f"lean-toolchain on disk ({disk_tc!r}) != manifest ({manifest_tc!r})")
        return LocalRecheckReport(
            ok=False,
            verified_locally=False,
            manifest_intact=False,
            toolchain_matches_manifest=tc_matches,
            lean_toolchain=manifest_tc,
            engine="manifest_only",
            checked_files=checked,
            tampered_files=tampered,
            missing_files=missing,
            error="; ".join(errs),
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    # Local kernel verification via turbo-lean ci-verify (preferred) or `lake build` fallback
    gate = TurboLeanGate(toolchain=manifest_tc)
    if use_turbo_lean and gate.available():
        receipt_path = root / ".vbm_local_recheck_receipt.json"
        ci = gate.ci_verify(
            root,
            mode="trusted",
            receipt_path=receipt_path,
            signing_key=signing_key,
            timeout_s=timeout_s,
        )
        receipt = ci.receipt
        try:
            receipt_path.unlink(missing_ok=True)
        except OSError:
            pass
        return LocalRecheckReport(
            ok=ci.ok,
            verified_locally=ci.ok,
            manifest_intact=True,
            toolchain_matches_manifest=True,
            lean_toolchain=manifest_tc,
            engine="turbo-lean",
            checked_files=checked,
            receipt=receipt,
            error=ci.error,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    lake = shutil.which("lake", path=_build_env().get("PATH"))
    if lake:
        try:
            proc = subprocess.run(
                [lake, "build"],
                cwd=str(root),
                env=_build_env(),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            ok = proc.returncode == 0
            return LocalRecheckReport(
                ok=ok,
                verified_locally=ok,
                manifest_intact=True,
                toolchain_matches_manifest=True,
                lean_toolchain=manifest_tc,
                engine="lake",
                checked_files=checked,
                error=None if ok else (proc.stderr or proc.stdout).strip()[:600],
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
        except Exception as exc:
            return LocalRecheckReport(
                ok=False,
                verified_locally=False,
                manifest_intact=True,
                toolchain_matches_manifest=True,
                lean_toolchain=manifest_tc,
                engine="lake",
                checked_files=checked,
                error=f"{type(exc).__name__}: {exc}",
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

    return LocalRecheckReport(
        ok=False,
        verified_locally=False,
        manifest_intact=True,
        toolchain_matches_manifest=True,
        lean_toolchain=manifest_tc,
        engine="error",
        checked_files=checked,
        error="Neither turbo-lean nor lake is available on PATH to perform local kernel recheck.",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )
