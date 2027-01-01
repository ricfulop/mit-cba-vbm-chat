"""Streamable HTTP Model Context Protocol (MCP 2025-11-25) server for VBM.

Exposes VBM's headless Lean 4.37.1 + Mathlib 4 kernel verifier, turbo-lean anti-vacuity /
falsification auditor, T4 numerical screener, persistent session `.olean` DAG, cascade
withdrawal/restore, and local-first Lake bundle export to AI agents, Wolfram Language /
LeanLink notebooks, Claude Code, Cursor, Codex, and OpenResearch.
"""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

MCP_PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_MCP_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
MAX_MCP_BATCH_SIZE = 20

VBM_API_VERSION = "1.2.0"

SERVER_INFO: dict[str, Any] = {
    "name": "mit-cba-vbm",
    "version": VBM_API_VERSION,
    "websiteUrl": "https://vbm.gigalean.org",
}


def negotiate_mcp_protocol_version(requested: str | None) -> str:
    req = str(requested or "").strip()
    if req in SUPPORTED_MCP_PROTOCOL_VERSIONS:
        return req
    return MCP_PROTOCOL_VERSION


VBM_MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "vbm_health",
        "description": "Return live VBM Lean 4.37.1 + Mathlib 4 kernel daemon status, loaded base modules, turbo-lean availability, and headless API metadata.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "vbm_verify_lean",
        "description": "Verify a single Lean 4 declaration (`theorem`, `lemma`, `def`, or `abbrev`) against the live Lean 4.37.1 + Mathlib 4 kernel (`trustLevel := 0`). Runs stateless by default (`admit=false`); pass `admit=true` and `session_id` to emit and admit a signed `.olean` block into a persistent session VBM DAG.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lean_code": {"type": "string", "description": "Complete Lean 4 declaration source (single `theorem`/`lemma`/`def`/`abbrev` with `:=`)."},
                "ident": {"type": "string", "description": "Optional identifier (automatically prefixed with `Stored.`)."},
                "title": {"type": "string", "description": "Optional human-readable title when admitting into a session DAG."},
                "summary": {"type": "string", "description": "Optional informal statement used for statement-specification alignment audit."},
                "session_id": {"type": "string", "description": "Optional 8-64 char `[A-Za-z0-9_-]` session ID. Required when `admit=true`; when `admit=false`, lets the check reference active blocks in that session without mutating it."},
                "admit": {"type": "boolean", "default": False, "description": "If true, emit `Stored.B_<id>.olean` and admit the verified block into `session_id`'s VBM DAG."},
                "use_global_cache": {"type": "boolean", "default": True, "description": "Reuse verified self-contained blocks from the global T0 cache when admitting."},
                "run_spec_audit": {"type": "boolean", "default": True, "description": "Run deterministic statement-specification alignment audit alongside kernel verification."},
                "max_heartbeats": {"type": "integer", "minimum": 100000, "maximum": 24000000, "description": "Optional Lean heartbeat cap."},
            },
            "required": ["lean_code"],
        },
    },
    {
        "name": "vbm_turbo_audit",
        "description": "Run deterministic statement-specification alignment plus `turbo-lean` ~12 ms `audit-spec` (vacuity/tautology check), optional `spec_card`, bounded counterexample `falsify`, and `bwrap`-sandboxed Ed25519/BLAKE3 `quarantine` receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lean_code": {"type": "string", "description": "Lean 4 source code to audit."},
                "informal_statement": {"type": "string", "description": "Optional informal mathematical statement to compare against the formal signature."},
                "include_spec_card": {"type": "boolean", "default": True},
                "run_falsify": {"type": "boolean", "default": False, "description": "Run bounded counterexample search via `turbo-lean falsify`."},
                "run_quarantine": {"type": "boolean", "default": False, "description": "Run `bwrap`-sandboxed quarantine check and emit an Ed25519/BLAKE3 verification receipt."},
                "falsify_budget_ms": {"type": "integer", "minimum": 250, "maximum": 10000, "default": 3000},
            },
            "required": ["lean_code"],
        },
    },
    {
        "name": "vbm_t4_screen",
        "description": "Run the sandboxed T4 numerical and counterexample screener over bounded variable ranges before spending Lean kernel/prover cycles on a conjecture.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "variables": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "low": {"type": "number", "default": -5.0},
                            "high": {"type": "number", "default": 5.0},
                            "integer": {"type": "boolean", "default": False},
                        },
                        "required": ["name"],
                    },
                },
                "property_expr": {"type": "string", "description": "Python-style pure math/boolean expression (e.g. 'x**2 + y**2 >= 2*x*y')."},
                "precondition_expr": {"type": "string", "default": "", "description": "Optional domain precondition expression (e.g. 'x > 0 and y > 0')."},
                "candidate_expr": {"type": "string", "default": "", "description": "Optional candidate expression bound as `V`/`cand` inside `property_expr`."},
                "num_samples": {"type": "integer", "minimum": 16, "maximum": 4000, "default": 400},
                "seed": {"type": "integer", "default": 0},
            },
            "required": ["variables", "property_expr"],
        },
    },
    {
        "name": "vbm_dag_get",
        "description": "Inspect a session's VBM `.olean` proof library DAG: active and withdrawn nodes, directed dependency edges, `scope_sha256`, axioms, and Lean toolchain.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "description": "Session ID (8-64 chars of `[A-Za-z0-9_-]`)."},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "vbm_dag_withdraw",
        "description": "Cascade-withdraw a verified block (by `const_name` or `block_id`) and every transitive dependent from a session VBM DAG, recycling stale Lean workers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "const_name": {"type": "string", "description": "Qualified `Stored.*` constant name to withdraw."},
                "block_id": {"type": "string", "description": "Block ID to withdraw (alternative to `const_name`)."},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "vbm_dag_restore",
        "description": "Restore a previously withdrawn block (and optionally its transitive dependents) back into active scope in a session VBM DAG.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "const_name": {"type": "string"},
                "block_id": {"type": "string"},
                "block_ids": {"type": "array", "items": {"type": "string"}},
                "include_dependents": {"type": "boolean", "default": True},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "vbm_probe_retired",
        "description": "Attempt a non-emitting Lean 4.37.1 verification referencing a retired `Stored.*` constant to confirm the kernel enforces withdrawal isolation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "const_name": {"type": "string", "description": "Retired `Stored.*` constant name to probe."},
            },
            "required": ["session_id", "const_name"],
        },
    },
    {
        "name": "vbm_export_bundle",
        "description": "Export a self-contained, locally recheckable Lean 4 project bundle (`lean-toolchain`, `lakefile.toml`, `turbo-lean.toml`, topological `Blocks.lean`, SHA-256 `vbm_manifest.json`, `recheck_local.sh`) for a session DAG.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "title": {"type": "string", "default": "VBM Verified Proof Library", "maxLength": 200},
            },
            "required": ["session_id"],
        },
    },
    {
        "name": "vbm_gigalean_search",
        "description": "Convenience read-only search against MIT CBA GigaLean (`hybrid`, `typesearch`, `search`, or `papers`). For all 35 GigaLean tools, connect directly to https://api.gigalean.org/mcp/v1.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "mode": {"type": "string", "enum": ["hybrid", "typesearch", "search", "papers"], "default": "hybrid"},
                "domain": {"type": "string"},
                "verified_only": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
            },
            "required": ["query"],
        },
    },
]

