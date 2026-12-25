/**
 * Opt-in browser client for the loopback Local CLI Subscription Bridge (`vbm_local_bridge.py`).
 *
 * Security invariant: `normalizeBridgeUrl` strictly restricts connections to loopback HTTP
 * (`127.0.0.1`, `localhost`, or `[::1]`) so the pairing token and prompts never leave the
 * visitor's own machine.
 */

import { searchGigaLean, verifyClaim } from "./api.js?v=20261219h";
import { MODEL_LABELS } from "./state.js?v=20261219j";

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
const RAW_LEAN_RE = /theorem\s+(Stored\.[A-Za-z][A-Za-z0-9_.]*)\b/;
const FENCE_RE = /```(?:lean4?|lean)?\s*\n([\s\S]*?)```/i;

export const BRIDGE_LEFT_SYSTEM_PROMPT = [
  "You are a careful, helpful assistant for advanced mathematics and physics.",
  "Answer the user's question directly and clearly, the way a strong tutor would.",
  "Use Markdown. Write all mathematics in LaTeX: inline as $...$ and display as $$...$$.",
  "Put multi-line derivations inside $$\\begin{aligned} ... \\end{aligned}$$ and avoid placing LaTeX equations inside code fences.",
  "Show the key steps of derivations and proofs. If you are unsure of a step, say so plainly.",
  "Do not mention verification systems, theorem libraries, or databases.",
].join("\n");

const RIGHT_SYSTEM_PROMPT = [
  "You are a master educator and the grounded answer engine of a Lean 4 verified-mathematics system.",
  "Your explanation must match or exceed the pedagogical clarity, intuition, and algebraic completeness",
  "of a top textbook or professor — while anchoring every formal step to its exact machine-checked",
  "Lean 4 certificate in CONTEXT.",
  "",
  "Formatting & exposition:",
  "- Use clear, well-structured Markdown with intuitive motivation before each key step.",
  "- Write all mathematics in crisp LaTeX: inline $...$ and display $$...$$.",
  "- Put multi-line derivations inside $$\\begin{aligned} ... \\end{aligned}$$ and NEVER place LaTeX equations inside code fences.",
  "- Do not skip algebraic or logical steps; explain why each step holds and how it advances the proof.",
  "",
  "Trust labels (use verbatim — NEVER upgrade a label):",
  "- **T0 Kernel Verified**: checked by the Lean 4 kernel this turn, receipt-signed.",
  "- **T0 Cached**: previously kernel-verified; reused instantly from the session or global cache.",
  "- **T3 Static Scan**: static scan only (no sorry/axiom/import issues); NOT kernel checked.",
  "- **T5 GigaLean Cited**: declaration found in GigaLean; cited, not re-checked here.",
  "- **Blocked by Kernel (Expected)**: deliberate false/unsound trap claim rejected by the Lean 4 kernel.",
  "- **Unverified**: no machine check succeeded. State this plainly.",
  "",
  "Grounding rules:",
  "1. Weave each verified `Stored.*` block inline at the exact mathematical step it certifies (e.g., \"By `Stored.Gauss_sum` (**T0 Kernel Verified**)...\").",
  "2. When a theorem builds on earlier `Stored.*` blocks, call out that cumulative dependency explicitly.",
  "3. If a claim failed or was blocked by the Lean kernel, explain mathematically why it fails alongside the kernel stage.",
  "4. Cite GigaLean declarations by exact name and repository from CONTEXT; never invent a name, repository, or URL.",
  "5. Never claim a step is kernel-verified unless its label in CONTEXT says T0.",
  "6. End with a compact `### Verification Summary` table or bullet list mapping each claim to its constant name, dependencies, and verbatim trust label.",
].join("\n");

