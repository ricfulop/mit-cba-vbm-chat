"""Typed runtime configuration loaded strictly at the process boundary."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil

from . import DEMO_ROOT
from vbm_v9.cslib import resolve_cslib_overlay_dir


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return float(raw.strip())


def _default_base_mods(lean_dir: Path) -> tuple[str, ...]:
    env_mods = os.environ.get("VBM_CHAT_BASE_MODS", "").strip()
    if env_mods:
        parts = tuple(p.strip() for p in env_mods.split(",") if p.strip())
        if parts:
            return parts
    mathlib_olean = lean_dir / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib" / "lean" / "Mathlib.olean"
    if mathlib_olean.is_file():
        return ("Mathlib",)
    return ("Init",)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    lean_dir: Path
    lean_bin: Path
    lean_sysroot: Path
    base_mods: tuple[str, ...]
    lean_path_override: str | None
    lean_enabled: bool
    lean_workers: int
    lean_rpc_timeout_s: float
    lean_startup_timeout_s: float
    lean_max_heartbeats: int
    lean_rss_limit_bytes: int
    gemini_api_key: str | None
    gemini_model: str
    gemini_base_url: str
    anthropic_api_key: str | None
    anthropic_model: str
    anthropic_base_url: str
    openai_api_key: str | None
    openai_model: str
    openai_base_url: str
    allow_local_cli: bool
    agy_bin: str | None
    claude_bin: str | None
    codex_bin: str | None
    gigalean_host: str
    gigalean_offline: bool
    gigalean_timeout_s: float
    stats_ttl_s: float
    search_cache_ttl_s: float
    lean_health_ttl_s: float
    trust_proxy_headers: bool
    max_repair_rounds: int
    max_claims_per_turn: int
    rate_limit_rpm: int
    max_message_chars: int
    session_ttl_hours: float
    use_global_cache: bool
    cors_origins: tuple[str, ...]
    gigalean_key: str | None = None
    repair_fanout: int = 2
    cslib_overlay_dir: Path | None = None

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def global_store_dir(self) -> Path:
        return self.data_dir / "global"

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = Path(os.environ.get("VBM_CHAT_DATA_DIR", str(DEMO_ROOT / "data"))).expanduser().resolve()
        lean_dir = Path(os.environ.get("VBM_CHAT_LEAN_DIR", str(DEMO_ROOT / "lean"))).expanduser().resolve()
        default_bin = lean_dir / ".lake" / "build" / "bin" / "vbm-chat-verifier"
        lean_bin = Path(os.environ.get("VBM_CHAT_LEAN_BIN", str(default_bin))).expanduser().resolve()
        default_sysroot = Path.home() / ".elan" / "toolchains" / "leanprover--lean4---v4.37.1"
        lean_sysroot = Path(os.environ.get("VBM_V8_SYSROOT", str(default_sysroot))).expanduser().resolve()
        base_mods = _default_base_mods(lean_dir)
        cors_raw = os.environ.get("VBM_CHAT_CORS_ORIGINS", "*").strip()
        cors_origins = tuple(o.strip() for o in cors_raw.split(",") if o.strip()) or ("*",)
        allow_cli = _env_bool("VBM_CHAT_ALLOW_LOCAL_CLI", False)
        return cls(
            host=os.environ.get("VBM_CHAT_HOST", "0.0.0.0"),
            port=_env_int("VBM_CHAT_PORT", 8080),
            data_dir=data_dir,
            lean_dir=lean_dir,
            lean_bin=lean_bin,
            lean_sysroot=lean_sysroot,
            base_mods=base_mods,
            lean_path_override=os.environ.get("VBM_CHAT_LEAN_PATH") or None,
            lean_enabled=_env_bool("VBM_CHAT_LEAN_ENABLED", True),
            lean_workers=max(1, _env_int("VBM_CHAT_LEAN_WORKERS", 1)),
            lean_rpc_timeout_s=_env_float("VBM_CHAT_LEAN_TIMEOUT_S", 30.0),
            lean_startup_timeout_s=_env_float("VBM_CHAT_LEAN_STARTUP_TIMEOUT_S", 180.0),
            lean_max_heartbeats=min(24_000_000, max(500_000, _env_int("VBM_CHAT_MAX_HEARTBEATS", 8_000_000))),
            lean_rss_limit_bytes=_env_int("VBM_CHAT_RSS_LIMIT_GIB", 14) * 1024 * 1024 * 1024,
            gemini_api_key=os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None,
            gemini_model=os.environ.get("NEON_MODEL", os.environ.get("GEMINI_MODEL", "gemini-4-neon-medium")).strip(),
            gemini_base_url=os.environ.get(
                "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
            ).rstrip("/"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            anthropic_model=os.environ.get("FABLE_MODEL", os.environ.get("ANTHROPIC_MODEL", "claude-fable-5-2")).strip(),
            anthropic_base_url=os.environ.get(
                "ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1"
            ).rstrip("/"),
            openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
            openai_model=os.environ.get("ASTRA_MODEL", os.environ.get("OPENAI_MODEL", "gpt-6.3-astra")).strip(),
            openai_base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            allow_local_cli=allow_cli,
            agy_bin=shutil.which("agy") if allow_cli else None,
            claude_bin=shutil.which("claude") if allow_cli else None,
            codex_bin=shutil.which("codex") if allow_cli else None,
            gigalean_host=os.environ.get("GIGALEAN_HOST", "api.gigalean.org").strip(),
            gigalean_offline=_env_bool("VBM_OFFLINE", False),
            gigalean_timeout_s=_env_float("GIGALEAN_TIMEOUT_S", 15.0),
            stats_ttl_s=_env_float("VBM_CHAT_STATS_TTL_S", 60.0),
            search_cache_ttl_s=max(0.0, _env_float("VBM_CHAT_SEARCH_CACHE_TTL_S", 300.0)),
            lean_health_ttl_s=max(0.0, _env_float("VBM_CHAT_LEAN_HEALTH_TTL_S", 5.0)),
            trust_proxy_headers=_env_bool("VBM_CHAT_TRUST_PROXY_HEADERS", False),
            max_repair_rounds=max(0, min(4, _env_int("VBM_CHAT_MAX_REPAIR_ROUNDS", 2))),
            max_claims_per_turn=max(1, min(6, _env_int("VBM_CHAT_MAX_CLAIMS_PER_TURN", 3))),
            rate_limit_rpm=max(0, _env_int("VBM_CHAT_RATE_LIMIT_RPM", 30)),
            max_message_chars=max(200, _env_int("VBM_CHAT_MAX_MESSAGE_CHARS", 8000)),
            session_ttl_hours=_env_float("VBM_CHAT_SESSION_TTL_HOURS", 24.0),
            use_global_cache=_env_bool("VBM_CHAT_USE_GLOBAL_CACHE", True),
            cors_origins=cors_origins,
            gigalean_key=os.environ.get("VBM_GIGALEAN_KEY") or None,
            repair_fanout=max(1, min(3, _env_int("VBM_CHAT_REPAIR_FANOUT", 2))),
            cslib_overlay_dir=resolve_cslib_overlay_dir(),
        )
