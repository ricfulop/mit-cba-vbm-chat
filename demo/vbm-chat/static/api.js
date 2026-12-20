/**
 * HTTP REST and SSE streaming client for VBM v8 + GigaLean backend.
 */

function buildHeaders(apiKeys = {}, includeJson = false, gigaleanToken = "", extra = {}) {
  const headers = {};
  if (includeJson) {
    headers["Content-Type"] = "application/json";
  }
  if (apiKeys.gemini) {
    headers["X-Gemini-Api-Key"] = apiKeys.gemini;
  }
  if (apiKeys.anthropic) {
    headers["X-Anthropic-Api-Key"] = apiKeys.anthropic;
  }
  if (apiKeys.openai) {
    headers["X-OpenAI-Api-Key"] = apiKeys.openai;
  }
  if (apiKeys.bridgePairId && apiKeys.bridgeToken) {
    headers["X-VBM-Bridge-Pair-Id"] = apiKeys.bridgePairId;
    headers["X-VBM-Bridge-Token"] = apiKeys.bridgeToken;
  }
  if (gigaleanToken && gigaleanToken.trim()) {
    headers.Authorization = `Bearer ${gigaleanToken.trim()}`;
  }
  if (extra.clientId && extra.clientId.trim()) {
    headers["X-Vbm-Client-Id"] = extra.clientId.trim();
  }
  if (extra.teamId && extra.teamId.trim()) {
    headers["X-Vbm-Team-Id"] = extra.teamId.trim();
  }
  if (extra.peerId && extra.peerId.trim()) {
    headers["X-Vbm-Peer-Id"] = extra.peerId.trim();
  }
  return headers;
}

async function readErrorMessage(response) {
  try {
    const text = await response.text();
    if (!text) return `HTTP ${response.status} ${response.statusText}`;
    try {
      const parsed = JSON.parse(text);
      if (typeof parsed.detail === "string") return parsed.detail;
      if (Array.isArray(parsed.detail)) {
        return parsed.detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      }
      if (typeof parsed.error === "string") return parsed.error;
      if (typeof parsed.message === "string") return parsed.message;
    } catch {
      // Not JSON
    }
    const trimmed = text.trim();
    if (/^<!doctype\s+html|^<html[\s>]/i.test(trimmed)) {
      const titleMatch = trimmed.match(/<title[^>]*>([^<]+)<\/title>/i);
      const title = titleMatch ? titleMatch[1].trim() : "";
      return title
        ? `HTTP ${response.status} — ${title}`
        : `HTTP ${response.status} ${response.statusText || "Upstream gateway error"}`;
    }
    return text.slice(0, 300);
  } catch {
    return `HTTP ${response.status} ${response.statusText}`;
  }
}

async function fetchJson(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    throw new Error(await readErrorMessage(res));
  }
  return res.json();
}

export function fetchHealth() {
  return fetchJson("/api/health");
}

export function fetchStats() {
  return fetchJson("/api/stats");
}

export function fetchStarters() {
  return fetchJson("/api/starters");
}

export function fetchPaperResults() {
  return fetchJson("/api/paper-results");
}

export function fetchSandboxScenarios() {
  return fetchJson("/api/sandbox/scenarios");
}

export function fetchAutopilotChallenges() {
  return fetchJson("/api/autopilot/challenges");
}

export async function streamAutopilot(payload, apiKeys, onEvent, signal) {
  const headers = buildHeaders(apiKeys || {}, true);
  headers.Accept = "text/event-stream";

  const response = await fetch("/api/autopilot/stream", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSse(response, onEvent);
}

export async function streamAutopilotContinue(payload, apiKeys, onEvent, signal) {
  const headers = buildHeaders(apiKeys || {}, true);
  headers.Accept = "text/event-stream";

  const response = await fetch("/api/autopilot/continue", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSse(response, onEvent);
}

export async function streamAutopilotExplain(payload, apiKeys, onEvent, signal) {
  const headers = buildHeaders(apiKeys || {}, true);
  headers.Accept = "text/event-stream";

  const response = await fetch("/api/autopilot/explain", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSse(response, onEvent);
}

export function publishSessionToGigaLean(sessionId, payload, gigaleanKey = "", authToken = "") {
  const headers = { "Content-Type": "application/json" };
  if (gigaleanKey && gigaleanKey.trim()) {
    headers["X-GigaLean-Key"] = gigaleanKey.trim();
  }
  if (authToken && authToken.trim()) {
    headers.Authorization = `Bearer ${authToken.trim()}`;
  }
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/publish-gigalean`, {
    method: "POST",
    headers,
    body: JSON.stringify({ session_id: sessionId, ...payload }),
  });
}

export function probeRetiredBlock(sessionId, constName) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/probe-retired`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, const_name: constName }),
  });
}

