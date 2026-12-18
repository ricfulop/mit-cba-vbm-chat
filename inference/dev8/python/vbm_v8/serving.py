"""Track C standard DGX Spark GB10 vLLM serving profiles & parallel DELEGATE runner.

Default Spark GB10 profile (`spark_fp8_per_channel`, verified in Track C run 6de8ec42):
  --dtype bfloat16 --quantization fp8_per_channel --gpu-memory-utilization 0.85
  --max-num-batched-tokens 8192 --enable-prefix-caching

Measured on spark-0808 (NVIDIA GB10, vLLM 0.34.0, a1zhang/RLM-27B):
  - w=1 decode: 8.11 tok/s (1.73x vs dev.7 4.70 tok/s)
  - w=16 agg decode: 78.7 tok/s (1.39x vs dev.7 56.6 tok/s)
  - Warm shared-prefix TTFT: 0.51 s (4.49x vs dev.7 2.29 s; 832-tok Mamba/Attn pages)
  - w=4 sibling DELEGATE wall: 18.1 s (2.11x vs dev.7 38.2 s)
  - Model weights: 28.08 GiB (-44% vs 50.13 GiB BF16; +38.2 GiB KV cache)
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import dataclass
import hashlib
import json
import re
import textwrap
import time
from typing import Any, TypeVar

T = TypeVar("T")

DEFAULT_SPARK_PROFILE = "spark_fp8_per_channel"
QWEN35_MAMBA_PAGE_TOKENS = 832
DEFAULT_DELEGATE_MAX_SIBLINGS = 4
DEFAULT_TAIL_BURN_MAX_TOKENS = 2048


@dataclass(frozen=True)
class ServingProfile:
    """Immutable, digest-pinned serving configuration for VBM v8."""

    name: str
    backend: str
    dtype: str
    quantization: str | None
    enforce_eager: bool
    gpu_memory_utilization: float
    max_num_batched_tokens: int
    enable_prefix_caching: bool
    max_model_len: int = 16384
    max_num_seqs: int = 16
    mamba_page_tokens: int = QWEN35_MAMBA_PAGE_TOKENS
    notes: str = ""

    def vllm_args(
        self,
        model_path: str,
        *,
        host: str = "127.0.0.1",
        port: int = 8000,
        served_model_name: str = "pilot",
        vllm_bin: str = "vllm",
        language_model_only: bool = True,
    ) -> list[str]:
        if self.backend != "vllm_spark":
            raise ValueError(f"profile {self.name!r} is not a local vLLM Spark profile")
        args = [
            vllm_bin,
            "serve",
            model_path,
            "--host",
            host,
            "--port",
            str(port),
            "--served-model-name",
            served_model_name,
            "--dtype",
            self.dtype,
            "--max-model-len",
            str(self.max_model_len),
            "--max-num-seqs",
            str(self.max_num_seqs),
            "--gpu-memory-utilization",
            f"{self.gpu_memory_utilization:.2f}",
            "--max-num-batched-tokens",
            str(self.max_num_batched_tokens),
            "--generation-config",
            "vllm",
        ]
        if language_model_only:
            args.append("--language-model-only")
        if self.quantization:
            args.extend(["--quantization", self.quantization])
        if self.enforce_eager:
            args.append("--enforce-eager")
        if self.enable_prefix_caching:
            args.append("--enable-prefix-caching")
        else:
            args.append("--no-enable-prefix-caching")
        return args

    def profile_sha256(self) -> str:
        canonical = json.dumps(
            {
                "name": self.name,
                "backend": self.backend,
                "dtype": self.dtype,
                "quantization": self.quantization,
                "enforce_eager": self.enforce_eager,
                "gpu_memory_utilization": self.gpu_memory_utilization,
                "max_num_batched_tokens": self.max_num_batched_tokens,
                "enable_prefix_caching": self.enable_prefix_caching,
                "max_model_len": self.max_model_len,
                "max_num_seqs": self.max_num_seqs,
                "mamba_page_tokens": self.mamba_page_tokens,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()


SERVING_PROFILES: dict[str, ServingProfile] = {
    "spark_fp8_per_channel": ServingProfile(
        name="spark_fp8_per_channel",
        backend="vllm_spark",
        dtype="bfloat16",
        quantization="fp8_per_channel",
        enforce_eager=False,
        gpu_memory_utilization=0.85,
        max_num_batched_tokens=8192,
        enable_prefix_caching=True,
        notes="v8 Track C standard winner: 1.73x w=1, 4.5x warm TTFT, 2.11x w=4 DELEGATE, 28.1 GiB weights.",
    ),
    "spark_bf16_cudagraph_pc": ServingProfile(
        name="spark_bf16_cudagraph_pc",
        backend="vllm_spark",
        dtype="bfloat16",
        quantization=None,
        enforce_eager=False,
        gpu_memory_utilization=0.85,
        max_num_batched_tokens=8192,
        enable_prefix_caching=True,
        notes="Unquantized BF16 fallback with CUDA graphs + 832-token hybrid prefix caching (3.0x warm TTFT).",
    ),
    "spark_dev7_control": ServingProfile(
        name="spark_dev7_control",
        backend="vllm_spark",
        dtype="bfloat16",
        quantization=None,
        enforce_eager=True,
        gpu_memory_utilization=0.70,
        max_num_batched_tokens=4096,
        enable_prefix_caching=False,
        notes="Frozen v0.1.0-dev.7 Spark control settings for paired A/B comparisons.",
    ),
    "cloud_frontier": ServingProfile(
        name="cloud_frontier",
        backend="cloud_api",
        dtype="provider",
        quantization=None,
        enforce_eager=False,
        gpu_memory_utilization=0.0,
        max_num_batched_tokens=0,
        enable_prefix_caching=True,
        max_model_len=65536,
        max_num_seqs=16,
        mamba_page_tokens=0,
        notes="Frontier cloud API (Astra / Neon) paired with Track A persistent Lean pool.",
    ),
}


def get_serving_profile(name: str = DEFAULT_SPARK_PROFILE) -> ServingProfile:
    if name not in SERVING_PROFILES:
        raise KeyError(
            f"unknown serving profile {name!r}; expected one of {sorted(SERVING_PROFILES)}"
        )
    return SERVING_PROFILES[name]


def align_prefix_tokens(
    prefix_ids: Sequence[int],
    pad_token_id: int,
    *,
    page_size: int = QWEN35_MAMBA_PAGE_TOKENS,
) -> list[int]:
    """Pad a shared system+bank prefix to an exact multiple of vLLM's hybrid page size (832 tok)."""
    ids = list(prefix_ids)
    if page_size <= 1 or not ids:
        return ids
    rem = len(ids) % page_size
    if rem == 0:
        return ids
    return ids + [int(pad_token_id)] * (page_size - rem)


