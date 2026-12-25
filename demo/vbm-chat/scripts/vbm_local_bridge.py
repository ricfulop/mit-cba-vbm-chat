#!/usr/bin/env python3
"""Opt-in local CLI subscription bridge for VBM v8 x GigaLean Chat.

Runs strictly on loopback (127.0.0.1 / localhost / ::1) with zero third-party
dependencies so visitors on a hosted VBM Chat website can route LLM calls
through their own logged-in `agy` (Neon), `claude` (Fable 5.2), or `codex`
(Astra 6.3) CLI subscriptions while Lean 4.37.1 and GigaLean run on the server.

Usage:
  python3 vbm_local_bridge.py --allow-origin https://your-demo-host.example
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
CLI_TIMEOUT_S = 180.0
MAX_BODY_BYTES = 256 * 1024
MAX_STDOUT_LINE = 4 * 1024 * 1024
MAX_STDERR_BYTES = 4096
MODEL_OVERRIDE_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")

DEFAULT_MODELS: dict[str, dict[str, str]] = {
    "neon": {"label": "Neon", "model": "gemini-4-neon-medium", "exe": "agy", "env": "VBM_BRIDGE_AGY_BIN"},
    "fable": {"label": "Fable 5.2", "model": "claude-fable-5-2", "exe": "claude", "env": "VBM_BRIDGE_CLAUDE_BIN"},
    "astra": {"label": "Astra 6.3", "model": "gpt-6.3-astra", "exe": "codex", "env": "VBM_BRIDGE_CODEX_BIN"},
}
CLI_MODEL_ALIASES: dict[tuple[str, str], str] = {
    ("fable", "claude-fable-5-2"): "fable",
}


def validate_host(host: str) -> str:
    clean = (host or "").strip().lower()
    if clean not in ALLOWED_HOSTS:
        raise ValueError(f"Refusing non-loopback host {host!r}; allowed: 127.0.0.1, localhost, ::1")
    return clean


def normalize_origin(origin: str) -> str:
    return (origin or "").strip().rstrip("/")


def detect_clis() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for model_id, meta in DEFAULT_MODELS.items():
        override = os.environ.get(meta["env"], "").strip()
        if override:
            out[model_id] = override if os.path.isfile(override) else None
        else:
            out[model_id] = shutil.which(meta["exe"])
    return out


def _norm_messages(raw_messages: Any) -> list[tuple[str, str]]:
    if not isinstance(raw_messages, list):
        return []
    out: list[tuple[str, str]] = []
    for item in raw_messages:
        if not isinstance(item, Mapping):
            continue
        role = "assistant" if str(item.get("role", "user")) == "assistant" else "user"
        content = str(item.get("content", ""))
        if content.strip():
            out.append((role, content))
    return out


def _cli_command(
    model: str, exe: str, name: str, system_prompt: str, msgs: Sequence[tuple[str, str]]
) -> tuple[list[str], bytes | None]:
    convo = "\n\n".join(f"{'Assistant' if r == 'assistant' else 'User'}: {c}" for r, c in msgs)
    if model == "fable":
        cli_model = CLI_MODEL_ALIASES.get((model, name), name)
        args = [
            exe, "-p", "--model", cli_model,
            "--system-prompt", system_prompt,
            "--tools", "",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
        ]
        return args, f"{convo}\n\nAssistant:".encode("utf-8")
    prompt = f"{system_prompt}\n\n{convo}\n\nAssistant:" if system_prompt else f"{convo}\n\nAssistant:"
    if model == "neon":
        args = [
            exe, "--model", name,
            "--disable-slash-commands",
            "--output-format", "stream-json",
            f"--print={prompt}",
        ]
        return args, None
    args = [
        exe, "exec",
        "--skip-git-repo-check",
        "-s", "read-only",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "-c", 'approval_policy="never"',
        "--json",
        "-m", name,
        "-",
    ]
    return args, prompt.encode("utf-8")


def _parse_cli_event(
    model: str, line: str, usage: list[int], *, emitted_any: bool
) -> tuple[str | None, str | None]:
    s = line.strip()
    if not s:
        return None, None
    try:
        data = json.loads(s)
    except ValueError:
        return None, None
    if not isinstance(data, Mapping):
        return None, None

    if model == "neon":
        ev = data.get("event")
        if ev == "step_update":
            su = data.get("step_update")
            if isinstance(su, Mapping) and su.get("step_type") == "agent_response":
                text = su.get("text_delta")
                if isinstance(text, str) and text:
                    return text, None
        elif ev == "result":
            res = data.get("result")
            if isinstance(res, Mapping):
                u = res.get("usage")
                if isinstance(u, Mapping):
                    tin = u.get("input_tokens")
                    tout = u.get("output_tokens")
                    if isinstance(tin, int) and not isinstance(tin, bool):
                        usage[0] = tin
                    if isinstance(tout, int) and not isinstance(tout, bool):
                        usage[1] = tout
                status = res.get("status")
                if status not in (None, "SUCCESS"):
                    return None, str(res.get("error") or res.get("message") or f"agy status {status}")
                if not emitted_any:
                    text = res.get("response")
                    if isinstance(text, str) and text:
                        return text, None
        return None, None

    if model == "fable":
        t = data.get("type")
        if t == "stream_event":
            ev = data.get("event")
            if isinstance(ev, Mapping) and ev.get("type") == "content_block_delta":
                delta = ev.get("delta")
                if isinstance(delta, Mapping) and delta.get("type") == "text_delta":
                    text = delta.get("text")
                    if isinstance(text, str) and text:
                        return text, None
        elif t == "result":
            u = data.get("usage")
            if isinstance(u, Mapping):
                usage[0] = (
                    int(u.get("input_tokens") or 0)
                    + int(u.get("cache_creation_input_tokens") or 0)
                    + int(u.get("cache_read_input_tokens") or 0)
                )
                usage[1] = int(u.get("output_tokens") or 0)
            if data.get("is_error"):
                return None, str(data.get("result") or data.get("error") or "Claude CLI returned an error")
            if not emitted_any:
                text = data.get("result")
                if isinstance(text, str) and text:
                    return text, None
        return None, None

    t = data.get("type")
    if t == "item.completed":
        item = data.get("item")
        if isinstance(item, Mapping) and item.get("type") == "agent_message" and item.get("phase") != "commentary":
            text = item.get("text")
            if isinstance(text, str) and text:
                return text, None
    elif t == "turn.completed":
        u = data.get("usage")
        if isinstance(u, Mapping):
            usage[0] = int(u.get("input_tokens") or 0)
            usage[1] = int(u.get("output_tokens") or 0)
    elif t in ("error", "turn.failed"):
        err_obj = data.get("error")
        err = data.get("message") or (err_obj.get("message") if isinstance(err_obj, Mapping) else None)
        return None, str(err or "Codex CLI failed")
    return None, None


def _kill_proc(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass


def _drain_stderr(stream: Any, box: list[bytes]) -> None:
    if stream is None:
        return
    buf = bytearray()
    try:
        while True:
            chunk = stream.read(1024)
            if not chunk:
                break
            rem = MAX_STDERR_BYTES - len(buf)
            if rem > 0:
                buf.extend(chunk[:rem])
    except Exception:
        pass
    box.append(bytes(buf))


def _run_cli(
    model: str,
    exe: str,
    model_name: str,
    system_prompt: str,
    msgs: Sequence[tuple[str, str]],
    on_delta: Any,
    timeout_s: float = CLI_TIMEOUT_S,
) -> dict[str, Any]:
    args, stdin_bytes = _cli_command(model, exe, model_name, system_prompt, msgs)
    t0 = time.perf_counter()
    usage = [0, 0]
    parts: list[str] = []
    cli_error: str | None = None
    timed_out = threading.Event()
    stderr_box: list[bytes] = []

    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    def _on_timeout() -> None:
        timed_out.set()
        _kill_proc(proc)

    timer = threading.Timer(timeout_s, _on_timeout)
    timer.daemon = True
    timer.start()
    err_thread = threading.Thread(target=_drain_stderr, args=(proc.stderr, stderr_box), daemon=True)
    err_thread.start()

    try:
        if stdin_bytes is not None and proc.stdin is not None:
            try:
                proc.stdin.write(stdin_bytes)
                proc.stdin.close()
            except OSError:
                pass
        if proc.stdout is not None:
            while True:
                raw_line = proc.stdout.readline(MAX_STDOUT_LINE + 1)
                if not raw_line:
                    break
                if len(raw_line) > MAX_STDOUT_LINE:
                    raise RuntimeError("CLI stdout line exceeded 4 MiB limit")
                delta, err = _parse_cli_event(
                    model, raw_line.decode("utf-8", errors="replace"), usage, emitted_any=bool(parts)
                )
                if err:
                    cli_error = err
                if delta:
                    parts.append(delta)
                    on_delta(delta)
        rc = proc.wait(timeout=5.0)
    except Exception:
        _kill_proc(proc)
        raise
    finally:
        timer.cancel()
        err_thread.join(timeout=2.0)

    if timed_out.is_set():
        raise RuntimeError(f"CLI timed out after {int(timeout_s)}s")
    if cli_error:
        raise RuntimeError(cli_error[:300])
    if rc != 0 and not parts:
        stderr_txt = (stderr_box[0].decode("utf-8", errors="replace").strip() if stderr_box else "")
        raise RuntimeError((stderr_txt or f"CLI exited with status {rc}")[:300])
    return {
        "text": "".join(parts),
        "input_tokens": usage[0],
        "output_tokens": usage[1],
        "model_name": model_name,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }


class BridgeServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        token: str,
        allowed_origins: frozenset[str],
        clis: dict[str, str | None],
        timeout_s: float = CLI_TIMEOUT_S,
    ) -> None:
        if ":" in server_address[0]:
            self.address_family = socket.AF_INET6
        self.token = token
        self.allowed_origins = allowed_origins
        self.clis = clis
        self.timeout_s = timeout_s
        super().__init__(server_address, handler_cls)


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: BridgeServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Never log tokens or prompt contents.
        return

    def _cors_origin(self) -> tuple[bool, str | None]:
        raw = self.headers.get("Origin")
        if not raw:
            return True, None
        norm = normalize_origin(raw)
        if norm in self.server.allowed_origins:
            return True, norm
        return False, None

    def _write_cors_headers(self, origin: str | None) -> None:
        if not origin:
            return
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-VBM-Bridge-Token")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")

    def _send_json(self, status: int, body: dict[str, Any], origin: str | None = None) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._write_cors_headers(origin)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _check_origin_and_token(self) -> tuple[bool, str | None]:
        allowed, origin = self._cors_origin()
        if not allowed:
            self._send_json(403, {"ok": False, "error": "origin not allowed"}, origin=None)
            return False, None
        supplied = (self.headers.get("X-VBM-Bridge-Token") or "").strip()
        if not supplied or not hmac.compare_digest(supplied, self.server.token):
            self._send_json(401, {"ok": False, "error": "invalid or missing X-VBM-Bridge-Token"}, origin=origin)
            return False, None
        return True, origin

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length") or "0"
        length = int(raw_len)
        if length <= 0 or length > MAX_BODY_BYTES:
            raise ValueError(f"Request body must be 1..{MAX_BODY_BYTES} bytes")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _parse_completion_request(self, body: dict[str, Any]) -> tuple[str, str, str, str, list[tuple[str, str]]]:
        model = str(body.get("model") or "").strip().lower()
        if model not in DEFAULT_MODELS:
            raise ValueError(f"Unsupported model {model!r}; expected one of neon, fable, astra")
        exe = self.server.clis.get(model)
        if not exe:
            raise ValueError(f"CLI for {model!r} ({DEFAULT_MODELS[model]['exe']}) is not installed on this machine")
        override = body.get("model_override")
        model_name = DEFAULT_MODELS[model]["model"]
        if override is not None and str(override).strip():
            cand = str(override).strip()
            if not MODEL_OVERRIDE_RE.fullmatch(cand):
                raise ValueError("Invalid model_override identifier")
            model_name = cand
        system_prompt = str(body.get("system_prompt") or "")
        msgs = _norm_messages(body.get("messages"))
        if not msgs:
            raise ValueError("messages must contain at least one non-empty message")
        return model, exe, model_name, system_prompt, msgs

    def do_OPTIONS(self) -> None:  # noqa: N802
        allowed, origin = self._cors_origin()
        if not allowed:
            self._send_json(403, {"ok": False, "error": "origin not allowed"}, origin=None)
            return
        self.send_response(204)
        self._write_cors_headers(origin)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path != "/health":
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        ok, origin = self._check_origin_and_token()
        if not ok:
            return
        models = {
            mid: {
                "ready": bool(self.server.clis.get(mid)),
                "model": meta["model"],
                "label": meta["label"],
            }
            for mid, meta in DEFAULT_MODELS.items()
        }
        self._send_json(200, {"ok": True, "version": VERSION, "models": models}, origin=origin)

    def _send_sse_chunk(self, event: str, data: dict[str, Any]) -> None:
        raw = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n".encode("utf-8")
        frame = f"{len(raw):x}\r\n".encode("ascii") + raw + b"\r\n"
        self.wfile.write(frame)
        self.wfile.flush()

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/v1/stream", "/v1/complete"):
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        ok, origin = self._check_origin_and_token()
        if not ok:
            return
        try:
            body = self._read_json_body()
            model, exe, model_name, system_prompt, msgs = self._parse_completion_request(body)
        except Exception as exc:
            self._send_json(400, {"ok": False, "error": str(exc)[:300]}, origin=origin)
            return

        if path == "/v1/complete":
            try:
                res = _run_cli(model, exe, model_name, system_prompt, msgs, lambda _d: None, timeout_s=self.server.timeout_s)
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)[:300]}, origin=origin)
                return
            self._send_json(200, {"ok": True, **res}, origin=origin)
            return

        self.close_connection = True
        self.send_response(200)
        self._write_cors_headers(origin)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            res = _run_cli(
                model,
                exe,
                model_name,
                system_prompt,
                msgs,
                lambda d: self._send_sse_chunk("delta", {"delta": d}),
                timeout_s=self.server.timeout_s,
            )
            self._send_sse_chunk("done", res)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            try:
                self._send_sse_chunk("error", {"message": str(exc)[:300]})
            except OSError:
                return
        try:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except OSError:
            pass


def _cert_has_server_auth(openssl: str, cert_path: Path) -> bool:
    try:
        chk = subprocess.run(
            [openssl, "x509", "-in", str(cert_path), "-noout", "-checkend", "86400"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if chk.returncode != 0:
            return False
        txt = subprocess.run(
            [openssl, "x509", "-in", str(cert_path), "-noout", "-text"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return txt.returncode == 0 and "TLS Web Server Authentication" in txt.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def _ensure_loopback_tls_cert(cert_dir: Path | None = None) -> tuple[Path, Path]:
    base = cert_dir or (Path.home() / ".local" / "share" / "vbm-bridge")
    base.mkdir(parents=True, exist_ok=True)
    cert_path = base / "loopback.crt"
    key_path = base / "loopback.key"
    openssl = shutil.which("openssl")
    if cert_path.is_file() and key_path.is_file():
        if not openssl or _cert_has_server_auth(openssl, cert_path):
            return cert_path, key_path
    if not openssl:
        raise RuntimeError("openssl is required for --tls loopback HTTPS mode")
    cmd = [
        openssl,
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-sha256",
        "-days",
        "365",
        "-nodes",
        "-keyout",
        str(key_path),
        "-out",
        str(cert_path),
        "-subj",
        "/CN=127.0.0.1",
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "keyUsage=critical,digitalSignature,keyEncipherment",
        "-addext",
        "extendedKeyUsage=serverAuth",
        "-addext",
        "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        raise RuntimeError(f"openssl failed: {(res.stderr or res.stdout).strip()[:240]}")
    os.chmod(key_path, 0o600)
    return cert_path, key_path


def _ensure_macos_keychain_trust(cert_path: Path) -> bool:
    if sys.platform != "darwin":
        return False
    security = shutil.which("security")
    if not security:
        return False
    try:
        chk = subprocess.run(
            [security, "verify-cert", "-c", str(cert_path), "-p", "ssl", "-s", "127.0.0.1"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if chk.returncode == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        return False
    keychain = Path.home() / "Library" / "Keychains" / "login.keychain-db"
    if not keychain.is_file():
        return False
    print("  Trusting loopback TLS cert in your macOS Login Keychain for Safari (approve the Touch ID / password prompt)...")
    try:
        add = subprocess.run(
            [
                security,
                "add-trusted-cert",
                "-r",
                "trustAsRoot",
                "-p",
                "ssl",
                "-k",
                str(keychain),
                str(cert_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return add.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    allowed_origins: Sequence[str] = ("http://127.0.0.1:8080", "http://localhost:8080"),
    token: str | None = None,
    clis: dict[str, str | None] | None = None,
    timeout_s: float = CLI_TIMEOUT_S,
    tls: bool = False,
    cert_dir: Path | None = None,
) -> BridgeServer:
    safe_host = validate_host(host)
    origins = frozenset(normalize_origin(o) for o in allowed_origins if normalize_origin(o))
    if not origins:
        raise ValueError("At least one --allow-origin is required")
    secret = (token or "").strip() or f"vbm_bridge_{secrets.token_urlsafe(24)}"
    detected = detect_clis() if clis is None else clis
    srv = BridgeServer(
        (safe_host, port),
        BridgeHandler,
        token=secret,
        allowed_origins=origins,
        clis=detected,
        timeout_s=timeout_s,
    )
    srv.tls_cert_path: Path | None = None
    if tls:
        cert_path, key_path = _ensure_loopback_tls_cert(cert_dir)
        srv.tls_cert_path = cert_path
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    return srv


def _build_client_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:
        if not ctx.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
            ctx.load_verify_locations(cafile="/etc/ssl/cert.pem")
    except OSError:
        pass
    return ctx


def _relay_http(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 35.0,
    ssl_ctx: ssl.SSLContext | None = None,
) -> tuple[int, bytes]:
    hdrs = {"User-Agent": f"VBM-Local-Bridge/{VERSION}", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _models_payload(clis: dict[str, str | None]) -> dict[str, dict[str, Any]]:
    return {
        mid: {
            "ready": bool(clis.get(mid)),
            "model": meta["model"],
            "label": meta["label"],
        }
        for mid, meta in DEFAULT_MODELS.items()
    }


class _KeepAliveClient:
    """Persistent HTTP/1.1 Keep-Alive client so streaming deltas reuse one TLS socket."""

    def __init__(self, origin: str, ssl_ctx: ssl.SSLContext | None, timeout: float = 15.0) -> None:
        parsed = urllib.parse.urlsplit(origin)
        self._scheme = parsed.scheme.lower()
        self._host = parsed.hostname or ""
        self._port = parsed.port or (443 if self._scheme == "https" else 80)
        self._ssl_ctx = ssl_ctx
        self._timeout = timeout
        self._conn: http.client.HTTPConnection | None = None

    def _ensure_conn(self) -> http.client.HTTPConnection:
        if self._conn is None:
            if self._scheme == "https":
                self._conn = http.client.HTTPSConnection(
                    self._host, self._port, timeout=self._timeout, context=self._ssl_ctx
                )
            else:
                self._conn = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def request_json(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, bytes]:
        hdrs = {
            "User-Agent": f"VBM-Local-Bridge/{VERSION}",
            "Accept": "application/json",
            "Connection": "keep-alive",
        }
        if headers:
            hdrs.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json; charset=utf-8"
            hdrs["Content-Length"] = str(len(data))
        for attempt in range(2):
            conn = self._ensure_conn()
            try:
                conn.request(method, path, body=data, headers=hdrs)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                if resp.will_close:
                    self.close()
                return status, raw
            except (http.client.HTTPException, OSError):
                self.close()
                if attempt == 1:
                    raise
        raise RuntimeError("unreachable")


def _execute_relay_job(
    server_origin: str,
    pair_id: str,
    worker_token: str,
    job: dict[str, Any],
    *,
    clis: dict[str, str | None],
    timeout_s: float,
    ssl_ctx: ssl.SSLContext,
) -> None:
    job_id = str(job.get("job_id") or "")
    event_path = f"/api/local-bridge/relay/{pair_id}/jobs/{job_id}/event"
    auth_hdr = {"X-VBM-Worker-Token": worker_token}
    client = _KeepAliveClient(server_origin, ssl_ctx, timeout=15.0)

    def _post_event(payload: dict[str, Any]) -> bool:
        try:
            status, raw = client.request_json("POST", event_path, headers=auth_hdr, body=payload)
            if status >= 400:
                return False
            if raw:
                data = json.loads(raw.decode("utf-8", errors="replace"))
                return bool(data.get("active", True))
            return True
        except Exception:
            return False

    cond = threading.Condition()
    pending_deltas: list[str] = []
    terminal_box: list[dict[str, Any]] = []
    cancelled = [False]

    def _sender_loop() -> None:
        try:
            while True:
                with cond:
                    if not pending_deltas and not terminal_box:
                        cond.wait(timeout=0.5)
                    # Coalesce rapid token bursts briefly (up to 80ms) unless already >= 512 chars or finishing.
                    if pending_deltas and not terminal_box:
                        deadline = time.monotonic() + 0.08
                        while not terminal_box and sum(len(s) for s in pending_deltas) < 512:
                            rem = deadline - time.monotonic()
                            if rem <= 0:
                                break
                            cond.wait(timeout=rem)
                    chunk = "".join(pending_deltas)
                    pending_deltas.clear()
                    term = terminal_box.pop(0) if terminal_box else None
                if chunk and not cancelled[0]:
                    if not _post_event({"event": "delta", "delta": chunk}):
                        cancelled[0] = True
                if term is not None:
                    if not cancelled[0] or term.get("event") == "error":
                        _post_event(term)
                    return
        finally:
            client.close()

    sender = threading.Thread(target=_sender_loop, daemon=True)
    sender.start()

    try:
        model = str(job.get("model") or "").strip().lower()
        if model not in DEFAULT_MODELS:
            raise ValueError(f"Unsupported model {model!r}; expected one of neon, fable, astra")
        exe = clis.get(model)
        if not exe:
            raise ValueError(f"CLI for {model!r} ({DEFAULT_MODELS[model]['exe']}) is not installed on this machine")
        override = job.get("model_override")
        model_name = DEFAULT_MODELS[model]["model"]
        if override is not None and str(override).strip():
            cand = str(override).strip()
            if not MODEL_OVERRIDE_RE.fullmatch(cand):
                raise ValueError("Invalid model_override identifier")
            model_name = cand
        system_prompt = str(job.get("system_prompt") or "")
        msgs = _norm_messages(job.get("messages"))
        if not msgs:
            raise ValueError("messages must contain at least one non-empty message")

        kind = str(job.get("kind") or "stream")

        def _on_delta(delta: str) -> None:
            if kind != "stream" or cancelled[0]:
                return
            with cond:
                pending_deltas.append(delta)
                cond.notify()

        result = _run_cli(
            model,
            exe,
            model_name,
            system_prompt,
            msgs,
            on_delta=_on_delta,
            timeout_s=timeout_s,
        )
        with cond:
            terminal_box.append({"event": "done", **result})
            cond.notify()
    except Exception as exc:
        with cond:
            terminal_box.append({"event": "error", "message": str(exc)[:300]})
            cond.notify()
    finally:
        sender.join(timeout=20.0)


def run_relay_worker(
    server_url: str,
    pair_code: str,
    *,
    clis: dict[str, str | None] | None = None,
    timeout_s: float = CLI_TIMEOUT_S,
    poll_timeout_s: float = 25.0,
    stop_event: threading.Event | None = None,
    quiet: bool = False,
) -> int:
    origin = normalize_origin(server_url)
    if not origin.startswith(("https://", "http://")):
        print(f"error: invalid --server URL {server_url!r}", file=sys.stderr)
        return 2
    detected = detect_clis() if clis is None else clis
    ssl_ctx = _build_client_ssl_context()
    claim_url = f"{origin}/api/local-bridge/relay/claim"
    try:
        status, raw = _relay_http(
            "POST",
            claim_url,
            body={"pair_code": pair_code.strip(), "version": VERSION, "models": _models_payload(detected)},
            timeout=15.0,
            ssl_ctx=ssl_ctx,
        )
    except Exception as exc:
        print(f"error: could not reach {origin}: {exc}", file=sys.stderr)
        return 1
    if status != 200:
        detail = raw.decode("utf-8", errors="replace")[:300]
        try:
            parsed = json.loads(detail)
            detail = str(parsed.get("detail") or parsed.get("error") or detail)
        except Exception:
            pass
        print(f"error: pairing failed (HTTP {status}): {detail}", file=sys.stderr)
        return 1

    claimed = json.loads(raw.decode("utf-8"))
    pair_id = str(claimed["pair_id"])
    worker_token = str(claimed["worker_token"])
    ready_models = [f"{mid} ({DEFAULT_MODELS[mid]['exe']})" for mid, exe in detected.items() if exe]
    if not quiet:
        print("VBM Local CLI Bridge connected!")
        print(f"  Server:        {origin}")
        print(f"  Detected CLIs: {', '.join(ready_models) if ready_models else '(none found in PATH)'}")
        print("  Status:        Paired automatically — return to your browser (no token or certificate needed).")
        print("Press Ctrl+C to stop.")

    next_url = f"{origin}/api/local-bridge/relay/{pair_id}/next?timeout={int(max(1, min(30, poll_timeout_s)))}"
    auth_hdr = {"X-VBM-Worker-Token": worker_token}
    backoff = 1.0
    try:
        while stop_event is None or not stop_event.is_set():
            try:
                status, raw = _relay_http(
                    "GET",
                    next_url,
                    headers=auth_hdr,
                    timeout=poll_timeout_s + 10.0,
                    ssl_ctx=ssl_ctx,
                )
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                if stop_event is not None and stop_event.is_set():
                    break
                if not quiet:
                    print(f"  Bridge poll hiccup ({exc}); retrying in {int(backoff)}s...", file=sys.stderr)
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 10.0)
                continue

            backoff = 1.0
            if status == 204:
                continue
            if status in (401, 404, 410):
                if not quiet:
                    print("\nBrowser ended the Local Bridge session.")
                return 0
            if status != 200:
                time.sleep(2.0)
                continue
            try:
                job = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            t = threading.Thread(
                target=_execute_relay_job,
                args=(origin, pair_id, worker_token, job),
                kwargs={"clis": detected, "timeout_s": timeout_s, "ssl_ctx": ssl_ctx},
                daemon=True,
            )
            t.start()
    except KeyboardInterrupt:
        if not quiet:
            print("\nStopping VBM Local CLI Bridge.")
    finally:
        try:
            _relay_http(
                "POST",
                f"{origin}/api/local-bridge/relay/{pair_id}/disconnect",
                headers=auth_hdr,
                body={},
                timeout=3.0,
                ssl_ctx=ssl_ctx,
            )
        except Exception:
            pass
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in local CLI subscription bridge for VBM v8 x GigaLean Chat")
    parser.add_argument(
        "--pair",
        default="",
        help="One-time pairing code from the Local Bridge modal (outbound HTTPS relay; works in all browsers including Safari).",
    )
    parser.add_argument(
        "--server",
        default=os.environ.get("VBM_BRIDGE_SERVER", "https://vbm.gigalean.org"),
        help="VBM Chat server URL for --pair relay mode (default: https://vbm.gigalean.org).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Loopback bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Port to bind (default: 8787)")
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="Allowed browser origin (repeatable or comma-separated). Defaults to localhost:8080.",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("VBM_BRIDGE_TOKEN", ""),
        help="Optional pairing token (auto-generated on launch when omitted).",
    )
    parser.add_argument(
        "--tls",
        action="store_true",
        help="Serve loopback HTTPS using a local self-signed cert (needed for Safari in loopback mode).",
    )
    args = parser.parse_args(argv)

    if (args.pair or "").strip():
        return run_relay_worker(args.server, args.pair)

    try:
        safe_host = validate_host(args.host)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    raw_origins: list[str] = []
    for item in args.allow_origin:
        raw_origins.extend(part.strip() for part in item.split(",") if part.strip())
    if not raw_origins:
        raw_origins = [
            "https://vbm.gigalean.org",
            "https://gigalean-vbm.fly.dev",
            "http://127.0.0.1:8080",
            "http://localhost:8080",
        ]

    server = create_server(
        safe_host,
        args.port,
        allowed_origins=raw_origins,
        token=args.token or None,
        tls=bool(args.tls),
    )
    host_disp = f"[{safe_host}]" if ":" in safe_host else safe_host
    bound_port = server.server_address[1]
    scheme = "https" if args.tls else "http"
    ready_models = [f"{mid} ({DEFAULT_MODELS[mid]['exe']})" for mid, exe in server.clis.items() if exe]

    print("VBM Local CLI Bridge running (loopback only)")
    print(f"  Bridge URL:      {scheme}://{host_disp}:{bound_port}")
    print(f"  Allowed Origins: {', '.join(sorted(server.allowed_origins))}")
    print(f"  Detected CLIs:   {', '.join(ready_models) if ready_models else '(none found in PATH)'}")
    print(f"  Bridge Token:    {server.token}")
    if args.tls and server.tls_cert_path is not None:
        if sys.platform == "darwin":
            if _ensure_macos_keychain_trust(server.tls_cert_path):
                print("  TLS Cert Trust:  trusted in macOS Login Keychain (Safari ready)")
            else:
                print(
                    "\nSafari requires the loopback cert to be trusted in your macOS Login Keychain for cross-origin fetch:\n"
                    f"  security add-trusted-cert -r trustAsRoot -p ssl -k ~/Library/Keychains/login.keychain-db {server.tls_cert_path}"
                )
        else:
            print(f"\nBrowser users: open {scheme}://{host_disp}:{bound_port}/health once in your browser to trust the local certificate.")
    print("\nPaste the Bridge URL and Bridge Token into Local Bridge -> Connect & Test.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping VBM Local CLI Bridge.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
