# MIT CBA VBM v8 × GigaLean Chat

**Live Demo:** [https://vbm.gigalean.org/](https://vbm.gigalean.org/) (8 vCPU / 32 GB RAM, warm Lean 4.37.1 + Mathlib 4.37.1 kernel workers + `turbo-lean` + `bwrap` sandbox)

Split-screen math, physics, and verified-code workbench and companion demo for *Verified Block Models for Cumulative Machine Intelligence* (Fulop & Gershenfeld, MIT Center for Bits and Atoms), comparing a standard stateless LLM (left pane) against the VBM v8 Lean 4.37.1 kernel verifier plus the live [GigaLean](https://gigalean.org/) corpus (right pane; dynamically queried at startup from `api.gigalean.org`, currently **154.8M+ Lean declarations across 2,322 repositories**, 6.94M formal files, and 28,569 formalized papers).

## Highlights

- **37 zero-key interactive Lean 4.37.1 sandboxes across 6 categories**: **15 Physics**, **4 Pre-Verified Code**, **7 LLM Blind Spots**, **5 Killer Apps**, **3 Scale**, and **3 Paper Reproductions** — all running against the real Lean 4.37.1 kernel (`trustLevel := 0`, `.olean` emission, HMAC-SHA256 receipts) with optional **Live LLM Race** mode and **What-If Surgery**.
- **Self-Driving VBM Autoresearch Studio**:
  - **Fast vs. Verify** modes (live GigaLean corpus + VBM cache vs. full Lean 4 + Mathlib 4 kernel check & `.olean` admission).
  - **Durable multi-day / multi-week Background Jobs** (`1h`–`30d`, WAL SQLite ledger, `after_seq` SSE replay, `Pause` / `Resume` / `Steer` / `Stop`, no secret persistence).
  - **Conjecture & Definition Synthesis (T4 → T0)**: sandboxed Python T4 numerical/counterexample screener (`POST /api/t4/screen`) paired with safe total `def` / `noncomputable def` / `abbrev` `.olean` admission in `vbm-chat-verifier`.
  - **Monotone GigaLean Promotion Loop & `turbo-lean` Quarantine Gate**: soundness-, anti-vacuity (`turbo-lean audit-spec`), deduplication-, and usefulness-gated promotion of verified lemmas, synthesized definitions, cross-model relays, and solved theorems into the local global cache and GigaLean, plus `POST /api/turbo-lean/audit` for ~12 ms vacuity/tautology auditing, kernel-certified counterexample refutation (`falsify`), and `bwrap`-sandboxed Ed25519/BLAKE3 `VerificationReceipt`s.
- **Projects, Research Teams & Real-Time Multiplayer**: Collapsible left sidebar with search, pinned/date-grouped chat history, and **Projects** sharing a single VBM `.olean` proof library across chats. Switch between **Personal** and **Research Team** workspaces (`owner` / `member` / `viewer` roles, `@handle` member management, and `/?join=inv_...` invite links) with native WebSocket multiplayer (`/api/ws/collab`): live GigaLean avatar presence, live composer draft previews, real-time broadcast of streaming LLM responses + Lean 4 `T0` verifications + DAG withdrawals/What-If surgery, Figma-style anchor-relative `@handle` cursors across Chat panes and VBM DAG SVGs, **Follow teammate** mode, and real-time Operational Transformation (OT) co-editing of **Shared Project Notes & Instructions**.
- **GigaLean Profile Linking, Frontier Models & Local Bridge**: Sign in with an existing [GigaLean](https://gigalean.org/) `@handle` + sign-in key to own durable background jobs (`My Jobs` filter) and auto-attribute published/promoted proofs. Supports **Neon** (Gemini API), **Fable 5.2** (Anthropic API), and **Astra 6.3** (OpenAI-compatible API), plus an opt-in loopback Local CLI Subscription Bridge (`install.sh` / `vbm_local_bridge.py` for `agy` / `claude` / `codex`).
- **Math rendering, sharing & paper reproductions**: Vendored KaTeX 0.16.11 equation rendering, shareable snapshot permalinks (`/api/shares`), and an offline-verified **Paper Results** drawer (Figs. 1–5).

See [demo/vbm-chat/README.md](demo/vbm-chat/README.md) for full documentation, all 37 sandboxes, environment variables, deployment profiles (`fly.toml` and `demo/vbm-chat/fly.core.toml`), and the T0–T5 trust-level legend, and [demo/vbm-chat/CONTRACT.md](demo/vbm-chat/CONTRACT.md) for the Lean RPC, REST, and SSE contracts.

## Quick start (Docker, Mathlib 4 baked in)

```bash
cp demo/vbm-chat/.dockerignore demo/vbm-chat/Dockerfile.dockerignore
docker build -f demo/vbm-chat/Dockerfile -t vbm-chat .
docker run --rm -p 8080:8080 \
  -e GEMINI_API_KEY="$GEMINI_API_KEY" \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  -e OPENAI_API_KEY="$OPENAI_API_KEY" \
  -v vbm_chat_data:/data \
  vbm-chat
```

For a smaller, fast-boot Lean 4.37.1 Core (`Init`) image without Mathlib 4 (runs all 37 sandboxes, What-If Surgery, Autoresearch Studio, T4 screening, and live GigaLean search), pass `--build-arg WITH_MATHLIB=0`.

## Quick start (local)

Requires Python 3.12+ and `elan` with `leanprover/lean4:v4.37.1`.

```bash
cd demo/vbm-chat
cp .env.example .env
pip install -r requirements.txt
./scripts/build_lean.sh          # or ./scripts/build_lean.sh --mathlib
VBM_CHAT_ALLOW_LOCAL_CLI=1 VBM_CHAT_LEAN_WORKERS=4 \
  uvicorn backend.app:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080`. All 37 sandboxes work immediately with zero API keys; `VBM_CHAT_ALLOW_LOCAL_CLI=1` enables local `agy` / `claude` / `codex` CLI fallbacks when API keys are unset.

## License

MIT. See [LICENSE](LICENSE).
