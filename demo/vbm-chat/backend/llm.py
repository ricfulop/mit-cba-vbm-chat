"""Neon (Gemini REST), Fable 5.2 (Anthropic Messages REST), and Astra (OpenAI-compatible REST) adapters.

API keys travel only in request headers (``x-goog-api-key`` / ``x-api-key`` / ``Authorization``),
are never placed in URLs, and are never logged or echoed in error text.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
import json
import re
import time
from typing import Any

import httpx

from .config import Settings
from .models import MODEL_OVERRIDE_RE, HistoryMessage, ModelId, ModelStatus

_KEY_RE = re.compile(r"^[\x21-\x7e]{8,512}$")
_FENCE_RE = re.compile(r"^\s*```[A-Za-z0-9_-]*\s*\n?(.*?)\n?```\s*$", re.DOTALL)
CLI_TIMEOUT_S = 180.0
MAX_ERROR_CHARS = 300


class ProviderNotConfiguredError(RuntimeError):
    """No API key (and no permitted local CLI) is available for this provider."""


class LlmError(RuntimeError):
    """Upstream provider failure (message is scrubbed of credentials)."""


@dataclass(frozen=True)
class ApiKeys:
    """Per-request bring-your-own keys (never persisted or logged)."""

    gemini: str | None = None
    anthropic: str | None = None
    openai: str | None = None

    def __repr__(self) -> str:  # never leak keys through repr/logging
        return (
            f"ApiKeys(gemini={'set' if self.gemini else None}, "
            f"anthropic={'set' if self.anthropic else None}, "
            f"openai={'set' if self.openai else None})"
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

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=10.0),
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

    def is_configured(self, model: ModelId, api_keys: ApiKeys | None = None) -> bool:
        return bool(self._request_key(model, api_keys) or self._settings_key(model) or self._cli_bin(model))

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
        else:
            cli = self._cli_bin(model)
            if cli is None:
                raise ProviderNotConfiguredError(self._not_configured_message(model))
            gen = self._cli_stream(model, cli, name, system_prompt, msgs)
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
        else:
            cli = self._cli_bin(model)
            if cli is None:
                raise ProviderNotConfiguredError(self._not_configured_message(model))
            parts = [d async for d in self._cli_stream(model, cli, name, system_prompt, msgs)]
            text, tin, tout = "".join(parts), 0, 0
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
        payload: dict[str, Any] = {
            "model": name,
            "system": system_prompt,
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
                        if isinstance(u, Mapping) and isinstance(u.get("input_tokens"), int):
                            usage[0] = u["input_tokens"]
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
        tin = u.get("input_tokens", 0) if isinstance(u, Mapping) else 0
        tout = u.get("output_tokens", 0) if isinstance(u, Mapping) else 0
        return text, int(tin or 0), int(tout or 0)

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
    ) -> AsyncIterator[str]:
        convo = "\n\n".join(f"{'Assistant' if r == 'assistant' else 'User'}: {c}" for r, c in msgs)
        prompt = f"{system_prompt}\n\n{convo}\n\nAssistant:"
        if model in (ModelId.NEON, ModelId.FABLE):
            args = [exe, "-p", prompt, "--model", name, "--output-format", "text"]
            stdin_data: bytes | None = None
        else:
            args = [exe, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", name, "-"]
            stdin_data = prompt.encode("utf-8")
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            raise LlmError(f"could not start local CLI: {type(exc).__name__}") from exc
        try:
            out, _ = await asyncio.wait_for(proc.communicate(stdin_data), timeout=CLI_TIMEOUT_S)
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise LlmError("local CLI timed out") from exc
        if proc.returncode != 0:
            raise LlmError(f"local CLI exited with status {proc.returncode}")
        text = out.decode("utf-8", "replace").strip()
        if text:
            yield text
