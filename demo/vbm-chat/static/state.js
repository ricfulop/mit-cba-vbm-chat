/**
 * Application state, sessionStorage key management, and history helpers.
 */

const STORAGE_KEYS = {
  SESSION_ID: "vbm_chat_session_id",
  THEME: "vbm_chat_theme",
  GEMINI_KEY: "vbm_chat_gemini_key",
  ANTHROPIC_KEY: "vbm_chat_anthropic_key",
  OPENAI_KEY: "vbm_chat_openai_key",
  NEON_OVERRIDE: "vbm_chat_neon_override",
  FABLE_OVERRIDE: "vbm_chat_fable_override",
  ASTRA_OVERRIDE: "vbm_chat_astra_override",
  GLOBAL_CACHE: "vbm_chat_global_cache",
  GLOBAL_CACHE_EXPLICIT: "vbm_chat_global_cache_explicit",
  BRIDGE_URL: "vbm_chat_bridge_url",
  BRIDGE_TOKEN: "vbm_chat_bridge_token",
  BRIDGE_ENABLED: "vbm_chat_bridge_enabled",
  GIGALEAN_TOKEN: "vbm_chat_gigalean_token",
  GIGALEAN_PROFILE: "vbm_chat_gigalean_profile",
  CLIENT_ID: "vbm_chat_client_id",
  SIDEBAR_OPEN: "vbm_chat_sidebar_open",
  ACTIVE_CHAT_ID: "vbm_chat_active_chat_id",
  ACTIVE_PROJECT_ID: "vbm_chat_active_project_id",
  ACTIVE_TEAM_ID: "vbm_chat_active_team_id",
  TURNS_PREFIX: "vbm_chat_turns_",
};

const SESSION_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;
const MAX_PERSISTED_TURNS = 20;

export const MODEL_LABELS = {
  neon: "Neon",
  fable: "Fable 5.2",
  astra: "Astra 6.3",
};

export const MODE_HINTS = {
  fast: "GigaLean live corpus & VBM cache, no fresh kernel wait",
  scan: "Fast + GigaLean static sorry/axiom scanner (T3)",
  verify: "Full Lean 4 + Mathlib 4 kernel check & .olean admission (T0)",
};

export function getModeHint(mode, declLabel = "") {
  if (mode === "fast" && declLabel) {
    return `GigaLean ${declLabel} & VBM cache, no fresh kernel wait`;
  }
  return MODE_HINTS[mode] || MODE_HINTS.fast;
}