VBM_MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "vbm://well-known/mcp.json",
        "name": "VBM MCP Discovery Manifest",
        "description": "Machine-readable MCP 2025-11-25 discovery manifest for vbm.gigalean.org.",
        "mimeType": "application/json",
    },
    {
        "uri": "vbm://api/v1/health",
        "name": "VBM Kernel Health",
        "description": "Live Lean 4.37.1 + Mathlib 4 + turbo-lean readiness snapshot.",
        "mimeType": "application/json",
    },
    {
        "uri": "vbm://wolfram/quickstart.wl",
        "name": "Wolfram Language & LeanLink Quickstart",
        "description": "Minimal Wolfram Language snippet calling MITCBA/GigaLean, VBMVerifyLean, VBMTurboAudit, and VBMDag.",
        "mimeType": "text/plain",
    },
]

WOLFRAM_QUICKSTART_WL = """(* MIT CBA GigaLean + VBM quickstart for Wolfram Language 14/15 & Wolfram/LeanLink *)
PacletInstall["https://github.com/ricfulop/gigalean-wolfram/releases/latest/download/MITCBA__GigaLean-1.0.0.paclet"];
Needs["MITCBA`GigaLean`"];

(* 1. Search GigaLean (12M+ Lean 4 files, 247M+ declarations) *)
GigaLeanTypeSearch["|- _ + _ = _ + _", "Limit" -> 5]
GigaLeanSpecAudit["theorem sub_add (n : Nat) : n - 1 + 1 = n := by sorry"]

(* 2. Stateless T0 Lean 4.37.1 + Mathlib 4 verification on vbm.gigalean.org *)
VBMVerifyLean["theorem add_comm_nat (a b : Nat) : a + b = b + a := Nat.add_comm a b"]

(* 3. Persistent VBM .olean proof DAG + native Wolfram Graph *)
VBMVerifyLean[
  "theorem Stored.GaussSum (n : Nat) : 2 * (n * (n + 1) / 2) = n * (n + 1) := Nat.mul_div_cancel' (Nat.even_mul_succ_self n).two_dvd",
  "SessionID" -> "wolfram_demo_01",
  "Admit" -> True
]
VBMDag["wolfram_demo_01", "Format" -> "Graph"]

(* 4. Use GigaLean + VBM as native LLMTools in Wolfram 15 Notebook Assistant / Chatbook *)
LLMConfiguration["Tools" -> Join[GigaLeanLLMTools[], VBMLLMTools[]]]
"""