export function runWhatIfSurgery(sessionId, payload, ctx = {}) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/what-if`, {
    method: "POST",
    headers: buildHeaders({}, true, ctx.token || "", ctx),
    body: JSON.stringify({ session_id: sessionId, ...payload }),
  });
}

export function searchGigaLean({
  q,
  mode = "hybrid",
  domain = "",
  verifiedOnly = false,
  limit = 10,
}) {
  const params = new URLSearchParams();
  params.set("q", q);
  params.set("mode", mode);
  if (domain && domain.trim()) {
    params.set("domain", domain.trim());
  }
  params.set("verified_only", verifiedOnly ? "true" : "false");
  params.set("limit", String(limit));
  return fetchJson(`/api/gigalean/search?${params.toString()}`);
}

export function fetchDag(sessionId) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/dag`);
}

export function verifyClaim(payload, apiKeys = {}, ctx = {}) {
  return fetchJson("/api/claims/verify", {
    method: "POST",
    headers: buildHeaders(apiKeys, true, ctx.token || "", ctx),
    body: JSON.stringify(payload),
  });
}

export function withdrawBlock(sessionId, payload, ctx = {}) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/withdraw`, {
    method: "POST",
    headers: buildHeaders({}, true, ctx.token || "", ctx),
    body: JSON.stringify(payload),
  });
}

export function restoreBlock(sessionId, payload, ctx = {}) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}/restore`, {
    method: "POST",
    headers: buildHeaders({}, true, ctx.token || "", ctx),
    body: JSON.stringify(payload),
  });
}

export function deleteSession(sessionId) {
  return fetchJson(`/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

async function consumeSse(response, onEvent) {
  if (!response.ok) {
    throw new Error(await readErrorMessage(response));
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let currentEvent = "message";
  let dataLines = [];

  const dispatchFrame = () => {
    if (dataLines.length === 0) {
      currentEvent = "message";
      return;
    }
    const raw = dataLines.join("\n");
    const eventName = currentEvent || "message";
    currentEvent = "message";
    dataLines = [];

    let parsed = raw;
    try {
      parsed = JSON.parse(raw);
    } catch {
      // Keep raw string if non-JSON
    }
    onEvent(eventName, parsed);
  };

  const processLines = (text, flush = false) => {
    buffer += text;
    const lines = buffer.split(/\r?\n/);
    if (!flush) {
      buffer = lines.pop() ?? "";
    } else {
      buffer = "";
    }

    for (const line of lines) {
      if (line === "") {
        dispatchFrame();
        continue;
      }
      if (line.startsWith(":")) {
        // SSE comment / keepalive
        continue;
      }
      const colonIdx = line.indexOf(":");
      const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
      let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
      if (value.startsWith(" ")) {
        value = value.slice(1);
      }

      if (field === "event") {
        currentEvent = value.trim() || "message";
      } else if (field === "data") {
        dataLines.push(value);
      }
    }

    if (flush && dataLines.length > 0) {
      dispatchFrame();
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        const tail = decoder.decode();
        processLines(tail, true);
        break;
      }
      const chunk = decoder.decode(value, { stream: true });
      processLines(chunk, false);
    }
  } finally {
    reader.releaseLock();
  }
}

/**
 * Parse and dispatch SSE frames from POST /api/chat/stream.
 */
export async function streamChat(payload, apiKeys, onEvent, signal, ctx = {}) {
  const headers = buildHeaders(apiKeys, true, ctx.token || "", ctx);
  headers.Accept = "text/event-stream";

  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSse(response, onEvent);
}

/**
 * Parse and dispatch SSE frames from POST /api/sandbox/run (zero API key required unless race_llm uses BYOK).
 */
export async function streamSandboxRun(payload, apiKeys, onEvent, signal, ctx = {}) {
  const headers = buildHeaders(apiKeys || {}, true, ctx.token || "", ctx);
  headers.Accept = "text/event-stream";

  const response = await fetch("/api/sandbox/run", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal,
  });
  await consumeSse(response, onEvent);
}

export function createShareSnapshot(payload) {
  return fetchJson("/api/shares", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchShareSnapshot(shareId) {
  return fetchJson(`/api/shares/${encodeURIComponent(shareId)}`);
}

export function gigaleanLogin(handle, loginKey) {
  return fetchJson("/api/gigalean/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ handle, login_key: loginKey }),
  });
}

export function gigaleanMe(token) {
  return fetchJson("/api/gigalean/auth/me", {
    method: "GET",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function gigaleanLogout(token) {
  return fetchJson("/api/gigalean/auth/logout", {
    method: "POST",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function fetchGigaLeanProfile(handle) {
  return fetchJson(`/api/gigalean/profiles/${encodeURIComponent(handle)}`);
}

export function listAutopilotJobs(limit = 30, { owner = "", token = "" } = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(limit));
  if (owner && owner.trim()) {
    params.set("owner", owner.trim());
  }
  return fetchJson(`/api/autopilot/jobs?${params.toString()}`, {
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function createAutopilotJob(payload, apiKeys = {}, token = "") {
  return fetchJson("/api/autopilot/jobs", {
    method: "POST",
    headers: buildHeaders(apiKeys || {}, true, token),
    body: JSON.stringify(payload),
  });
}

export function getAutopilotJob(runId) {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}`);
}

