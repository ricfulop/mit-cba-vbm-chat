"""Two-process persistent Lean 4.37.1 supervisor pool and local trial path for VBM v9.

Enforces the Process Separation Invariant:
- vbm-probe-daemon (OS process 1): untrusted read-only tactic elaboration & probing.
- vbm-audit-daemon (OS process 2): isolated T0 kernel verifier & Stored.B_<id>.olean emitter.
- vbm-recheck (one-shot OS process): fresh offline -t0 bank/export audit.

Hardens dev.7 warm.py process lifecycle with:
- 4-byte big-endian length-framed RPC + 4 MiB limit
- Per-RPC 128-bit nonce + lean_commit + binary_sha256 + base_manifest_sha256 attestation
- Process-group SIGKILL cleanup with Darwin EPERM disappearance confirmation
- Automatic clean respawn on timeout, crash, or RSS cap
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile
import threading
import time
from typing import Any, Literal

from .cslib import (
    CslibOverlay,
    build_lean_paths_with_cslib,
    discover_cslib_overlay,
    module_hints_cslib,
    resolve_cslib_overlay_dir,
)
from .protocol import (
    ALLOWED_AXIOMS,
    LEAN_COMMIT,
    MAX_FRAME_BYTES,
    AuditInfraError,
    AuditRequest,
    AuditResult,
    DaemonAttestationError,
    DaemonProcessError,
    HealthStatus,
    ProbeInfraError,
    ProbeItem,
    ProbeResult,
    ProtocolError,
    RecheckResult,
    StoredRef,
    compute_manifest_sha256,
    exchange_frame,
    file_sha256,
    remaining_seconds,
    resolve_bin_dir,
    resolve_sysroot,
    toolchain_from_sysroot,
)
from .store import (
    BlockAdmission,
    IncrementalVbmStore,
    StoredBlock,
    UnauthorizedBlockError,
    compute_content_hash,
    make_block_id,
    mod_name_for_block_id,
)
from .telemetry import (
    CacheAndServing,
    SpanRecorder,
    TrialCounts,
    TrialTelemetryV8,
)
from .turbo_lean import (
    FalsifyOutcome,
    QuarantineReport,
    SpecAuditOutcome,
    TurboLeanGate,
    statement_to_theorem_snippet,
)

DEFAULT_RSS_LIMIT_BYTES = 12 * 1024 * 1024 * 1024  # 12 GiB (Mathlib dual-env baseline is ~4-6 GiB)
DEFAULT_MAX_REQUESTS_BEFORE_RECYCLE = 5000
DEFAULT_RPC_TIMEOUT_S = 120.0
DEFAULT_STARTUP_TIMEOUT_S = 120.0


def _read_process_rss_bytes(pid: int) -> int | None:
    """Best-effort portable RSS query for idle-boundary recycling."""
    proc_statm = Path(f"/proc/{pid}/statm")
    if proc_statm.is_file():
        try:
            parts = proc_statm.read_text().split()
            if len(parts) >= 2:
                return int(parts[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError):
            return None
    try:
        out = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(pid)],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
        ).strip()
        if out:
            return int(out) * 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def _kill_process_group(proc: subprocess.Popen[Any]) -> tuple[bool, bool]:
    """Signal an unreaped child's process group with SIGKILL, handling Darwin P_WEXIT EPERM.

    Returns (retiring_group_hit, needs_wait). Never signals a child whose returncode is
    already an int (already reaped, PID eligible for reuse). Re-raises PermissionError
    if the child stays live after the bounded exit check.
    """
    if type(proc.returncode) is int:
        return False, False
    try:
        os.killpg(proc.pid, signal.SIGKILL)
        return False, True
    except ProcessLookupError:
        return False, True
    except PermissionError:
        exited = type(proc.poll()) is int
        if not exited:
            try:
                exited = type(proc.wait(timeout=1.0)) is int
            except subprocess.TimeoutExpired:
                exited = False
        if not exited:
            raise
        return True, False


def _build_lean_env(
    *,
    sysroot: Path,
    lean_paths: Sequence[Path],
    lean_commit: str,
    manifest_sha256: str,
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    bin_dir = sysroot / "bin"
    env: dict[str, str] = {
        "PATH": f"{bin_dir}:{os.defpath}",
        "HOME": str(Path.home()),
        "LANG": "en_US.UTF-8",
        "LEAN_SYSROOT": str(sysroot),
        "LEAN_PATH": ":".join(str(p) for p in lean_paths),
        "LEAN_NUM_THREADS": "1",
        "VBM_LEAN_COMMIT": lean_commit,
        "VBM_BASE_MANIFEST_SHA256": manifest_sha256,
    }
    if extra_env:
        env.update(extra_env)
    return env


class LeanDaemonProcess:
    """Lifecycle manager for one persistent native Lean 4.37.1 daemon process."""

    def __init__(
        self,
        *,
        role: Literal["probe", "audit"],
        binary_path: str | Path,
        argv_extra: Sequence[str],
        expected_lean_commit: str = LEAN_COMMIT,
        expected_manifest_sha256: str,
        expected_binary_sha256: str | None = None,
        lean_paths: Sequence[str | Path] = (),
        sysroot: str | Path | None = None,
        cwd: str | Path | None = None,
        stderr_log_path: str | Path | None = None,
        rss_limit_bytes: int = DEFAULT_RSS_LIMIT_BYTES,
        max_requests_before_recycle: int = DEFAULT_MAX_REQUESTS_BEFORE_RECYCLE,
        max_frame_bytes: int = MAX_FRAME_BYTES,
        handshake_on_start: bool = True,
        rss_probe: Callable[[int], int | None] | None = None,
        extra_env: Mapping[str, str] | None = None,
    ) -> None:
        if role not in ("probe", "audit"):
            raise ValueError(f"role must be 'probe' or 'audit', got {role!r}")
        self.role = role
        self.binary_path = Path(binary_path).resolve()
        self.argv_extra = tuple(str(a) for a in argv_extra)
        self.expected_lean_commit = expected_lean_commit
        self.expected_manifest_sha256 = expected_manifest_sha256
        self.expected_binary_sha256 = (
            expected_binary_sha256
            if expected_binary_sha256 is not None
            else file_sha256(self.binary_path)
        )
        self.lean_paths = tuple(Path(p) for p in lean_paths)
        self.sysroot = resolve_sysroot(sysroot)
        self.cwd = Path(cwd).resolve() if cwd is not None else None
        self.stderr_log_path = Path(stderr_log_path) if stderr_log_path is not None else None
        self.rss_limit_bytes = int(rss_limit_bytes)
        self.max_requests_before_recycle = int(max_requests_before_recycle)
        self.max_frame_bytes = int(max_frame_bytes)
        self.handshake_on_start = bool(handshake_on_start)
        self._rss_probe = rss_probe if rss_probe is not None else _read_process_rss_bytes
        self._extra_env = dict(extra_env) if extra_env else None

        self._proc: subprocess.Popen[bytes] | None = None
        self._stderr_fh: Any = None
        self._retiring_group: int | None = None
        self._lock = threading.Lock()
        self._requests_served: int = 0
        self._spawn_count: int = 0
        self._last_rss_bytes: int | None = None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def requests_served(self) -> int:
        return self._requests_served

    @property
    def spawn_count(self) -> int:
        return self._spawn_count

    def _infra_error_cls(self) -> type[DaemonProcessError]:
        return ProbeInfraError if self.role == "probe" else AuditInfraError

    def __enter__(self) -> LeanDaemonProcess:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._stop()
            self._confirm_exit(time.monotonic() + 1.0)

    def _confirm_exit(self, deadline: float) -> None:
        """Wait for a retiring process group to vanish without signaling a reused PGID.

        Preserves dev.7 warm.py:88-105 Darwin transient EPERM handling.
        """
        until = time.monotonic() + 1.0
        while self._retiring_group is not None:
            left = remaining_seconds(deadline)
            try:
                os.killpg(self._retiring_group, 0)
            except ProcessLookupError:
                self._retiring_group = None
            except PermissionError:
                delay = min(left, until - time.monotonic())
                if delay <= 0:
                    raise
                time.sleep(min(0.01, delay))
            else:
                raise PermissionError("previous Lean process group still exists")

    def _stop(self) -> None:
        proc, self._proc = self._proc, None
        stderr_fh, self._stderr_fh = self._stderr_fh, None
        self._requests_served = 0
        self._last_rss_bytes = None
        if proc is None:
            if stderr_fh is not None:
                stderr_fh.close()
            return
        should_wait = False
        try:
            retiring, should_wait = _kill_process_group(proc)
            if retiring:
                self._retiring_group = proc.pid
        except PermissionError:
            self._retiring_group = proc.pid
            raise
        finally:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
            if stderr_fh is not None:
                try:
                    stderr_fh.close()
                except OSError:
                    pass
            if should_wait and type(proc.returncode) is not int:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    def _start(self, deadline: float) -> None:
        remaining_seconds(deadline)
        env = _build_lean_env(
            sysroot=self.sysroot,
            lean_paths=self.lean_paths,
            lean_commit=self.expected_lean_commit,
            manifest_sha256=self.expected_manifest_sha256,
            extra_env=self._extra_env,
        )
        cmd = [str(self.binary_path), *self.argv_extra]
        stderr_target: Any = subprocess.DEVNULL
        stderr_fh = None
        if self.stderr_log_path is not None:
            self.stderr_log_path.parent.mkdir(parents=True, exist_ok=True)
            stderr_fh = self.stderr_log_path.open("ab")
            stderr_target = stderr_fh
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=self.cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr_target,
                start_new_session=True,
                bufsize=0,
            )
            assert proc.stdin is not None and proc.stdout is not None
            os.set_blocking(proc.stdin.fileno(), False)
            os.set_blocking(proc.stdout.fileno(), False)
        except BaseException:
            if stderr_fh is not None:
                stderr_fh.close()
            raise
        self._proc = proc
        self._stderr_fh = stderr_fh
        self._requests_served = 0
        self._last_rss_bytes = None
        self._spawn_count += 1

    def _validate_envelope(self, reply: Mapping[str, Any], nonce: str) -> None:
        if not isinstance(reply, Mapping):
            raise DaemonAttestationError("Lean reply is not a JSON object")
        if reply.get("nonce") != nonce:
            raise DaemonAttestationError(
                f"nonce mismatch: expected {nonce!r}, got {reply.get('nonce')!r}"
            )
        if reply.get("lean_commit") != self.expected_lean_commit:
            raise DaemonAttestationError(
                f"lean_commit mismatch: expected {self.expected_lean_commit!r}, "
                f"got {reply.get('lean_commit')!r}"
            )
        if reply.get("binary_sha256") != self.expected_binary_sha256:
            raise DaemonAttestationError(
                f"binary_sha256 mismatch: expected {self.expected_binary_sha256!r}, "
                f"got {reply.get('binary_sha256')!r}"
            )
        if reply.get("base_manifest_sha256") != self.expected_manifest_sha256:
            raise DaemonAttestationError(
                f"base_manifest_sha256 mismatch: expected {self.expected_manifest_sha256!r}, "
                f"got {reply.get('base_manifest_sha256')!r}"
            )
        if type(reply.get("ok")) is not bool:
            raise ProtocolError("Lean reply missing boolean 'ok'")
        if "elapsed_ns" in reply:
            ens = reply["elapsed_ns"]
            if type(ens) is not int or ens < 0:
                raise ProtocolError("Lean reply 'elapsed_ns' must be non-negative int")

    def _exchange_once(
        self, op: str, body: Mapping[str, Any], deadline: float
    ) -> dict[str, Any]:
        assert self._proc is not None
        nonce = secrets.token_hex(16)
        req = dict(body)
        req["nonce"] = nonce
        req["op"] = op
        reply = exchange_frame(
            self._proc.stdin,
            self._proc.stdout,
            req,
            deadline,
            max_bytes=self.max_frame_bytes,
        )
        self._validate_envelope(reply, nonce)
        if self._proc.poll() is not None:
            raise self._infra_error_cls()(f"{self.role} daemon exited after reply")
        self._requests_served += 1
        rss = reply.get("rss_bytes")
        if type(rss) is int and rss >= 0:
            self._last_rss_bytes = rss
        return reply

    def _needs_recycle(self) -> bool:
        if self._proc is None or self._proc.poll() is not None:
            return False
        if self._requests_served >= self.max_requests_before_recycle:
            return True
        if self.rss_limit_bytes > 0:
            rss = self._last_rss_bytes
            if rss is None:
                rss = self._rss_probe(self._proc.pid)
                self._last_rss_bytes = rss
            if rss is not None and rss > self.rss_limit_bytes:
                return True
        return False

    def maybe_recycle(self, deadline: float | None = None) -> bool:
        """Cleanly stop the daemon at an idle boundary if RSS or request cap exceeded."""
        with self._lock:
            if not self._needs_recycle():
                return False
            self._stop()
            self._confirm_exit(
                time.monotonic() + 1.0 if deadline is None else deadline
            )
            return True

    def call(
        self,
        op: str,
        body: Mapping[str, Any],
        *,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """Execute one attested framed RPC against this persistent daemon."""
        eff_deadline = (
            time.monotonic() + DEFAULT_RPC_TIMEOUT_S if deadline is None else deadline
        )
        remaining_seconds(eff_deadline)
        if not self._lock.acquire(blocking=False):
            raise RuntimeError(f"Lean {self.role} daemon is busy")
        try:
            remaining_seconds(eff_deadline)
            if self._needs_recycle():
                self._stop()
            just_started = False
            if self._proc is None or self._proc.poll() is not None:
                self._stop()
                self._confirm_exit(eff_deadline)
                remaining_seconds(eff_deadline)
                self._start(eff_deadline)
                just_started = True
            if just_started and self.handshake_on_start and op != "HEALTH_CHECK":
                hc = self._exchange_once("HEALTH_CHECK", {}, eff_deadline)
                if hc.get("ok") is not True:
                    raise DaemonAttestationError(
                        f"{self.role} daemon startup HEALTH_CHECK failed: {hc.get('error')}"
                    )
            reply = self._exchange_once(op, body, eff_deadline)
            remaining_seconds(eff_deadline)
            return reply
        except TimeoutError:
            self._stop()
            raise
        except DaemonAttestationError:
            self._stop()
            raise
        except (DaemonProcessError, ProtocolError, OSError) as exc:
            self._stop()
            if isinstance(exc, (ProbeInfraError, AuditInfraError)):
                raise
            raise self._infra_error_cls()(
                f"Lean {self.role} daemon RPC {op!r} failed: {exc}"
            ) from exc
        except BaseException:
            self._stop()
            raise
        finally:
            self._lock.release()

    def health_check(self, *, deadline: float | None = None) -> HealthStatus:
        raw = self.call("HEALTH_CHECK", {}, deadline=deadline)
        return HealthStatus.from_wire(raw)


class VbmLeanVerifierPool:
    """Coordinates two strictly separated OS daemons (Probe + Audit) and offline vbm-recheck."""

    def __init__(
        self,
        *,
        elab_mod: str,
        kernel_base_mods: Sequence[str],
        manifest_sha256: str,
        lean_paths: Sequence[str | Path],
        bin_dir: str | Path | None = None,
        sysroot: str | Path | None = None,
        lean_commit: str = LEAN_COMMIT,
        prune_held: Sequence[str] = (),
        cwd: str | Path | None = None,
        log_dir: str | Path | None = None,
        probe_binary: str | Path | None = None,
        audit_binary: str | Path | None = None,
        recheck_binary: str | Path | None = None,
        rss_limit_bytes: int = DEFAULT_RSS_LIMIT_BYTES,
        max_requests_before_recycle: int = DEFAULT_MAX_REQUESTS_BEFORE_RECYCLE,
        handshake_on_start: bool = True,
        cslib_overlay_dir: str | Path | None = None,
        cslib_overlay: CslibOverlay | None = None,
        auto_discover_cslib: bool = False,
        require_cslib_toolchain_match: bool = True,
    ) -> None:
        self.elab_mod = elab_mod
        self.kernel_base_mods = tuple(kernel_base_mods)
        self.kernel_base_mods_csv = ",".join(self.kernel_base_mods)
        self.manifest_sha256 = manifest_sha256
        self.sysroot = resolve_sysroot(sysroot)

        resolved_overlay: CslibOverlay | None = cslib_overlay
        if resolved_overlay is not None:
            expected_tc = toolchain_from_sysroot(self.sysroot)
            if require_cslib_toolchain_match and (
                not resolved_overlay.lean_toolchain
                or resolved_overlay.lean_toolchain.lower() != expected_tc.lower()
            ):
                raise ValueError(
                    f"CSLib overlay toolchain mismatch: overlay {resolved_overlay.root} is pinned to "
                    f"{resolved_overlay.lean_toolchain!r}, expected {expected_tc!r}"
                )
        else:
            wants_cslib = (
                cslib_overlay_dir is not None
                or auto_discover_cslib
                or module_hints_cslib(elab_mod)
                or any(module_hints_cslib(m) for m in self.kernel_base_mods)
            )
            if wants_cslib:
                ov_dir = resolve_cslib_overlay_dir(cslib_overlay_dir)
                if ov_dir is not None:
                    resolved_overlay = discover_cslib_overlay(
                        ov_dir,
                        lean_toolchain=toolchain_from_sysroot(self.sysroot),
                        require_toolchain_match=require_cslib_toolchain_match,
                    )
                elif cslib_overlay_dir is not None:
                    raise FileNotFoundError(
                        f"CSLib overlay directory not found: {cslib_overlay_dir}"
                    )
        self.cslib_overlay: CslibOverlay | None = resolved_overlay
        if self.cslib_overlay is not None:
            self.lean_paths = build_lean_paths_with_cslib(
                lean_paths,
                self.cslib_overlay,
                sysroot=self.sysroot,
                include_sysroot=False,
            )
        else:
            self.lean_paths = tuple(Path(p) for p in lean_paths)
        self.lean_commit = lean_commit
        self.prune_held = tuple(prune_held)
        self.cwd = Path(cwd).resolve() if cwd is not None else None

        bdir = resolve_bin_dir(bin_dir)
        self.probe_binary = (
            Path(probe_binary).resolve()
            if probe_binary is not None
            else (bdir / "vbm-probe-daemon").resolve()
        )
        self.audit_binary = (
            Path(audit_binary).resolve()
            if audit_binary is not None
            else (bdir / "vbm-audit-daemon").resolve()
        )
        self.recheck_binary = (
            Path(recheck_binary).resolve()
            if recheck_binary is not None
            else (bdir / "vbm-recheck").resolve()
        )
        if self.probe_binary == self.audit_binary:
            raise ValueError(
                "process separation invariant violated: probe and audit binaries must be distinct"
            )

        probe_sha = file_sha256(self.probe_binary)
        audit_sha = file_sha256(self.audit_binary)

        probe_args = [
            self.elab_mod,
            self.lean_commit,
            self.manifest_sha256,
            probe_sha,
        ]
        audit_args = [
            self.elab_mod,
            self.kernel_base_mods_csv,
            self.lean_commit,
            self.manifest_sha256,
            audit_sha,
        ]
        if self.prune_held:
            audit_args.extend(["--prune-held", ",".join(self.prune_held)])

        probe_log = Path(log_dir) / "vbm-probe-daemon.stderr.log" if log_dir else None
        audit_log = Path(log_dir) / "vbm-audit-daemon.stderr.log" if log_dir else None

        self.probe_daemon = LeanDaemonProcess(
            role="probe",
            binary_path=self.probe_binary,
            argv_extra=probe_args,
            expected_lean_commit=self.lean_commit,
            expected_manifest_sha256=self.manifest_sha256,
            expected_binary_sha256=probe_sha,
            lean_paths=self.lean_paths,
            sysroot=self.sysroot,
            cwd=self.cwd,
            stderr_log_path=probe_log,
            rss_limit_bytes=rss_limit_bytes,
            max_requests_before_recycle=max_requests_before_recycle,
            handshake_on_start=handshake_on_start,
        )
        self.audit_daemon = LeanDaemonProcess(
            role="audit",
            binary_path=self.audit_binary,
            argv_extra=audit_args,
            expected_lean_commit=self.lean_commit,
            expected_manifest_sha256=self.manifest_sha256,
            expected_binary_sha256=audit_sha,
            lean_paths=self.lean_paths,
            sysroot=self.sysroot,
            cwd=self.cwd,
            stderr_log_path=audit_log,
            rss_limit_bytes=rss_limit_bytes,
            max_requests_before_recycle=max_requests_before_recycle,
            handshake_on_start=handshake_on_start,
        )
        self._loaded_lock = threading.Lock()
        self._loaded_spawn: dict[Literal["probe", "audit"], int | None] = {
            "probe": None,
            "audit": None,
        }
        self._loaded_blocks: dict[Literal["probe", "audit"], set[tuple[str, str]]] = {
            "probe": set(),
            "audit": set(),
        }

    @classmethod
    def with_cslib_overlay(
        cls,
        *,
        elab_mod: str,
        kernel_base_mods: Sequence[str],
        cslib_overlay_dir: str | Path | None = None,
        cslib_overlay: CslibOverlay | None = None,
        lean_paths: Sequence[str | Path] = (),
        manifest_sha256: str | None = None,
        manifest_modules: Sequence[str] | None = None,
        sysroot: str | Path | None = None,
        require_cslib_toolchain_match: bool = True,
        **kwargs: Any,
    ) -> VbmLeanVerifierPool:
        """Construct a verifier pool wired with a validated CSLib `.olean` overlay and `LEAN_PATH`.

        When `manifest_sha256` is omitted, deterministically hashes `manifest_modules`
        (defaulting to `[elab_mod, *kernel_base_mods]`) over the merged search paths.
        """
        eff_sysroot = resolve_sysroot(sysroot)
        overlay = (
            cslib_overlay
            if cslib_overlay is not None
            else discover_cslib_overlay(
                cslib_overlay_dir,
                lean_toolchain=toolchain_from_sysroot(eff_sysroot),
                require_toolchain_match=require_cslib_toolchain_match,
            )
        )
        merged_paths = build_lean_paths_with_cslib(
            lean_paths,
            overlay,
            sysroot=eff_sysroot,
            include_sysroot=True,
        )
        eff_manifest_sha = manifest_sha256
        if eff_manifest_sha is None:
            if manifest_modules is not None:
                mods = list(manifest_modules)
            else:
                mods = [
                    m.strip()
                    for m in (*elab_mod.split(","), *kernel_base_mods)
                    if m.strip()
                ]
            eff_manifest_sha = compute_manifest_sha256(merged_paths, mods)
        return cls(
            elab_mod=elab_mod,
            kernel_base_mods=kernel_base_mods,
            manifest_sha256=eff_manifest_sha,
            lean_paths=merged_paths,
            sysroot=eff_sysroot,
            cslib_overlay=overlay,
            require_cslib_toolchain_match=require_cslib_toolchain_match,
            **kwargs,
        )

    def _clear_loaded_blocks(self, role: Literal["probe", "audit"]) -> None:
        with self._loaded_lock:
            self._loaded_spawn[role] = None
            self._loaded_blocks[role].clear()

    def _record_loaded_blocks(
        self,
        role: Literal["probe", "audit"],
        refs: Sequence[StoredRef],
    ) -> None:
        daemon = self.probe_daemon if role == "probe" else self.audit_daemon
        if not daemon.is_running:
            self._clear_loaded_blocks(role)
            return
        spawn = daemon.spawn_count
        entries = [(ref.block_id, ref.sha256) for ref in refs]
        with self._loaded_lock:
            if self._loaded_spawn[role] != spawn:
                self._loaded_blocks[role].clear()
                self._loaded_spawn[role] = spawn
            self._loaded_blocks[role].update(entries)

    def _live_loaded_blocks(
        self, role: Literal["probe", "audit"]
    ) -> frozenset[tuple[str, str]]:
        daemon = self.probe_daemon if role == "probe" else self.audit_daemon
        if not daemon.is_running:
            self._clear_loaded_blocks(role)
            return frozenset()
        spawn = daemon.spawn_count
        with self._loaded_lock:
            if self._loaded_spawn[role] != spawn:
                self._loaded_blocks[role].clear()
                self._loaded_spawn[role] = None
                return frozenset()
            return frozenset(self._loaded_blocks[role])

    def __enter__(self) -> VbmLeanVerifierPool:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        err: BaseException | None = None
        for role, daemon in (("probe", self.probe_daemon), ("audit", self.audit_daemon)):
            try:
                daemon.close()
            except BaseException as exc:
                if err is None:
                    err = exc
            finally:
                if not daemon.is_running:
                    self._clear_loaded_blocks(role)
        if err is not None:
            raise err

    def assert_process_separation(self) -> None:
        """Verify probe and audit daemons never share an OS PID."""
        p_pid = self.probe_daemon.pid
        a_pid = self.audit_daemon.pid
        if p_pid is not None and a_pid is not None and p_pid == a_pid:
            raise RuntimeError(
                f"process separation invariant violated: shared PID {p_pid}"
            )

    def health_check(
        self, *, deadline: float | None = None
    ) -> tuple[HealthStatus, HealthStatus]:
        eff = time.monotonic() + DEFAULT_STARTUP_TIMEOUT_S if deadline is None else deadline
        p_health = self.probe_daemon.health_check(deadline=eff)
        a_health = self.audit_daemon.health_check(deadline=eff)
        self.assert_process_separation()
        return p_health, a_health

    def probe_batch(
        self,
        items: Sequence[ProbeItem],
        authorized_stored: Sequence[StoredRef] = (),
        *,
        stop_on_first_ok: bool = True,
        deadline: float | None = None,
    ) -> tuple[list[ProbeResult], int]:
        """Run one batched speculative probe on the untrusted vbm-probe-daemon."""
        body = {
            "authorized_stored": [ref.to_wire() for ref in authorized_stored],
            "stop_on_first_ok": bool(stop_on_first_ok),
            "items": [it.to_wire() for it in items],
        }
        try:
            raw = self.probe_daemon.call("PROBE_BATCH", body, deadline=deadline)
        except BaseException:
            if not self.probe_daemon.is_running:
                self._clear_loaded_blocks("probe")
            raise
        self._record_loaded_blocks("probe", authorized_stored)
        self.assert_process_separation()
        if raw.get("ok") is not True:
            raise ProbeInfraError(f"PROBE_BATCH failed: {raw.get('error')}")
        results_raw = raw.get("results")
        if not isinstance(results_raw, list):
            raise ProtocolError("PROBE_BATCH reply missing list 'results'")
        parsed = [ProbeResult.from_wire(item) for item in results_raw]
        return parsed, int(raw.get("elapsed_ns", 0))

    def audit_and_emit(
        self,
        request: AuditRequest,
        *,
        deadline: float | None = None,
    ) -> AuditResult:
        """Run independent T0 kernel audit and Stored.B_<id>.olean emission on vbm-audit-daemon."""
        out_path = Path(request.out_olean)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        def _cleanup_tmps() -> None:
            for tmp_file in out_path.parent.glob(out_path.name + ".tmp*"):
                tmp_file.unlink(missing_ok=True)

        body = request.to_wire(nonce="")
        body.pop("nonce", None)
        body.pop("op", None)
        try:
            raw = self.audit_daemon.call("AUDIT_AND_EMIT", body, deadline=deadline)
        except BaseException:
            if not self.audit_daemon.is_running:
                self._clear_loaded_blocks("audit")
            _cleanup_tmps()
            raise
        finally:
            _cleanup_tmps()

        self._record_loaded_blocks("audit", request.authorized_stored)
        self.assert_process_separation()
        res = AuditResult.from_wire(raw)
        if not res.ok:
            return res

        # Supervisor belt-and-suspenders verification of T0 axioms, disk digest, and probe cross-check
        verdict = res.verdict or {}
        axioms = verdict.get("axioms", [])
        if (
            not isinstance(axioms, list)
            or "sorryAx" in axioms
            or not set(axioms).issubset(ALLOWED_AXIOMS)
        ):
            out_path.unlink(missing_ok=True)
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error=f"supervisor axiom policy rejected axioms={axioms}",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        if not out_path.is_file():
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error=f"emitted .olean missing on disk: {out_path}",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        disk_sha = file_sha256(out_path)
        if disk_sha != res.olean_sha256:
            out_path.unlink(missing_ok=True)
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error=f"emitted .olean SHA-256 mismatch: disk={disk_sha} vs reply={res.olean_sha256}",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        if (
            request.expected_type_hash is not None
            and verdict.get("type_hash") != request.expected_type_hash
        ):
            out_path.unlink(missing_ok=True)
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error="probe vs audit type_hash mismatch",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        if (
            request.expected_body_hash is not None
            and verdict.get("body_hash") != request.expected_body_hash
        ):
            out_path.unlink(missing_ok=True)
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error="probe vs audit body_hash mismatch",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        if request.expected_deps is not None and sorted(
            verdict.get("deps", [])
        ) != sorted(request.expected_deps):
            out_path.unlink(missing_ok=True)
            return AuditResult(
                ok=False,
                verdict=None,
                olean_sha256=None,
                overlay_size=res.overlay_size,
                elab_ns=res.elab_ns,
                kernel_ns=res.kernel_ns,
                emit_ns=res.emit_ns,
                elapsed_ns=res.elapsed_ns,
                error="probe vs audit deps mismatch",
                lean_commit=res.lean_commit,
                binary_sha256=res.binary_sha256,
                base_manifest_sha256=res.base_manifest_sha256,
            )

        return res

    def recheck_batch(
        self,
        authorized_stored: Sequence[StoredRef],
        keys: Sequence[str],
        *,
        held: Sequence[str] = (),
        retired: Sequence[str] = (),
        permitted_prefix: Sequence[str] = (),
        permitted_prefix_prefixes: Sequence[str] | None = None,
        enable_case_support: bool | None = None,
        deadline: float | None = None,
    ) -> RecheckResult:
        """Recheck one or more disk-backed Stored.B_<id>.olean modules on vbm-audit-daemon."""
        body: dict[str, Any] = {
            "authorized_stored": [ref.to_wire() for ref in authorized_stored],
            "keys": list(keys),
            "held": list(held),
            "retired": list(retired),
            "permitted_prefix": list(permitted_prefix),
        }
        if permitted_prefix_prefixes is not None:
            body["permitted_prefix_prefixes"] = list(permitted_prefix_prefixes)
        if enable_case_support is not None:
            body["enable_case_support"] = bool(enable_case_support)
        try:
            raw = self.audit_daemon.call("RECHECK_BATCH", body, deadline=deadline)
        except BaseException:
            if not self.audit_daemon.is_running:
                self._clear_loaded_blocks("audit")
            raise
        self._record_loaded_blocks("audit", authorized_stored)
        self.assert_process_separation()
        return RecheckResult.from_wire(raw)

    def run_offline_recheck(
        self,
        spec: Mapping[str, Any],
        *,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """Run vbm-recheck in a fresh one-shot OS process with zero inherited daemon state."""
        eff_deadline = (
            time.monotonic() + DEFAULT_RPC_TIMEOUT_S if deadline is None else deadline
        )
        left = remaining_seconds(eff_deadline)
        env = _build_lean_env(
            sysroot=self.sysroot,
            lean_paths=self.lean_paths,
            lean_commit=self.lean_commit,
            manifest_sha256=self.manifest_sha256,
        )
        with tempfile.TemporaryDirectory(prefix="vbm-v9-recheck-") as tmpdir:
            spec_path = Path(tmpdir) / "spec.json"
            spec_path.write_text(
                json.dumps(spec, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                encoding="utf-8",
            )
            cmd = [
                str(self.recheck_binary),
                self.elab_mod,
                self.kernel_base_mods_csv,
                self.lean_commit,
                self.manifest_sha256,
                str(spec_path),
            ]
            if self.prune_held:
                cmd.extend(["--prune-held", ",".join(self.prune_held)])
            proc = subprocess.Popen(
                cmd,
                cwd=self.cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                text=True,
            )
            try:
                stdout, stderr = proc.communicate(timeout=left)
            except subprocess.TimeoutExpired as exc:
                _, should_wait = _kill_process_group(proc)
                if should_wait and type(proc.returncode) is not int:
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                raise TimeoutError("vbm-recheck deadline expired") from exc

            parsed: dict[str, Any] | None = None
            if stdout.strip():
                try:
                    obj = json.loads(stdout)
                    if isinstance(obj, dict) and type(obj.get("ok")) is bool:
                        parsed = obj
                except json.JSONDecodeError:
                    parsed = None

            if parsed is None:
                if proc.returncode != 0:
                    raise AuditInfraError(
                        f"vbm-recheck exited with code {proc.returncode}: "
                        f"{(stderr or stdout).strip()[:800]}"
                    )
                raise ProtocolError(
                    f"vbm-recheck emitted malformed JSON: {stdout[:400]}"
                )
            if proc.returncode != 0 and parsed.get("ok") is True:
                raise AuditInfraError(
                    f"vbm-recheck exited with code {proc.returncode} despite ok=true"
                )
            if (
                "lean_commit" in parsed
                and parsed["lean_commit"] != self.lean_commit
            ):
                raise DaemonAttestationError(
                    f"vbm-recheck lean_commit mismatch: {parsed['lean_commit']!r}"
                )
            if (
                "base_manifest_sha256" in parsed
                and parsed["base_manifest_sha256"] != self.manifest_sha256
            ):
                raise DaemonAttestationError(
                    f"vbm-recheck manifest mismatch: {parsed['base_manifest_sha256']!r}"
                )
            return parsed

    def recycle_if_needed(self, *, deadline: float | None = None) -> tuple[bool, bool]:
        """Recycle either daemon cleanly at an idle boundary if RSS/request limits tripped."""
        probe_recycled = self.probe_daemon.maybe_recycle(deadline=deadline)
        if probe_recycled:
            self._clear_loaded_blocks("probe")
        audit_recycled = self.audit_daemon.maybe_recycle(deadline=deadline)
        if audit_recycled:
            self._clear_loaded_blocks("audit")
        return (probe_recycled, audit_recycled)

    def discard_stale_workers(
        self,
        *,
        eligible_blocks: Iterable[tuple[str, str]] | None = None,
        retired_block_ids: Iterable[str] | None = None,
    ) -> tuple[bool, bool]:
        """Close any running daemon whose loaded blocks are retired or no longer eligible."""
        eligible_set = set(eligible_blocks) if eligible_blocks is not None else None
        retired_set = set(retired_block_ids) if retired_block_ids is not None else None

        discarded = [False, False]
        err: BaseException | None = None
        for idx, (role, daemon) in enumerate(
            (("probe", self.probe_daemon), ("audit", self.audit_daemon))
        ):
            loaded = self._live_loaded_blocks(role)
            if not loaded:
                continue
            stale = (
                (eligible_set is None and retired_set is None)
                or (eligible_set is not None and not loaded.issubset(eligible_set))
                or (
                    retired_set is not None
                    and any(bid in retired_set for bid, _ in loaded)
                )
            )
            if not stale:
                continue
            try:
                daemon.close()
                discarded[idx] = True
            except BaseException as exc:
                if err is None:
                    err = exc
            finally:
                if not daemon.is_running:
                    self._clear_loaded_blocks(role)
        if err is not None:
            raise err
        return (discarded[0], discarded[1])


@dataclass(frozen=True)
class TrialOutcome:
    """Complete result of one v8 0-cold-start local trial execution."""

    ok: bool
    block: StoredBlock | None
    winning_script: str | None
    probe_results: tuple[ProbeResult, ...]
    audit_result: AuditResult | None
    recheck_result: RecheckResult | None
    telemetry: TrialTelemetryV8
    error: str | None = None
    spec_audit: SpecAuditOutcome | None = None
    falsify_result: FalsifyOutcome | None = None
    quarantine_report: QuarantineReport | None = None


def execute_trial_local_path(
    pool: VbmLeanVerifierPool,
    store: IncrementalVbmStore,
    *,
    raw: str,
    ident: str,
    family_id: str,
    slot: int,
    statement: str,
    base_import: str,
    visible_names: Sequence[str],
    held: Sequence[str],
    allowed_public: Sequence[str] = (),
    candidate_scripts: Sequence[str] = (),
    include_quick_tactics: bool = True,
    permitted_prefix: Sequence[str] = (),
    permitted_prefix_prefixes: Sequence[str] | None = None,
    enable_case_support: bool = False,
    enable_omega: bool = False,
    verify_disk_readback: bool = True,
    telemetry_meta: Mapping[str, Any] | None = None,
    deadline: float | None = None,
    turbo_lean_gate: TurboLeanGate | None = None,
    turbo_spec_audit: bool = True,
    turbo_reject_trivial: bool = False,
    turbo_falsify_pre_probe: bool = False,
    turbo_falsify_on_fail: bool = True,
    turbo_quarantine: bool = False,
) -> TrialOutcome:
    """Execute the v8 0-cold-start trial flow with full trial_telemetry_v8 spans.

    Flow:
    0. Optional turbo-lean pre-probe anti-vacuity audit (~0.3-15 ms) and/or falsifier
    1. Incremental SQLite refresh (PRAGMA data_version) + scope_sha256 + disk-verified closure refs
    2. 1 batched PROBE_BATCH (intros; rfl + intros; assumption + optional candidates)
       (+ optional turbo-lean falsifier on failure to surface kernel-certified counterexamples)
    3. 1 isolated AUDIT_AND_EMIT on vbm-audit-daemon (passes only script + expected hashes/deps)
    4. Optional 1-block disk-readback RECHECK_BATCH on vbm-audit-daemon
       (+ optional turbo-lean sandboxed quarantine receipt for self-contained Init blocks)
    5. Single BEGIN IMMEDIATE SQLite commit into IncrementalVbmStore
    """
    if type(slot) is not int or slot < 0:
        raise UnauthorizedBlockError(f"slot must be a non-negative int, got {slot!r}")
    if store.stored_dir is None:
        raise ValueError("stored_dir must be configured on store for trial execution")

    recorder = SpanRecorder()
    meta = dict(telemetry_meta) if telemetry_meta else {}
    goal_id = str(meta.pop("goal_id", raw))
    condition = str(meta.pop("condition", "local"))
    arm = str(meta.pop("arm", "vbm"))
    held_tuple = tuple(held)
    held_set = set(held_tuple)

    with recorder.span("bank_open_ns"):
        bank_cache_hit = store.refresh()
        authorized_stored = store.authorized_closure_refs(
            visible_names,
            family_id=family_id,
            max_slot=slot,
            held=held_tuple,
            verify_olean_on_disk=True,
        )
        eligible_blocks = store.list_active(family_id=family_id, max_slot=slot)
        scope_sha = store.scope_sha256(family_id=family_id, max_slot=slot)
        retired = store.retired_const_names(family_id=family_id)
        eligible_keys = {
            (b.block_id, b.olean_sha256)
            for b in eligible_blocks
            if b.slot >= 0 and b.const_name not in held_set
        }
        if any(
            (ref.block_id, ref.sha256) not in eligible_keys for ref in authorized_stored
        ):
            raise UnauthorizedBlockError(
                "authorized closure is no longer eligible in current trial snapshot"
            )
        discard = getattr(pool, "discard_stale_workers", None)
        if callable(discard):
            discard(eligible_blocks=eligible_keys)

    # Optional Stage 0: turbo-lean pre-probe anti-vacuity & counterexample gate
    spec_audit_res: SpecAuditOutcome | None = None
    falsify_res: FalsifyOutcome | None = None
    quarantine_res: QuarantineReport | None = None
    gate_active = turbo_lean_gate is not None and turbo_lean_gate.available()
    pool_overlay = getattr(pool, "cslib_overlay", None)
    gate_lean_paths = (
        getattr(pool, "lean_paths", None)
        if (pool_overlay is not None or module_hints_cslib(base_import))
        else None
    )
    goal_import_header = base_import if module_hints_cslib(base_import) else None
    goal_snippet = (
        statement_to_theorem_snippet(
            statement, ident=ident, import_header=goal_import_header
        )
        if gate_active and statement.strip()
        else ""
    )

    if gate_active and goal_snippet and turbo_spec_audit:
        assert turbo_lean_gate is not None
        with recorder.span("parse_ns"):
            spec_audit_res = turbo_lean_gate.audit_spec(goal_snippet)
        spec_rejected = spec_audit_res.vacuous or (
            turbo_reject_trivial and spec_audit_res.trivial_count > 0
        )
        if spec_rejected:
            reason_parts: list[str] = []
            if spec_audit_res.vacuous:
                reason_parts.append("vacuous precondition")
            if turbo_reject_trivial and spec_audit_res.trivial_count > 0:
                reason_parts.append(f"trivial spec ({spec_audit_res.trivial_count})")
            cache_serving = CacheAndServing(
                bank_open_cache_hit=bank_cache_hit,
                probe_daemon_warm=pool.probe_daemon.is_running,
                audit_baseke_warm=pool.audit_daemon.is_running,
                prefix_cache_source="unavailable",
            )
            telem = recorder.finalize(
                fid=family_id,
                goal_id=goal_id,
                condition=condition,
                arm=arm,
                scope_sha256=scope_sha,
                ok=False,
                stop_reason="lean_rejected",
                cache_and_serving=cache_serving,
                counts=TrialCounts(calls=0, checks=0),
                bank_eligible_count=len(eligible_blocks),
                bank_visible_count=len(visible_names),
                **meta,
            )
            return TrialOutcome(
                ok=False,
                block=None,
                winning_script=None,
                probe_results=(),
                audit_result=None,
                recheck_result=None,
                telemetry=telem,
                error=f"turbo-lean spec gate rejected: {', '.join(reason_parts)}",
                spec_audit=spec_audit_res,
            )

    if gate_active and goal_snippet and turbo_falsify_pre_probe:
        assert turbo_lean_gate is not None
        with recorder.span("audit_kernel_ns"):
            falsify_res = turbo_lean_gate.falsify(
                goal_snippet,
                lean_paths=gate_lean_paths,
            )
        if falsify_res.falsified:
            cache_serving = CacheAndServing(
                bank_open_cache_hit=bank_cache_hit,
                probe_daemon_warm=pool.probe_daemon.is_running,
                audit_baseke_warm=pool.audit_daemon.is_running,
                prefix_cache_source="unavailable",
            )
            telem = recorder.finalize(
                fid=family_id,
                goal_id=goal_id,
                condition=condition,
                arm=arm,
                scope_sha256=scope_sha,
                ok=False,
                stop_reason="lean_rejected",
                cache_and_serving=cache_serving,
                counts=TrialCounts(calls=0, checks=0),
                bank_eligible_count=len(eligible_blocks),
                bank_visible_count=len(visible_names),
                **meta,
            )
            witness_str = json.dumps(falsify_res.witness) if falsify_res.witness else "counterexample found"
            return TrialOutcome(
                ok=False,
                block=None,
                winning_script=None,
                probe_results=(),
                audit_result=None,
                recheck_result=None,
                telemetry=telem,
                error=f"turbo-lean falsified conjecture (kernel_certified={falsify_res.kernel_certified}): {witness_str}",
                spec_audit=spec_audit_res,
                falsify_result=falsify_res,
            )

    scripts: list[str] = []
    if include_quick_tactics:
        scripts.extend(["(intros; rfl)", "(intros; assumption)"])
    for sc in candidate_scripts:
        if sc not in scripts:
            scripts.append(sc)

    allowed_list = tuple(dict.fromkeys([*visible_names, *allowed_public]))
    probe_items = [
        ProbeItem(
            raw=raw,
            script=sc,
            allowed=allowed_list,
            held=held_tuple,
            retired=tuple(retired),
            route=(),
            preview=False,
            enable_omega=enable_omega,
            enable_case_support=enable_case_support,
        )
        for sc in scripts
    ]

    probe_warm = pool.probe_daemon.is_running
    with recorder.span("probe_batch_ns"):
        probe_results, _ = pool.probe_batch(
            probe_items,
            authorized_stored,
            stop_on_first_ok=True,
            deadline=deadline,
        )

    win_idx: int | None = None
    for idx, pr in enumerate(probe_results):
        if pr.ok:
            win_idx = idx
            break

    cache_serving = CacheAndServing(
        bank_open_cache_hit=bank_cache_hit,
        probe_daemon_warm=probe_warm,
        audit_baseke_warm=pool.audit_daemon.is_running,
        prefix_cache_source="unavailable",
    )
    counts = TrialCounts(
        calls=0,
        checks=len(probe_results),
    )

    if win_idx is None:
        feedback = probe_results[-1].feedback if probe_results else "no candidate scripts"
        if (
            gate_active
            and goal_snippet
            and turbo_falsify_on_fail
            and falsify_res is None
        ):
            assert turbo_lean_gate is not None
            with recorder.span("audit_kernel_ns"):
                falsify_res = turbo_lean_gate.falsify(
                    goal_snippet,
                    lean_paths=gate_lean_paths,
                )
            if falsify_res.falsified:
                witness_str = json.dumps(falsify_res.witness) if falsify_res.witness else "counterexample found"
                feedback = (
                    f"{feedback} | turbo-lean falsified "
                    f"(kernel_certified={falsify_res.kernel_certified}): {witness_str}"
                )
        telem = recorder.finalize(
            fid=family_id,
            goal_id=goal_id,
            condition=condition,
            arm=arm,
            scope_sha256=scope_sha,
            ok=False,
            stop_reason="lean_rejected",
            cache_and_serving=cache_serving,
            counts=counts,
            bank_eligible_count=len(eligible_blocks),
            bank_visible_count=len(visible_names),
            **meta,
        )
        return TrialOutcome(
            ok=False,
            block=None,
            winning_script=None,
            probe_results=tuple(probe_results),
            audit_result=None,
            recheck_result=None,
            telemetry=telem,
            error=feedback,
            spec_audit=spec_audit_res,
            falsify_result=falsify_res,
        )

    # Process-separation handoff: pass ONLY script + expected hashes/deps to AuditDaemon
    winning_script = scripts[win_idx]
    winning_probe = probe_results[win_idx]
    ref_by_const = {ref.const_name: ref for ref in authorized_stored}
    visible_set = set(visible_names)

    direct_dep_ids: list[str] = []
    direct_stored_mods: list[str] = []
    for dep_name in winning_probe.deps:
        if dep_name not in visible_set or dep_name not in ref_by_const:
            telem = recorder.finalize(
                fid=family_id,
                goal_id=goal_id,
                condition=condition,
                arm=arm,
                scope_sha256=scope_sha,
                ok=False,
                stop_reason="lean_rejected",
                cache_and_serving=cache_serving,
                counts=counts,
                bank_eligible_count=len(eligible_blocks),
                bank_visible_count=len(visible_names),
                **meta,
            )
            return TrialOutcome(
                ok=False,
                block=None,
                winning_script=winning_script,
                probe_results=tuple(probe_results),
                audit_result=None,
                recheck_result=None,
                telemetry=telem,
                error=f"probe cited unexposed Stored constant: {dep_name}",
            )
        ref = ref_by_const[dep_name]
        direct_dep_ids.append(ref.block_id)
        direct_stored_mods.append(ref.mod_name)

    recipe = {
        "raw": raw,
        "ident": ident,
        "script": winning_script,
        "allowed": list(allowed_list),
        "enable_omega": enable_omega,
    }
    pre_hash = compute_content_hash(
        statement,
        json.dumps([recipe, winning_script], sort_keys=True, separators=(",", ":")),
        direct_dep_ids,
    )
    block_id = make_block_id(pre_hash)
    mod_name = mod_name_for_block_id(block_id)
    out_olean = str(store.olean_path_for(block_id))

    audit_req = AuditRequest(
        authorized_stored=tuple(authorized_stored),
        raw=raw,
        ident=ident,
        block_id=block_id,
        mod_name=mod_name,
        base_import=base_import,
        direct_stored_mods=tuple(sorted(set(direct_stored_mods))),
        out_olean=out_olean,
        allowed=allowed_list,
        held=held_tuple,
        retired=tuple(retired),
        permitted_prefix=tuple(permitted_prefix),
        permitted_prefix_prefixes=(
            tuple(permitted_prefix_prefixes)
            if permitted_prefix_prefixes is not None
            else None
        ),
        script=winning_script,
        enable_case_support=enable_case_support,
        enable_omega=enable_omega,
        expected_type_hash=winning_probe.type_hash,
        expected_body_hash=winning_probe.body_hash,
        expected_deps=winning_probe.deps,
    )

    audit_t0 = time.monotonic_ns()
    audit_res = pool.audit_and_emit(audit_req, deadline=deadline)
    audit_wall_ns = time.monotonic_ns() - audit_t0
    emit_part_ns = min(audit_res.emit_ns, audit_wall_ns)
    recorder.add_ns("audit_kernel_ns", audit_wall_ns - emit_part_ns)
    recorder.add_ns("olean_emit_ns", emit_part_ns)

    if not audit_res.ok or audit_res.verdict is None or audit_res.olean_sha256 is None:
        telem = recorder.finalize(
            fid=family_id,
            goal_id=goal_id,
            condition=condition,
            arm=arm,
            scope_sha256=scope_sha,
            ok=False,
            stop_reason="lean_rejected",
            cache_and_serving=cache_serving,
            counts=counts,
            bank_eligible_count=len(eligible_blocks),
            bank_visible_count=len(visible_names),
            **meta,
        )
        return TrialOutcome(
            ok=False,
            block=None,
            winning_script=winning_script,
            probe_results=tuple(probe_results),
            audit_result=audit_res,
            recheck_result=None,
            telemetry=telem,
            error=audit_res.error or "audit rejected",
        )

    recheck_res: RecheckResult | None = None
    if verify_disk_readback:
        emitted_ref = StoredRef(
            block_id=block_id,
            mod_name=mod_name,
            const_name=ident,
            olean_path=out_olean,
            sha256=audit_res.olean_sha256,
        )
        with recorder.span("audit_kernel_ns"):
            recheck_res = pool.recheck_batch(
                [*authorized_stored, emitted_ref],
                [ident],
                held=held_tuple,
                retired=retired,
                permitted_prefix=permitted_prefix,
                permitted_prefix_prefixes=permitted_prefix_prefixes,
                enable_case_support=enable_case_support,
                deadline=deadline,
            )
        recheck_ok = (
            recheck_res.ok
            and len(recheck_res.results) == 1
            and recheck_res.results[0].ok
            and recheck_res.results[0].key == ident
            and recheck_res.results[0].verdict == audit_res.verdict
        )
        if not recheck_ok:
            Path(out_olean).unlink(missing_ok=True)
            telem = recorder.finalize(
                fid=family_id,
                goal_id=goal_id,
                condition=condition,
                arm=arm,
                scope_sha256=scope_sha,
                ok=False,
                stop_reason="lean_rejected",
                cache_and_serving=cache_serving,
                counts=counts,
                bank_eligible_count=len(eligible_blocks),
                bank_visible_count=len(visible_names),
                **meta,
            )
            return TrialOutcome(
                ok=False,
                block=None,
                winning_script=winning_script,
                probe_results=tuple(probe_results),
                audit_result=audit_res,
                recheck_result=recheck_res,
                telemetry=telem,
                error=recheck_res.error or "disk readback RECHECK_BATCH mismatch",
            )

    if (
        gate_active
        and turbo_quarantine
        and base_import in ("", "Init")
        and not direct_dep_ids
        and statement.strip()
    ):
        assert turbo_lean_gate is not None
        proved_snippet = statement_to_theorem_snippet(
            statement,
            ident=ident,
            proof=f"by {winning_script}",
        )
        with recorder.span("audit_kernel_ns"):
            quarantine_res = turbo_lean_gate.quarantine_verify_snippet(
                proved_snippet,
                run_falsify=False,
            )
        if not quarantine_res.passed:
            Path(out_olean).unlink(missing_ok=True)
            telem = recorder.finalize(
                fid=family_id,
                goal_id=goal_id,
                condition=condition,
                arm=arm,
                scope_sha256=scope_sha,
                ok=False,
                stop_reason="lean_rejected",
                cache_and_serving=cache_serving,
                counts=counts,
                bank_eligible_count=len(eligible_blocks),
                bank_visible_count=len(visible_names),
                **meta,
            )
            return TrialOutcome(
                ok=False,
                block=None,
                winning_script=winning_script,
                probe_results=tuple(probe_results),
                audit_result=audit_res,
                recheck_result=recheck_res,
                telemetry=telem,
                error=f"turbo-lean quarantine rejected: {'; '.join(quarantine_res.reasons) or quarantine_res.status}",
                spec_audit=spec_audit_res,
                falsify_result=falsify_res,
                quarantine_report=quarantine_res,
            )

    with recorder.span("sqlite_commit_ns"):
        block = store.admit(
            BlockAdmission(
                const_name=ident,
                family_id=family_id,
                slot=slot,
                statement=statement,
                verdict=audit_res.verdict,
                recipe=recipe,
                olean_path=out_olean,
                olean_sha256=audit_res.olean_sha256,
                direct_dep_ids=tuple(sorted(set(direct_dep_ids))),
                block_id=block_id,
                mod_name=mod_name,
                lean_commit=pool.lean_commit,
            ),
            verify_olean_on_disk=True,
        )

    counts.checked_dependencies = len(audit_res.verdict.get("deps", ()))
    receipt_sha = hashlib.sha256(block.mac).hexdigest()
    telem = recorder.finalize(
        fid=family_id,
        goal_id=goal_id,
        condition=condition,
        arm=arm,
        scope_sha256=scope_sha,
        ok=True,
        stop_reason="verified",
        cache_and_serving=cache_serving,
        counts=counts,
        bank_eligible_count=len(eligible_blocks),
        bank_visible_count=len(visible_names),
        related_used=len(audit_res.verdict.get("deps", ())),
        receipt_sha256=receipt_sha,
        **meta,
    )
    return TrialOutcome(
        ok=True,
        block=block,
        winning_script=winning_script,
        probe_results=tuple(probe_results),
        audit_result=audit_res,
        recheck_result=recheck_res,
        telemetry=telem,
        spec_audit=spec_audit_res,
        falsify_result=falsify_res,
        quarantine_report=quarantine_res,
    )
