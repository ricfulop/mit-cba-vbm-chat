# VBM v8 + GigaLean Chat Demo Contract

Standalone application under `demo/vbm-chat/`. Reuses `inference/dev8/python/vbm_v8` (real `IncrementalVbmStore`, `GigaLeanClient`, `LeanDaemonProcess`, `protocol`) and `inference/dev8/lean` (`VbmV8.Common`, `VbmV8.AuditCore`) without modifying any file outside `demo/vbm-chat/`.

## 1. Domain Enums (defined in `backend/models.py`)

- `ModelId`: `"neon"` | `"fable"` | `"astra"`
  - `"neon"` defaults to `GEMINI_MODEL` (`gemini-4-neon-medium`) via Gemini REST API (`GEMINI_API_KEY` or request header `X-Gemini-Api-Key`), or optional local `agy` CLI when `VBM_CHAT_ALLOW_LOCAL_CLI=1`.
  - `"fable"` defaults to `FABLE_MODEL` (`claude-fable-5-2`) via Anthropic Messages REST API (`ANTHROPIC_API_KEY` or request header `X-Anthropic-Api-Key`, `ANTHROPIC_BASE_URL` default `https://api.anthropic.com/v1`), or optional local `claude` CLI when `VBM_CHAT_ALLOW_LOCAL_CLI=1`.
  - `"astra"` defaults to `OPENAI_MODEL` (`gpt-6.3-astra`) via OpenAI-compatible REST API (`OPENAI_API_KEY` or request header `X-OpenAI-Api-Key`, `OPENAI_BASE_URL` default `https://api.openai.com/v1`), or optional local `codex` CLI when `VBM_CHAT_ALLOW_LOCAL_CLI=1`.
- `VerifyMode`: `"fast"` | `"scan"` | `"verify"`
  - `"fast"`: Check session + global VBM `T0` cache, query live GigaLean (149.95M+ declarations across 2,321 repositories, `exclude_flagged=true`, optional `verified_only`), answer with GigaLean citations (`T5_GIGALEAN`) and any instant `T0_CACHED` hits. Zero fresh Lean kernel runs unless user clicks "Verify in Lean 4" on a claim.
  - `"scan"`: Everything in `"fast"`, plus formalize key claims into Lean 4 and run GigaLean `POST /api/v1/audit-lean` static scanner (checks `sorry`, axioms, imports, SHA-256). Badged `T3_STATIC` (never `T0`).
  - `"verify"`: Everything in `"fast"`, plus formalize key claims and verify in the persistent warm Lean 4.37.1 `vbm-chat-verifier` daemon (`trustLevel := 0`, up to `MAX_REPAIR_ROUNDS` = 2 kernel-error repairs). Emits `Stored.B_<id>.olean` and admits to `IncrementalVbmStore` with HMAC-SHA256 receipt (`T0_KERNEL`), or returns instant `T0_CACHED` on normalized statement/code cache hit.
- `TrustLevel`: `"T0_KERNEL"` | `"T0_CACHED"` | `"T3_STATIC"` | `"T5_GIGALEAN"` | `"UNVERIFIED"` | `"WITHDRAWN"`

## 2. Lean 4.37.1 Daemon RPC (`vbm-chat-verifier`)

CLI invocation (managed by `vbm_v8.lean_pool.LeanDaemonProcess` with 4-byte big-endian length-framed JSON):

```text
vbm-chat-verifier <baseModsCsv> <expectedCommit> <manifestSha> <binarySha>
```

- `<baseModsCsv>`: comma-separated module names to import at `trustLevel := 0` (e.g. `Init` for fast local dev, `Mathlib` on server with Mathlib 4.37.1 baked in).
- Every reply includes the standard `VbmV8.mkBaseReply` envelope: `nonce`, `lean_commit`, `binary_sha256`, `base_manifest_sha256`, `ok`, `elapsed_ns`, and optional `error`.
- Operations:
  - `HEALTH_CHECK`: returns `cached_oleans`, `base_const_count`, `elab_const_count`, `base_mods` (array of strings), `mathlib_loaded` (bool).
  - `VERIFY_THEOREM`:
    - Request fields:
      - `ident`: `str` (must start with `Stored.`, e.g. `Stored.Chat_1_am_gm`, valid Lean identifier segments `[A-Za-z0-9_]+`).
      - `code`: `str` (Lean 4 source: optional `open` / `universe` / `variable` commands followed by exactly one `theorem <ident> ... := ...` declaration; no `import`, `set_option`, `axiom`, `sorry`, `admit`, `opaque`, `unsafe`, `partial`, `implemented_by`, `extern`, `macro`, `syntax`, `elab`, `run_cmd`, `run_meta`, `by_elab`, `run_tac`, `evalTactic`, `#eval`, `#check`, `#print`, `IO`, `System`, `dbg_trace`, `native_decide`, `ofReduceBool`, `trustCompiler`, `debug.skipKernelTC`).
      - `mod_name`: `str` (e.g. `Stored.B_0123456789abcdef`, required when `emit` is true).
      - `base_import`: `str` (e.g. `Init` or `Mathlib`, recorded in `.olean` header when emitting).
      - `direct_stored_mods`: `list[str]` (module names of authorized stored deps to record in `.olean`).
      - `out_olean`: `str` (target output path for `Stored.B_<id>.olean`; omit or empty when `emit` is false).
      - `emit`: `bool` (default `true`).
      - `authorized_stored`: `list[StoredRef]` (topologically sorted previously admitted `Stored.B_<id>.olean` refs).
      - `retired`: `list[str]` (retired `const_name`s forbidden in scope).
      - `max_heartbeats`: `int` (optional, default `8000000`, capped at `24000000`).
    - Success reply fields (`ok: true`):
      - `verdict`: standard `VbmV8.AuditCore` verdict object (`ok`, `key`, `direct`, `deps`, `transitive`, `axioms`, `closure`, `type_hash`, `body_hash`).
      - `pretty_type`: `str` (pretty-printed Lean theorem type).
      - `olean_sha256`: `str` (64 lowercase hex chars when `emit=true`, else `""`).
      - `overlay_size`: `int`.
      - `elab_ns`: `int`.
      - `kernel_ns`: `int`.
      - `emit_ns`: `int`.
    - Rejection reply (`ok: false`):
      - `error`: `str` (concise human-readable diagnostic, capped at 2400 chars).
      - `stage`: `"syntax"` | `"firewall"` | `"elab"` | `"audit"` | `"emit"`.