export function generateSessionId() {
  const bytes = new Uint8Array(8);
  if (globalThis.crypto && typeof globalThis.crypto.getRandomValues === "function") {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `sess_${hex}`;
}

function readSessionStorage(key, fallback = "") {
  try {
    const val = sessionStorage.getItem(key);
    return val === null ? fallback : val;
  } catch {
    return fallback;
  }
}

function writeSessionStorage(key, value) {
  try {
    if (!value) {
      sessionStorage.removeItem(key);
    } else {
      sessionStorage.setItem(key, value);
    }
  } catch {
    // Ignore storage quota / private mode failures
  }
}

function loadOrCreateSessionId() {
  const existing = readSessionStorage(STORAGE_KEYS.SESSION_ID, "");
  if (SESSION_ID_RE.test(existing)) {
    return existing;
  }
  const fresh = generateSessionId();
  writeSessionStorage(STORAGE_KEYS.SESSION_ID, fresh);
  return fresh;
}

export function loadTheme() {
  try {
    const saved = localStorage.getItem(STORAGE_KEYS.THEME);
    if (saved === "light" || saved === "dark") {
      return saved;
    }
  } catch {
    // Ignore localStorage failure
  }
  return "light";
}

export function saveTheme(theme) {
  try {
    localStorage.setItem(STORAGE_KEYS.THEME, theme);
  } catch {
    // Ignore localStorage failure
  }
}

export function loadApiKeys() {
  return {
    gemini: readSessionStorage(STORAGE_KEYS.GEMINI_KEY, "").trim(),
    anthropic: readSessionStorage(STORAGE_KEYS.ANTHROPIC_KEY, "").trim(),
    openai: readSessionStorage(STORAGE_KEYS.OPENAI_KEY, "").trim(),
  };
}

export function saveApiKeys({ gemini, anthropic, openai }) {
  writeSessionStorage(STORAGE_KEYS.GEMINI_KEY, (gemini || "").trim());
  writeSessionStorage(STORAGE_KEYS.ANTHROPIC_KEY, (anthropic || "").trim());
  writeSessionStorage(STORAGE_KEYS.OPENAI_KEY, (openai || "").trim());
}

export function loadLocalBridge() {
  return {
    url: readSessionStorage(STORAGE_KEYS.BRIDGE_URL, "http://127.0.0.1:8787").trim() || "http://127.0.0.1:8787",
    token: readSessionStorage(STORAGE_KEYS.BRIDGE_TOKEN, "").trim(),
    enabled: readSessionStorage(STORAGE_KEYS.BRIDGE_ENABLED, "0") === "1",
  };
}

export function saveLocalBridge({ url, token, enabled }) {
  writeSessionStorage(STORAGE_KEYS.BRIDGE_URL, (url || "http://127.0.0.1:8787").trim());
  writeSessionStorage(STORAGE_KEYS.BRIDGE_TOKEN, (token || "").trim());
  writeSessionStorage(STORAGE_KEYS.BRIDGE_ENABLED, enabled ? "1" : "0");
}

export function clearLocalBridgeToken() {
  writeSessionStorage(STORAGE_KEYS.BRIDGE_TOKEN, "");
  writeSessionStorage(STORAGE_KEYS.BRIDGE_ENABLED, "0");
}

export function loadGigaLeanSession() {
  try {
    const token = (localStorage.getItem(STORAGE_KEYS.GIGALEAN_TOKEN) || "").trim();
    const rawProfile = localStorage.getItem(STORAGE_KEYS.GIGALEAN_PROFILE) || "";
    const profile = rawProfile ? JSON.parse(rawProfile) : null;
    if (!token) return { token: "", profile: null };
    return { token, profile: profile && profile.handle ? profile : null };
  } catch {
    return { token: "", profile: null };
  }
}

export function saveGigaLeanSession({ token, profile }) {
  try {
    const tok = (token || "").trim();
    if (!tok) {
      localStorage.removeItem(STORAGE_KEYS.GIGALEAN_TOKEN);
      localStorage.removeItem(STORAGE_KEYS.GIGALEAN_PROFILE);
      return;
    }
    localStorage.setItem(STORAGE_KEYS.GIGALEAN_TOKEN, tok);
    if (profile && profile.handle) {
      localStorage.setItem(STORAGE_KEYS.GIGALEAN_PROFILE, JSON.stringify(profile));
    } else {
      localStorage.removeItem(STORAGE_KEYS.GIGALEAN_PROFILE);
    }
  } catch {
    // Ignore localStorage quota / private mode errors
  }
}

export function clearGigaLeanSession() {
  try {
    localStorage.removeItem(STORAGE_KEYS.GIGALEAN_TOKEN);
    localStorage.removeItem(STORAGE_KEYS.GIGALEAN_PROFILE);
  } catch {
    // Ignore
  }
}

export function loadOrCreateClientId() {
  try {
    const existing = (localStorage.getItem(STORAGE_KEYS.CLIENT_ID) || "").trim();
    if (SESSION_ID_RE.test(existing)) return existing;
    const bytes = new Uint8Array(8);
    if (globalThis.crypto && typeof globalThis.crypto.getRandomValues === "function") {
      globalThis.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < bytes.length; i += 1) {
        bytes[i] = Math.floor(Math.random() * 256);
      }
    }
    const fresh = `cli_${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
    localStorage.setItem(STORAGE_KEYS.CLIENT_ID, fresh);
    return fresh;
  } catch {
    return generateSessionId().replace(/^sess_/, "cli_");
  }
}

export function generateChatId() {
  const bytes = new Uint8Array(6);
  if (globalThis.crypto && typeof globalThis.crypto.getRandomValues === "function") {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  return `chat_${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export function loadSidebarPref() {
  try {
    const saved = localStorage.getItem(STORAGE_KEYS.SIDEBAR_OPEN);
    if (saved === "1") return true;
    if (saved === "0") return false;
  } catch {
    // Ignore
  }
  return typeof window !== "undefined" ? window.innerWidth >= 1024 : true;
}

export function saveSidebarPref(open) {
  try {
    localStorage.setItem(STORAGE_KEYS.SIDEBAR_OPEN, open ? "1" : "0");
  } catch {
    // Ignore
  }
}

export function loadActiveTeamId() {
  try {
    return (localStorage.getItem(STORAGE_KEYS.ACTIVE_TEAM_ID) || "").trim();
  } catch {
    return "";
  }
}

export function saveActiveTeamId(teamId) {
  try {
    const clean = (teamId || "").trim();
    if (!clean) localStorage.removeItem(STORAGE_KEYS.ACTIVE_TEAM_ID);
    else localStorage.setItem(STORAGE_KEYS.ACTIVE_TEAM_ID, clean);
  } catch {
    // Ignore
  }
}

export function loadModelOverrides() {
  return {
    neon: readSessionStorage(STORAGE_KEYS.NEON_OVERRIDE, "").trim(),
    fable: readSessionStorage(STORAGE_KEYS.FABLE_OVERRIDE, "").trim(),
    astra: readSessionStorage(STORAGE_KEYS.ASTRA_OVERRIDE, "").trim(),
  };
}

export function saveModelOverrides({ neon, fable, astra }) {
  writeSessionStorage(STORAGE_KEYS.NEON_OVERRIDE, (neon || "").trim());
  writeSessionStorage(STORAGE_KEYS.FABLE_OVERRIDE, (fable || "").trim());
  writeSessionStorage(STORAGE_KEYS.ASTRA_OVERRIDE, (astra || "").trim());
}

export function hasExplicitGlobalCachePref() {
  return readSessionStorage(STORAGE_KEYS.GLOBAL_CACHE_EXPLICIT, "") === "1";
}

export function loadGlobalCachePref() {
  const raw = readSessionStorage(STORAGE_KEYS.GLOBAL_CACHE, "1");
  return raw !== "0";
}

export function saveGlobalCachePref(enabled, explicit = true) {
  writeSessionStorage(STORAGE_KEYS.GLOBAL_CACHE, enabled ? "1" : "0");
  if (explicit) {
    writeSessionStorage(STORAGE_KEYS.GLOBAL_CACHE_EXPLICIT, "1");
  }
}

export function saveSessionTurns(sessionId, turns, totals) {
  if (!SESSION_ID_RE.test(sessionId)) return;
  try {
    const trimmed = (turns || []).slice(-MAX_PERSISTED_TURNS);
    sessionStorage.setItem(
      STORAGE_KEYS.TURNS_PREFIX + sessionId,
      JSON.stringify({ turns: trimmed, totals })
    );
  } catch {
    // Ignore storage quota failures
  }
}

export function loadSessionTurns(sessionId) {
  if (!SESSION_ID_RE.test(sessionId)) return null;
  try {
    const raw = sessionStorage.getItem(STORAGE_KEYS.TURNS_PREFIX + sessionId);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || !Array.isArray(parsed.turns)) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function clearSessionTurns(sessionId) {
  if (!SESSION_ID_RE.test(sessionId)) return;
  writeSessionStorage(STORAGE_KEYS.TURNS_PREFIX + sessionId, "");
}

export function createInitialDag(sessionId) {
  return {
    session_id: sessionId,
    scope_sha256: "",
    active_count: 0,
    withdrawn_count: 0,
    cache_hits: 0,
    receipt_verified_count: 0,
    nodes: [],
    edges: [],
  };
}

export const state = {
  sessionId: loadOrCreateSessionId(),
  theme: loadTheme(),
  model: "neon",
  verifyMode: "fast",
  verifiedOnly: false,
  useGlobalCache: loadGlobalCachePref(),
  apiKeys: loadApiKeys(),
  modelOverrides: loadModelOverrides(),
  localBridge: {
    ...loadLocalBridge(),
    connected: false,
    models: {},
    error: "",
  },
  gigaleanSession: loadGigaLeanSession(),
  clientId: loadOrCreateClientId(),
  sidebarOpen: loadSidebarPref(),
  activeTeamId: loadActiveTeamId(),
  activeTeamRole: "owner",
  teams: [],
  activeChatId: "",
  activeProjectId: null,
  projects: [],
  chats: [],
  chatSearch: "",
  guestImportCounts: { projects: 0, chats: 0 },
  collab: {
    connected: false,
    peerId: "",
    selfPeer: null,
    peers: [],
    drafts: {},
    followingPeerId: null,
    instructionsRev: 0,
    instructionsCarets: [],
  },
  health: null,
  stats: null,
  starters: [],
  sandboxScenarios: [],
  autopilotChallenges: [],
  activeSandboxCategory: "all",
  paperResults: null,
  activePaperTab: "overview",
  turns: [],
  dag: null,
  dagSessionId: null,
  dagSessionLabel: "",
  selectedDagNodeId: null,
  streaming: false,
  abortController: null,
  activeMobilePane: "left",
  totals: {
    leftMs: 0,
    leftOutTokens: 0,
    rightMs: 0,
    rightOutTokens: 0,
    reusedCount: 0,
  },
};

state.dag = createInitialDag(state.sessionId);

export function rotateSessionId() {
  clearSessionTurns(state.sessionId);
  const fresh = generateSessionId();
  state.sessionId = fresh;
  writeSessionStorage(STORAGE_KEYS.SESSION_ID, fresh);
  state.turns = [];
  state.dagSessionId = null;
  state.dagSessionLabel = "";
  state.dag = createInitialDag(fresh);
  state.selectedDagNodeId = null;
  state.totals = {
    leftMs: 0,
    leftOutTokens: 0,
    rightMs: 0,
    rightOutTokens: 0,
    reusedCount: 0,
  };
  return fresh;
}

export function getActiveDagSessionId() {
  return state.dagSessionId || state.sessionId;
}

export function adoptSessionId(newSessionId) {
  if (!SESSION_ID_RE.test(newSessionId)) {
    throw new Error("Invalid session id");
  }
  clearSessionTurns(state.sessionId);
  state.sessionId = newSessionId;
  writeSessionStorage(STORAGE_KEYS.SESSION_ID, newSessionId);
  state.turns = [];
  state.dagSessionId = null;
  state.dagSessionLabel = "";
  state.dag = createInitialDag(newSessionId);
  state.selectedDagNodeId = null;
  state.totals = {
    leftMs: 0,
    leftOutTokens: 0,
    rightMs: 0,
    rightOutTokens: 0,
    reusedCount: 0,
  };
  return newSessionId;
}

export function createTurn({
  turnId,
  question,
  model,
  verifyMode,
  followUp = "",
  sandboxId = "",
  defaultWithdrawConst = "",
  author = null,
}) {
  return {
    turnId,
    question,
    model,
    modelName: MODEL_LABELS[model] || model,
    verifyMode,
    followUp,
    sandboxId,
    defaultWithdrawConst,
    author,
    left: {
      text: "",
      done: false,
      elapsedMs: null,
      inputTokens: 0,
      outputTokens: 0,
      modelName: MODEL_LABELS[model] || model,
      error: null,
    },
    right: {
      text: "",
      done: false,
      elapsedMs: null,
      inputTokens: 0,
      outputTokens: 0,
      modelName: MODEL_LABELS[model] || model,
      steps: [],
      gigalean: null,
      claims: [],
      cacheHits: 0,
      verifiedCount: 0,
      reusedCount: 0,
      error: null,
    },
  };
}

export function buildHistory(side) {
  const history = [];
  for (const turn of state.turns) {
    const bucket = side === "left" ? turn.left : turn.right;
    if (!turn.question) continue;
    if (!bucket.done || !bucket.text.trim()) continue;
    history.push({ role: "user", content: turn.question.slice(0, 24000) });
    history.push({ role: "assistant", content: bucket.text.slice(0, 24000) });
  }
  return history.slice(-24);
}

export function getActiveModelOverride(modelId = state.model) {
  const val = state.modelOverrides[modelId];
  return val ? val : null;
}

export function getModelServerStatus(health, modelId) {
  if (!health) return { api: false, cli: false, model: "", ready: false };
  if (health.models && health.models[modelId]) {
    const m = health.models[modelId];
    return {
      api: Boolean(m.api_configured),
      cli: Boolean(m.cli_available),
      model: m.model || "",
      ready: Boolean(m.ready),
    };
  }
  if (health.models_configured && health.models_configured[modelId]) {
    const m = health.models_configured[modelId];
    return {
      api: Boolean(m.api),
      cli: Boolean(m.cli),
      model: m.model || "",
      ready: Boolean(m.api || m.cli),
    };
  }
  return { api: false, cli: false, model: "", ready: false };
}
