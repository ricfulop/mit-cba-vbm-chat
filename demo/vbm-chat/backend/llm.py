"""Neon (Gemini REST), Fable 5.2 (Anthropic Messages REST), and Astra (OpenAI-compatible REST) adapters.

API keys travel only in request headers (``x-goog-api-key`` / ``x-api-key`` / ``Authorization``),
are never placed in URLs, and are never logged or echoed in error text.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
import json
import os
import re
import time
from typing import Any

import httpx

from .config import Settings
from .models import MODEL_OVERRIDE_RE, HistoryMessage, ModelId, ModelStatus

_KEY_RE = re.compile(r"^[\x21-\x7e]{8,512}$")
_FENCE_RE = re.compile(r"^\s*```[A-Za-z0-9_-]*\s*\n?(.*?)\n?```\s*$", re.DOTALL)
CLI_TIMEOUT_S = 180.0
CLI_STDOUT_LIMIT = 4 * 1024 * 1024
MAX_ERROR_CHARS = 300
_CLI_MODEL_ALIASES: dict[tuple[ModelId, str], str] = {
    (ModelId.FABLE, "claude-fable-5-2"): "fable",
}


class ProviderNotConfiguredError(RuntimeError):
    """No API key (and no permitted local CLI) is available for this provider."""


class LlmError(RuntimeError):
    """Upstream provider failure (message is scrubbed of credentials)."""


@dataclass(frozen=True)
class ApiKeys:
    """Per-request bring-your-own keys or paired Local Bridge relay credentials (never persisted or logged)."""

    gemini: str | None = None
    anthropic: str | None = None
    openai: str | None = None
    bridge_pair_id: str | None = None
    bridge_token: str | None = None

    def __repr__(self) -> str:  # never leak keys through repr/logging
        return (
            f"ApiKeys(gemini={'set' if self.gemini else None}, "
            f"anthropic={'set' if self.anthropic else None}, "
            f"openai={'set' if self.openai else None}, "
            f"bridge={'set' if (self.bridge_pair_id and self.bridge_token) else None})"
        )


@dataclass(frozen=True)
class LlmChunk:
    delta: str


@dataclass(frozen=True)
class LlmUsage:
    input_tokens: int
    output_tokens: int
    model_name: str
    elapsed_ms: float


Message = HistoryMessage | Mapping[str, str]
UsageCallback = Callable[[LlmUsage], None]


def _norm_messages(messages: Sequence[Message]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in messages:
        role = m.role if isinstance(m, HistoryMessage) else str(m.get("role", "user"))
        content = m.content if isinstance(m, HistoryMessage) else str(m.get("content", ""))
        role = "assistant" if role == "assistant" else "user"
        if content.strip():
            out.append((role, content))
    return out


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse the outermost JSON object from model text (tolerates fences and prose)."""
    s = text.strip()
    m = _FENCE_RE.match(s)
    if m:
        s = m.group(1).strip()
    try:
        val = json.loads(s)
        if isinstance(val, dict):
            return val
    except ValueError:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end <= start:
        raise LlmError("model did not return a JSON object")
    try:
        val = json.loads(s[start : end + 1])
    except ValueError as exc:
        raise LlmError("model returned malformed JSON") from exc
    if not isinstance(val, dict):
        raise LlmError("model JSON is not an object")
    return val