## 3. HTTP REST & SSE API (`backend/app.py`)

All routes under `/api/*`. Static UI served at `/`.

- `GET /api/health` -> `HealthResponse`
  - Returns `{ ok, lean_ready, lean_starting, lean_commit, base_mods, mathlib_loaded, base_const_count, daemon_error, models: { neon, fable, astra } (each ModelStatus: { id, label, model, api_configured, cli_available, ready }), gigalean_snapshot_id, gigalean_offline, active_sessions, use_global_cache }`.
- `GET /api/stats` -> `GigaLeanStats`
  - Live (60s TTL cached) stats from `api.gigalean.org/api/v1/stats` + `/api/v1/typesearch/stats` (`decl_count`, `repo_count`, `formal_files`, `formalized_papers`, `domain_count`, `snapshot_id`, `checked_at_utc`, `cached`, `stale`).
- `GET /api/paper-results` -> JSON object
  - Verified offline datasets extracted from `vbm-science-review-v1.0.0.zip` by `scripts/extract_paper_data.py` (`meta`, `fig2_scaling`, `fig3_speed`, `fig4_transfer`, `fig5_withdrawal`).
- `GET /api/sandbox/scenarios` -> `list[SandboxScenario]`
  - Returns the zero-key real-Lean 4.37.1 `Init`-only paper scenarios (`henon-chain`, `withdrawal-diamond`, `withdrawal-contract`).
- `POST /api/sandbox/run` -> `text/event-stream` (SSE)
  - Body: `SandboxRunRequest` (`session_id`, `scenario_id`, `recipient_model`, `use_global_cache`). Runs every theorem through the real `vbm-chat-verifier` daemon and session `IncrementalVbmStore` (no LLM key required; emits the same SSE frame vocabulary as `/api/chat/stream`).
- `GET /api/starters` -> `list[StarterPrompt]`
  - Curated math & physics prompts with optional follow-up prompt showing cumulative reuse across turns.
- `GET /api/gigalean/search?q=...&mode=hybrid|search|typesearch|papers&domain=&verified_only=false&limit=10` -> `GigaLeanSearchResponse`
  - Direct read-only search against GigaLean (always passes `exclude_flagged=true` on module search and `exclude_private=true` on type search).
- `POST /api/chat/stream` -> `text/event-stream` (SSE)
  - Body: `ChatRequest` (`session_id`, `message`, `model`, `verify_mode`, `verified_only`, `model_override`, `use_global_cache`, `history_left`, `history_right`).
  - Optional headers: `X-Gemini-Api-Key`, `X-Anthropic-Api-Key`, `X-OpenAI-Api-Key` (BYOK; never logged or written to disk).
  - SSE frames use `event: <name>\ndata: <json>\n\n`:
    - `turn.start`: `{ turn_id, session_id, model, model_name, verify_mode }`
    - `left.delta`: `{ turn_id, text }`
    - `left.done`: `{ turn_id, text, elapsed_ms, input_tokens, output_tokens, model_name, error }`
    - `right.step`: `{ turn_id, step_id, label, detail, status: "running"|"done"|"warn"|"error", elapsed_ms }`
    - `right.gigalean`: `{ turn_id, hits: list[GigaLeanHit], papers: list[GigaLeanPaper], snapshot_id, elapsed_ms, server_db_ms }`
    - `right.claim`: `{ turn_id, claim: ClaimRecord }` (emitted when created and again whenever upgraded/verified/withdrawn)
    - `right.delta`: `{ turn_id, text }`
    - `right.done`: `{ turn_id, text, elapsed_ms, input_tokens, output_tokens, model_name, claims: list[ClaimRecord], cache_hits, verified_count, reused_count, error }`
    - `dag.update`: `DagSnapshot`
    - `turn.done`: `{ turn_id, session_id }`
    - `error`: `{ turn_id, message }`