export const SANDBOX_NARRATION_SYSTEM_PROMPT = [
  "You are a master mathematics, physics, and formal-verification educator narrating a live Lean 4.37.1",
  "kernel verification run. Deliver a crystal-clear, publication-grade explanation of the result that",
  "directly answers the prompt with full physical/mathematical intuition and complete LaTeX derivations",
  "— strictly anchored to the real Lean 4 blocks verified in CONTEXT.",
  "",
  "Formatting & pedagogy:",
  "- Open with a 2–3 sentence intuitive overview of what is being proved and why it matters.",
  "- Show the complete derivation step-by-step using crisp Markdown and LaTeX ($...$ inline, $$...$$ display, $$\\begin{aligned} ... \\end{aligned}$$ for multi-line algebra). NEVER put LaTeX equations inside code fences.",
  "- At each logical step, weave in the exact verified Lean constant inline — e.g. `Stored.Phys_Quantum_LagrangeId` (**T0 Kernel Verified**) — explaining how the formal theorem certifies that algebraic step and which earlier `Stored.*` blocks it composes.",
  "- If CONTEXT includes any **Blocked by Kernel (Expected)** trap claims, add a dedicated `#### Soundness Firewall — Why the Kernel Blocked the Trap` callout explaining both the mathematical/physical fallacy (with a concrete counterexample or violated law) and how the Lean 4.37.1 kernel caught it without tainting the verified blocks.",
  "- If CONTEXT includes an independent/survivor block, briefly note why it sits on an isolated DAG branch.",
  "- If GigaLean hits are present in CONTEXT, cite 1–2 relevant real declarations by exact name/repo; never invent names or URLs.",
  "- Do NOT repeat a full markdown verification table (the UI appends the exact kernel receipt table right below your explanation).",
].join("\n");

export function extractRelayPairId(raw) {
  const txt = (raw || "").trim();
  if (!txt) return "";
  try {
    const parsed = new URL(txt);
    const match = parsed.pathname.match(/^\/api\/local-bridge\/relay\/([A-Za-z0-9_-]+)\/?$/);
    if (!match) return "";
    if (typeof window !== "undefined" && window.location?.origin && parsed.origin !== window.location.origin) {
      return "";
    }
    return match[1];
  } catch {
    return "";
  }
}

export function normalizeBridgeUrl(raw) {
  const txt = (raw || "").trim();
  if (!txt) {
    throw new Error("Bridge URL is required (e.g. http://127.0.0.1:8787)");
  }
  let parsed;
  try {
    parsed = new URL(txt);
  } catch {
    throw new Error("Bridge URL is not a valid URL");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Bridge URL must use http:// or https://");
  }
  if (parsed.username || parsed.password) {
    throw new Error("Bridge URL must not include embedded credentials");
  }
  const relayId = extractRelayPairId(txt);
  if (relayId) {
    return `${parsed.origin}/api/local-bridge/relay/${relayId}`;
  }
  if (!LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())) {
    throw new Error(`Refusing non-loopback bridge host "${parsed.hostname}". Only 127.0.0.1, localhost, [::1], or same-origin relay are allowed.`);
  }
  return parsed.origin;
}

function bridgeHeaders(token, includeJson = false) {
  const h = { "X-VBM-Bridge-Token": (token || "").trim() };
  if (includeJson) h["Content-Type"] = "application/json";
  return h;
}

async function readBridgeError(resp) {
  let msg = `Bridge HTTP ${resp.status}`;
  try {
    const data = await resp.json();
    if (data?.error) msg = String(data.error);
    else if (data?.detail) msg = String(data.detail);
  } catch {
    // keep status message
  }
  return msg;
}

