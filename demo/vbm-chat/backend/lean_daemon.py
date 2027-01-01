"""Bounded, exclusive access to warm Lean chat verifiers."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any

from vbm_v9.cslib import build_lean_paths_with_cslib, discover_cslib_overlay, module_hints_cslib
from vbm_v9.lean_pool import LeanDaemonProcess
from vbm_v9.protocol import LEAN_COMMIT, ManifestPin, StoredRef, file_sha256, toolchain_from_sysroot

from .config import Settings
from .models import VerifyOutcome

log = logging.getLogger("vbm_chat.lean_daemon")


def _resolve_lean_paths_and_cslib(settings: Settings) -> tuple[tuple[Path, ...], bool]:
    raw = settings.lean_path_override
    saved = settings.lean_dir / ".lean_path"
    if not raw and saved.is_file():
        raw = saved.read_text().strip()
    if not raw:
        env = os.environ.copy()
        env["PATH"] = str(settings.lean_sysroot / "bin") + os.pathsep + env.get("PATH", os.defpath)
        raw = subprocess.check_output(
            ["lake", "env", "printenv", "LEAN_PATH"],
            cwd=settings.lean_dir,
            env=env,
            timeout=settings.lean_startup_timeout_s,
            text=True,
        ).strip()
    paths = [(settings.lean_dir / Path(p).expanduser()).resolve() for p in raw.split(os.pathsep) if p]
    paths.append((settings.lean_sysroot / "lib/lean").resolve())
    base_paths = tuple(dict.fromkeys(paths))
    if settings.cslib_overlay_dir is None:
        return base_paths, False
    requires_cslib = any(module_hints_cslib(m) for m in settings.base_mods)
    try:
        overlay = discover_cslib_overlay(
            settings.cslib_overlay_dir,
            lean_toolchain=toolchain_from_sysroot(settings.lean_sysroot),
            require_toolchain_match=True,
        )
        merged = build_lean_paths_with_cslib(
            base_paths,
            overlay,
            sysroot=settings.lean_sysroot,
            include_sysroot=True,
        )
        return merged, True
    except Exception as exc:
        if requires_cslib:
            raise
        log.warning("Skipping optional CSLib overlay at %s: %s", settings.cslib_overlay_dir, exc)
        return base_paths, False


def _lean_paths(settings: Settings) -> tuple[Path, ...]:
    paths, _ = _resolve_lean_paths_and_cslib(settings)
    return paths


class ChatVerifierPool:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.daemon_error: str | None = None
        self._lifecycle = threading.Lock()
        self._available = threading.Condition()
        self._idle: deque[LeanDaemonProcess] = deque()
        self._worker_loaded_blocks: dict[int, set[str]] = {}
        self._pending_recycle: set[int] = set()
        self._started = False
        self._starting = False
        self._cslib_overlay_ready = False
        self._cached_health: dict[str, Any] | None = None
        self._cached_health_at: float = 0.0

    def _format_health(self, raw: dict[str, Any], *, busy: bool = False, starting: bool = False) -> dict[str, Any]:
        raw_mods = raw.get("base_mods")
        base_mods = [str(m) for m in raw_mods] if isinstance(raw_mods, list) else list(self.settings.base_mods)
        return {
            "ready": bool(raw.get("ok")) and not starting,
            "ok": bool(raw.get("ok")) and not starting,
            "busy": busy,
            "starting": starting,
            "lean_commit": raw.get("lean_commit", LEAN_COMMIT),
            "base_mods": base_mods,
            "mathlib_loaded": bool(raw.get("mathlib_loaded", "Mathlib" in base_mods)),
            "cslib_loaded": bool(
                raw.get("cslib_loaded", any(module_hints_cslib(str(m)) for m in base_mods))
            ),
            "cslib_overlay_ready": bool(raw.get("cslib_overlay_ready", self._cslib_overlay_ready)),
            "base_const_count": int(raw.get("base_const_count", 0) or 0),
            "cached_oleans": int(raw.get("cached_oleans", 0) or 0),
            "error": raw.get("error"),
        }

    def start(self) -> None:
        with self._lifecycle:
            with self._available:
                if self._started:
                    return
                settings = self.settings
                if not settings.lean_enabled:
                    self.daemon_error = "Lean verification disabled"
                    return
                if not settings.lean_bin.is_file():
                    self.daemon_error = f"Missing verifier {settings.lean_bin}. Run scripts/build_lean.sh"
                    return
                self._starting = True
                self.daemon_error = None
            workers: list[LeanDaemonProcess] = []
            last_reply: dict[str, Any] | None = None
            cslib_overlay_ready = False
            try:
                paths, cslib_overlay_ready = _resolve_lean_paths_and_cslib(settings)
                pin = ManifestPin.from_paths(paths, settings.base_mods)
                digest = file_sha256(settings.lean_bin)

                def _boot_one() -> tuple[LeanDaemonProcess, dict[str, Any]]:
                    worker = LeanDaemonProcess(
                        role="audit",
                        binary_path=settings.lean_bin,
                        argv_extra=[
                            ",".join(settings.base_mods),
                            LEAN_COMMIT,
                            pin.manifest_sha256,
                            digest,
                        ],
                        expected_manifest_sha256=pin.manifest_sha256,
                        expected_binary_sha256=digest,
                        lean_paths=paths,
                        sysroot=settings.lean_sysroot,
                        cwd=settings.lean_dir,
                        rss_limit_bytes=settings.lean_rss_limit_bytes,
                    )
                    try:
                        reply = worker.call(
                            "HEALTH_CHECK",
                            {},
                            deadline=time.monotonic() + settings.lean_startup_timeout_s,
                        )
                        if not reply["ok"] or reply.get("base_mods") != list(settings.base_mods):
                            raise RuntimeError(reply.get("error") or "Lean base modules mismatch")
                        return worker, reply
                    except Exception:
                        worker.close()
                        raise

                if settings.lean_workers <= 1:
                    w, reply = _boot_one()
                    workers.append(w)
                    last_reply = reply
                else:
                    with ThreadPoolExecutor(max_workers=settings.lean_workers) as pool:
                        futures = [pool.submit(_boot_one) for _ in range(settings.lean_workers)]
                        first_err: Exception | None = None
                        for fut in futures:
                            try:
                                w, reply = fut.result()
                                workers.append(w)
                                last_reply = reply
                            except Exception as exc:
                                if first_err is None:
                                    first_err = exc
                        if first_err is not None:
                            raise first_err
            except Exception as exc:
                for w in workers:
                    w.close()
                with self._available:
                    self._starting = False
                    self._started = False
                    self._cslib_overlay_ready = False
                    self._cached_health = None
                    self._cached_health_at = 0.0
                    self.daemon_error = str(exc) or type(exc).__name__
                    self._available.notify_all()
                return
            with self._available:
                self._idle.extend(workers)
                self._starting = False
                self._started = True
                self._cslib_overlay_ready = cslib_overlay_ready
                self.daemon_error = None
                self._cached_health = self._format_health(last_reply or {"ok": True})
                self._cached_health_at = time.monotonic()
                self._available.notify_all()

    def _close_idle(self) -> None:
        while self._idle:
            w = self._idle.popleft()
            self._worker_loaded_blocks.pop(id(w), None)
            self._pending_recycle.discard(id(w))
            w.close()

    def discard_stale_workers(self, *, retired_block_ids: Sequence[str] = ()) -> int:
        """S1 soundness: recycle any Lean worker whose OleanCache loaded a retired block."""
        retired = {str(b) for b in retired_block_ids if b}
        if not retired:
            return 0
        recycled = 0
        to_close: list[LeanDaemonProcess] = []
        with self._available:
            for wid, loaded in list(self._worker_loaded_blocks.items()):
                if loaded & retired:
                    self._pending_recycle.add(wid)
            for w in list(self._idle):
                wid = id(w)
                if wid in self._pending_recycle:
                    self._pending_recycle.discard(wid)
                    self._worker_loaded_blocks[wid] = set()
                    to_close.append(w)
                    recycled += 1
        for w in to_close:
            # Closing terminates the stale OS process; LeanDaemonProcess transparently
            # respawns a clean worker with an empty OleanCache on its next RPC.
            w.close()
        return recycled

    def close(self) -> None:
        with self._lifecycle, self._available:
            if self._started:
                self._started = False
                self._cslib_overlay_ready = False
                self._cached_health = None
                self._cached_health_at = 0.0
                self._available.notify_all()
                self._available.wait_for(lambda: len(self._idle) == self.settings.lean_workers)
                self._close_idle()

    def _call(
        self,
        op: str,
        body: dict[str, Any],
        timeout_s: float | None = None,
        *,
        loaded_block_ids: Sequence[str] = (),
    ) -> dict[str, Any]:
        budget = self.settings.lean_rpc_timeout_s if timeout_s is None else timeout_s
        deadline = time.monotonic() + budget
        with self._available:
            if not self._available.wait_for(lambda: self._idle or not self._started, timeout=budget):
                raise TimeoutError("Timed out waiting for a Lean verifier")
            if not self._started:
                raise RuntimeError(self.daemon_error or "Lean verifier pool is stopped")
            worker = self._idle.popleft()
            wid = id(worker)
            if wid in self._pending_recycle:
                self._pending_recycle.discard(wid)
                self._worker_loaded_blocks[wid] = set()
                worker.close()
        try:
            # LeanDaemonProcess kills a failed process and handshakes again on its next RPC.
            reply = worker.call(op, body, deadline=deadline)
            if loaded_block_ids:
                with self._available:
                    self._worker_loaded_blocks.setdefault(wid, set()).update(loaded_block_ids)
            return reply
        finally:
            should_close = False
            with self._available:
                if wid in self._pending_recycle:
                    self._pending_recycle.discard(wid)
                    self._worker_loaded_blocks[wid] = set()
                    should_close = True
                self._idle.append(worker)
                self._available.notify_all()
            if should_close:
                worker.close()

    def health(self) -> dict[str, Any]:
        worker: LeanDaemonProcess | None = None
        with self._available:
            if self._starting:
                return self._format_health({"ok": False, "error": "Lean verifier is warming up"}, starting=True)
            if not self._started:
                return self._format_health({"ok": False, "error": self.daemon_error or "Lean verifier pool is stopped"})
            if (
                self._cached_health is not None
                and self.settings.lean_health_ttl_s > 0
                and (time.monotonic() - self._cached_health_at) < self.settings.lean_health_ttl_s
            ):
                return {**self._cached_health, "busy": not self._idle}
            if not self._idle:
                if self._cached_health is not None:
                    return {**self._cached_health, "busy": True}
                return self._format_health({"ok": True}, busy=True)
            worker = self._idle.popleft()
        # Never cold-boot Mathlib inside a 5s health probe (which would SIGKILL it mid-load).
        proc = getattr(worker, "_proc", None)
        if proc is None or proc.poll() is not None:
            def _rewarm(w: LeanDaemonProcess) -> None:
                try:
                    reply = w.call(
                        "HEALTH_CHECK",
                        {},
                        deadline=time.monotonic() + self.settings.lean_startup_timeout_s,
                    )
                    formatted_bg = self._format_health(reply)
                    with self._available:
                        if formatted_bg["ok"]:
                            self._cached_health = formatted_bg
                            self._cached_health_at = time.monotonic()
                except Exception:
                    pass
                finally:
                    with self._available:
                        self._idle.append(w)
                        self._available.notify_all()

            threading.Thread(target=_rewarm, args=(worker,), daemon=True).start()
            if self._cached_health is not None:
                return {**self._cached_health, "busy": True}
            return self._format_health({"ok": False, "error": "Lean verifier is warming up"}, starting=True)
        try:
            raw = worker.call("HEALTH_CHECK", {}, deadline=time.monotonic() + min(5.0, self.settings.lean_rpc_timeout_s))
        except Exception as exc:
            raw = {"ok": False, "error": str(exc) or type(exc).__name__}
        finally:
            with self._available:
                self._idle.append(worker)
                self._available.notify_all()
        formatted = self._format_health(raw)
        if formatted["ok"]:
            with self._available:
                self._cached_health = formatted
                self._cached_health_at = time.monotonic()
        return formatted

    def verify_theorem(
        self,
        ident: str,
        code: str,
        *,
        mod_name: str = "",
        base_import: str = "",
        direct_stored_mods: Sequence[str] = (),
        out_olean: str | Path = "",
        authorized_stored: Sequence[StoredRef] = (),
        retired: Sequence[str] = (),
        emit: bool = True,
        max_heartbeats: int | None = None,
        timeout_s: float | None = None,
    ) -> VerifyOutcome:
        try:
            output = str(Path(out_olean).absolute()) if emit and out_olean else ""
            body = {
                "ident": ident,
                "code": code,
                "mod_name": mod_name,
                "base_import": base_import,
                "direct_stored_mods": list(direct_stored_mods),
                "out_olean": output,
                "authorized_stored": [ref.to_wire() for ref in authorized_stored],
                "retired": list(retired),
                "emit": emit,
                "max_heartbeats": self.settings.lean_max_heartbeats
                if max_heartbeats is None
                else max_heartbeats,
            }
            raw = self._call(
                "VERIFY_THEOREM",
                body,
                timeout_s,
                loaded_block_ids=[ref.block_id for ref in authorized_stored if getattr(ref, "block_id", "")],
            )
            if raw["ok"]:
                if raw["verdict"]["ok"] is not True or raw["verdict"]["key"] != ident:
                    raise ValueError("Unexpected Lean verdict")
                if emit and file_sha256(output) != raw["olean_sha256"]:
                    raise ValueError("Emitted olean digest mismatch")
                if authorized_stored:
                    with self._available:
                        self._cached_health_at = 0.0
            return VerifyOutcome(
                ok=raw["ok"],
                ident=ident,
                stage="done" if raw["ok"] else raw["stage"],
                verdict=raw.get("verdict", {}),
                pretty_type=raw.get("pretty_type", ""),
                olean_sha256=raw.get("olean_sha256", ""),
                olean_path=output if raw["ok"] else "",
                overlay_size=raw.get("overlay_size", 0),
                elab_ms=raw.get("elab_ns", 0) / 1e6,
                kernel_ms=raw.get("kernel_ns", 0) / 1e6,
                emit_ms=raw.get("emit_ns", 0) / 1e6,
                elapsed_ms=raw["elapsed_ns"] / 1e6,
                error=raw.get("error"),
            )
        except Exception as exc:
            return VerifyOutcome(
                ok=False, ident=ident, stage="infra", error=str(exc) or type(exc).__name__
            )

    async def verify_theorem_async(self, ident: str, code: str, **kwargs: Any) -> VerifyOutcome:
        return await asyncio.to_thread(self.verify_theorem, ident, code, **kwargs)