- `POST /api/claims/verify` -> `VerifyClaimResponse`
  - On-demand `T0` kernel verification for a single claim (e.g. clicking "Verify in Lean 4" on a `T5_GIGALEAN`, `T3_STATIC`, or `UNVERIFIED` claim, or verifying edited Lean code directly). Body: `VerifyClaimRequest`. Returns `{ claim: ClaimRecord, dag: DagSnapshot }`.
- `GET /api/sessions/{session_id}/dag` -> `DagSnapshot`
  - Active and withdrawn blocks from the session's `IncrementalVbmStore`, plus directed edges (`source_id -> target_id` where `target` depends on `source`), `scope_sha256`, `active_count`, `withdrawn_count`, `cache_hits`, `receipt_verified_count`.
- `POST /api/sessions/{session_id}/withdraw` -> `WithdrawResponse`
  - Body: `WithdrawRequest` (`const_name` or `block_id`). Calls `IncrementalVbmStore.withdraw()` and returns `{ root_const_name, retired_block_ids, retired_const_names, surviving_active_count, elapsed_ms, dag: DagSnapshot }`.
- `POST /api/sessions/{session_id}/probe-retired` -> `ProbeRetiredResponse`
  - Body: `ProbeRetiredRequest` (`session_id`, `const_name`). Attempts a non-emitting Lean 4.37.1 verification citing `const_name` with the session's retired set enforced and returns `{ const_name, blocked, stage, diagnostic, elapsed_ms }`.
- `DELETE /api/sessions/{session_id}` -> `{ ok: true }`
  - Closes and removes an isolated ephemeral session directory.

## 3b. Headless REST (`/api/v1/*`) & Streamable HTTP MCP (`/mcp/v1`)

Deterministic, zero-LLM-key endpoints for external scripts, CI, AI agents, and Wolfram Language / `Wolfram/LeanLink` (`MITCBA/GigaLean` paclet):

- `GET /api/v1/health` -> `HeadlessHealthResponse`
- `POST /api/v1/verify` -> `HeadlessVerifyResponse` (`admit=false` stateless check by default; `admit=true` + `session_id` emits `.olean` and returns `dag`)
- `POST /api/v1/audit` -> `TurboLeanAuditResponse` (deterministic statement alignment + `turbo-lean` vacuity/falsify/quarantine receipt)
- `POST /api/v1/t4/screen` -> `T4ScreenResult` (sandboxed numerical & counterexample screener)
- `GET /api/v1/sessions/{session_id}/dag` -> `DagSnapshot`
- `POST /api/v1/sessions/{session_id}/withdraw` -> `WithdrawResponse`
- `POST /api/v1/sessions/{session_id}/restore` -> `RestoreResponse`
- `POST /api/v1/sessions/{session_id}/probe-retired` -> `ProbeRetiredResponse`
- `GET /api/v1/sessions/{session_id}/export-bundle` -> `SessionExportBundleResponse`
- `GET /.well-known/mcp.json` -> MCP 2025-11-25 discovery manifest
- `GET /mcp/v1` (and `/mcp`) -> MCP server info JSON (`405` on `Accept: text/event-stream`)
- `POST /mcp/v1` (and `/mcp`) -> Streamable HTTP JSON-RPC 2.0 MCP server (single + batch up to 20; 10 tools: `vbm_health`, `vbm_verify_lean`, `vbm_turbo_audit`, `vbm_t4_screen`, `vbm_dag_get`, `vbm_dag_withdraw`, `vbm_dag_restore`, `vbm_probe_retired`, `vbm_export_bundle`, `vbm_gigalean_search`; 3 resources: `vbm://well-known/mcp.json`, `vbm://api/v1/health`, `vbm://wolfram/quickstart.wl`)
- Optional `X-VBM-Api-Key` header (validated against `VBM_API_KEYS` env var) grants a 5× rate-limit tier while anonymous access remains open.

## 4. Security & Isolation

- `session_id` strictly validated against `^[A-Za-z0-9_-]{8,64}$` before touching the filesystem.
- Each session has its own `IncrementalVbmStore` (`data/sessions/<session_id>/store.db` + `Stored/B_<id>.olean` + `.receipt-key`).
- Optional global `T0` cache (`data/global/`) stores only self-contained (zero `Stored.*` dependency) blocks; on hit, the `.olean` bytes are SHA-256 verified and copied into the requesting session's own store so a withdrawal in session A never affects session B.
- `api.gigalean.org` is accessed strictly read-only (plus stateless `POST /api/v1/audit-lean` static scan). Never calls `gigalean_vbm_register` or `gigalean_submit_proof`.
- Frontend renders all Markdown/LaTeX safely without allowing raw untrusted HTML injection; external links use `rel="noopener noreferrer" target="_blank"` and must start with `https://` or `http://`.