def build_well_known_mcp(base_url: str = "https://vbm.gigalean.org") -> dict[str, Any]:
    root = base_url.rstrip("/")
    return {
        "schemaVersion": "1.0",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "supportedProtocolVersions": list(SUPPORTED_MCP_PROTOCOL_VERSIONS),
        "server": {
            **SERVER_INFO,
            "description": (
                "MIT CBA Verified Block Models (VBM) headless Lean 4.37.1 + Mathlib 4 T0 kernel verifier, "
                "turbo-lean vacuity/falsification auditor, T4 numerical screener, persistent .olean DAG, "
                "and portable local-first Lake bundle exporter."
            ),
            "homepage": root,
            "repository": "https://github.com/ricfulop/mit-cba-vbm-chat",
            "companionMcp": "https://api.gigalean.org/mcp/v1",
            "wolframPaclet": "https://github.com/ricfulop/gigalean-wolfram",
        },
        "transports": [
            {
                "type": "streamable-http",
                "url": f"{root}/mcp/v1",
                "methods": ["POST", "GET"],
            }
        ],
        "rest": {
            "baseUrl": f"{root}/api/v1",
            "openapi": f"{root}/openapi.json",
            "endpoints": [
                "GET /api/v1/health",
                "POST /api/v1/verify",
                "POST /api/v1/audit",
                "POST /api/v1/t4/screen",
                "GET /api/v1/sessions/{session_id}/dag",
                "POST /api/v1/sessions/{session_id}/withdraw",
                "POST /api/v1/sessions/{session_id}/restore",
                "POST /api/v1/sessions/{session_id}/probe-retired",
                "GET /api/v1/sessions/{session_id}/export-bundle",
            ],
        },
        "tools": [t["name"] for t in VBM_MCP_TOOLS],
        "resources": [r["uri"] for r in VBM_MCP_RESOURCES],
    }


def build_mcp_server_info(base_url: str = "https://vbm.gigalean.org") -> dict[str, Any]:
    root = base_url.rstrip("/")
    return {
        "ok": True,
        "protocol": "mcp",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "supportedProtocolVersions": list(SUPPORTED_MCP_PROTOCOL_VERSIONS),
        "serverInfo": SERVER_INFO,
        "endpoint": f"{root}/mcp/v1",
        "wellKnown": f"{root}/.well-known/mcp.json",
        "openapi": f"{root}/openapi.json",
        "toolCount": len(VBM_MCP_TOOLS),
        "tools": [t["name"] for t in VBM_MCP_TOOLS],
        "resourceCount": len(VBM_MCP_RESOURCES),
        "resources": [r["uri"] for r in VBM_MCP_RESOURCES],
    }


ToolDispatcher = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
ResourceReader = Callable[[str], Awaitable[tuple[str, str]]]


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


async def handle_mcp_request(
    msg: Any,
    *,
    dispatch_tool: ToolDispatcher,
    read_resource: ResourceReader,
) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message. Returns ``None`` for notifications."""
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "Invalid Request: expected JSON object")
    req_id = msg.get("id")
    is_notification = "id" not in msg
    if msg.get("jsonrpc") != "2.0":
        return _rpc_error(req_id, -32600, "Invalid Request: jsonrpc must be '2.0'")
    method = msg.get("method")
    if not isinstance(method, str) or not method:
        return _rpc_error(req_id, -32600, "Invalid Request: missing method")
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "Invalid params: expected JSON object")

    if method == "initialize":
        negotiated = negotiate_mcp_protocol_version(params.get("protocolVersion"))
        return _rpc_result(
            req_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "MIT CBA VBM headless verification server. Use vbm_verify_lean for Lean 4.37.1 + "
                    "Mathlib 4 T0 kernel verification (stateless by default, or admit=true with session_id "
                    "for persistent .olean DAG blocks), vbm_turbo_audit for vacuity/falsification/receipts, "
                    "vbm_t4_screen for bounded numerical screening, and vbm_dag_* / vbm_export_bundle for "
                    "DAG management and local-first Lake bundle export."
                ),
            },
        )

    if method in ("notifications/initialized", "notifications/cancelled", "initialized"):
        return None if is_notification else _rpc_result(req_id, {})

    if method == "ping":
        return None if is_notification else _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": VBM_MCP_TOOLS})

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments")
        if not isinstance(name, str) or not name:
            return _rpc_error(req_id, -32602, "Missing tool name")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _rpc_error(req_id, -32602, "Tool arguments must be a JSON object")
        known = {t["name"] for t in VBM_MCP_TOOLS}
        if name not in known:
            return _rpc_error(req_id, -32602, f"Unknown tool: {name}")
        try:
            payload = await dispatch_tool(name, args)
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": payload,
                    "isError": False,
                },
            )
        except ValueError as exc:
            err_payload = {"ok": False, "error": str(exc)}
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            )
        except Exception as exc:
            err_payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:600]}
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            )

    if method == "resources/list":
        return _rpc_result(req_id, {"resources": VBM_MCP_RESOURCES})

    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return _rpc_error(req_id, -32602, "Missing resource uri")
        try:
            mime_type, content = await read_resource(uri)
        except KeyError:
            return _rpc_error(req_id, -32002, f"Unknown resource URI: {uri}")
        return _rpc_result(
            req_id,
            {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": mime_type,
                        "text": content,
                    }
                ]
            },
        )

    if is_notification:
        return None
    return _rpc_error(req_id, -32601, f"Method not found: {method}")
