"""Neon (Gemini REST) and Astra (OpenAI-compatible REST) provider adapters.

API keys travel only in request headers (``x-goog-api-key`` / ``Authorization``),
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
    openai: str | None = None

    def __repr__(self) -> str:  # never leak keys through repr/logging
        return f"ApiKeys(gemini={'set' if self.gemini else None}, openai={'set' if self.openai else None})"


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
    """Routes ``ModelId.NEON`` / ``ModelId.ASTRA`` to their REST (or local CLI) transports."""

    LABELS = {ModelId.NEON: "Neon", ModelId.ASTRA: "Astra"}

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
        return self.settings.gemini_api_key if model == ModelId.NEON else self.settings.openai_api_key

    def _cli_bin(self, model: ModelId) -> str | None:
        if not self.settings.allow_local_cli:
            return None
        return self.settings.agy_bin if model == ModelId.NEON else self.settings.codex_bin

    def _request_key(self, model: ModelId, api_keys: ApiKeys | None) -> str | None:
        if api_keys is None:
            return None
        key = api_keys.gemini if model == ModelId.NEON else api_keys.openai
        return key.strip() if key and key.strip() else None

    def _resolve_key(self, model: ModelId, api_keys: ApiKeys | None) -> str | None:
        key = self._request_key(model, api_keys) or self._settings_key(model)
        if key and not _KEY_RE.fullmatch(key):
            raise LlmError("API key has an invalid format")
        return key

    def model_status(self) -> dict[str, ModelStatus]:
        out: dict[str, ModelStatus] = {}
        for mid in (ModelId.NEON, ModelId.ASTRA):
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
        return self.settings.gemini_model if model == ModelId.NEON else self.settings.openai_model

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
            gen = (
                self._gemini_stream(name, key, system_prompt, msgs, max_tokens, temperature, usage)
                if model == ModelId.NEON
                else self._openai_stream(name, key, system_prompt, msgs, max_tokens, temperature, usage)
            )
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
            if model == ModelId.NEON:
                text, tin, tout = await self._gemini_complete(name, key, system_prompt, msgs, max_tokens)
            else:
                text, tin, tout = await self._openai_complete(name, key, system_prompt, msgs, max_tokens)
        else:
            cli = self._cli_bin(model)
            if cli is None:
                raise ProviderNotConfiguredError(self._not_configured_message(model))
            parts = [d async for d in self._cli_stream(model, cli, name, system_prompt, msgs)]
            text, tin, tout = "".join(parts), 0, 0
        data = extract_json_object(text)
        return data, LlmUsage(tin, tout, name, round((time.perf_counter() - t0) * 1000.0, 2))

    @staticmethod
    def _not_configured_message(model: ModelId) -> str:
        if model == ModelId.NEON:
            return "Neon is not configured: set GEMINI_API_KEY on the server or send the X-Gemini-Api-Key header."
        return "Astra is not configured: set OPENAI_API_KEY on the server or send the X-OpenAI-Api-Key header."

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
        if model == ModelId.NEON:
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
