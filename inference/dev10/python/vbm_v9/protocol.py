"""Wire protocol, manifest pinning, and length-framed RPC exchange for VBM v8.

Framing: 4-byte unsigned big-endian uint32 length prefix + UTF-8 JSON body,
capped strictly at 4 MiB (4,194,304 bytes).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import struct
import time
from typing import Any

RELEASE_VERSION = "0.1.0-dev.10"
LEAN_COMMIT = "6be762c4573d467cf3159beda61a8e74cc269a36"
DEFAULT_LEAN_TOOLCHAIN = "leanprover/lean4:v4.37.1"
DEFAULT_SYSROOT = Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.37.1"
DEFAULT_BIN_DIR = Path.home() / ".local" / "share" / "vbm" / "v9-bin"


def normalize_lean_toolchain(toolchain: str | None) -> str:
    """Normalize a Lean toolchain string (`v4.37.1`, `leanprover--lean4---v4.37.1`, etc.)."""
    raw = (toolchain or "").strip()
    if not raw:
        return DEFAULT_LEAN_TOOLCHAIN
    if "---" in raw and "--" in raw:
        org_repo, tag = raw.split("---", 1)
        return f"{org_repo.replace('--', '/')}:{tag}"
    if "/" not in raw and ":" not in raw:
        tag = raw if raw.startswith("v") else f"v{raw}"
        return f"leanprover/lean4:{tag}"
    return raw


def toolchain_from_sysroot(sysroot: str | Path | None = None) -> str:
    """Infer a canonical `leanprover/lean4:vX.Y.Z` identifier from a Lean sysroot path."""
    path = resolve_sysroot(sysroot)
    name = path.name
    if "---" in name and "--" in name:
        return normalize_lean_toolchain(name)
    return DEFAULT_LEAN_TOOLCHAIN


def resolve_sysroot(sysroot: str | Path | None = None) -> Path:
    if sysroot is not None:
        return Path(sysroot).expanduser()
    for var in ("VBM_V9_SYSROOT", "LEAN_SYSROOT"):
        env = os.environ.get(var, "").strip()
        if env:
            return Path(env).expanduser()
    return DEFAULT_SYSROOT


def resolve_bin_dir(bin_dir: str | Path | None = None) -> Path:
    if bin_dir is not None:
        return Path(bin_dir).expanduser()
    env = os.environ.get("VBM_V9_BIN_DIR", "").strip()
    return Path(env).expanduser() if env else DEFAULT_BIN_DIR


MAX_FRAME_BYTES = 4 * 1024 * 1024  # 4 MiB (4,194,304 bytes)
ALLOWED_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_BLOCK_ID_RE = re.compile(r"^blk_[0-9a-f]{16}$")
_HEADER_STRUCT = struct.Struct(">I")
_OLEAN_SUFFIXES = (".olean", ".olean.private", ".olean.server")


class ProtocolError(RuntimeError):
    """Malformed length-framed JSON or wire protocol violation."""


class FrameTooLargeError(ProtocolError):
    """Serialized frame payload exceeded MAX_FRAME_BYTES."""


class DaemonAttestationError(RuntimeError):
    """Daemon failed nonce, lean_commit, binary_sha256, or manifest attestation."""


class DaemonProcessError(RuntimeError):
    """Underlying Lean daemon process crashed, exited, or broke its pipe."""


class ProbeInfraError(DaemonProcessError):
    """Infrastructure failure in vbm-probe-daemon (distinct from proof rejection)."""


class AuditInfraError(DaemonProcessError):
    """Infrastructure failure in vbm-audit-daemon (distinct from T0 rejection)."""


class AuditRejectionError(RuntimeError):
    """Explicit T0 kernel or policy rejection."""


def is_hex64(value: Any) -> bool:
    return type(value) is str and bool(_HEX64_RE.fullmatch(value))


def is_block_id(value: Any) -> bool:
    return type(value) is str and bool(_BLOCK_ID_RE.fullmatch(value))


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _resolve_module_oleans(
    search_paths: Sequence[Path], module: str
) -> list[tuple[str, Path]]:
    if not module or any(not part for part in module.split(".")):
        raise ValueError(f"invalid Lean module name: {module!r}")
    rel_stem = Path(*module.split("."))
    for base in search_paths:
        primary = base / f"{rel_stem}.olean"
        if primary.is_file():
            found: list[tuple[str, Path]] = []
            for suffix in _OLEAN_SUFFIXES:
                candidate = base / f"{rel_stem}{suffix}"
                if candidate.is_file():
                    found.append((f"{rel_stem.as_posix()}{suffix}", candidate))
            return found
    raise FileNotFoundError(
        f"cannot locate {rel_stem}.olean in lean_paths={[str(p) for p in search_paths]}"
    )


@dataclass(frozen=True)
class ManifestPin:
    """Deterministic SHA-256 manifest pinning upstream .olean artifacts."""

    lean_commit: str
    manifest_sha256: str
    modules: tuple[str, ...]
    files: tuple[tuple[str, str], ...]

    @classmethod
    def from_paths(
        cls,
        lean_paths: Sequence[str | Path],
        modules: Sequence[str],
        *,
        lean_commit: str = LEAN_COMMIT,
    ) -> ManifestPin:
        resolved_paths = tuple(Path(p) for p in lean_paths)
        unique_modules = tuple(sorted(set(modules)))
        if not unique_modules:
            raise ValueError("at least one pinned module is required")
        entries: dict[str, str] = {}
        for mod in unique_modules:
            for rel_key, fpath in _resolve_module_oleans(resolved_paths, mod):
                entries[rel_key] = file_sha256(fpath)
        sorted_files = tuple(sorted(entries.items()))
        canonical = json.dumps(
            [[k, v] for k, v in sorted_files],
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()
        return cls(
            lean_commit=lean_commit,
            manifest_sha256=digest,
            modules=unique_modules,
            files=sorted_files,
        )


def compute_manifest_sha256(
    lean_paths: Sequence[str | Path], modules: Sequence[str]
) -> str:
    """Deterministically hash pinned .olean/.olean.private/.olean.server files."""
    return ManifestPin.from_paths(lean_paths, modules).manifest_sha256


@dataclass(frozen=True)
class StoredRef:
    """Reference to an immutable Stored.B_<id>.olean block overlaid in Lean."""

    block_id: str
    mod_name: str
    const_name: str
    olean_path: str
    sha256: str

    def __post_init__(self) -> None:
        if not self.block_id or not self.mod_name or not self.const_name:
            raise ValueError("StoredRef requires non-empty block_id, mod_name, const_name")
        if not self.olean_path:
            raise ValueError("StoredRef requires non-empty olean_path")
        if not is_hex64(self.sha256):
            raise ValueError(f"StoredRef sha256 must be 64 lowercase hex chars: {self.sha256!r}")

    def to_wire(self) -> dict[str, str]:
        return {
            "block_id": self.block_id,
            "mod_name": self.mod_name,
            "const_name": self.const_name,
            "olean_path": self.olean_path,
            "sha256": self.sha256,
        }

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> StoredRef:
        if not isinstance(raw, Mapping):
            raise ProtocolError("StoredRef must be a JSON object")
        return cls(
            block_id=str(raw["block_id"]),
            mod_name=str(raw["mod_name"]),
            const_name=str(raw["const_name"]),
            olean_path=str(raw["olean_path"]),
            sha256=str(raw["sha256"]),
        )


@dataclass(frozen=True)
class ProbeItem:
    """One speculative tactic probe item inside a PROBE_BATCH request."""

    raw: str
    script: str
    allowed: tuple[str, ...] = ()
    held: tuple[str, ...] = ()
    retired: tuple[str, ...] = ()
    route: tuple[tuple[str, int], ...] = ()
    preview: bool = False
    enable_omega: bool = False
    enable_case_support: bool = False

    def to_wire(self) -> dict[str, Any]:
        wire: dict[str, Any] = {
            "raw": self.raw,
            "allowed": list(self.allowed),
            "held": list(self.held),
            "route": [[step_pre, int(step_idx)] for step_pre, step_idx in self.route],
            "script": self.script,
            "preview": bool(self.preview),
            "enable_omega": bool(self.enable_omega),
        }
        if self.retired:
            wire["retired"] = list(self.retired)
        if self.enable_case_support:
            wire["enable_case_support"] = True
        return wire


@dataclass(frozen=True)
class ProbeResult:
    """Result for one item returned by vbm-probe-daemon PROBE_BATCH."""

    ok: bool
    elapsed_ns: int = 0
    feedback: str | None = None
    goals: tuple[dict[str, Any], ...] = ()
    deps: tuple[str, ...] = ()
    direct: tuple[str, ...] = ()
    transitive: tuple[str, ...] = ()
    axioms: tuple[str, ...] = ()
    closure: int | None = None
    type_hash: str | None = None
    body_hash: str | None = None

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> ProbeResult:
        if not isinstance(raw, Mapping) or type(raw.get("ok")) is not bool:
            raise ProtocolError("ProbeResult requires boolean 'ok'")
        elapsed = raw.get("elapsed_ns", 0)
        if type(elapsed) is not int or elapsed < 0:
            raise ProtocolError("ProbeResult 'elapsed_ns' must be non-negative int")
        goals_raw = raw.get("goals")
        goals: tuple[dict[str, Any], ...] = ()
        if goals_raw is not None:
            if not isinstance(goals_raw, list) or not all(
                isinstance(g, dict) for g in goals_raw
            ):
                raise ProtocolError("ProbeResult 'goals' must be a list of objects")
            goals = tuple(goals_raw)
        closure = raw.get("closure")
        if closure is not None and type(closure) is not int:
            raise ProtocolError("ProbeResult 'closure' must be int or null")
        return cls(
            ok=raw["ok"],
            elapsed_ns=elapsed,
            feedback=_opt_str(raw.get("feedback"), "feedback"),
            goals=goals,
            deps=_opt_str_tuple(raw.get("deps"), "deps"),
            direct=_opt_str_tuple(raw.get("direct"), "direct"),
            transitive=_opt_str_tuple(raw.get("transitive"), "transitive"),
            axioms=_opt_str_tuple(raw.get("axioms"), "axioms"),
            closure=closure,
            type_hash=_opt_str(raw.get("type_hash"), "type_hash"),
            body_hash=_opt_str(raw.get("body_hash"), "body_hash"),
        )


@dataclass(frozen=True)
class AuditRequest:
    """Supervisor-owned independent T0 AUDIT_AND_EMIT request."""

    authorized_stored: tuple[StoredRef, ...]
    raw: str
    ident: str
    block_id: str
    mod_name: str
    base_import: str
    direct_stored_mods: tuple[str, ...]
    out_olean: str
    allowed: tuple[str, ...]
    held: tuple[str, ...]
    retired: tuple[str, ...]
    permitted_prefix: tuple[str, ...]
    script: str
    permitted_prefix_prefixes: tuple[str, ...] | None = None
    enable_case_support: bool | None = None
    enable_omega: bool | None = None
    is_ref: bool | None = None
    change: bool | None = None
    expand_all: bool | None = None
    rename: tuple[tuple[str, str, bool], ...] | None = None
    expected_type_hash: str | None = None
    expected_body_hash: str | None = None
    expected_deps: tuple[str, ...] | None = None

    def to_wire(self, nonce: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "nonce": nonce,
            "op": "AUDIT_AND_EMIT",
            "authorized_stored": [ref.to_wire() for ref in self.authorized_stored],
            "raw": self.raw,
            "ident": self.ident,
            "block_id": self.block_id,
            "mod_name": self.mod_name,
            "base_import": self.base_import,
            "direct_stored_mods": list(self.direct_stored_mods),
            "out_olean": self.out_olean,
            "allowed": list(self.allowed),
            "held": list(self.held),
            "retired": list(self.retired),
            "permitted_prefix": list(self.permitted_prefix),
            "script": self.script,
        }
        if self.permitted_prefix_prefixes is not None:
            payload["permitted_prefix_prefixes"] = list(self.permitted_prefix_prefixes)
        if self.enable_case_support is not None:
            payload["enable_case_support"] = bool(self.enable_case_support)
        if self.enable_omega is not None:
            payload["enable_omega"] = bool(self.enable_omega)
        if self.is_ref is not None:
            payload["is_ref"] = bool(self.is_ref)
        if self.change is not None:
            payload["change"] = bool(self.change)
        if self.expand_all is not None:
            payload["expand_all"] = bool(self.expand_all)
        if self.rename is not None:
            payload["rename"] = [[a, b, bool(c)] for a, b, c in self.rename]
        if self.expected_type_hash is not None:
            payload["expected_type_hash"] = self.expected_type_hash
        if self.expected_body_hash is not None:
            payload["expected_body_hash"] = self.expected_body_hash
        if self.expected_deps is not None:
            payload["expected_deps"] = list(self.expected_deps)
        return payload


@dataclass(frozen=True)
class AuditResult:
    """Result from vbm-audit-daemon AUDIT_AND_EMIT."""

    ok: bool
    verdict: dict[str, Any] | None
    olean_sha256: str | None
    overlay_size: int
    elab_ns: int
    kernel_ns: int
    emit_ns: int
    elapsed_ns: int
    error: str | None = None
    lean_commit: str = ""
    binary_sha256: str = ""
    base_manifest_sha256: str = ""

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> AuditResult:
        if not isinstance(raw, Mapping) or type(raw.get("ok")) is not bool:
            raise ProtocolError("AuditResult requires boolean 'ok'")
        ok = raw["ok"]
        verdict = raw.get("verdict")
        if ok:
            if not isinstance(verdict, dict) or verdict.get("ok") is not True:
                raise ProtocolError("Accepted AuditResult must contain verdict with ok=true")
            olean_sha = raw.get("olean_sha256")
            if not is_hex64(olean_sha):
                raise ProtocolError("Accepted AuditResult requires 64-hex olean_sha256")
        else:
            if verdict is not None and not isinstance(verdict, dict):
                raise ProtocolError("AuditResult 'verdict' must be object or null")
            olean_sha = _opt_str(raw.get("olean_sha256"), "olean_sha256")
        return cls(
            ok=ok,
            verdict=verdict,
            olean_sha256=olean_sha,
            overlay_size=_nonneg_int(raw.get("overlay_size", 0), "overlay_size"),
            elab_ns=_nonneg_int(raw.get("elab_ns", 0), "elab_ns"),
            kernel_ns=_nonneg_int(raw.get("kernel_ns", 0), "kernel_ns"),
            emit_ns=_nonneg_int(raw.get("emit_ns", 0), "emit_ns"),
            elapsed_ns=_nonneg_int(raw.get("elapsed_ns", 0), "elapsed_ns"),
            error=_opt_str(raw.get("error"), "error"),
            lean_commit=str(raw.get("lean_commit", "")),
            binary_sha256=str(raw.get("binary_sha256", "")),
            base_manifest_sha256=str(raw.get("base_manifest_sha256", "")),
        )


@dataclass(frozen=True)
class RecheckItemResult:
    """Per-key result inside a RECHECK_BATCH response."""

    ok: bool
    key: str
    verdict: dict[str, Any] | None = None
    error: str | None = None
    overlay_size: int | None = None
    kernel_ns: int | None = None

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> RecheckItemResult:
        if (
            not isinstance(raw, Mapping)
            or type(raw.get("ok")) is not bool
            or type(raw.get("key")) is not str
        ):
            raise ProtocolError("RecheckItemResult requires boolean 'ok' and string 'key'")
        verdict = raw.get("verdict")
        if verdict is not None and not isinstance(verdict, dict):
            raise ProtocolError("RecheckItemResult 'verdict' must be object or null")
        overlay = raw.get("overlay_size")
        if overlay is not None and (type(overlay) is not int or overlay < 0):
            raise ProtocolError("RecheckItemResult 'overlay_size' must be non-negative int")
        kernel_ns = raw.get("kernel_ns")
        if kernel_ns is not None and (type(kernel_ns) is not int or kernel_ns < 0):
            raise ProtocolError("RecheckItemResult 'kernel_ns' must be non-negative int")
        return cls(
            ok=raw["ok"],
            key=raw["key"],
            verdict=verdict,
            error=_opt_str(raw.get("error"), "error"),
            overlay_size=overlay,
            kernel_ns=kernel_ns,
        )


@dataclass(frozen=True)
class RecheckResult:
    """Result from vbm-audit-daemon RECHECK_BATCH."""

    ok: bool
    results: tuple[RecheckItemResult, ...] = field(default_factory=tuple)
    absent: tuple[str, ...] = field(default_factory=tuple)
    elapsed_ns: int = 0
    error: str | None = None
    lean_commit: str = ""
    binary_sha256: str = ""
    base_manifest_sha256: str = ""

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> RecheckResult:
        if not isinstance(raw, Mapping) or type(raw.get("ok")) is not bool:
            raise ProtocolError("RecheckResult requires boolean 'ok'")
        items_raw = raw.get("results", [])
        if not isinstance(items_raw, list):
            raise ProtocolError("RecheckResult 'results' must be a list")
        items = tuple(RecheckItemResult.from_wire(it) for it in items_raw)
        return cls(
            ok=raw["ok"],
            results=items,
            absent=_opt_str_tuple(raw.get("absent"), "absent"),
            elapsed_ns=_nonneg_int(raw.get("elapsed_ns", 0), "elapsed_ns"),
            error=_opt_str(raw.get("error"), "error"),
            lean_commit=str(raw.get("lean_commit", "")),
            binary_sha256=str(raw.get("binary_sha256", "")),
            base_manifest_sha256=str(raw.get("base_manifest_sha256", "")),
        )


@dataclass(frozen=True)
class HealthStatus:
    """Result from HEALTH_CHECK on either daemon."""

    ok: bool
    cached_oleans: int
    base_const_count: int
    elab_const_count: int
    elapsed_ns: int
    lean_commit: str
    binary_sha256: str
    base_manifest_sha256: str
    rss_bytes: int | None = None
    requests_served: int | None = None
    error: str | None = None

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> HealthStatus:
        if not isinstance(raw, Mapping) or type(raw.get("ok")) is not bool:
            raise ProtocolError("HealthStatus requires boolean 'ok'")
        rss = raw.get("rss_bytes")
        if rss is not None and (type(rss) is not int or rss < 0):
            raise ProtocolError("HealthStatus 'rss_bytes' must be non-negative int")
        reqs = raw.get("requests_served")
        if reqs is not None and (type(reqs) is not int or reqs < 0):
            raise ProtocolError("HealthStatus 'requests_served' must be non-negative int")
        return cls(
            ok=raw["ok"],
            cached_oleans=_nonneg_int(raw.get("cached_oleans", 0), "cached_oleans"),
            base_const_count=_nonneg_int(raw.get("base_const_count", 0), "base_const_count"),
            elab_const_count=_nonneg_int(raw.get("elab_const_count", 0), "elab_const_count"),
            elapsed_ns=_nonneg_int(raw.get("elapsed_ns", 0), "elapsed_ns"),
            lean_commit=str(raw.get("lean_commit", "")),
            binary_sha256=str(raw.get("binary_sha256", "")),
            base_manifest_sha256=str(raw.get("base_manifest_sha256", "")),
            rss_bytes=rss,
            requests_served=reqs,
            error=_opt_str(raw.get("error"), "error"),
        )


def _opt_str(val: Any, name: str) -> str | None:
    if val is None:
        return None
    if type(val) is not str:
        raise ProtocolError(f"field {name!r} must be string or null")
    return val


def _opt_str_tuple(val: Any, name: str) -> tuple[str, ...]:
    if val is None:
        return ()
    if not isinstance(val, list) or not all(type(x) is str for x in val):
        raise ProtocolError(f"field {name!r} must be a list of strings")
    return tuple(val)


def _nonneg_int(val: Any, name: str) -> int:
    if type(val) is not int or val < 0:
        raise ProtocolError(f"field {name!r} must be a non-negative int")
    return val


def remaining_seconds(deadline: float) -> float:
    """Validate a finite monotonic deadline and return remaining seconds."""
    if type(deadline) not in (int, float) or not math.isfinite(deadline):
        raise ValueError("expected a finite monotonic deadline")
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Lean deadline expired")
    return left


def encode_frame(
    payload: Mapping[str, Any], *, max_bytes: int = MAX_FRAME_BYTES
) -> bytes:
    """Serialize a JSON object with 4-byte big-endian uint32 length prefix."""
    if not isinstance(payload, Mapping):
        raise ProtocolError("frame payload must be a JSON object")
    try:
        body = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"cannot serialize JSON frame: {exc}") from exc
    if not body:
        raise ProtocolError("empty frame payload")
    if len(body) > max_bytes:
        raise FrameTooLargeError(
            f"outgoing frame {len(body)} bytes exceeds limit {max_bytes}"
        )
    return _HEADER_STRUCT.pack(len(body)) + body


def decode_frame_body(
    body: bytes, *, max_bytes: int = MAX_FRAME_BYTES
) -> dict[str, Any]:
    """Decode UTF-8 JSON object from raw frame body bytes."""
    if not body:
        raise ProtocolError("empty frame body")
    if len(body) > max_bytes:
        raise FrameTooLargeError(
            f"incoming frame {len(body)} bytes exceeds limit {max_bytes}"
        )
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"malformed JSON frame body: {exc}") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("decoded frame body must be a JSON object")
    return obj


def decode_frame(
    raw: bytes, *, max_bytes: int = MAX_FRAME_BYTES
) -> tuple[dict[str, Any], bytes]:
    """Decode one length-prefixed frame from raw bytes, returning (obj, rest)."""
    if len(raw) < 4:
        raise ProtocolError("truncated 4-byte length header")
    (body_len,) = _HEADER_STRUCT.unpack_from(raw, 0)
    if body_len == 0:
        raise ProtocolError("zero-length frame header")
    if body_len > max_bytes:
        raise FrameTooLargeError(
            f"incoming frame {body_len} bytes exceeds limit {max_bytes}"
        )
    total = 4 + body_len
    if len(raw) < total:
        raise ProtocolError(
            f"truncated frame body: expected {body_len} bytes, got {len(raw) - 4}"
        )
    return decode_frame_body(raw[4:total], max_bytes=max_bytes), raw[total:]


def exchange_frame(
    stdin_obj: Any,
    stdout_obj: Any,
    request: Mapping[str, Any],
    deadline: float,
    *,
    max_bytes: int = MAX_FRAME_BYTES,
) -> dict[str, Any]:
    """Perform one non-blocking length-framed request/reply RPC under a monotonic deadline.

    Hardens dev.7's warm.py:_exchange for binary 4-byte big-endian length framing:
    - Enforces MAX_FRAME_BYTES before reading oversized bodies.
    - Handles partial writes and partial reads across arbitrary chunk boundaries.
    - Rejects unsolicited early replies, trailing bytes, zero-length frames, and EOF.
    """
    remaining_seconds(deadline)
    frame = encode_frame(request, max_bytes=max_bytes)
    pending = memoryview(frame)
    buf = bytearray()
    expected_body_len: int | None = None

    with selectors.DefaultSelector() as selector:
        selector.register(stdin_obj, selectors.EVENT_WRITE, data="stdin")
        selector.register(stdout_obj, selectors.EVENT_READ, data="stdout")
        while True:
            left = remaining_seconds(deadline)
            events = selector.select(left)
            if not events:
                raise TimeoutError("Lean deadline expired")
            for key, _ in events:
                if key.data == "stdin":
                    try:
                        written = os.write(key.fd, pending)
                    except BlockingIOError:
                        continue
                    except (BrokenPipeError, ConnectionResetError, OSError) as exc:
                        raise DaemonProcessError("Lean daemon closed stdin") from exc
                    if written == 0:
                        raise DaemonProcessError("Lean daemon stdin write returned 0")
                    pending = pending[written:]
                    if not pending:
                        selector.unregister(stdin_obj)
                    continue

                try:
                    chunk = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    raise DaemonProcessError("Lean daemon stdout read error") from exc
                if not chunk:
                    raise DaemonProcessError("Lean daemon exited unexpectedly")
                buf.extend(chunk)

                if expected_body_len is None and len(buf) >= 4:
                    (body_len,) = _HEADER_STRUCT.unpack_from(buf, 0)
                    if body_len == 0:
                        raise ProtocolError("zero-length frame from Lean daemon")
                    if body_len > max_bytes:
                        raise FrameTooLargeError(
                            f"Lean reply frame {body_len} bytes exceeds limit {max_bytes}"
                        )
                    expected_body_len = body_len

                if expected_body_len is not None:
                    total_len = 4 + expected_body_len
                    if len(buf) > total_len:
                        raise ProtocolError(
                            "unexpected trailing bytes after Lean reply frame"
                        )
                    if len(buf) == total_len:
                        if pending:
                            raise ProtocolError(
                                "Lean daemon replied before request write completed"
                            )
                        return decode_frame_body(
                            bytes(buf[4:total_len]), max_bytes=max_bytes
                        )
                elif len(buf) > max_bytes + 4:
                    raise FrameTooLargeError("Lean reply exceeded buffer cap")