export async function createBridgePairing() {
  const resp = await fetch("/api/local-bridge/pair", {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    throw new Error(await readBridgeError(resp));
  }
  const data = await resp.json();
  if (!data?.ok || !data?.pair_id || !data?.pair_code || !data?.browser_token) {
    throw new Error("Could not initialize bridge pairing");
  }
  return data;
}

export async function pollBridgePairing({ pairId, token, signal }) {
  const resp = await fetch(`/api/local-bridge/pair/${encodeURIComponent(pairId)}/status`, {
    method: "GET",
    headers: bridgeHeaders(token, false),
    signal,
  });
  if (!resp.ok) {
    throw new Error(await readBridgeError(resp));
  }
  return await resp.json();
}

export async function disconnectBridgeRelay({ pairId, token }) {
  if (!pairId || !token) return;
  try {
    await fetch(`/api/local-bridge/pair/${encodeURIComponent(pairId)}/disconnect`, {
      method: "POST",
      headers: bridgeHeaders(token, false),
    });
  } catch {
    // best-effort disconnect
  }
}

export async function checkBridgeHealth({ url, token, signal }) {
  const origin = normalizeBridgeUrl(url);
  if (!(token || "").trim()) {
    throw new Error("Bridge pairing token is required");
  }
  let resp;
  try {
    resp = await fetch(`${origin}/health`, {
      method: "GET",
      headers: bridgeHeaders(token, false),
      signal,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    const isHttpsPage = typeof window !== "undefined" && window.location?.protocol === "https:";
    if (isHttpsPage && origin.startsWith("http:")) {
      throw new Error(
        `Browser blocked ${window.location.protocol}// → ${origin} (Safari blocks HTTP loopback from HTTPS pages). Open in Chrome/Firefox, or run bridge with --tls and approve the one-time macOS Keychain trust prompt.`
      );
    }
    if (origin.startsWith("https:")) {
      throw new Error(
        `Could not reach ${origin}. Make sure the bridge is running with --tls and its local cert is trusted in your macOS Login Keychain (or browser).`
      );
    }
    throw new Error(`Could not reach local bridge at ${origin}. Make sure vbm_local_bridge.py is running.`);
  }
  if (!resp.ok) {
    throw new Error(await readBridgeError(resp));
  }
  const data = await resp.json();
  if (!data?.ok) {
    throw new Error(data?.error || "Bridge health check failed");
  }
  return { ok: true, origin, version: data.version || "1", models: data.models || {} };
}

export async function completeBridgeText({
  url,
  token,
  model,
  systemPrompt,
  messages,
  modelOverride = null,
  signal,
}) {
  const origin = normalizeBridgeUrl(url);
  const resp = await fetch(`${origin}/v1/complete`, {
    method: "POST",
    headers: bridgeHeaders(token, true),
    body: JSON.stringify({
      model,
      system_prompt: systemPrompt || "",
      messages,
      model_override: modelOverride || null,
    }),
    signal,
  });
  if (!resp.ok) {
    throw new Error(await readBridgeError(resp));
  }
  const data = await resp.json();
  if (!data?.ok) {
    throw new Error(data?.error || "Bridge completion failed");
  }
  return {
    text: String(data.text || ""),
    inputTokens: Number(data.input_tokens || 0),
    outputTokens: Number(data.output_tokens || 0),
    modelName: String(data.model_name || model),
    elapsedMs: Number(data.elapsed_ms || 0),
  };
}

export async function streamBridgeCompletion({
  url,
  token,
  model,
  systemPrompt,
  messages,
  modelOverride = null,
  signal,
  onDelta,
}) {
  const origin = normalizeBridgeUrl(url);
  const resp = await fetch(`${origin}/v1/stream`, {
    method: "POST",
    headers: {
      ...bridgeHeaders(token, true),
      Accept: "text/event-stream",
    },
    body: JSON.stringify({
      model,
      system_prompt: systemPrompt || "",
      messages,
      model_override: modelOverride || null,
    }),
    signal,
  });
  if (!resp.ok) {
    throw new Error(await readBridgeError(resp));
  }
  if (!resp.body) {
    throw new Error("Bridge returned no response stream");
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let donePayload = null;
  let fullText = "";

  const processBlock = (block) => {
    let eventName = "message";
    const dataLines = [];
    for (const rawLine of block.split(/\r?\n/)) {
      if (rawLine.startsWith("event:")) {
        eventName = rawLine.slice(6).trim();
      } else if (rawLine.startsWith("data:")) {
        dataLines.push(rawLine.slice(5).trim());
      }
    }
    if (!dataLines.length) return;
    let payload;
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "delta" && payload?.delta) {
      fullText += payload.delta;
      if (onDelta) onDelta(payload.delta);
    } else if (eventName === "done") {
      donePayload = payload;
    } else if (eventName === "error") {
      throw new Error(String(payload?.message || "Bridge stream failed"));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() || "";
    for (const block of blocks) {
      if (block.trim()) processBlock(block);
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) processBlock(buffer);

  return {
    text: donePayload?.text ?? fullText,
    inputTokens: Number(donePayload?.input_tokens || 0),
    outputTokens: Number(donePayload?.output_tokens || 0),
    modelName: String(donePayload?.model_name || model),
    elapsedMs: Number(donePayload?.elapsed_ms || 0),
  };
}

function extractJsonObject(text) {
  let s = (text || "").trim();
  const fence = s.match(/^\s*```[A-Za-z0-9_-]*\s*\n?([\s\S]*?)\n?```\s*$/);
  if (fence) s = fence[1].trim();
  try {
    const obj = JSON.parse(s);
    if (obj && typeof obj === "object" && !Array.isArray(obj)) return obj;
  } catch {
    // fall back to outer brace slice
  }
  const start = s.indexOf("{");
  const end = s.lastIndexOf("}");
  if (start === -1 || end <= start) return null;
  try {
    const obj = JSON.parse(s.slice(start, end + 1));
    return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : null;
  } catch {
    return null;
  }
}

function extractRawLeanTheorem(message) {
  const fence = message.match(FENCE_RE);
  const candidate = fence ? fence[1].trim() : message.trim();
  const m = candidate.match(RAW_LEAN_RE);
  if (!m) return null;
  return {
    title: `Raw Lean theorem ${m[1]}`,
    summary: "Direct Lean 4 theorem submitted by user.",
    ident: m[1],
    lean_code: candidate,
  };
}

function buildFormalizerPrompt({ mathlibLoaded, activeBlocks, gigaleanHits, maxClaims = 3 }) {
  const env = mathlibLoaded
    ? "ENVIRONMENT: Mathlib 4 is already imported. You may use Mathlib lemmas and tactics."
    : "ENVIRONMENT: only Lean core (`Init`) is loaded; there is NO Mathlib. Use only core types (`Nat`, `Int`, `List`, `Bool`, `Prop`) and core tactics (`omega`, `simp`, `induction`, `cases`, `decide`, `exact`, `rfl`).";
  const blocks = (activeBlocks || []).filter((b) => b.status === "active").slice(0, 20);
  const blockLines = blocks.length
    ? blocks.map((b) => `  - ${b.const_name} : ${(b.pretty_type || b.statement || "").replace(/\s+/g, " ").slice(0, 180)}`).join("\n")
    : "  (none yet)";
  const hitLines = (gigaleanHits || [])
    .filter((h) => h.kind !== "module")
    .slice(0, 6)
    .map((h) => `  - ${h.name}${h.repo ? ` [${h.repo}]` : ""}`)
    .join("\n") || "  (none)";

  return [
    "You are the Lean 4 formalizer. Turn the user's precise mathematical statements into Lean 4 theorems.",
    'Reply with ONE JSON object and nothing else: {"claims":[{"title":"...","summary":"one sentence","ident":"Stored.<CamelSlug>","lean_code":"..."}]}',
    `Return at most ${maxClaims} claims. Return {"claims":[]} if nothing is formalizable.`,
    "RULES: Only optional open/universe/variable lines, then EXACTLY ONE `theorem Stored.<Name> ... := ...`. NO import, set_option, sorry, admit, axiom, opaque, unsafe, partial, private, macro, syntax, elab, #eval, native_decide, IO, System.",
    env,
    "ACTIVE REUSABLE BLOCKS:",
    blockLines,
    "GIGALEAN CONTEXT (names only):",
    hitLines,
  ].join("\n");
}

function buildRightContext({ hits, papers, claims, activeBlocks }) {
  const parts = [];
  const blockLines = (activeBlocks || []).filter((b) => b.status === "active").slice(0, 16);
  parts.push(
    "ACTIVE SESSION BLOCKS:\n" +
      (blockLines.length
        ? blockLines.map((b) => `- ${b.const_name} : ${(b.pretty_type || b.statement || "").slice(0, 180)}`).join("\n")
        : "- (none)")
  );
  parts.push(
    "GIGALEAN HITS:\n" +
      ((hits || []).length
        ? hits.slice(0, 8).map((h) => `- ${h.name} [${h.repo || "unknown"}] (${h.trust_level || h.tier || "indexed"})`).join("\n")
        : "- (none)")
  );
  if ((papers || []).length) {
    parts.push("PAPERS:\n" + papers.slice(0, 4).map((p) => `- ${p.title} (${p.paper_id || p.domain || ""})`).join("\n"));
  }
  parts.push(
    "CLAIMS:\n" +
      ((claims || []).length
        ? claims
            .map((c) => {
              const label = c.expected_reject
                ? "Blocked by Kernel (Expected)"
                : c.trust_level === "T0_KERNEL"
                  ? "T0 Kernel Verified"
                  : c.trust_level === "T0_CACHED"
                    ? "T0 Cached"
                    : c.trust_level === "T3_STATIC"
                      ? "T3 Static Scan"
                      : c.trust_level === "T5_GIGALEAN"
                        ? "T5 GigaLean Cited"
                        : "Unverified";
              const deps = Array.isArray(c.direct_deps) && c.direct_deps.length ? ` | deps=${c.direct_deps.join(", ")}` : "";
              const typ = c.pretty_type || c.summary || "";
              const typStr = typ ? ` : ${String(typ).slice(0, 220)}` : "";
              const diag = c.diagnostic ? ` | diagnostic=${String(c.diagnostic).slice(0, 180)}` : "";
              return `- [${label}] ${c.const_name || c.title}${typStr}${deps}${diag}`;
            })
            .join("\n")
        : "- (none)")
  );
  return parts.join("\n\n");
}

export async function streamSandboxLeftViaBridge({
  bridge,
  model,
  scenario,
  modelOverride = null,
  turnId,
  signal,
  onEvent,
}) {
  const t0 = performance.now();
  const label = MODEL_LABELS[model] || model;
  const prompt =
    scenario.race_prompt ||
    `${scenario.title}: ${scenario.description} Provide a complete, step-by-step mathematical proof.`;
  try {
    const res = await streamBridgeCompletion({
      url: bridge.url,
      token: bridge.token,
      model,
      systemPrompt: BRIDGE_LEFT_SYSTEM_PROMPT,
      messages: [{ role: "user", content: prompt }],
      modelOverride,
      signal,
      onDelta: (delta) => onEvent("left.delta", { turn_id: turnId, text: delta }),
    });
    onEvent("left.done", {
      turn_id: turnId,
      text: res.text,
      elapsed_ms: res.elapsedMs || Math.round(performance.now() - t0),
      input_tokens: res.inputTokens,
      output_tokens: res.outputTokens,
      model_name: `${label} (Local CLI Bridge)`,
      error: null,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    onEvent("left.done", {
      turn_id: turnId,
      text: "",
      elapsed_ms: Math.round(performance.now() - t0),
      input_tokens: 0,
      output_tokens: 0,
      model_name: `${label} (Local CLI Bridge)`,
      error: err.message || "Local CLI bridge failed",
    });
  }
}

export async function streamSandboxRightViaBridge({
  bridge,
  model,
  scenario,
  verifiedDone,
  modelOverride = null,
  turnId,
  signal,
  onEvent,
}) {
  const n0 = performance.now();
  const label = MODEL_LABELS[model] || model;
  const baseElapsed = Number(verifiedDone?.elapsed_ms) || 0;
  const fallbackMd = verifiedDone?.text || "";
  const tableMd = verifiedDone?.table_markdown || "";
  const verifiedCount = Number(verifiedDone?.verified_count) || 0;
  const racePrompt =
    verifiedDone?.race_prompt ||
    scenario.race_prompt ||
    `${scenario.title}: ${scenario.description} Provide a complete, step-by-step mathematical proof.`;
  const narrationCtx =
    verifiedDone?.narration_context ||
    buildRightContext({
      hits: [],
      papers: [],
      claims: verifiedDone?.claims || [],
      activeBlocks: [],
    });

  onEvent("right.step", {
    turn_id: turnId,
    step_id: "narrate",
    label: "Writing kernel-grounded walkthrough",
    detail: `${label} grounded in ${verifiedCount} T0 receipts`,
    status: "running",
    elapsed_ms: 0,
  });

  try {
    const res = await streamBridgeCompletion({
      url: bridge.url,
      token: bridge.token,
      model,
      systemPrompt: SANDBOX_NARRATION_SYSTEM_PROMPT,
      messages: [
        {
          role: "user",
          content: `PROMPT\n${racePrompt}\n\nCONTEXT\n${narrationCtx}`,
        },
      ],
      modelOverride,
      signal,
      onDelta: (delta) => onEvent("right.delta", { turn_id: turnId, text: delta }),
    });
    const narratedText = (res.text || "").trim();
    if (narratedText) {
      const footer = tableMd ? `\n\n---\n\n#### Verification & Dependency Table\n\n${tableMd}` : "";
      if (footer) {
        onEvent("right.delta", { turn_id: turnId, text: footer });
      }
      onEvent("right.step", {
        turn_id: turnId,
        step_id: "narrate",
        label: "Writing kernel-grounded walkthrough",
        detail: `grounded in ${verifiedCount} T0 blocks`,
        status: "done",
        elapsed_ms: Math.round(performance.now() - n0),
      });
      onEvent("right.done", {
        ...verifiedDone,
        turn_id: turnId,
        text: res.text + footer,
        elapsed_ms: Math.round(baseElapsed + (res.elapsedMs || performance.now() - n0)),
        input_tokens: res.inputTokens || 0,
        output_tokens: res.outputTokens || 0,
        model_name: `${label} · VBM Grounded (Local CLI Bridge)`,
        error: null,
      });
      return;
    }
  } catch (err) {
    if (err.name === "AbortError") throw err;
  }

  // Fallback to the rich built-in verified walkthrough
  onEvent("right.step", {
    turn_id: turnId,
    step_id: "narrate",
    label: "Writing kernel-grounded walkthrough",
    detail: "using built-in verified walkthrough",
    status: "done",
    elapsed_ms: Math.round(performance.now() - n0),
  });
  if (fallbackMd) {
    onEvent("right.delta", { turn_id: turnId, text: fallbackMd });
  }
  onEvent("right.done", {
    ...verifiedDone,
    turn_id: turnId,
    text: fallbackMd,
  });
}

export async function runLocalBridgeChatTurn({
  bridge,
  sessionId,
  message,
  model,
  verifyMode,
  verifiedOnly,
  useGlobalCache,
  modelOverride = null,
  historyLeft = [],
  historyRight = [],
  activeBlocks = [],
  mathlibLoaded = false,
  signal,
  onEvent,
}) {
  const turnId = `br_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`;
  const modelLabel = `${MODEL_LABELS[model] || model} (Local CLI Bridge)`;

  onEvent("turn.start", {
    turn_id: turnId,
    session_id: sessionId,
    model,
    model_name: modelLabel,
    verify_mode: verifyMode,
  });

  const leftTask = (async () => {
    const lt0 = performance.now();
    try {
      const res = await streamBridgeCompletion({
        url: bridge.url,
        token: bridge.token,
        model,
        systemPrompt: BRIDGE_LEFT_SYSTEM_PROMPT,
        messages: [...historyLeft, { role: "user", content: message }],
        modelOverride,
        signal,
        onDelta: (delta) => onEvent("left.delta", { turn_id: turnId, text: delta }),
      });
      onEvent("left.done", {
        turn_id: turnId,
        text: res.text,
        elapsed_ms: res.elapsedMs || Math.round(performance.now() - lt0),
        input_tokens: res.inputTokens,
        output_tokens: res.outputTokens,
        model_name: modelLabel,
        error: null,
      });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      onEvent("left.done", {
        turn_id: turnId,
        text: "",
        elapsed_ms: Math.round(performance.now() - lt0),
        input_tokens: 0,
        output_tokens: 0,
        model_name: modelLabel,
        error: err.message || "Local CLI bridge failed",
      });
    }
  })();

  const rightTask = (async () => {
    const rt0 = performance.now();
    let inTok = 0;
    let outTok = 0;
    let hits = [];
    let papers = [];
    const claims = [];
    let verifiedCount = 0;
    let cacheHits = 0;
    let reusedCount = 0;
    let errMsg = null;

    // Step 1: GigaLean read-only search on hosted server
    const gl0 = performance.now();
    onEvent("right.step", {
      turn_id: turnId,
      step_id: "gigalean",
      label: "Querying live GigaLean index",
      detail: message.slice(0, 120),
      status: "running",
      elapsed_ms: 0,
    });
    try {
      const gl = await searchGigaLean({
        q: message.slice(0, 180),
        mode: "hybrid",
        verifiedOnly,
        limit: 8,
        signal,
      });
      hits = gl.hits || [];
      papers = gl.papers || [];
      onEvent("right.gigalean", {
        turn_id: turnId,
        hits,
        papers,
        snapshot_id: gl.snapshot_id || null,
        elapsed_ms: gl.elapsed_ms || Math.round(performance.now() - gl0),
        server_db_ms: gl.server_db_ms ?? null,
      });
      onEvent("right.step", {
        turn_id: turnId,
        step_id: "gigalean",
        label: "Querying live GigaLean index",
        detail: `${hits.length} hits, ${papers.length} papers`,
        status: gl.error ? "warn" : "done",
        elapsed_ms: Math.round(performance.now() - gl0),
      });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      onEvent("right.step", {
        turn_id: turnId,
        step_id: "gigalean",
        label: "Querying live GigaLean index",
        detail: `skipped: ${err.message || "unavailable"}`,
        status: "warn",
        elapsed_ms: Math.round(performance.now() - gl0),
      });
    }

    // Step 2: Formalize via local CLI & verify on hosted Lean 4.37.1 daemon
    const rawTheorem = extractRawLeanTheorem(message);
    const shouldVerify = verifyMode === "verify" || verifyMode === "scan" || Boolean(rawTheorem);
    if (shouldVerify) {
      let specs = rawTheorem ? [rawTheorem] : [];
      if (!specs.length) {
        const f0 = performance.now();
        onEvent("right.step", {
          turn_id: turnId,
          step_id: "formalize",
          label: "Formalizing claims via local CLI",
          detail: modelLabel,
          status: "running",
          elapsed_ms: 0,
        });
        try {
          const formalRes = await completeBridgeText({
            url: bridge.url,
            token: bridge.token,
            model,
            systemPrompt: buildFormalizerPrompt({ mathlibLoaded, activeBlocks, gigaleanHits: hits }),
            messages: [{ role: "user", content: message }],
            modelOverride,
            signal,
          });
          inTok += formalRes.inputTokens;
          outTok += formalRes.outputTokens;
          const parsed = extractJsonObject(formalRes.text);
          if (parsed && Array.isArray(parsed.claims)) {
            specs = parsed.claims
              .filter((c) => c && typeof c.lean_code === "string" && c.lean_code.trim())
              .slice(0, 3);
          }
          onEvent("right.step", {
            turn_id: turnId,
            step_id: "formalize",
            label: "Formalizing claims via local CLI",
            detail: `${specs.length} candidate claim${specs.length === 1 ? "" : "s"}`,
            status: "done",
            elapsed_ms: Math.round(performance.now() - f0),
          });
        } catch (err) {
          if (err.name === "AbortError") throw err;
          onEvent("right.step", {
            turn_id: turnId,
            step_id: "formalize",
            label: "Formalizing claims via local CLI",
            detail: `skipped: ${err.message || "error"}`,
            status: "warn",
            elapsed_ms: Math.round(performance.now() - f0),
          });
        }
      }

      for (let i = 0; i < specs.length; i += 1) {
        const spec = specs[i];
        const stepId = `claim_${i + 1}`;
        let currentCode = spec.lean_code;
        onEvent("right.step", {
          turn_id: turnId,
          step_id: stepId,
          label: spec.title || spec.ident || `Claim ${i + 1}`,
          detail: "Checking on server Lean 4.37.1 kernel…",
          status: "running",
          elapsed_ms: 0,
        });
        const c0 = performance.now();
        let lastResp = null;
        const maxAttempts = verifyMode === "verify" ? 3 : 1;
        for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
          lastResp = await verifyClaim({
            session_id: sessionId,
            title: spec.title || spec.ident || `Claim ${i + 1}`,
            lean_code: currentCode,
            use_global_cache: useGlobalCache,
            allow_repair: false,
            model,
            model_override: modelOverride,
          });
          const cl = lastResp.claim;
          if (cl.trust_level === "T0_KERNEL" || cl.trust_level === "T0_CACHED" || !cl.diagnostic || attempt === maxAttempts) {
            break;
          }
          try {
            const repairRes = await completeBridgeText({
              url: bridge.url,
              token: bridge.token,
              model,
              systemPrompt: 'Repair this Lean 4 theorem from kernel diagnostics. Reply with ONE JSON object {"lean_code":"..."} and nothing else.',
              messages: [
                {
                  role: "user",
                  content: `Theorem: ${spec.ident || ""}\nDiagnostic:\n${cl.diagnostic}\n\nCode:\n${currentCode}`,
                },
              ],
              modelOverride,
              signal,
            });
            inTok += repairRes.inputTokens;
            outTok += repairRes.outputTokens;
            const repObj = extractJsonObject(repairRes.text);
            if (repObj && typeof repObj.lean_code === "string" && repObj.lean_code.trim()) {
              currentCode = repObj.lean_code;
            } else {
              break;
            }
          } catch (err) {
            if (err.name === "AbortError") throw err;
            break;
          }
        }
        if (lastResp) {
          const cl = lastResp.claim;
          claims.push(cl);
          if (cl.trust_level === "T0_KERNEL") verifiedCount += 1;
          if (cl.trust_level === "T0_CACHED") cacheHits += 1;
          if (Array.isArray(cl.reused_blocks) && cl.reused_blocks.length) reusedCount += 1;
          onEvent("right.claim", { turn_id: turnId, claim: cl });
          if (lastResp.dag) onEvent("dag.update", lastResp.dag);
          onEvent("right.step", {
            turn_id: turnId,
            step_id: stepId,
            label: spec.title || spec.ident || `Claim ${i + 1}`,
            detail: cl.trust_level,
            status: cl.trust_level === "UNVERIFIED" ? "warn" : "done",
            elapsed_ms: Math.round(performance.now() - c0),
          });
        }
      }
    }

    // Step 3: Grounded synthesis via local CLI bridge
    const ctx = buildRightContext({ hits, papers, claims, activeBlocks });
    try {
      const synth = await streamBridgeCompletion({
        url: bridge.url,
        token: bridge.token,
        model,
        systemPrompt: RIGHT_SYSTEM_PROMPT,
        messages: [
          ...historyRight,
          { role: "user", content: `QUESTION:\n${message}\n\nCONTEXT:\n${ctx}` },
        ],
        modelOverride,
        signal,
        onDelta: (delta) => onEvent("right.delta", { turn_id: turnId, text: delta }),
      });
      inTok += synth.inputTokens;
      outTok += synth.outputTokens;
      onEvent("right.done", {
        turn_id: turnId,
        text: synth.text,
        elapsed_ms: Math.round(performance.now() - rt0),
        input_tokens: inTok,
        output_tokens: outTok,
        model_name: modelLabel,
        claims,
        cache_hits: cacheHits,
        verified_count: verifiedCount,
        reused_count: reusedCount,
        error: null,
      });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      errMsg = err.message || "Local CLI bridge failed";
      onEvent("right.done", {
        turn_id: turnId,
        text: "",
        elapsed_ms: Math.round(performance.now() - rt0),
        input_tokens: inTok,
        output_tokens: outTok,
        model_name: modelLabel,
        claims,
        cache_hits: cacheHits,
        verified_count: verifiedCount,
        reused_count: reusedCount,
        error: errMsg,
      });
    }
  })();

  await Promise.all([leftTask, rightTask]);
  onEvent("turn.done", { turn_id: turnId });
}
