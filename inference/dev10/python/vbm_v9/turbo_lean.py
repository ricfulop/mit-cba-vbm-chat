"""Optional turbo-lean integration for VBM T0 verification & quarantine gates.

Complements VBM's persistent Lean 4.37.1 ``vbm-probe-daemon`` / ``vbm-audit-daemon``
incremental `.olean` DAG engine with four orthogonal turbo-lean capabilities:

1. ``audit_spec`` (~12 ms): anti-narrowing / vacuity / tautology specification audit
   before spending prover or promotion budget on degenerate statements.
2. ``falsify`` (~500 ms): Lean-kernel-certified counterexample refuter to reject false
   conjectures early with a concrete witness.
3. ``check_file`` / ``audit_axioms``: independent theorem-level checking and axiom
   hygiene auditing against the Lean 4.37.1 kernel.
4. ``ci_verify`` / ``quarantine_verify_snippet`` / ``verify_receipt``: sandboxed
   (`bwrap` on Linux) independent kernel replay with BLAKE3 / Ed25519 cryptographic
   ``VerificationReceipt`` generation and offline verification.

Never passes ``--no-daemon`` on macOS (avoids an upstream ``os error 62`` symlink bug
with ``/tmp -> /private/tmp``). Gracefully degrades when ``turbo-lean`` is not installed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

from .cslib import CslibOverlay, discover_cslib_overlay

DEFAULT_LEAN_TOOLCHAIN = "leanprover/lean4:v4.37.1"
_MODULE_IDENT_RE = re.compile(r"^[A-Z][A-Za-z0-9_]*$")
_STRICT_TURBO_LEAN_TOML = """# Ephemeral strict zero-unsafe quarantine configuration for VBM / GigaLean T0 verification.
[axioms]
allow = ["propext", "Classical.choice", "Quot.sound"]

