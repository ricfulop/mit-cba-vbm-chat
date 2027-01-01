# VBM v8 × GigaLean — Split-Screen Math, Physics & Verified-Code Workbench

> **Live Demo:** [https://gigalean-vbm.fly.dev/](https://gigalean-vbm.fly.dev/) — running on Fly.io (`performance-8x`, 8 vCPU / 32 GB RAM) with 2 warm Lean 4.37.1 + Mathlib 4.37.1 kernel workers backed by a persistent 35 GB NVMe `/data` volume.

Standalone web workbench and companion demo for *Verified Block Models for Cumulative Machine Intelligence* (Fulop & Gershenfeld, MIT Center for Bits and Atoms), comparing a **Standard Stateless LLM** (left pane) side-by-side against **VBM v8 + GigaLean** (right pane) using **Neon** (`gemini-4-neon-medium`), **Claude Fable 5.2** (`claude-fable-5-2`), and **Astra 6.3** (`gpt-6.3-astra`) with persistent Lean 4.37.1 (+ optional Mathlib 4) kernel verification and live [GigaLean](https://gigalean.org/) retrieval.

## Features

- **Live dynamic GigaLean corpus stats & search**: Fetches live totals from `api.gigalean.org` (currently **154,763,274 Lean declarations across 2,322 repositories**, 6,935,666 formal files, and 28,569 formalized papers across 27 domains) with repository trust tiers (`verified_core`, `curated`, `community`), static `sorry_free` scan metadata, and read-only declaration/paper exploration.
- **37 zero-key interactive Lean 4.37.1 sandboxes (6 categories)**: Every scenario runs directly through the live Lean 4.37.1 kernel daemon (`trustLevel := 0`, `.olean` emission, HMAC-SHA256 receipts) with zero API keys required, and supports **Live LLM Race** mode (pit the live stateless LLM on the left against the Lean-verified VBM pipeline on the right) and **What-If Surgery** (live assumption mutation and cascade recheck):
  - **Physics (15)**: `phys-lorentz-invariance` (Minkowski Interval & Light-Cone Invariance), `phys-carnot-thermo` (Carnot Efficiency Ceiling & Perpetual Motion Ban), `phys-landauer-cba` (Landauer Limit & Reversible Computing), `phys-noether-symplectic` (Symplectic Velocity Verlet & Angular Momentum), `phys-quantum-uncertainty` (Cauchy–Schwarz & Heisenberg Uncertainty Floor), `phys-bell-chsh` (Bell–CHSH Local Hidden-Variable Ceiling), `phys-lawson-fusion` (Lawson Triple-Product Ignition Margin), `phys-schwarzschild-gr` (Schwarzschild Horizon & Exact Photon Sphere), `phys-maxwell-poynting` (Poynting Flux Orthogonality & Max Power Transfer), `phys-orbital-kepler` (Virial Theorem, Escape Speed & Hohmann Transfer), `phys-fluids-bernoulli` (Bernoulli Venturi Drop & CFL Stability), `phys-optics-snell` (Snell's Law, TIR & Rayleigh Diffraction), `phys-statmech-boltzmann` (AM–GM Max Entropy & Detailed Balance), `phys-particle-conservation` (Standard Model Charge, Baryon & Lepton Laws), `phys-condensed-supercond` (Cooper Pairs, Flux Quantization & Josephson).
  - **Pre-Verified Code (4)**: `verified-escrow` (Verified Escrow & Atomic Settlement), `verified-rbac-policy` (Verified Access-Control Policy Compiler), `verified-packet-parser` (Zero-OOB Binary Frame & Ring-Buffer Code), `verified-compiler-opt` (Verified Compiler Peephole & Folding Pass).
  - **LLM Blind Spots (7)**: `plausible-lie` (The Plausible Lie — Missing Hypotheses), `poisoned-firewall` (Poisoned-Lemma Firewall Attack), `exhaust-case-audit` (Exhaustive Edge-Case & Boundary Hunter), `cryptographic-mod-arith` (Exact Modular & Cryptographic Range Math), `scheduling-deadlock-free` (Lock-Order Deadlock Freedom & WCET Slack), `state-machine-liveness` (Autonomous Controller Safety ∀ n Steps), `sorting-list-invariants` (Verified Functional Data Structures).
  - **Killer Apps (5)**: `amm-tower` (10-Block AMM Invariant Tower), `quorum-safety` (BFT Quorum Safety & Off-by-One Trap), `spec-change-impact` (Living Spec & Change-Impact Engine), `swarm-lift` (Multi-Model Swarm Harvest), `risk-certificate` (Cryptographic Risk & Solvency Audit).
  - **Scale (3)**: `frontier-2026` (Lyapunov Contraction + Live Corpus), `horizon-20` (20-Step Exponential Horizon 2²⁰), `scale-100` (100-Step Cumulative Proof Pipeline with serpentine DAG layout).
  - **Paper Reproductions (3)**: `henon-chain` (Hénon Map Cross-Model Chain), `withdrawal-diamond` (Cascade Withdrawal Diamond + live Lean retired-block probe), `withdrawal-contract` (Formal Withdrawal Contract).
- **Interactive Paper Results drawer (Figs. 1–5)**: Built-in SVG charts backed by `backend/paper_data.json`, generated deterministically from the offline reviewer archive via `scripts/extract_paper_data.py` (scaling curves with 95% paper-cluster intervals, time-to-proof curves, 6×20 cross-model chain matrix, 4×5 transfer heatmap, 24,000-request replay bars, 45 live withdrawal timings, and the Fig. 5C Clamp replacement timeline).
- **Query on top, split-screen below**: Ask any math, physics, or verification question once and watch the stateless LLM answer stream on the left (with vendored KaTeX 0.16.11 rendering) while VBM v8 retrieves live GigaLean evidence, checks cached `.olean` blocks, and scans or kernel-verifies claims on the right.
- **Cross-model `.olean` block reuse**: Switch between **Neon**, **Fable 5.2**, and **Astra 6.3** mid-chat; theorems and definitions admitted by one model stay live in the session's `IncrementalVbmStore` and are highlighted with cross-model transfer edges in the DAG.
- **Three chat verification tiers (speed vs. rigor)**:
  - **Fast**: Instant VBM `T0` cache lookup + live GigaLean 154.8M+ corpus retrieval (`exclude_flagged=true`), zero fresh Lean kernel wait.
  - **Scan**: Everything in Fast, plus Lean 4 formalization of key claims checked by GigaLean's static `sorry`/axiom scanner (`POST /api/v1/audit-lean`).
  - **Verify**: Full Lean 4.37.1 (+ optional Mathlib 4) kernel check at `trustLevel := 0` in the warm multi-worker `vbm-chat-verifier` pool, emitting `Stored.B_<id>.olean` with an HMAC-SHA256 admission receipt.
- **One-click upgrade, cascade withdrawal, What-If surgery & retired-block probe**: Upgrade any `T5_GIGALEAN`, `T3_STATIC`, or `UNVERIFIED` claim to `T0` kernel verification on demand, withdraw an admitted block to cascade dependents in milliseconds, mutate assumptions live via What-If Surgery, and probe the Lean kernel to verify rejection of retired blocks.
- **Projects & Persistent Chat History**: Collapsible left sidebar backed by WAL SQLite (`workspace.db`; `/api/projects`, `/api/chats`) with search, pinning, renaming, moving chats across projects, and date-grouped history. Works anonymously via a persistent browser ID (`X-Vbm-Client-Id`) or synced to your GigaLean `@handle` (with one-click **Import local items** via `/api/workspace/claim-guest`). Projects enable **Shared VBM `.olean` Proof Libraries** by default so verified theorems accumulate across every chat in a project and are protected from TTL session purging.
- **Real-Time Team Collaboration (Multiplayer Rooms, Cursors & OT Co-Editing)**:
  - **Research Teams & Roles (`/api/teams`, `/api/teams/invites/{token}`)**: Create shared team workspaces tied to GigaLean `@handle` accounts with `owner`, `member`, and read-only `viewer` roles, direct `@handle` additions, shareable `/?join=inv_...` invite links (optional handle lock & expiry), and author attribution on every turn.
  - **Live Multiplayer Rooms (`WS /api/ws/collab`)**: See online teammates' GigaLean avatars in the top bar, live composer draft previews (`"@handle is drafting …"`), real-time broadcast of streaming LLM responses, Lean 4 `T0` claim verifications, DAG cascade withdrawals, and What-If surgery, backed by per-session VBM mutation locking and atomic server-side turn persistence.
  - **Figma Anchor-Relative Cursors, Follow Mode & Shared Project Notes**: Smooth anchor-relative `@handle` cursors across Chat panes (`[data-claim-id]` / `[data-turn-id]`) and VBM DAG SVGs (`viewBox` ratios), click-an-avatar **Follow teammate** mode (syncing open chat, DAG drawer, and selected proof block), and real-time Operational Transformation (OT) collaborative editing of **Shared Project Notes & Instructions** (automatically injected into subsequent turns).
- **Sign in with GigaLean (`@handle` profiles)**: Click **Sign in** in the top bar to link an existing GigaLean `@handle` + sign-in key (`/api/gigalean/auth/login`, `/api/gigalean/auth/me`, `/api/gigalean/auth/logout`, `/api/gigalean/profiles/{handle}`). Tokens are validated via `api.gigalean.org` (cached in memory for 60s, never persisted in SQLite), enabling owner-scoped durable background jobs (`owner_handle`, `My Jobs` filter, HTTP `403` protection on edits by other users) and automatic author/affiliation attribution on Publish & Promotion (`Authorization: Bearer` + `X-GigaLean-Handle`).
- **Shareable snapshot permalinks, turn copy & Publish to GigaLean**: Copy any response or generate an immutable shareable snapshot link (`/api/shares`), and prepare verified `.olean` blocks for GigaLean submission.
- **Headless REST API (`/api/v1/*`), Streamable HTTP MCP (`/mcp/v1`) & Wolfram Paclet**: Verify Lean 4.37.1 + Mathlib 4 theorems, run `turbo-lean` anti-vacuity/falsification audits, run T4 numerical screening, manage persistent `.olean` DAGs, and export local-first Lake bundles headlessly with zero LLM keys via `https://vbm.gigalean.org/api/v1/*`, `https://vbm.gigalean.org/mcp/v1` (discovery at `/.well-known/mcp.json`), or from Wolfram Language 14/15 & `Wolfram/LeanLink` via [`MITCBA/GigaLean`](https://github.com/ricfulop/gigalean-wolfram). Click **API & MCP** in the top bar for copyable configs.
- **Opt-in loopback Local CLI Subscription Bridge**: Hosted web visitors can use their local `agy` / `claude` / `codex` subscriptions strictly over loopback HTTP (`127.0.0.1` / `localhost`) so credentials never leave their machine:
  ```bash
  # One-line installer (macOS / Linux)
  curl -fsSL https://gigalean-vbm.fly.dev/api/local-bridge/install.sh | bash
  ```
  Or download `vbm_local_bridge.py` directly from `/api/local-bridge/script`.

### Self-Driving VBM Autoresearch Studio

Autonomous multi-team Lean 4.37.1 proving studio combining isolated `.olean` DAG stores and live GigaLean retrieval with Depth/Reach/Width scaling controls (`henon-radius`, `lyapunov-horizon`, `nicomachus-tower`, and `custom` problems), rotating heterogeneous models for cross-model `.olean` relay, stall diagnosis, and topological Lean bundle export.

- **Fast vs. Verify modes**: Switch between **Fast** (GigaLean live corpus & VBM cache, no fresh kernel wait) and **Verify** (full Lean 4 + Mathlib 4 kernel check & `.olean` admission at `T0`).
- **Durable Multi-Day / Multi-Week Background Jobs**: Launch detached jobs (`1h`, `6h`, `24h`, `7d`, `30d`) persisted in a WAL-mode SQLite ledger (`autoresearch_jobs.db`, never storing API keys or GigaLean write tokens). Reconnect from any browser tab with monotonic `after_seq` SSE replay, and control runs live via `POST/GET /api/autopilot/jobs`, `GET /api/autopilot/jobs/{run_id}/events?after_seq=0`, and `/pause`, `/resume`, `/steer`, and `/stop` endpoints.
- **Conjecture & Definition Synthesis (T4 → T0)**: Agents can propose candidate definitions and Lyapunov/entropy functionals screened numerically in a sandboxed AST-whitelisted Python runner (`POST /api/t4/screen`, `RLIMIT_CPU=2s`, `RLIMIT_AS=256MB`, vacuous-precondition guard) before Lean elaboration. Survivors can be admitted as safe total `def`, `noncomputable def`, or `abbrev` `.olean` blocks by `vbm-chat-verifier` (rejecting `partial`, `unsafe`, `private`, and `sorry`).
- **Monotone GigaLean Promotion Loop**: Promote qualifying `T0` blocks automatically or on demand (`GET`/`POST /api/autopilot/jobs/{run_id}/promote(s)`). Candidates must pass soundness (`propext`, `Classical.choice`, `Quot.sound` only; no `sorry`/`admit`), statement-SHA deduplication, and usefulness gates (≥2 downstream dependents, cross-model relay foundation, cited synthesized `definition`, or top-level solved theorem), promoting zero-dep blocks into the local global cache, submitting bundles to GigaLean's intake queue, and optionally registering Layer 3 VBM blocks when `VBM_GIGALEAN_KEY` / `X-GigaLean-Key` is provided.

## Trust-Level Legend (T0–T5)

| Badge | Code | Meaning |
| --- | --- | --- |
| **T0 Kernel Verified** | `T0_KERNEL` | Checked by this server's Lean 4.37.1 kernel (`trustLevel := 0`), emitted to `Stored.B_<id>.olean`, admitted with HMAC-SHA256 receipt. |
| **T0 Cached** | `T0_CACHED` | Exact match hit in session or shared zero-dep global `T0` store; `.olean` bytes are SHA-256 verified before reuse. |
| **T3 Static Scan** | `T3_STATIC` | Formalized Lean 4 source checked by GigaLean's fast static scanner (`/api/v1/audit-lean`) for `sorry`, axioms, and imports — **not** kernel-elaborated. |
| **T4 Numerically Screened** | `T4_NUMERIC` | Candidate conjecture/functional passed all valid numerical and boundary probes in the sandboxed Python T4 screener (not yet `T0` kernel-verified). |
| **T4 Falsified** | `T4_FALSIFIED` | Sandboxed T4 screener found a concrete counterexample; logged as a dead end before spending Lean elaboration budget. |
| **T5 GigaLean Cited** | `T5_GIGALEAN` | Grounded in live indexed GigaLean declarations/papers (`verified_core` / `curated` / `community` with file-level `sorry_free` scan metadata). |
| **Unverified** | `UNVERIFIED` | Natural-language or failed formalization not yet accepted by the Lean kernel. |
| **Withdrawn** | `WITHDRAWN` | Explicitly retracted (or transitively invalidated via DAG cascade) from the active session scope. |

> **GigaLean pre-scan vs. kernel verification**: GigaLean dynamically indexes 154.76M+ Lean declarations across 2,322 repositories with trust tiers (`verified_core`, `curated`, `community`) and static `sorry_free` metadata, plus a fast stateless `/api/v1/audit-lean` scanner. Those checks make **Fast** and **Scan** modes nearly instantaneous, while **Verify** (or the per-claim **Verify in Lean 4 (T0)** button) runs the actual Lean 4.37.1 kernel when you want cryptographic `T0` certainty.

## Local Quickstart

Prerequisites: Python 3.12+, `elan` with `leanprover/lean4:v4.37.1`.

```bash
cd demo/vbm-chat
cp .env.example .env
# Edit .env to set GEMINI_API_KEY, ANTHROPIC_API_KEY, and/or OPENAI_API_KEY (or supply BYOK keys in Settings)
pip install -r requirements.txt
```

### Option A: Fast local dev (`Init` base module, seconds to build)

```bash
./scripts/build_lean.sh
uvicorn backend.app:app --host 127.0.0.1 --port 8080
```

### Option B: Full local / server build with Mathlib 4.37.1 baked in

```bash
./scripts/build_lean.sh --mathlib
VBM_CHAT_BASE_MODS=Mathlib uvicorn backend.app:app --host 0.0.0.0 --port 8080
```

Open `http://127.0.0.1:8080`.

## Neon, Fable 5.2 & Astra 6.3 Configuration

- **Server-side keys**: Set `GEMINI_API_KEY` (Neon, default `gemini-4-neon-medium`), `ANTHROPIC_API_KEY` (Fable 5.2, default `claude-fable-5-2`), and `OPENAI_API_KEY` (Astra 6.3, default `gpt-6.3-astra`) in `.env` or container secrets.
- **Per-tab BYOK**: Open the **Settings** modal in the top right to provide temporary API keys. They live exclusively in browser `sessionStorage`, are cleared when the tab closes, and are forwarded per-request via `X-Gemini-Api-Key` / `X-Anthropic-Api-Key` / `X-OpenAI-Api-Key` headers without being logged or persisted on disk.
- **Optional GigaLean write key**: Set `VBM_GIGALEAN_KEY` on the server (or pass `X-GigaLean-Key` per request) to enable Layer 3 VBM block registration (`POST /api/v1/vbm/blocks`) during promotion; public intake submission (`POST /api/v1/submissions`) and local global-cache promotion work without it.
- **Local CLI fallback (dev only)**: Set `VBM_CHAT_ALLOW_LOCAL_CLI=1` to enable local `agy` (Neon), `claude` (Fable 5.2), and `codex` (Astra) CLI fallbacks when API keys are unset.
- **Multi-worker Lean pool**: Set `VBM_CHAT_LEAN_WORKERS=4` (default `1` locally) to run concurrent Lean 4.37.1 verifier daemons behind FastAPI with selective gzip and response caching.

## Regenerating Paper Results

`demo/vbm-chat/backend/paper_data.json` is generated offline from the reviewer archive zip:

```bash
python3 demo/vbm-chat/scripts/extract_paper_data.py /path/to/vbm-review-archive.zip
```

## Docker & Docker Compose (Mathlib 4 Baked In)

`Dockerfile` builds from the **repository root** so `inference/dev8/lean` and `inference/dev8/python` remain the single source of truth.

> **BuildKit `.dockerignore` tip**: Docker BuildKit reads `<dockerfile>.dockerignore` automatically when present. To keep the build context small without touching the repo root, copy `demo/vbm-chat/.dockerignore` to `demo/vbm-chat/Dockerfile.dockerignore` before running `docker build` or `docker compose`.

### Docker Compose

```bash
cd demo/vbm-chat
cp .env.example .env
# Full server image with Mathlib 4.37.1 baked in
docker compose up --build

# Or lightweight Lean 4.37.1 Core (`Init`) image:
WITH_MATHLIB=0 docker compose up --build
```

### Direct `docker build` (from repo root)

```bash
cp demo/vbm-chat/.dockerignore demo/vbm-chat/Dockerfile.dockerignore
docker build -f demo/vbm-chat/Dockerfile --build-arg WITH_MATHLIB=1 -t vbm-chat .
docker run --rm -p 8080:8080 --env-file demo/vbm-chat/.env -v vbm_chat_data:/data vbm-chat
```

## Fly.io Deployment

Two production profiles are included (run from the **repository root**):

- **Root [`fly.toml`](../../fly.toml)** (live app `gigalean-vbm` at `https://gigalean-vbm.fly.dev/`, `performance-8x` / 8 vCPU / `32768mb` RAM, 35 GB NVMe `/data` volume): keeps the Docker image compact (`WITH_MATHLIB=0`, ~984 MB) while storing the full Mathlib 4.37.1 `.olean` cache on `/data/mathlib_root` (populated once via `demo/vbm-chat/scripts/bootstrap_mathlib_volume.sh`). Runs 2 warm Mathlib workers (`VBM_CHAT_RSS_LIMIT_GIB=12`), and `demo/vbm-chat/scripts/fly_entrypoint.sh` executes the freshly built image `vbm-chat-verifier` binary directly against `/data/mathlib_root/.lean_path`.
- **[`demo/vbm-chat/fly.core.toml`](fly.core.toml)** (fast boot ~2s, `performance-4x` / `8192mb` RAM, 4 Lean `Init` workers): runs all 37 sandboxes, What-If Surgery, Autoresearch Studio, T4 screening, raw Lean 4.37.1 checks, and live GigaLean search at lower memory cost.

```bash
fly apps create gigalean-vbm
fly volumes create vbm_chat_data --region iad --size 35 -c fly.toml
fly secrets set GEMINI_API_KEY="..." ANTHROPIC_API_KEY="..." OPENAI_API_KEY="..." -c fly.toml
fly deploy -c fly.toml --remote-only
# One-time Mathlib 4.37.1 volume bootstrap:
fly ssh console -c fly.toml -C "/app/demo/vbm-chat/scripts/bootstrap_mathlib_volume.sh"
```
