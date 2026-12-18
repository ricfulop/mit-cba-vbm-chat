# VBM v8 × GigaLean — Split-Screen Math & Physics Chat

Standalone web workbench comparing a **Standard Stateless LLM** (left pane) side-by-side against **VBM v8 + GigaLean** (right pane) for mathematical and physics reasoning, using **Neon** and **Astra 6.3** with persistent Lean 4.36.0 + Mathlib 4 kernel verification.

## Features

- **Query on top, split-screen below**: Ask any math or physics question once and watch the stateless LLM answer stream on the left while VBM v8 retrieves GigaLean evidence, checks cached `.olean` blocks, and optionally scans or kernel-verifies claims on the right.
- **Cross-model `.olean` block reuse**: Switch between **Neon** and **Astra 6.3** mid-chat; theorems admitted by one model stay live in the session's `IncrementalVbmStore` and can be reused by the other.
- **Three verification tiers (speed vs. rigor)**:
  - **Fast** — Instant VBM `T0` cache lookup + live GigaLean 131M+ corpus retrieval (`exclude_flagged=true`), zero fresh Lean kernel wait.
  - **Scan** — Everything in Fast, plus Lean 4 formalization of key claims checked by GigaLean's static `sorry`/axiom scanner (`POST /api/v1/audit-lean`).
  - **Verify** — Full Lean 4.36.0 (+ Mathlib 4) kernel check at `trustLevel := 0` in the warm `vbm-chat-verifier` daemon, emitting `Stored.B_<id>.olean` with an HMAC-SHA256 admission receipt.
- **One-click upgrade & cascade withdrawal**: Upgrade any `T5_GIGALEAN`, `T3_STATIC`, or `UNVERIFIED` claim to `T0` kernel verification on demand, or withdraw an admitted block and watch all dependent blocks cascade to `WITHDRAWN` in milliseconds.
- **Interactive Library DAG & GigaLean Explorer**: Slide-over layered SVG DAG inspector (including a direct Lean 4 theorem verifier that works even without LLM API keys) and a live read-only GigaLean declaration/paper explorer.

## Trust-Level Legend & GigaLean Pre-Scan vs. Kernel Verification

| Badge | Code | Meaning |
| --- | --- | --- |
| **T0 Kernel Verified** | `T0_KERNEL` | Checked by this server's Lean 4.36.0 kernel (`trustLevel := 0`), emitted to `Stored.B_<id>.olean`, admitted with HMAC receipt. |
| **T0 Cached** | `T0_CACHED` | Exact match hit in session or shared zero-dep global `T0` store; `.olean` bytes are SHA-256 verified before reuse. |
| **T3 Static Scan** | `T3_STATIC` | Formalized Lean 4 source checked by GigaLean's fast static scanner (`/api/v1/audit-lean`) for `sorry`, axioms, and imports — **not** kernel-elaborated. |
| **T5 GigaLean Cited** | `T5_GIGALEAN` | Grounded in live indexed GigaLean declarations/papers (`verified_core` / `curated` / `community` with file-level `sorry_free` scan metadata). |
| **Unverified** | `UNVERIFIED` | Natural-language or failed formalization not yet accepted by the Lean kernel. |
| **Withdrawn** | `WITHDRAWN` | Explicitly retracted (or transitively invalidated via DAG cascade) from the active session scope. |

> **GigaLean pre-scan vs. kernel verification**: GigaLean indexes 131M+ Lean declarations with repository trust tiers (`verified_core`, `curated`, `community`) and static `sorry_free` metadata, plus a fast stateless `/api/v1/audit-lean` scanner. Those checks make **Fast** and **Scan** modes nearly instantaneous, while **Verify** (or the per-claim **Verify in Lean 4 (T0)** button) runs the actual Lean 4.36.0 kernel when you want cryptographic `T0` certainty.

## Local Quickstart

Prerequisites: Python 3.12+, `elan` with `leanprover/lean4:v4.36.0`.

```bash
cd demo/vbm-chat
cp .env.example .env
# Edit .env to set GEMINI_API_KEY and/or OPENAI_API_KEY (or supply BYOK keys in the UI Settings modal)
pip install -r requirements.txt
```

### Option A: Fast local dev (`Init` base module, seconds to build)

```bash
./scripts/build_lean.sh
uvicorn backend.app:app --host 127.0.0.1 --port 8080
```

### Option B: Full local / server build with Mathlib 4.36.0 baked in

```bash
./scripts/build_lean.sh --mathlib
VBM_CHAT_BASE_MODS=Mathlib uvicorn backend.app:app --host 0.0.0.0 --port 8080
```

Open `http://127.0.0.1:8080`.

## Neon & Astra 6.3 Configuration

- **Server-side keys**: Set `GEMINI_API_KEY` (Neon, default `gemini-4-neon-medium`) and `OPENAI_API_KEY` (Astra 6.3, default `gpt-6.3-astra`) in `.env` or container secrets.
- **Per-tab BYOK**: Open the **Settings** modal in the top right to provide temporary API keys. They live exclusively in browser `sessionStorage`, are cleared when the tab closes, and are forwarded per-request via `X-Gemini-Api-Key` / `X-OpenAI-Api-Key` headers without being logged or persisted on disk.
- **Local CLI fallback (dev only)**: Set `VBM_CHAT_ALLOW_LOCAL_CLI=1` to enable local `agy` (Neon) and `codex` (Astra) CLI fallbacks when API keys are unset.

## Docker & Docker Compose (Mathlib 4 Baked In)

`Dockerfile` builds from the **repository root** so `inference/dev8/lean` and `inference/dev8/python` remain the single source of truth.

> **BuildKit `.dockerignore` tip**: Docker BuildKit reads `<dockerfile>.dockerignore` automatically when present. To keep the build context small without touching the repo root, copy `demo/vbm-chat/.dockerignore` to `demo/vbm-chat/Dockerfile.dockerignore` before running `docker build` or `docker compose`.

### Docker Compose

```bash
cd demo/vbm-chat
cp .env.example .env
# Full server image with Mathlib 4.36.0 baked in (16 GB RAM recommended for warm dual-env daemon)
docker compose up --build

# Or lightweight Lean 4.36 Core (`Init`) image:
WITH_MATHLIB=0 docker compose up --build
```

### Direct `docker build` (from repo root)

```bash
cp demo/vbm-chat/.dockerignore demo/vbm-chat/Dockerfile.dockerignore
docker build -f demo/vbm-chat/Dockerfile --build-arg WITH_MATHLIB=1 -t vbm-chat .
docker run --rm -p 8080:8080 --env-file demo/vbm-chat/.env -v vbm_chat_data:/data vbm-chat
```

## Fly.io Deployment

`demo/vbm-chat/fly.toml` targets a `performance-4x` machine with `16384mb` RAM, persistent `/data` volume, `auto_stop_machines = "off"` (keeping the Mathlib 4 daemon warm), and a `120s` startup health-check grace period on `/api/health`.

Run from the **repository root**:

```bash
cp demo/vbm-chat/.dockerignore demo/vbm-chat/Dockerfile.dockerignore
fly apps create vbm-chat-demo
fly volumes create vbm_chat_data --region iad --size 20 -c demo/vbm-chat/fly.toml
fly secrets set GEMINI_API_KEY="..." OPENAI_API_KEY="..." -c demo/vbm-chat/fly.toml
fly deploy -c demo/vbm-chat/fly.toml
```