[unsafe]
allow = []
"""


def find_turbo_lean_binary() -> str | None:
    """Locate the ``turbo-lean`` executable if installed on this host."""
    env_bin = (os.environ.get("TURBO_LEAN_BIN") or "").strip()
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    found = shutil.which("turbo-lean")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / "turbo-lean",
        Path("/usr/local/bin/turbo-lean"),
        Path("/mnt/gigalean-data/bin/turbo-lean"),
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _build_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for prefix in (
        str(Path.home() / ".local" / "bin"),
        str(Path.home() / ".elan" / "bin"),
        "/opt/elan/bin",
        "/mnt/gigalean-data/elan/bin",
        "/mnt/gigalean-data/bin",
        "/usr/local/bin",
    ):
        if os.path.isdir(prefix) and prefix not in path_parts:
            path_parts.insert(0, prefix)
    env["PATH"] = os.pathsep.join(path_parts)
    if not env.get("ELAN_HOME"):
        for cand in ("/opt/elan", "/mnt/gigalean-data/elan", str(Path.home() / ".elan")):
            if os.path.isdir(cand):
                env["ELAN_HOME"] = cand
                break
    if extra:
        env.update(extra)
    return env


def _parse_json_output(stdout: str, stderr: str) -> dict[str, Any]:
    """Extract the last valid JSON object emitted by turbo-lean CLI."""
    for text in (stdout, stderr):
        s = (text or "").strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        # Fallback: scan lines from bottom for a JSON object
        lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
        for ln in reversed(lines):
            if ln.startswith("{") and ln.endswith("}"):
                try:
                    obj = json.loads(ln)
                    if isinstance(obj, dict):
                        return obj
                except json.JSONDecodeError:
                    continue
        # Fallback: locate first '{' .. last '}'
        first = s.find("{")
        last = s.rfind("}")
        if first != -1 and last > first:
            try:
                obj = json.loads(s[first : last + 1])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
    return {}


def _sanitize_lean_ident(ident: str) -> str:
    raw = (ident or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw).strip("_")
    if not cleaned or not (cleaned[0].isalpha() or cleaned[0] == "_"):
        cleaned = f"vbm_{cleaned or 'goal'}"
    return cleaned


def _split_top_level_comma(text: str) -> tuple[str, str] | None:
    depth_paren = 0
    depth_brace = 0
    depth_brack = 0
    for idx, ch in enumerate(text):
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren = max(0, depth_paren - 1)
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace = max(0, depth_brace - 1)
        elif ch == "[":
            depth_brack += 1
        elif ch == "]":
            depth_brack = max(0, depth_brack - 1)
        elif ch == "," and depth_paren == 0 and depth_brace == 0 and depth_brack == 0:
            return text[:idx].strip(), text[idx + 1 :].strip()
    return None


def statement_to_theorem_snippet(
    statement: str,
    *,
    ident: str = "vbm_goal",
    proof: str = "by sorry",
    import_header: str | None = None,
) -> str:
    """Wrap a VBM Lean proposition/statement into a theorem snippet for turbo-lean.

    Hoists leading ``∀`` / ``forall`` binders into the theorem header so both
    ``turbo-lean audit-spec`` and ``turbo-lean falsify`` can inspect and evaluate
    bound variables concretely. If ``statement`` already declares a theorem/lemma,
    it is returned unchanged.
    """
    src = (statement or "").strip()
    if not src:
        return ""
    if re.match(
        r"^(?:(?:private|protected|noncomputable|unsafe)\s+)*(?:theorem|lemma|example|def|abbrev|inductive|structure)\b",
        src,
    ):
        snippet = src
    else:
        binders: list[str] = []
        body = src
        while True:
            if body.startswith("∀"):
                rest = body[1:].lstrip()
            elif re.match(r"^forall\b", body):
                rest = body[6:].lstrip()
            else:
                break
            split = _split_top_level_comma(rest)
            if split is None:
                break
            binder_part, tail = split
            if not binder_part or not tail:
                break
            if (
                (binder_part.startswith("(") and binder_part.endswith(")"))
                or (binder_part.startswith("{") and binder_part.endswith("}"))
                or (binder_part.startswith("[") and binder_part.endswith("]"))
            ):
                binders.append(binder_part)
            elif any(b in binder_part for b in ("(", "{", "[")):
                # Multiple bracketed groups such as `(a : Nat) (b : Nat)`
                binders.append(binder_part)
            else:
                # Bare binder like `n : Nat` or `n m : Nat`
                binders.append(f"({binder_part})")
            body = tail

        clean_name = _sanitize_lean_ident(ident)
        binder_str = (" " + " ".join(binders)) if binders else ""
        snippet = f"theorem {clean_name}{binder_str} : {body} := {proof}"

    if import_header and import_header.strip():
        import_lines: list[str] = []
        seen_mods: set[str] = set()
        for chunk in re.split(r"[\r\n,]+", import_header):
            mod = chunk.strip()
            if mod.startswith("import "):
                mod = mod[7:].strip()
            if not mod or mod == "Init" or mod in seen_mods:
                continue
            seen_mods.add(mod)
            import_lines.append(f"import {mod}")
        if import_lines and not snippet.lstrip().startswith("import "):
            snippet = "\n".join(import_lines) + "\n\n" + snippet
    return snippet if snippet.endswith("\n") else snippet + "\n"


def _materialize_ephemeral_project(
    root: Path,
    lean_code: str,
    *,
    module_name: str = "Candidate",
    toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
) -> Path:
    if not _MODULE_IDENT_RE.match(module_name):
        module_name = "Candidate"
    root.mkdir(parents=True, exist_ok=True)
    (root / "lean-toolchain").write_text(f"{toolchain}\n", encoding="utf-8")
    (root / "lakefile.toml").write_text(
        f'name = "vbm_quarantine"\n'
        f'defaultTargets = ["{module_name}"]\n\n'
        f"[[lean_lib]]\n"
        f'name = "{module_name}"\n',
        encoding="utf-8",
    )
    (root / "turbo-lean.toml").write_text(_STRICT_TURBO_LEAN_TOML, encoding="utf-8")
    src_path = root / f"{module_name}.lean"
    body = lean_code if lean_code.endswith("\n") else lean_code + "\n"
    src_path.write_text(body, encoding="utf-8")
    return src_path


@dataclass(frozen=True)
class SpecCardOutcome:
    available: bool
    ok: bool
    audit_ok: bool = False
    hygiene_clean: bool = False
    status: str = "unknown"
    analysis_tier: str = "source_syntactic"
    cards: list[dict[str, Any]] = field(default_factory=list)
    unchecked_boundaries: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SpecAuditOutcome:
    available: bool
    ok: bool
    vacuous: bool = False
    trivial_count: int = 0
    theorem_count: int = 0
    findings: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FalsifyOutcome:
    available: bool
    verdict: str = "unknown"  # "falsified" | "not_falsified" | "unknown" | "unavailable" | "error"
    falsified: bool = False
    kernel_certified: bool = False
    witness: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CheckOutcome:
    available: bool
    ok: bool
    returncode: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AxiomAuditOutcome:
    available: bool
    ok: bool
    axioms: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class QuarantineVerifyOutcome:
    available: bool
    ok: bool
    mode: str = "untrusted"
    sandbox_backend: str = "unknown"
    returncode: int = 0
    receipt: dict[str, Any] | None = None
    receipt_path: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReceiptVerifyOutcome:
    available: bool
    ok: bool
    signed: bool = False
    raw: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class QuarantineReport:
    passed: bool
    status: str  # "t0_kernel_verified" | "t0_rejected" | "unavailable" | "error"
    toolchain: str
    turbo_lean_version: str
    sandbox_backend: str
    audit_spec: SpecAuditOutcome | None = None
    falsify: FalsifyOutcome | None = None
    ci_verify: QuarantineVerifyOutcome | None = None
    receipt: dict[str, Any] | None = None
    receipt_verified: bool = False
    reasons: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "status": self.status,
            "toolchain": self.toolchain,
            "turbo_lean_version": self.turbo_lean_version,
            "sandbox_backend": self.sandbox_backend,
            "audit_spec": self.audit_spec.to_dict() if self.audit_spec else None,
            "falsify": self.falsify.to_dict() if self.falsify else None,
            "ci_verify": self.ci_verify.to_dict() if self.ci_verify else None,
            "receipt": self.receipt,
            "receipt_verified": self.receipt_verified,
            "reasons": list(self.reasons),
            "elapsed_ms": round(self.elapsed_ms, 2),
        }


class TurboLeanGate:
    """Thin, fail-closed wrapper around the ``turbo-lean`` CLI."""

    def __init__(
        self,
        binary: str | None = None,
        *,
        cache_dir: str | Path | None = None,
        toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
        lean_paths: Sequence[str | Path] | None = None,
        cslib_overlay: CslibOverlay | str | Path | None = None,
        require_cslib_toolchain_match: bool = True,
    ) -> None:
        self._binary = binary or find_turbo_lean_binary()
        self._cache_dir = str(cache_dir) if cache_dir else (os.environ.get("TURBO_LEAN_HOME") or None)
        self._toolchain = toolchain
        self._cslib_overlay: CslibOverlay | None = None
        if isinstance(cslib_overlay, CslibOverlay):
            self._cslib_overlay = cslib_overlay
        elif cslib_overlay is not None:
            self._cslib_overlay = discover_cslib_overlay(
                cslib_overlay,
                lean_toolchain=toolchain,
                require_toolchain_match=require_cslib_toolchain_match,
            )
        merged_lp: list[Path] = [Path(p) for p in (lean_paths or ())]
        if self._cslib_overlay is not None:
            seen = {p.resolve() for p in merged_lp}
            for ov_p in self._cslib_overlay.lean_paths:
                if ov_p.resolve() not in seen:
                    seen.add(ov_p.resolve())
                    merged_lp.append(ov_p)
        self._lean_paths: tuple[Path, ...] = tuple(merged_lp)
        self._version_cache: str | None = None

    def _merge_lean_path_env(
        self,
        *,
        lean_paths: Sequence[str | Path] | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, str] | None:
        combined: list[str] = []
        sysroot_tail: list[str] = []
        seen: set[Path] = set()
        raw_entries: list[str] = [str(Path(p)) for p in (*(lean_paths or ()), *self._lean_paths)]
        out = dict(extra_env) if extra_env else {}
        if raw_entries:
            existing = out.get("LEAN_PATH") or os.environ.get("LEAN_PATH", "")
            raw_entries.extend(part for part in existing.split(os.pathsep) if part)
            for raw in raw_entries:
                if not raw:
                    continue
                p = Path(raw)
                rp = p.resolve()
                if rp in seen:
                    continue
                seen.add(rp)
                if rp.name == "lean" and rp.parent.name == "lib" and (rp / "Init.olean").is_file():
                    sysroot_tail.append(str(p))
                else:
                    combined.append(str(p))
            combined.extend(sysroot_tail)
            out["LEAN_PATH"] = os.pathsep.join(combined)
        return out or None

    @property
    def binary(self) -> str | None:
        return self._binary

    def available(self) -> bool:
        return bool(self._binary and os.path.isfile(self._binary))

    def has_bwrap(self) -> bool:
        return platform.system() == "Linux" and bool(shutil.which("bwrap"))

    def version(self) -> str:
        if self._version_cache is not None:
            return self._version_cache
        if not self.available():
            self._version_cache = ""
            return ""
        try:
            proc = subprocess.run(
                [self._binary, "--version"],  # type: ignore[list-item]
                capture_output=True,
                text=True,
                timeout=5.0,
                env=_build_env(),
            )
            self._version_cache = (proc.stdout or proc.stderr or "").strip()
        except Exception:
            self._version_cache = ""
        return self._version_cache

    def _base_cmd(self, subcmd: str) -> list[str]:
        assert self._binary is not None
        cmd = [self._binary, "--no-telemetry", subcmd]
        if self._cache_dir:
            cmd.extend(["--cache-dir", self._cache_dir])
        return cmd

    def _run(
        self,
        cmd: list[str],
        *,
        cwd: str | Path | None = None,
        timeout_s: float = 30.0,
        extra_env: dict[str, str] | None = None,
    ) -> tuple[int, str, str, float]:
        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=_build_env(extra_env),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return proc.returncode, proc.stdout, proc.stderr, elapsed_ms

    def doctor(self, *, timeout_s: float = 10.0) -> dict[str, Any]:
        if not self.available():
            return {"available": False, "version": "", "bwrap": self.has_bwrap(), "output": ""}
        try:
            rc, out, err, elapsed_ms = self._run(
                [self._binary, "--no-telemetry", "doctor"],  # type: ignore[list-item]
                timeout_s=timeout_s,
            )
            return {
                "available": True,
                "ok": rc == 0,
                "version": self.version(),
                "bwrap": self.has_bwrap(),
                "elapsed_ms": round(elapsed_ms, 2),
                "output": (out or err).strip(),
            }
        except Exception as exc:
            return {
                "available": True,
                "ok": False,
                "version": self.version(),
                "bwrap": self.has_bwrap(),
                "error": f"{type(exc).__name__}: {exc}",
            }

    def spec_card(
        self,
        source_or_path: str | Path,
        *,
        decl: str | None = None,
        policy: str = "default",
        public_only: bool = False,
        timeout_s: float = 15.0,
    ) -> SpecCardOutcome:
        """Run ``turbo-lean spec-card --json`` for human-auditable contract cards & witnesses."""
        if not self.available():
            return SpecCardOutcome(
                available=False,
                ok=False,
                status="unavailable",
                error="turbo-lean binary not installed",
            )

        is_path = isinstance(source_or_path, Path) or (
            isinstance(source_or_path, str)
            and "\n" not in source_or_path
            and len(source_or_path) < 512
            and os.path.exists(source_or_path)
        )
        tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
        try:
            if is_path:
                target = Path(source_or_path)
            else:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="vbm_tl_card_")
                target = Path(tmp_ctx.name) / "Candidate.lean"
                body = str(source_or_path)
                if not body.endswith("\n"):
                    body += "\n"
                target.write_text(body, encoding="utf-8")

            cmd = self._base_cmd("spec-card")
            cmd.extend(["--json", "--policy", policy])
            if decl:
                cmd.extend(["--decl", decl])
            if public_only:
                cmd.append("--public-only")
            cmd.append(str(target))

            rc, out, err, elapsed_ms = self._run(cmd, timeout_s=timeout_s)
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
            audit_ok = bool(summary.get("audit_ok", ok))
            hygiene_clean = bool(summary.get("hygiene_clean", ok))
            cards = raw.get("cards") if isinstance(raw.get("cards"), list) else []
            unchecked = [str(x) for x in (raw.get("unchecked_boundaries") or [])] if isinstance(raw.get("unchecked_boundaries"), list) else []
            err_msg = None if (ok or audit_ok) else (str(raw.get("error") or err.strip() or "") or None)
            return SpecCardOutcome(
                available=True,
                ok=ok,
                audit_ok=audit_ok,
                hygiene_clean=hygiene_clean,
                status=str(raw.get("status") or ("ok" if ok else "failed")),
                analysis_tier=str(raw.get("analysis_tier") or "source_syntactic"),
                cards=cards,
                unchecked_boundaries=unchecked,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return SpecCardOutcome(available=True, ok=False, status="timeout", error=f"spec-card timed out after {timeout_s}s")
        except Exception as exc:
            return SpecCardOutcome(available=True, ok=False, status="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    def audit_spec(
        self,
        source_or_path: str | Path,
        *,
        project_dir: str | Path | None = None,
        decl: str | None = None,
        policy: str = "default",
        require_nonempty: bool = False,
        timeout_s: float = 15.0,
    ) -> SpecAuditOutcome:
        """Run 12 ms anti-narrowing / vacuity / tautology specification audit."""
        if not self.available():
            return SpecAuditOutcome(
                available=False,
                ok=True,
                error="turbo-lean binary not installed",
            )

        is_path = isinstance(source_or_path, Path) or (
            isinstance(source_or_path, str)
            and "\n" not in source_or_path
            and len(source_or_path) < 512
            and os.path.exists(source_or_path)
        )
        tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
        try:
            if is_path:
                target = Path(source_or_path)
            else:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="vbm_tl_spec_")
                target = Path(tmp_ctx.name) / "Candidate.lean"
                body = str(source_or_path)
                if not body.endswith("\n"):
                    body += "\n"
                target.write_text(body, encoding="utf-8")

            cmd = self._base_cmd("audit-spec")
            cmd.extend(["--json", "--policy", policy])
            if decl:
                cmd.extend(["--decl", decl])
            if require_nonempty:
                cmd.append("--require-nonempty")
            if project_dir:
                cmd.extend(["--project-dir", str(project_dir)])
            cmd.append(str(target))

            rc, out, err, elapsed_ms = self._run(cmd, cwd=project_dir, timeout_s=timeout_s)
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            findings: list[dict[str, Any]] = []
            vacuous = False
            trivial_count = 0
            theorem_count = 0

            # Normalize turbo-lean audit-spec JSON across file/single layouts.
            files = raw.get("files") if isinstance(raw.get("files"), list) else []
            if not files and isinstance(raw.get("theorems"), list):
                files = [raw]
            for fobj in files:
                if not isinstance(fobj, dict):
                    continue
                if fobj.get("vacuous") or fobj.get("vacuous_precondition"):
                    vacuous = True
                if isinstance(fobj.get("trivial_count"), int):
                    trivial_count += int(fobj["trivial_count"])
                for key in ("findings", "issues", "violations", "warnings"):
                    items = fobj.get(key)
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict):
                                findings.append(item)
                                kind = str(item.get("kind") or item.get("rule") or item.get("code") or "").lower()
                                msg = str(item.get("message") or item.get("reason") or "").lower()
                                if "vacuous" in kind or "vacuous" in msg:
                                    vacuous = True
                                if "trivial" in kind or "tautolog" in kind or "tautolog" in msg:
                                    trivial_count += 1
                            elif isinstance(item, str):
                                findings.append({"message": item})
                                low = item.lower()
                                if "vacuous" in low:
                                    vacuous = True
                                if "trivial" in low or "tautolog" in low:
                                    trivial_count += 1
                theorems = fobj.get("theorems") if isinstance(fobj.get("theorems"), list) else []
                theorem_count += len(theorems)
                for thm in theorems:
                    if not isinstance(thm, dict):
                        continue
                    if thm.get("vacuous") or thm.get("vacuous_precondition"):
                        vacuous = True
                    if thm.get("trivial") or thm.get("is_trivial") or thm.get("tautology"):
                        trivial_count += 1
            if raw.get("vacuous") or raw.get("vacuous_preconditions"):
                vacuous = True
            if isinstance(raw.get("total_specs_audited"), int):
                theorem_count = max(theorem_count, int(raw["total_specs_audited"]))
            if isinstance(raw.get("specs"), list):
                theorem_count = max(theorem_count, len(raw["specs"]))
                for sp in raw["specs"]:
                    if isinstance(sp, dict):
                        if sp.get("vacuous"):
                            vacuous = True
                        if sp.get("trivial"):
                            trivial_count = max(trivial_count, 1)
            if isinstance(raw.get("trivial_specs"), int):
                trivial_count = max(trivial_count, int(raw["trivial_specs"]))
            if isinstance(raw.get("trivial_count"), int):
                trivial_count = max(trivial_count, int(raw["trivial_count"]))
            if isinstance(raw.get("summary"), dict):
                summ = raw["summary"]
                if summ.get("vacuous") or int(summ.get("vacuous_count", 0) or 0) > 0:
                    vacuous = True
                if int(summ.get("trivial_count", 0) or 0) > 0:
                    trivial_count = max(trivial_count, int(summ["trivial_count"]))
                if isinstance(summ.get("theorem_count"), int):
                    theorem_count = max(theorem_count, int(summ["theorem_count"]))

            # Also inspect raw JSON text defensively for top-level findings keys
            for key in ("findings", "violations", "errors"):
                items = raw.get(key)
                if isinstance(items, list) and not findings:
                    for item in items:
                        if isinstance(item, dict):
                            findings.append(item)
                        elif isinstance(item, str):
                            findings.append({"message": item})

            err_msg = None if ok else (str(raw.get("error") or err.strip() or "") or None)
            return SpecAuditOutcome(
                available=True,
                ok=ok,
                vacuous=vacuous,
                trivial_count=trivial_count,
                theorem_count=theorem_count,
                findings=findings,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return SpecAuditOutcome(available=True, ok=False, error=f"audit-spec timed out after {timeout_s}s")
        except Exception as exc:
            return SpecAuditOutcome(available=True, ok=False, error=f"{type(exc).__name__}: {exc}")
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    def falsify(
        self,
        source_or_path: str | Path,
        *,
        project_dir: str | Path | None = None,
        decl: str | None = None,
        budget_ms: int = 3000,
        lean_paths: Sequence[str | Path] | None = None,
        timeout_s: float = 20.0,
    ) -> FalsifyOutcome:
        """Run Lean-kernel-certified counterexample refuter on a conjecture."""
        if not self.available():
            return FalsifyOutcome(available=False, verdict="unavailable", error="turbo-lean binary not installed")

        is_path = isinstance(source_or_path, Path) or (
            isinstance(source_or_path, str)
            and "\n" not in source_or_path
            and len(source_or_path) < 512
            and os.path.exists(source_or_path)
        )
        tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
        try:
            if is_path:
                target = Path(source_or_path).resolve()
                run_cwd = Path(project_dir).resolve() if project_dir else target.parent
            else:
                tmp_ctx = tempfile.TemporaryDirectory(prefix="vbm_tl_falsify_")
                proj = Path(tmp_ctx.name)
                target = _materialize_ephemeral_project(proj, str(source_or_path), toolchain=self._toolchain)
                run_cwd = proj

            cmd = self._base_cmd("falsify")
            cmd.extend(["--json", "--budget-ms", str(max(250, int(budget_ms)))])
            if decl:
                cmd.extend(["--decl", decl])
            cmd.append(str(target))

            rc, out, err, elapsed_ms = self._run(
                cmd,
                cwd=run_cwd,
                timeout_s=timeout_s,
                extra_env=self._merge_lean_path_env(lean_paths=lean_paths),
            )
            raw = _parse_json_output(out, err)
            verdict = str(raw.get("verdict") or ("error" if rc != 0 and not raw else "unknown")).lower()
            falsified = verdict == "falsified"
            kernel_certified = bool(raw.get("kernel_certified", False))
            witness = raw.get("witness") if isinstance(raw.get("witness"), dict) else None
            err_msg = str(raw.get("error") or "").strip() or (err.strip() if rc != 0 and not raw else None)
            return FalsifyOutcome(
                available=True,
                verdict=verdict,
                falsified=falsified,
                kernel_certified=kernel_certified,
                witness=witness,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return FalsifyOutcome(
                available=True,
                verdict="timeout",
                error=f"falsify timed out after {timeout_s}s",
            )
        except Exception as exc:
            return FalsifyOutcome(available=True, verdict="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    def check_file(
        self,
        file_path: str | Path,
        *,
        project_dir: str | Path,
        decl: str | None = None,
        untrusted: bool = False,
        lean_paths: Sequence[str | Path] | None = None,
        timeout_s: float = 60.0,
    ) -> CheckOutcome:
        if not self.available():
            return CheckOutcome(available=False, ok=False, error="turbo-lean binary not installed")
        try:
            cmd = self._base_cmd("check")
            cmd.extend(["--json", "--project-dir", str(project_dir)])
            if decl:
                cmd.extend(["--decl", decl])
            if untrusted:
                cmd.extend(["--mode", "untrusted"])
            cmd.append(str(file_path))
            rc, out, err, elapsed_ms = self._run(
                cmd,
                cwd=project_dir,
                timeout_s=timeout_s,
                extra_env=self._merge_lean_path_env(lean_paths=lean_paths),
            )
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            err_msg = None if ok else (str(raw.get("error") or err.strip() or out.strip())[:600] or None)
            return CheckOutcome(
                available=True,
                ok=ok,
                returncode=rc,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return CheckOutcome(available=True, ok=False, returncode=-1, error=f"check timed out after {timeout_s}s")
        except Exception as exc:
            return CheckOutcome(available=True, ok=False, returncode=-1, error=f"{type(exc).__name__}: {exc}")

    def audit_axioms(
        self,
        modules: list[str],
        *,
        project_dir: str | Path,
        timeout_s: float = 30.0,
    ) -> AxiomAuditOutcome:
        if not self.available():
            return AxiomAuditOutcome(available=False, ok=False, error="turbo-lean binary not installed")
        try:
            cmd = self._base_cmd("audit-axioms")
            cmd.extend(["--json", "--project-dir", str(project_dir), *modules])
            rc, out, err, elapsed_ms = self._run(cmd, cwd=project_dir, timeout_s=timeout_s)
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            axioms: list[str] = []
            if isinstance(raw.get("axioms"), list):
                axioms = [str(a) for a in raw["axioms"]]
            elif isinstance(raw.get("modules"), list):
                seen: set[str] = set()
                for m in raw["modules"]:
                    if isinstance(m, dict) and isinstance(m.get("axioms"), list):
                        for a in m["axioms"]:
                            sa = str(a)
                            if sa not in seen:
                                seen.add(sa)
                                axioms.append(sa)
            err_msg = None if ok else (str(raw.get("error") or err.strip() or out.strip())[:600] or None)
            return AxiomAuditOutcome(
                available=True,
                ok=ok,
                axioms=axioms,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return AxiomAuditOutcome(available=True, ok=False, error=f"audit-axioms timed out after {timeout_s}s")
        except Exception as exc:
            return AxiomAuditOutcome(available=True, ok=False, error=f"{type(exc).__name__}: {exc}")

    def ci_verify(
        self,
        project_dir: str | Path,
        *,
        mode: str = "untrusted",
        receipt_path: str | Path | None = None,
        signing_key: str | None = None,
        scope: str | None = None,
        max_memory_mb: int | None = None,
        timeout_s: float = 120.0,
    ) -> QuarantineVerifyOutcome:
        """Run ``turbo-lean ci-verify`` with optional signed VerificationReceipt output."""
        if not self.available():
            return QuarantineVerifyOutcome(
                available=False,
                ok=False,
                mode=mode,
                sandbox_backend="unavailable",
                error="turbo-lean binary not installed",
            )
        sandbox_backend = "bwrap" if (mode == "untrusted" and self.has_bwrap()) else (
            "trusted_host" if mode == "trusted" else "host_no_bwrap"
        )
        try:
            cmd = self._base_cmd("ci-verify")
            cmd.extend(["--json", "--mode", mode, "--project-dir", str(project_dir)])
            if receipt_path:
                cmd.extend(["--receipt", str(receipt_path)])
            if scope:
                cmd.extend(["--scope", scope])
            if max_memory_mb:
                cmd.extend(["--max-memory-mb", str(int(max_memory_mb))])
            extra_env: dict[str, str] = {}
            if signing_key:
                # Pass signing key via environment rather than argv to keep it out of ps listings.
                extra_env["TURBO_LEAN_RECEIPT_SIGNING_KEY"] = signing_key

            rc, out, err, elapsed_ms = self._run(
                cmd,
                cwd=project_dir,
                timeout_s=timeout_s,
                extra_env=extra_env or None,
            )
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            receipt_data: dict[str, Any] | None = None
            rp_str = str(receipt_path) if receipt_path else None
            if receipt_path and Path(receipt_path).is_file():
                try:
                    receipt_data = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
                except Exception:
                    receipt_data = None
            err_msg = None if ok else (
                str(raw.get("error") or raw.get("reason") or err.strip() or out.strip())[:800] or None
            )
            return QuarantineVerifyOutcome(
                available=True,
                ok=ok,
                mode=mode,
                sandbox_backend=sandbox_backend,
                returncode=rc,
                receipt=receipt_data,
                receipt_path=rp_str,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return QuarantineVerifyOutcome(
                available=True,
                ok=False,
                mode=mode,
                sandbox_backend=sandbox_backend,
                returncode=-1,
                error=f"ci-verify timed out after {timeout_s}s",
            )
        except Exception as exc:
            return QuarantineVerifyOutcome(
                available=True,
                ok=False,
                mode=mode,
                sandbox_backend=sandbox_backend,
                returncode=-1,
                error=f"{type(exc).__name__}: {exc}",
            )

    def verify_receipt(
        self,
        receipt_path: str | Path,
        *,
        verify_pubkey: str | None = None,
        require_signature: bool = False,
        timeout_s: float = 15.0,
    ) -> ReceiptVerifyOutcome:
        if not self.available():
            return ReceiptVerifyOutcome(available=False, ok=False, error="turbo-lean binary not installed")
        try:
            cmd = self._base_cmd("verify-receipt")
            cmd.append("--json")
            if verify_pubkey:
                cmd.extend(["--verify-pubkey", verify_pubkey])
            if require_signature:
                cmd.append("--require-signature")
            cmd.append(str(receipt_path))
            rc, out, err, elapsed_ms = self._run(cmd, timeout_s=timeout_s)
            raw = _parse_json_output(out, err)
            ok = bool(raw.get("ok", rc == 0)) if raw else (rc == 0)
            signed = bool(raw.get("signature_valid") or raw.get("signed") or require_signature and ok)
            err_msg = None if ok else (str(raw.get("error") or err.strip() or out.strip())[:600] or None)
            return ReceiptVerifyOutcome(
                available=True,
                ok=ok,
                signed=signed,
                raw=raw,
                elapsed_ms=round(elapsed_ms, 2),
                error=err_msg,
            )
        except subprocess.TimeoutExpired:
            return ReceiptVerifyOutcome(available=True, ok=False, error=f"verify-receipt timed out after {timeout_s}s")
        except Exception as exc:
            return ReceiptVerifyOutcome(available=True, ok=False, error=f"{type(exc).__name__}: {exc}")

    def quarantine_verify_snippet(
        self,
        lean_code: str,
        *,
        module_name: str = "Candidate",
        mode: str = "untrusted",
        require_sandbox: bool = False,
        run_falsify: bool = False,
        signing_key: str | None = None,
        verify_pubkey: str | None = None,
        max_memory_mb: int | None = 2048,
        timeout_s: float = 90.0,
    ) -> QuarantineReport:
        """Full end-to-end quarantine verification of an untrusted standalone Lean snippet.

        Runs:
        1. ``audit-spec --require-nonempty`` (~12 ms) to reject vacuous/tautological/empty specs.
        2. Optional ``falsify`` to catch false conjectures with kernel-certified counterexamples.
        3. ``ci-verify`` (in ``untrusted`` `bwrap` sandbox on Linux, or ``trusted`` fallback when
           ``require_sandbox=False`` on non-Linux dev hosts) producing a cryptographic
           ``VerificationReceipt``.
        4. Offline ``verify-receipt`` validation of the emitted receipt.
        """
        t0 = time.perf_counter()
        ver = self.version()
        if not self.available():
            return QuarantineReport(
                passed=False,
                status="unavailable",
                toolchain=self._toolchain,
                turbo_lean_version="",
                sandbox_backend="unavailable",
                reasons=["turbo-lean binary not installed"],
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        effective_mode = mode
        if mode == "untrusted" and not self.has_bwrap():
            if require_sandbox:
                return QuarantineReport(
                    passed=False,
                    status="t0_rejected",
                    toolchain=self._toolchain,
                    turbo_lean_version=ver,
                    sandbox_backend="missing_bwrap",
                    reasons=["bwrap sandbox required for untrusted quarantine verification on this host"],
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                )
            effective_mode = "trusted"

        sandbox_backend = "bwrap" if (effective_mode == "untrusted" and self.has_bwrap()) else "trusted_host"
        reasons: list[str] = []

        with tempfile.TemporaryDirectory(prefix="vbm_quarantine_") as td:
            proj = Path(td) / "proj"
            src = _materialize_ephemeral_project(
                proj,
                lean_code,
                module_name=module_name,
                toolchain=self._toolchain,
            )
            receipt_path = Path(td) / "receipt.json"

            spec_out = self.audit_spec(src, project_dir=proj, require_nonempty=True, timeout_s=15.0)
            if not spec_out.ok or spec_out.vacuous or spec_out.trivial_count > 0:
                if spec_out.vacuous:
                    reasons.append("audit-spec flagged vacuous precondition")
                if spec_out.trivial_count > 0:
                    reasons.append(f"audit-spec flagged {spec_out.trivial_count} trivial/tautological spec(s)")
                if not spec_out.ok and not reasons:
                    reasons.append(spec_out.error or "audit-spec rejected specification")
                return QuarantineReport(
                    passed=False,
                    status="t0_rejected",
                    toolchain=self._toolchain,
                    turbo_lean_version=ver,
                    sandbox_backend=sandbox_backend,
                    audit_spec=spec_out,
                    reasons=reasons,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                )

            falsify_out: FalsifyOutcome | None = None
            if run_falsify:
                falsify_out = self.falsify(src, project_dir=proj, budget_ms=2500, timeout_s=15.0)
                if falsify_out.falsified:
                    reasons.append("falsify refuted theorem with counterexample")
                    return QuarantineReport(
                        passed=False,
                        status="t0_rejected",
                        toolchain=self._toolchain,
                        turbo_lean_version=ver,
                        sandbox_backend=sandbox_backend,
                        audit_spec=spec_out,
                        falsify=falsify_out,
                        reasons=reasons,
                        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    )

            ci_out = self.ci_verify(
                proj,
                mode=effective_mode,
                receipt_path=receipt_path,
                signing_key=signing_key,
                max_memory_mb=max_memory_mb,
                timeout_s=timeout_s,
            )
            if not ci_out.ok:
                reasons.append(ci_out.error or "ci-verify kernel replay failed")
                return QuarantineReport(
                    passed=False,
                    status="t0_rejected",
                    toolchain=self._toolchain,
                    turbo_lean_version=ver,
                    sandbox_backend=sandbox_backend,
                    audit_spec=spec_out,
                    falsify=falsify_out,
                    ci_verify=ci_out,
                    receipt=ci_out.receipt,
                    receipt_verified=False,
                    reasons=reasons,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                )

            receipt_verified = False
            if receipt_path.is_file():
                rv = self.verify_receipt(
                    receipt_path,
                    verify_pubkey=verify_pubkey,
                    require_signature=bool(signing_key or verify_pubkey),
                )
                receipt_verified = rv.ok
                if not rv.ok:
                    reasons.append(rv.error or "verify-receipt failed")

            passed = ci_out.ok and (receipt_verified or not receipt_path.is_file())
            return QuarantineReport(
                passed=passed,
                status="t0_kernel_verified" if passed else "t0_rejected",
                toolchain=self._toolchain,
                turbo_lean_version=ver,
                sandbox_backend=sandbox_backend,
                audit_spec=spec_out,
                falsify=falsify_out,
                ci_verify=ci_out,
                receipt=ci_out.receipt,
                receipt_verified=receipt_verified,
                reasons=reasons,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