export async function streamAutopilotJobEvents(runId, afterSeq = 0, onEvent, signal) {
  const response = await fetch(
    `/api/autopilot/jobs/${encodeURIComponent(runId)}/events?after_seq=${encodeURIComponent(afterSeq)}`,
    {
      method: "GET",
      headers: { Accept: "text/event-stream" },
      signal,
    }
  );
  await consumeSse(response, onEvent);
}

export function pauseAutopilotJob(runId, token = "") {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/pause`, {
    method: "POST",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function resumeAutopilotJob(runId, payload = {}, apiKeys = {}, token = "") {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/resume`, {
    method: "POST",
    headers: buildHeaders(apiKeys || {}, true, token),
    body: JSON.stringify(payload),
  });
}

export function steerAutopilotJob(runId, payload, token = "") {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/steer`, {
    method: "POST",
    headers: buildHeaders({}, true, token),
    body: JSON.stringify(payload),
  });
}

export function stopAutopilotJob(runId, token = "") {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/stop`, {
    method: "POST",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function listJobPromotions(runId) {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/promotions`);
}

export function promoteJob(runId, apiKeys = {}, token = "") {
  return fetchJson(`/api/autopilot/jobs/${encodeURIComponent(runId)}/promote`, {
    method: "POST",
    headers: buildHeaders(apiKeys || {}, false, token),
  });
}

export function screenT4Conjecture(payload) {
  return fetchJson("/api/t4/screen", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

function workspaceHeaders(auth = {}, includeJson = false) {
  const headers = {};
  if (includeJson) headers["Content-Type"] = "application/json";
  if (auth.token && auth.token.trim()) {
    headers.Authorization = `Bearer ${auth.token.trim()}`;
  }
  if (auth.clientId && auth.clientId.trim()) {
    headers["X-Vbm-Client-Id"] = auth.clientId.trim();
  }
  if (auth.teamId && auth.teamId.trim()) {
    headers["X-Vbm-Team-Id"] = auth.teamId.trim();
  }
  if (auth.peerId && auth.peerId.trim()) {
    headers["X-Vbm-Peer-Id"] = auth.peerId.trim();
  }
  return headers;
}

export function listProjects(auth = {}) {
  return fetchJson("/api/projects", { headers: workspaceHeaders(auth) });
}

export function createProject(payload, auth = {}) {
  return fetchJson("/api/projects", {
    method: "POST",
    headers: workspaceHeaders(auth, true),
    body: JSON.stringify(payload),
  });
}

export function updateProject(projectId, payload, auth = {}) {
  return fetchJson(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "PATCH",
    headers: workspaceHeaders(auth, true),
    body: JSON.stringify(payload),
  });
}

export function deleteProject(projectId, deleteChats = false, auth = {}) {
  const qs = deleteChats ? "?delete_chats=true" : "";
  return fetchJson(`/api/projects/${encodeURIComponent(projectId)}${qs}`, {
    method: "DELETE",
    headers: workspaceHeaders(auth),
  });
}

export function listChats(params = {}, auth = {}) {
  const qs = new URLSearchParams();
  if (params.project_id) qs.set("project_id", params.project_id);
  if (params.unassigned) qs.set("unassigned", "true");
  if (params.q && params.q.trim()) qs.set("q", params.q.trim());
  if (params.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson(`/api/chats${suffix}`, { headers: workspaceHeaders(auth) });
}

export function getChat(chatId, auth = {}) {
  return fetchJson(`/api/chats/${encodeURIComponent(chatId)}`, {
    headers: workspaceHeaders(auth),
  });
}

export function upsertChat(chatId, payload, auth = {}) {
  return fetchJson(`/api/chats/${encodeURIComponent(chatId)}`, {
    method: "PUT",
    headers: workspaceHeaders(auth, true),
    body: JSON.stringify(payload),
  });
}

export function updateChatMeta(chatId, payload, auth = {}) {
  return fetchJson(`/api/chats/${encodeURIComponent(chatId)}`, {
    method: "PATCH",
    headers: workspaceHeaders(auth, true),
    body: JSON.stringify(payload),
  });
}

export function deleteChat(chatId, auth = {}) {
  return fetchJson(`/api/chats/${encodeURIComponent(chatId)}`, {
    method: "DELETE",
    headers: workspaceHeaders(auth),
  });
}

export function fetchGuestSummary(clientId) {
  return fetchJson("/api/workspace/guest-summary", {
    headers: clientId ? { "X-Vbm-Client-Id": clientId } : {},
  });
}

export function claimGuestWorkspace(auth = {}) {
  return fetchJson("/api/workspace/claim-guest", {
    method: "POST",
    headers: workspaceHeaders(auth),
  });
}

// ------------------------------------------------------------------ Teams API
export function listTeams(token) {
  return fetchJson("/api/teams", {
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function createTeam(payload, token) {
  return fetchJson("/api/teams", {
    method: "POST",
    headers: buildHeaders({}, true, token),
    body: JSON.stringify(payload),
  });
}

export function getTeamDetail(teamId, token) {
  return fetchJson(`/api/teams/${encodeURIComponent(teamId)}`, {
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function updateTeam(teamId, payload, token) {
  return fetchJson(`/api/teams/${encodeURIComponent(teamId)}`, {
    method: "PATCH",
    headers: buildHeaders({}, true, token),
    body: JSON.stringify(payload),
  });
}

export function deleteTeam(teamId, token) {
  return fetchJson(`/api/teams/${encodeURIComponent(teamId)}`, {
    method: "DELETE",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}

export function addTeamMember(teamId, payload, token) {
  return fetchJson(`/api/teams/${encodeURIComponent(teamId)}/members`, {
    method: "POST",
    headers: buildHeaders({}, true, token),
    body: JSON.stringify(payload),
  });
}

export function updateTeamMemberRole(teamId, handle, role, token) {
  return fetchJson(
    `/api/teams/${encodeURIComponent(teamId)}/members/${encodeURIComponent(handle)}`,
    {
      method: "PATCH",
      headers: buildHeaders({}, true, token),
      body: JSON.stringify({ role }),
    }
  );
}

export function removeTeamMember(teamId, handle, token) {
  return fetchJson(
    `/api/teams/${encodeURIComponent(teamId)}/members/${encodeURIComponent(handle)}`,
    {
      method: "DELETE",
      headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
    }
  );
}

export function createTeamInvite(teamId, payload, token) {
  return fetchJson(`/api/teams/${encodeURIComponent(teamId)}/invites`, {
    method: "POST",
    headers: buildHeaders({}, true, token),
    body: JSON.stringify(payload),
  });
}

export function revokeTeamInvite(teamId, inviteToken, token) {
  return fetchJson(
    `/api/teams/${encodeURIComponent(teamId)}/invites/${encodeURIComponent(inviteToken)}`,
    {
      method: "DELETE",
      headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
    }
  );
}

export function previewTeamInvite(inviteToken) {
  return fetchJson(`/api/teams/invites/${encodeURIComponent(inviteToken)}`);
}

export function acceptTeamInvite(inviteToken, token) {
  return fetchJson(`/api/teams/invites/${encodeURIComponent(inviteToken)}/accept`, {
    method: "POST",
    headers: token && token.trim() ? { Authorization: `Bearer ${token.trim()}` } : {},
  });
}