def _scrub(text: str, secrets: Sequence[str | None]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text[:MAX_ERROR_CHARS]


def _cli_command(
    model: ModelId, exe: str, name: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
) -> tuple[list[str], bytes | None]:
    convo = "\n\n".join(f"{'Assistant' if r == 'assistant' else 'User'}: {c}" for r, c in msgs)
    if model == ModelId.FABLE:
        cli_model = _CLI_MODEL_ALIASES.get((model, name), name)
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
    prompt = f"{system_prompt}\n\n{convo}\n\nAssistant:"
    if model == ModelId.NEON:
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
    model: ModelId, line: str, usage: list[int], *, emitted_any: bool,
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

    if model == ModelId.NEON:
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

    if model == ModelId.FABLE:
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


async def _drain_bounded(stream: asyncio.StreamReader | None, max_bytes: int = 4096) -> bytes:
    if stream is None:
        return b""
    buf = bytearray()
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        remaining = max_bytes - len(buf)
        if remaining > 0:
            buf.extend(chunk[:remaining])
    return bytes(buf)


class LlmRouter:
    """Routes ``ModelId.NEON`` / ``ModelId.FABLE`` / ``ModelId.ASTRA`` to REST (or local CLI) transports."""

    LABELS = {
        ModelId.NEON: "Neon",
        ModelId.FABLE: "Fable 5.2",
        ModelId.ASTRA: "Astra 6.3",
    }
    _NOT_CONFIGURED = {
        ModelId.NEON: "Neon is not configured: set GEMINI_API_KEY on the server or send the X-Gemini-Api-Key header.",
        ModelId.FABLE: "Fable 5.2 is not configured: set ANTHROPIC_API_KEY on the server or send the X-Anthropic-Api-Key header.",
        ModelId.ASTRA: "Astra 6.3 is not configured: set OPENAI_API_KEY on the server or send the X-OpenAI-Api-Key header.",
    }
    _KEY_FIELDS = {
        ModelId.NEON: "gemini",
        ModelId.FABLE: "anthropic",
        ModelId.ASTRA: "openai",
    }
    _SETTINGS_KEY_FIELDS = {
        ModelId.NEON: "gemini_api_key",
        ModelId.FABLE: "anthropic_api_key",
        ModelId.ASTRA: "openai_api_key",
    }
    _CLI_FIELDS = {
        ModelId.NEON: "agy_bin",
        ModelId.FABLE: "claude_bin",
        ModelId.ASTRA: "codex_bin",
    }
    _MODEL_FIELDS = {
        ModelId.NEON: "gemini_model",
        ModelId.FABLE: "anthropic_model",
        ModelId.ASTRA: "openai_model",
    }

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        bridge_relay: Any = None,
    ) -> None:
        self.settings = settings
        self.bridge_relay = bridge_relay
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=10.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=40, keepalive_expiry=30.0),
            headers={"User-Agent": "vbm-chat-demo/0.1"},
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # ----------------------------------------------------------- configuration
    def _settings_key(self, model: ModelId) -> str | None:
        return getattr(self.settings, self._SETTINGS_KEY_FIELDS[model])

    def _cli_bin(self, model: ModelId) -> str | None:
        if not self.settings.allow_local_cli:
            return None
        return getattr(self.settings, self._CLI_FIELDS[model])

    def _request_key(self, model: ModelId, api_keys: ApiKeys | None) -> str | None:
        if api_keys is None:
            return None
        key = getattr(api_keys, self._KEY_FIELDS[model])
        return key.strip() if key and key.strip() else None

    def _resolve_key(self, model: ModelId, api_keys: ApiKeys | None) -> str | None:
        key = self._request_key(model, api_keys) or self._settings_key(model)
        if key and not _KEY_RE.fullmatch(key):
            raise LlmError("API key has an invalid format")
        return key

    def model_status(self) -> dict[str, ModelStatus]:
        out: dict[str, ModelStatus] = {}
        for mid in (ModelId.NEON, ModelId.FABLE, ModelId.ASTRA):
            api = bool(self._settings_key(mid))
            cli = self._cli_bin(mid) is not None
            out[mid.value] = ModelStatus(
                id=mid,
                label=self.LABELS[mid],
                model=self.resolve_model_name(mid),
                api_configured=api,
                cli_available=cli,
                ready=api or cli,
            )
        return out

    def resolve_model_name(self, model: ModelId, override: str | None = None) -> str:
        if override and override.strip():
            cleaned = override.strip()
            if not MODEL_OVERRIDE_RE.fullmatch(cleaned):
                raise LlmError("invalid model override")
            return cleaned
        return getattr(self.settings, self._MODEL_FIELDS[model])

    def _bridge_creds(self, api_keys: ApiKeys | None) -> tuple[str, str] | None:
        if self.bridge_relay is None or api_keys is None:
            return None
        pair_id = (api_keys.bridge_pair_id or "").strip()
        token = (api_keys.bridge_token or "").strip()
        if not pair_id or not token:
            return None
        return pair_id, token

    def _bridge_ready(self, model: ModelId, api_keys: ApiKeys | None) -> bool:
        creds = self._bridge_creds(api_keys)
        if creds is None:
            return False
        pair_id, token = creds
        try:
            health = self.bridge_relay.get_health(pair_id, token)
        except Exception:
            return False
        models = health.get("models") if isinstance(health, Mapping) else None
        if isinstance(models, Mapping):
            meta = models.get(model.value)
            if isinstance(meta, Mapping) and "ready" in meta:
                return bool(meta["ready"])
        return True

    def is_configured(self, model: ModelId, api_keys: ApiKeys | None = None) -> bool:
        return bool(
            self._request_key(model, api_keys)
            or self._settings_key(model)
            or self._bridge_ready(model, api_keys)
            or self._cli_bin(model)
        )

    # ---------------------------------------------------------------- streaming
    async def stream_text(
        self,
        model: ModelId,
        system_prompt: str,
        messages: Sequence[Message],
        *,
        api_keys: ApiKeys | None = None,
        model_override: str | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        on_usage: UsageCallback | None = None,
    ) -> AsyncIterator[str]:
        """Yield text deltas; ``on_usage`` receives token usage once the stream ends."""
        name = self.resolve_model_name(model, model_override)
        msgs = _norm_messages(messages)
        if not msgs:
            raise LlmError("no messages to send")
        key = self._resolve_key(model, api_keys)
        t0 = time.perf_counter()
        usage = [0, 0]
        if key:
            streamers = {
                ModelId.NEON: self._gemini_stream,
                ModelId.FABLE: self._anthropic_stream,
                ModelId.ASTRA: self._openai_stream,
            }
            gen = streamers[model](name, key, system_prompt, msgs, max_tokens, temperature, usage)
        elif self._bridge_ready(model, api_keys):
            assert api_keys is not None
            clean_override = model_override.strip() if (model_override and model_override.strip()) else None
            gen = self._bridge_stream(model, clean_override, api_keys, system_prompt, msgs, usage)
        else:
            cli = self._cli_bin(model)
            if cli is None:
                raise ProviderNotConfiguredError(self._not_configured_message(model))
            gen = self._cli_stream(model, cli, name, system_prompt, msgs, usage)
        async for delta in gen:
            if delta:
                yield delta
        if on_usage is not None:
            on_usage(LlmUsage(usage[0], usage[1], name, round((time.perf_counter() - t0) * 1000.0, 2)))

    async def complete_json(
        self,
        model: ModelId,
        system_prompt: str,
        user_prompt: str,
        *,
        api_keys: ApiKeys | None = None,
        model_override: str | None = None,
        max_tokens: int = 2048,
    ) -> tuple[dict[str, Any], LlmUsage]:
        name = self.resolve_model_name(model, model_override)
        key = self._resolve_key(model, api_keys)
        t0 = time.perf_counter()
        msgs = [("user", user_prompt)]
        if key:
            completers = {
                ModelId.NEON: self._gemini_complete,
                ModelId.FABLE: self._anthropic_complete,
                ModelId.ASTRA: self._openai_complete,
            }
            text, tin, tout = await completers[model](name, key, system_prompt, msgs, max_tokens)
        elif self._bridge_ready(model, api_keys):
            assert api_keys is not None
            clean_override = model_override.strip() if (model_override and model_override.strip()) else None
            usage = [0, 0]
            parts = [d async for d in self._bridge_stream(model, clean_override, api_keys, system_prompt, msgs, usage)]
            text, tin, tout = "".join(parts), usage[0], usage[1]
        else:
            cli = self._cli_bin(model)
            if cli is None:
                raise ProviderNotConfiguredError(self._not_configured_message(model))
            usage = [0, 0]
            parts = [d async for d in self._cli_stream(model, cli, name, system_prompt, msgs, usage)]
            text, tin, tout = "".join(parts), usage[0], usage[1]
        data = extract_json_object(text)
        return data, LlmUsage(tin, tout, name, round((time.perf_counter() - t0) * 1000.0, 2))

    @classmethod
    def _not_configured_message(cls, model: ModelId) -> str:
        return cls._NOT_CONFIGURED[model]

    # ------------------------------------------------------------------ Gemini
    def _gemini_url(self, name: str, method: str, suffix: str = "") -> str:
        bare = name[len("models/") :] if name.startswith("models/") else name
        return f"{self.settings.gemini_base_url}/models/{bare}:{method}{suffix}"

    @staticmethod
    def _gemini_body(
        system_prompt: str,
        msgs: Sequence[tuple[str, str]],
        max_tokens: int,
        temperature: float | None,
        *,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        contents: list[dict[str, Any]] = []
        for role, text in msgs:
            grole = "model" if role == "assistant" else "user"
            if contents and contents[-1]["role"] == grole:
                contents[-1]["parts"][0]["text"] += "\n\n" + text
            else:
                contents.append({"role": grole, "parts": [{"text": text}]})
        while contents and contents[0]["role"] != "user":
            contents.pop(0)
        cfg: dict[str, Any] = {"maxOutputTokens": int(max_tokens)}
        if temperature is not None:
            cfg["temperature"] = float(temperature)
        if json_mode:
            cfg["responseMimeType"] = "application/json"
        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": cfg,
        }

    @staticmethod
    def _gemini_text(chunk: Mapping[str, Any]) -> str:
        cands = chunk.get("candidates")
        if not isinstance(cands, list) or not cands:
            return ""
        content = cands[0].get("content") if isinstance(cands[0], Mapping) else None
        parts = content.get("parts") if isinstance(content, Mapping) else None
        if not isinstance(parts, list):
            return ""
        return "".join(p["text"] for p in parts if isinstance(p, Mapping) and isinstance(p.get("text"), str)
                       and not p.get("thought"))

    @staticmethod
    def _gemini_usage(chunk: Mapping[str, Any], usage: list[int]) -> None:
        um = chunk.get("usageMetadata")
        if isinstance(um, Mapping):
            tin = um.get("promptTokenCount")
            out = (um.get("candidatesTokenCount") or 0) + (um.get("thoughtsTokenCount") or 0)
            if isinstance(tin, int):
                usage[0] = tin
            if isinstance(out, int) and out:
                usage[1] = out

    async def _gemini_stream(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
        max_tokens: int, temperature: float, usage: list[int],
    ) -> AsyncIterator[str]:
        url = self._gemini_url(name, "streamGenerateContent", "?alt=sse")
        body = self._gemini_body(system_prompt, msgs, max_tokens, temperature)
        headers = {"x-goog-api-key": key, "content-type": "application/json"}
        try:
            async with self._client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    raw = (await resp.aread()).decode("utf-8", "replace")
                    raise LlmError(f"Neon HTTP {resp.status_code}: {_scrub(raw, [key])}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(chunk, Mapping):
                        continue
                    self._gemini_usage(chunk, usage)
                    text = self._gemini_text(chunk)
                    if text:
                        yield text
        except httpx.HTTPError as exc:
            raise LlmError(f"Neon request failed: {type(exc).__name__}") from exc

    async def _gemini_complete(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]], max_tokens: int,
    ) -> tuple[str, int, int]:
        url = self._gemini_url(name, "generateContent")
        body = self._gemini_body(system_prompt, msgs, max_tokens, 0.1, json_mode=True)
        headers = {"x-goog-api-key": key, "content-type": "application/json"}
        try:
            resp = await self._client.post(url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise LlmError(f"Neon request failed: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise LlmError(f"Neon HTTP {resp.status_code}: {_scrub(resp.text, [key])}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise LlmError("Neon returned non-JSON") from exc
        usage = [0, 0]
        self._gemini_usage(data, usage)
        return self._gemini_text(data), usage[0], usage[1]

    # --------------------------------------------------------------- Anthropic
    @staticmethod
    def _anthropic_payload(
        name: str,
        system_prompt: str,
        msgs: Sequence[tuple[str, str]],
        max_tokens: int,
        temperature: float | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        for role, text in msgs:
            arole = "assistant" if role == "assistant" else "user"
            if messages and messages[-1]["role"] == arole:
                messages[-1]["content"] += "\n\n" + text
            else:
                messages.append({"role": arole, "content": text})
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        # Enable Anthropic ephemeral prompt caching for large static system prompts
        # (formalizer / repair / autoresearch frontiers) while keeping short prompts plain.
        system_field: Any = (
            [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}]
            if len(system_prompt) >= 2048
            else system_prompt
        )
        payload: dict[str, Any] = {
            "model": name,
            "system": system_field,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "stream": bool(stream),
        }
        if temperature is not None:
            payload["temperature"] = float(temperature)
        return payload

    async def _anthropic_stream(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
        max_tokens: int, temperature: float, usage: list[int],
    ) -> AsyncIterator[str]:
        url = f"{self.settings.anthropic_base_url}/messages"
        payload = self._anthropic_payload(name, system_prompt, msgs, max_tokens, temperature, stream=True)
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        try:
            async with self._client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code != 200:
                    raw = (await resp.aread()).decode("utf-8", "replace")
                    raise LlmError(f"Fable HTTP {resp.status_code}: {_scrub(raw, [key])}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(chunk, Mapping):
                        continue
                    ctype = chunk.get("type")
                    if ctype == "message_start":
                        msg = chunk.get("message")
                        u = msg.get("usage") if isinstance(msg, Mapping) else None
                        if isinstance(u, Mapping):
                            tin = (
                                int(u.get("input_tokens") or 0)
                                + int(u.get("cache_creation_input_tokens") or 0)
                                + int(u.get("cache_read_input_tokens") or 0)
                            )
                            if tin > 0:
                                usage[0] = tin
                    elif ctype == "content_block_delta":
                        delta = chunk.get("delta")
                        if isinstance(delta, Mapping) and delta.get("type") == "text_delta":
                            text = delta.get("text")
                            if isinstance(text, str) and text:
                                yield text
                    elif ctype == "message_delta":
                        u = chunk.get("usage")
                        if isinstance(u, Mapping) and isinstance(u.get("output_tokens"), int):
                            usage[1] = u["output_tokens"]
        except httpx.HTTPError as exc:
            raise LlmError(f"Fable request failed: {type(exc).__name__}") from exc

    async def _anthropic_complete(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]], max_tokens: int,
    ) -> tuple[str, int, int]:
        url = f"{self.settings.anthropic_base_url}/messages"
        payload = self._anthropic_payload(name, system_prompt, msgs, max_tokens, 0.1, stream=False)
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        try:
            resp = await self._client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise LlmError(f"Fable request failed: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise LlmError(f"Fable HTTP {resp.status_code}: {_scrub(resp.text, [key])}")
        try:
            data = resp.json()
            blocks = data.get("content")
            text = "".join(
                b["text"]
                for b in (blocks if isinstance(blocks, list) else [])
                if isinstance(b, Mapping) and b.get("type") == "text" and isinstance(b.get("text"), str)
            )
        except (ValueError, TypeError) as exc:
            raise LlmError("Fable returned an unexpected response") from exc
        u = data.get("usage") if isinstance(data, Mapping) else None
        tin = (
            int(u.get("input_tokens") or 0)
            + int(u.get("cache_creation_input_tokens") or 0)
            + int(u.get("cache_read_input_tokens") or 0)
        ) if isinstance(u, Mapping) else 0
        tout = int(u.get("output_tokens") or 0) if isinstance(u, Mapping) else 0
        return text, tin, tout

    # ------------------------------------------------------------------ OpenAI
    def _openai_payload(
        self, name: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
        max_tokens: int, temperature: float | None, *, stream: bool, json_mode: bool = False,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages += [{"role": r, "content": c} for r, c in msgs]
        payload: dict[str, Any] = {"model": name, "messages": messages, "max_completion_tokens": int(max_tokens)}
        if temperature is not None:
            payload["temperature"] = float(temperature)
        if stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _unsupported_params(error_text: str, payload: Mapping[str, Any]) -> list[str]:
        low = error_text.lower()
        return [p for p in ("max_completion_tokens", "temperature", "response_format") if p in low and p in payload]

    async def _openai_stream(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
        max_tokens: int, temperature: float, usage: list[int],
    ) -> AsyncIterator[str]:
        url = f"{self.settings.openai_base_url}/chat/completions"
        payload = self._openai_payload(name, system_prompt, msgs, max_tokens, temperature, stream=True)
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
        for attempt in (0, 1):
            try:
                async with self._client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code == 400 and attempt == 0:
                        raw = (await resp.aread()).decode("utf-8", "replace")
                        bad = self._unsupported_params(raw, payload)
                        if bad:
                            for p in bad:
                                payload.pop(p, None)
                            continue
                        raise LlmError(f"Astra HTTP 400: {_scrub(raw, [key])}")
                    if resp.status_code != 200:
                        raw = (await resp.aread()).decode("utf-8", "replace")
                        raise LlmError(f"Astra HTTP {resp.status_code}: {_scrub(raw, [key])}")
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(data)
                        except ValueError:
                            continue
                        if not isinstance(chunk, Mapping):
                            continue
                        u = chunk.get("usage")
                        if isinstance(u, Mapping):
                            if isinstance(u.get("prompt_tokens"), int):
                                usage[0] = u["prompt_tokens"]
                            if isinstance(u.get("completion_tokens"), int):
                                usage[1] = u["completion_tokens"]
                        choices = chunk.get("choices")
                        if isinstance(choices, list) and choices and isinstance(choices[0], Mapping):
                            delta = choices[0].get("delta")
                            text = delta.get("content") if isinstance(delta, Mapping) else None
                            if isinstance(text, str) and text:
                                yield text
                    return
            except httpx.HTTPError as exc:
                raise LlmError(f"Astra request failed: {type(exc).__name__}") from exc

    async def _openai_complete(
        self, name: str, key: str, system_prompt: str, msgs: Sequence[tuple[str, str]], max_tokens: int,
    ) -> tuple[str, int, int]:
        url = f"{self.settings.openai_base_url}/chat/completions"
        payload = self._openai_payload(name, system_prompt, msgs, max_tokens, 0.1, stream=False, json_mode=True)
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
        resp: httpx.Response | None = None
        for attempt in (0, 1):
            try:
                resp = await self._client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                raise LlmError(f"Astra request failed: {type(exc).__name__}") from exc
            if resp.status_code == 400 and attempt == 0:
                bad = self._unsupported_params(resp.text, payload)
                if bad:
                    for p in bad:
                        payload.pop(p, None)
                    continue
            break
        assert resp is not None
        if resp.status_code != 200:
            raise LlmError(f"Astra HTTP {resp.status_code}: {_scrub(resp.text, [key])}")
        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmError("Astra returned an unexpected response") from exc
        u = data.get("usage") if isinstance(data, Mapping) else None
        tin = u.get("prompt_tokens", 0) if isinstance(u, Mapping) else 0
        tout = u.get("completion_tokens", 0) if isinstance(u, Mapping) else 0
        return text, int(tin or 0), int(tout or 0)

    # --------------------------------------------------------- local CLI fallback
    async def _cli_stream(
        self, model: ModelId, exe: str, name: str, system_prompt: str, msgs: Sequence[tuple[str, str]],
        usage: list[int],
    ) -> AsyncIterator[str]:
        args, stdin_data = _cli_command(model, exe, name, system_prompt, msgs)
        env = (
            {k: v for k, v in os.environ.items() if k not in {"CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"}}
            if model == ModelId.FABLE
            else None
        )
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                limit=CLI_STDOUT_LIMIT,
            )
        except OSError as exc:
            raise LlmError(f"could not start local CLI: {type(exc).__name__}") from exc
        stderr_task = asyncio.create_task(_drain_bounded(proc.stderr))
        emitted_any = False
        cli_error: str | None = None
        deadline = time.monotonic() + CLI_TIMEOUT_S
        try:
            if stdin_data is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(stdin_data)
                    await proc.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    proc.stdin.close()
            assert proc.stdout is not None
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
                if not raw_line:
                    break
                delta, err = _parse_cli_event(
                    model, raw_line.decode("utf-8", "replace"), usage, emitted_any=emitted_any,
                )
                if delta:
                    emitted_any = True
                    yield delta
                if err:
                    cli_error = err
                    break
            await asyncio.wait_for(proc.wait(), timeout=max(1.0, deadline - time.monotonic()))
            stderr_bytes = await stderr_task
        except TimeoutError as exc:
            raise LlmError("local CLI timed out") from exc
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
            if not stderr_task.done():
                stderr_task.cancel()
            try:
                await stderr_task
            except asyncio.CancelledError:
                pass
        if cli_error:
            raise LlmError(f"local CLI error: {_scrub(cli_error, [])}")
        if proc.returncode != 0:
            detail = _scrub(stderr_bytes.decode("utf-8", "replace").strip(), [])
            raise LlmError(f"local CLI exited with status {proc.returncode}" + (f": {detail}" if detail else ""))

    # ---------------------------------------------------- paired Local CLI Bridge
    async def _bridge_stream(
        self,
        model: ModelId,
        model_override: str | None,
        api_keys: ApiKeys,
        system_prompt: str,
        msgs: Sequence[tuple[str, str]],
        usage: list[int],
    ) -> AsyncIterator[str]:
        creds = self._bridge_creds(api_keys)
        if creds is None:
            raise ProviderNotConfiguredError(self._not_configured_message(model))
        pair_id, token = creds
        try:
            sess, job = self.bridge_relay.enqueue_job(
                pair_id,
                token,
                kind="stream",
                payload={
                    "model": model.value,
                    "system_prompt": system_prompt,
                    "messages": [{"role": r, "content": c} for r, c in msgs],
                    "model_override": model_override,
                },
            )
        except Exception as exc:
            raise LlmError(f"Local CLI bridge unavailable: {_scrub(str(exc), [token])}") from exc

        deadline = time.monotonic() + CLI_TIMEOUT_S
        emitted_any = False
        finished = False
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LlmError("Local CLI bridge timed out waiting for response")
                try:
                    ev = await asyncio.wait_for(job.events.get(), timeout=remaining)
                except TimeoutError as exc:
                    raise LlmError("Local CLI bridge timed out waiting for response") from exc
                ev_type = str(ev.get("event") or "")
                if ev_type == "delta":
                    text = ev.get("text")
                    if isinstance(text, str) and text:
                        emitted_any = True
                        yield text
                elif ev_type == "done":
                    finished = True
                    usage[0] = int(ev.get("input_tokens") or 0)
                    usage[1] = int(ev.get("output_tokens") or 0)
                    if not emitted_any:
                        full = ev.get("text")
                        if isinstance(full, str) and full:
                            yield full
                    return
                elif ev_type == "error":
                    finished = True
                    msg = str(ev.get("message") or "Local CLI bridge failed")
                    raise LlmError(f"Local CLI bridge error: {_scrub(msg, [token])}")
        finally:
            if finished:
                self.bridge_relay.finish_job(sess, job.job_id)
            else:
                self.bridge_relay.cancel_job(sess, job)