def extract_tactic_proof(answer_text: str) -> str:
    """Extract and dedent a Lean tactic proof body (fixes Track C t09 2-space indent bug)."""
    text = answer_text.strip()
    if not text:
        return ""
    m = re.search(r"```(?:lean4?|lean)?\s*\n(.*?)```", text, re.DOTALL | re.IGNORECASE)
    body = m.group(1) if m else text
    m_by = re.search(r":=\s*by\b(.*)$", body, re.DOTALL)
    if m_by:
        body = m_by.group(1)
    else:
        stripped = body.lstrip()
        if stripped.startswith("by "):
            body = stripped[3:]
        elif stripped.startswith("by\n"):
            body = stripped[3:]
    # Preserve relative indentation across multi-line tactics while removing common leading spaces
    lines = body.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    # If line 0 had leading whitespace stripped (e.g., right after `:= by`), dedent tail cleanly
    if len(lines) > 1 and not lines[0].startswith((" ", "\t")):
        tail_dedented = textwrap.dedent("\n".join(lines[1:]))
        return (lines[0].rstrip() + "\n" + tail_dedented).strip()
    return textwrap.dedent("\n".join(lines)).strip()


@dataclass(frozen=True)
class SiblingResult:
    """Outcome of one sibling subgoal call inside ParallelDelegateRunner."""

    index: int
    ok: bool
    value: Any = None
    error: str | None = None
    elapsed_ms: float = 0.0


class ParallelDelegateRunner:
    """Execute independent sibling DELEGATE child frames concurrently with tail-burn cutoffs."""

    def __init__(
        self,
        *,
        max_siblings: int = DEFAULT_DELEGATE_MAX_SIBLINGS,
        call_timeout_s: float = 120.0,
        max_tokens_per_call: int = DEFAULT_TAIL_BURN_MAX_TOKENS,
    ) -> None:
        if max_siblings < 1:
            raise ValueError("max_siblings must be >= 1")
        self.max_siblings = int(max_siblings)
        self.call_timeout_s = float(call_timeout_s)
        self.max_tokens_per_call = int(max_tokens_per_call)

    def run_siblings(
        self,
        tasks: Sequence[T],
        fn: Callable[[T], Any],
    ) -> list[SiblingResult]:
        if not tasks:
            return []
        workers = min(self.max_siblings, len(tasks))

        def _exec(idx: int, item: T) -> SiblingResult:
            t0 = time.monotonic()
            try:
                val = fn(item)
                return SiblingResult(
                    index=idx,
                    ok=True,
                    value=val,
                    elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
                )
            except Exception as exc:
                return SiblingResult(
                    index=idx,
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                    elapsed_ms=round((time.monotonic() - t0) * 1000.0, 2),
                )

        if workers == 1:
            return [_exec(i, t) for i, t in enumerate(tasks)]

        results: list[SiblingResult | None] = [None] * len(tasks)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [(i, ex.submit(_exec, i, t)) for i, t in enumerate(tasks)]
            for idx, fut in futs:
                try:
                    results[idx] = fut.result(timeout=self.call_timeout_s)
                except FuturesTimeout:
                    results[idx] = SiblingResult(
                        index=idx,
                        ok=False,
                        error=f"tail_burn_timeout>{self.call_timeout_s}s",
                        elapsed_ms=round(self.call_timeout_s * 1000.0, 2),
                    )
        return [r for r in results if r is not None]
