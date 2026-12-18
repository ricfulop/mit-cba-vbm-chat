/**
 * Main UI controller for VBM v8 x GigaLean split-screen math & physics chat.
 */

import {
  deleteSession,
  fetchDag,
  fetchHealth,
  fetchStarters,
  fetchStats,
  searchGigaLean,
  streamChat,
  verifyClaim,
  withdrawBlock,
} from "./api.js";
import { renderDagInspector, renderDagSvg } from "./dag.js";
import {
  escapeHtml,
  formatCompactNumber,
  formatMs,
  formatNumber,
  renderRichContent,
  safeUrl,
  tierBadgeClass,
  trustMeta,
} from "./render.js";
import {
  MODE_HINTS,
  MODEL_LABELS,
  buildHistory,
  createTurn,
  getActiveModelOverride,
  getModelServerStatus,
  rotateSessionId,
  saveApiKeys,
  saveGlobalCachePref,
  saveModelOverrides,
  saveTheme,
  state,
} from "./state.js";

const $ = (id) => document.getElementById(id);

const dom = {
  corpusPill: $("corpus-pill"),
  corpusDot: $("corpus-dot"),
  corpusPillText: $("corpus-pill-text"),
  leanPill: $("lean-pill"),
  leanDot: $("lean-dot"),
  leanPillText: $("lean-pill-text"),
  dagToggleBtn: $("dag-toggle-btn"),
  dagCountBadge: $("dag-count-badge"),
  newChatBtn: $("new-chat-btn"),
  themeToggleBtn: $("theme-toggle-btn"),
  themeIconSun: $("theme-icon-sun"),
  themeIconMoon: $("theme-icon-moon"),
  settingsBtn: $("settings-btn"),

  composerForm: $("composer-form"),
  queryInput: $("query-input"),
  sendBtn: $("send-btn"),
  stopBtn: $("stop-btn"),
  modeHint: $("mode-hint"),
  verifiedOnlyCheckbox: $("verified-only-checkbox"),
  explorerToggleBtn: $("explorer-toggle-btn"),
  modelDotNeon: $("model-dot-neon"),
  modelDotAstra: $("model-dot-astra"),

  emptyState: $("empty-state"),
  startersGrid: $("starters-grid"),
  mobilePaneTabs: $("mobile-pane-tabs"),
  splitWorkspace: $("split-workspace"),
  paneLeft: $("pane-left"),
  paneRight: $("pane-right"),
  leftPaneModel: $("left-pane-model"),
  leftPaneMetrics: $("left-pane-metrics"),
  leftTurns: $("left-turns"),
  rightSessionBadge: $("right-session-badge"),
  rightPaneMetrics: $("right-pane-metrics"),
  rightTurns: $("right-turns"),

  backdrop: $("drawer-backdrop"),
  dagDrawer: $("dag-drawer"),
  dagRefreshBtn: $("dag-refresh-btn"),
  dagCloseBtn: $("dag-close-btn"),
  dagSvgWrap: $("dag-svg-wrap"),
  dagInspector: $("dag-inspector"),
  dagScopeHash: $("dag-scope-hash"),
  dagFooterCounts: $("dag-footer-counts"),
  directVerifyForm: $("direct-verify-form"),
  directTitle: $("direct-title"),
  directConst: $("direct-const"),
  directCode: $("direct-code"),
  directVerifySubmit: $("direct-verify-submit"),
  directVerifyStatus: $("direct-verify-status"),

  explorerDrawer: $("explorer-drawer"),
  explorerCloseBtn: $("explorer-close-btn"),
  explorerForm: $("explorer-form"),
  explorerQuery: $("explorer-query"),
  explorerMode: $("explorer-mode"),
  explorerDomain: $("explorer-domain"),
  explorerVerifiedOnly: $("explorer-verified-only"),
  explorerSubmit: $("explorer-submit"),
  explorerMeta: $("explorer-meta"),
  explorerResults: $("explorer-results"),

  settingsModal: $("settings-modal"),
  settingsCloseBtn: $("settings-close-btn"),
  settingsForm: $("settings-form"),
  settingGeminiKey: $("setting-gemini-key"),
  settingOpenaiKey: $("setting-openai-key"),
  settingNeonOverride: $("setting-neon-override"),
  settingAstraOverride: $("setting-astra-override"),
  settingGlobalCache: $("setting-global-cache"),
  settingsClearKeysBtn: $("settings-clear-keys-btn"),
  serverNeonStatus: $("server-neon-status"),
  serverAstraStatus: $("server-astra-status"),
  healthLeanCommit: $("health-lean-commit"),
  healthBaseMods: $("health-base-mods"),
  healthBaseConsts: $("health-base-consts"),
  healthGlSnapshot: $("health-gl-snapshot"),
  healthSessionId: $("health-session-id"),

  toastContainer: $("toast-container"),
};

// Track per-turn DOM elements and rAF render schedulers
const turnEls = new Map();
const pendingRenderFrames = new Map();
const expandedClaims = new Set();

function showToast(message, variant = "success") {
  const el = document.createElement("div");
  el.className = `toast toast--${variant}`;
  el.textContent = message;
  dom.toastContainer.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4200);
}

/* ---------- Theme ---------- */

function applyTheme(theme) {
  state.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  saveTheme(theme);
  const isLight = theme === "light";
  dom.themeIconSun.classList.toggle("hidden", !isLight);
  dom.themeIconMoon.classList.toggle("hidden", isLight);
}

/* ---------- Drawers & Modal ---------- */

function closeAllOverlays() {
  dom.dagDrawer.classList.add("hidden");
  dom.explorerDrawer.classList.add("hidden");
  dom.settingsModal.classList.add("hidden");
  dom.backdrop.classList.add("hidden");
}

function openDagDrawer() {
  closeAllOverlays();
  dom.backdrop.classList.remove("hidden");
  dom.dagDrawer.classList.remove("hidden");
  renderDagView();
  refreshDag();
}

function openExplorerDrawer(initialQuery = "") {
  closeAllOverlays();
  dom.backdrop.classList.remove("hidden");
  dom.explorerDrawer.classList.remove("hidden");
  if (initialQuery) {
    dom.explorerQuery.value = initialQuery;
  }
  dom.explorerQuery.focus();
}

function openSettingsModal() {
  closeAllOverlays();
  dom.settingGeminiKey.value = state.apiKeys.gemini;
  dom.settingOpenaiKey.value = state.apiKeys.openai;
  dom.settingNeonOverride.value = state.modelOverrides.neon;
  dom.settingAstraOverride.value = state.modelOverrides.astra;
  dom.settingGlobalCache.checked = state.useGlobalCache;
  renderHealthSnapshotInSettings();
  dom.backdrop.classList.remove("hidden");
  dom.settingsModal.classList.remove("hidden");
}

/* ---------- Header, Controls & Metrics ---------- */

function updateModelDots() {
  const neonSrv = getModelServerStatus(state.health, "neon");
  const astraSrv = getModelServerStatus(state.health, "astra");
  const neonReady = neonSrv.ready || Boolean(state.apiKeys.gemini);
  const astraReady = astraSrv.ready || Boolean(state.apiKeys.openai);

  dom.modelDotNeon.classList.toggle("is-ready", neonReady);
  dom.modelDotAstra.classList.toggle("is-ready", astraReady);
}

function renderHealthPills() {
  const h = state.health;
  updateModelDots();

  if (!h) {
    dom.leanDot.className = "status-dot status-dot--muted";
    dom.leanPillText.textContent = "Kernel status unavailable";
    return;
  }

  if (h.lean_ready) {
    dom.leanDot.className = "status-dot status-dot--emerald";
    const label = h.mathlib_loaded ? "Lean 4.36 + Mathlib 4" : "Lean 4.36 Core";
    dom.leanPillText.textContent = label;
    const mods = (h.base_mods || []).join(", ") || "Init";
    const consts = h.base_const_count ? ` · ${formatNumber(h.base_const_count)} consts` : "";
    dom.leanPill.title = `Warm verifier ready (${mods}${consts}, commit ${(h.lean_commit || "").slice(0, 10)})`;
  } else {
    dom.leanDot.className = "status-dot status-dot--amber";
    dom.leanPillText.textContent = "Kernel offline";
    dom.leanPill.title = h.daemon_error || "Lean verifier daemon is not running";
  }

  renderHealthSnapshotInSettings();
}

function renderHealthSnapshotInSettings() {
  const h = state.health;
  dom.healthSessionId.textContent = state.sessionId;
  if (!h) return;

  const neonSrv = getModelServerStatus(h, "neon");
  const astraSrv = getModelServerStatus(h, "astra");

  const describeSrv = (srv, hasByok) => {
    const parts = [];
    if (srv.api) parts.push("server key active");
    if (srv.cli) parts.push("local CLI active");
    if (hasByok) parts.push("BYOK set");
    if (parts.length === 0) return { text: "No key configured", ready: false };
    return { text: parts.join(" · "), ready: true };
  };

  const nDesc = describeSrv(neonSrv, Boolean(state.apiKeys.gemini));
  dom.serverNeonStatus.textContent = nDesc.text;
  dom.serverNeonStatus.classList.toggle("mini-status--ready", nDesc.ready);

  const aDesc = describeSrv(astraSrv, Boolean(state.apiKeys.openai));
  dom.serverAstraStatus.textContent = aDesc.text;
  dom.serverAstraStatus.classList.toggle("mini-status--ready", aDesc.ready);

  dom.healthLeanCommit.textContent = h.lean_commit || "—";
  dom.healthBaseMods.textContent = (h.base_mods || []).join(", ") || "—";
  dom.healthBaseConsts.textContent = h.base_const_count ? formatNumber(h.base_const_count) : "—";
  dom.healthGlSnapshot.textContent = h.gigalean_snapshot_id || (state.stats?.snapshot_id ?? "—");
}

function renderStatsPill() {
  const s = state.stats;
  if (!s || !s.decl_count) {
    dom.corpusDot.className = "status-dot status-dot--amber";
    dom.corpusPillText.textContent = state.health?.gigalean_offline
      ? "GigaLean offline mode"
      : "GigaLean stats unavailable";
    return;
  }

  dom.corpusDot.className = s.stale ? "status-dot status-dot--amber" : "status-dot status-dot--sky";
  dom.corpusPillText.textContent = `${formatCompactNumber(s.decl_count)} decls · ${formatCompactNumber(s.formal_files)} files · ${formatNumber(s.repo_count)} repos`;

  const tipParts = [
    `Snapshot: ${s.snapshot_id || "live"}`,
    `Declarations: ${formatNumber(s.decl_count)}`,
    `Formal files: ${formatNumber(s.formal_files)}`,
    `Repositories: ${formatNumber(s.repo_count)}`,
  ];
  if (s.formalized_papers) {
    tipParts.push(`Papers: ${formatNumber(s.formalized_papers)}`);
  }
  if (s.trust_level_counts && Object.keys(s.trust_level_counts).length > 0) {
    const summary = Object.entries(s.trust_level_counts)
      .map(([k, v]) => `${k}: ${formatNumber(v?.repos ?? v?.count ?? 0)}`)
      .join(", ");
    tipParts.push(`Trust tiers: ${summary}`);
  }
  dom.corpusPill.title = tipParts.join("\n");
}

function updatePaneHeaders() {
  const modelLabel = MODEL_LABELS[state.model] || state.model;
  dom.leftPaneModel.textContent = modelLabel;

  const leftParts = [];
  if (state.totals.leftMs > 0) leftParts.push(formatMs(state.totals.leftMs));
  if (state.totals.leftOutTokens > 0) leftParts.push(`${formatNumber(state.totals.leftOutTokens)} tok`);
  dom.leftPaneMetrics.textContent = leftParts.length ? leftParts.join(" · ") : "Ready";

  const activeBlocks = state.dag?.active_count || 0;
  const cacheHits = state.dag?.cache_hits || 0;
  const reused = state.totals.reusedCount || 0;
  dom.rightSessionBadge.textContent = `${activeBlocks} blocks · ${cacheHits} cache · ${reused} reused`;
  dom.dagCountBadge.textContent = String(activeBlocks);

  const rightParts = [];
  if (state.totals.rightMs > 0) rightParts.push(formatMs(state.totals.rightMs));
  if (state.totals.rightOutTokens > 0) rightParts.push(`${formatNumber(state.totals.rightOutTokens)} tok`);
  dom.rightPaneMetrics.textContent = rightParts.length ? rightParts.join(" · ") : "Ready";
}

function setModel(modelId) {
  state.model = modelId;
  document.querySelectorAll("[data-model]").forEach((btn) => {
    const active = btn.dataset.model === modelId;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
  updatePaneHeaders();
}

function setVerifyMode(mode) {
  state.verifyMode = mode;
  document.querySelectorAll("[data-mode]").forEach((btn) => {
    const active = btn.dataset.mode === mode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
  dom.modeHint.textContent = MODE_HINTS[mode] || "";
}

function setMobilePane(pane) {
  state.activeMobilePane = pane;
  document.querySelectorAll(".mobile-tab").forEach((btn) => {
    const active = btn.dataset.pane === pane;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  dom.paneLeft.classList.toggle("is-mobile-active", pane === "left");
  dom.paneRight.classList.toggle("is-mobile-active", pane === "right");
}

function setStreamingUI(streaming) {
  state.streaming = streaming;
  dom.sendBtn.classList.toggle("hidden", streaming);
  dom.stopBtn.classList.toggle("hidden", !streaming);
  dom.sendBtn.disabled = streaming;
}

function autoResizeTextarea() {
  const el = dom.queryInput;
  el.style.height = "auto";
  el.style.height = `${Math.min(160, Math.max(26, el.scrollHeight))}px`;
}

/* ---------- Starters ---------- */

function renderStarters() {
  const starters = state.starters || [];
  if (starters.length === 0) {
    dom.startersGrid.innerHTML =
      '<div class="starter-skeleton">Ask any math or physics question above to compare Standard LLM vs. VBM v8 + GigaLean.</div>';
    return;
  }

  dom.startersGrid.innerHTML = "";
  for (const starter of starters) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "starter-card";

    const modeBadgeClass =
      starter.recommended_mode === "verify"
        ? "badge--emerald"
        : starter.recommended_mode === "scan"
        ? "badge--amber"
        : "badge--sky";

    const mathlibBadge = starter.needs_mathlib
      ? '<span class="badge badge--neutral">Mathlib</span>'
      : "";

    card.innerHTML = `
      <div class="starter-meta">
        <span class="starter-category">${escapeHtml(starter.category || "Research")}</span>
        <span class="badge ${modeBadgeClass}">${escapeHtml(starter.recommended_mode || "fast")}</span>
        ${mathlibBadge}
      </div>
      <div class="starter-title">${escapeHtml(starter.title)}</div>
      <div class="starter-preview">${escapeHtml(starter.prompt)}</div>
    `;

    card.addEventListener("click", () => {
      if (state.streaming) return;
      if (starter.recommended_mode) {
        setVerifyMode(starter.recommended_mode);
      }
      sendMessage(starter.prompt, starter.follow_up || "");
    });

    dom.startersGrid.appendChild(card);
  }
}

/* ---------- Turn DOM Creation & Updates ---------- */

function showWorkspace() {
  dom.emptyState.classList.add("hidden");
  dom.splitWorkspace.classList.remove("hidden");
  dom.mobilePaneTabs.classList.remove("hidden");
}

function createTurnDOM(turn) {
  showWorkspace();

  // Left pane turn
  const leftTurnEl = document.createElement("article");
  leftTurnEl.className = "turn";
  leftTurnEl.dataset.turnId = turn.turnId;
  leftTurnEl.innerHTML = `
    <div class="user-bubble">${escapeHtml(turn.question)}</div>
    <div class="assistant-block">
      <div class="turn-meta-bar">
        <span class="badge badge--neutral">${escapeHtml(turn.modelName)}</span>
        <span class="left-turn-timing">Streaming…</span>
      </div>
      <div class="prose left-prose">
        <span class="streaming-placeholder"><span class="spinner"></span>Generating answer…</span>
      </div>
      <div class="turn-error hidden left-error"></div>
    </div>
  `;
  dom.leftTurns.appendChild(leftTurnEl);

  // Right pane turn
  const rightTurnEl = document.createElement("article");
  rightTurnEl.className = "turn";
  rightTurnEl.dataset.turnId = turn.turnId;
  rightTurnEl.innerHTML = `
    <div class="user-bubble">${escapeHtml(turn.question)}</div>
    <div class="assistant-block">
      <div class="turn-meta-bar">
        <span class="badge badge--emerald">${escapeHtml(turn.modelName)} · ${escapeHtml(turn.verifyMode)}</span>
        <span class="right-turn-timing">Starting pipeline…</span>
      </div>
      <details class="panel-collapsible right-steps-panel" open>
        <summary class="panel-summary">
          <span class="panel-summary-left">
            <span class="spinner right-steps-spinner"></span>
            <span class="right-steps-title">VBM v8 pipeline running…</span>
          </span>
          <span class="right-steps-count mono">0 steps</span>
        </summary>
        <div class="panel-body right-steps-body"></div>
      </details>
      <details class="panel-collapsible right-gl-panel hidden">
        <summary class="panel-summary">
          <span class="panel-summary-left">
            <span class="status-dot status-dot--sky"></span>
            <span class="right-gl-title">GigaLean Evidence</span>
          </span>
          <span class="right-gl-meta mono"></span>
        </summary>
        <div class="panel-body right-gl-body"></div>
      </details>
      <div class="prose right-prose">
        <span class="streaming-placeholder"><span class="spinner"></span>Retrieving GigaLean &amp; VBM context…</span>
      </div>
      <div class="claims-list right-claims"></div>
      <div class="turn-error hidden right-error"></div>
      <div class="right-followup-slot"></div>
    </div>
  `;
  dom.rightTurns.appendChild(rightTurnEl);

  const refs = {
    leftTurnEl,
    leftTiming: leftTurnEl.querySelector(".left-turn-timing"),
    leftProse: leftTurnEl.querySelector(".left-prose"),
    leftError: leftTurnEl.querySelector(".left-error"),
    rightTurnEl,
    rightTiming: rightTurnEl.querySelector(".right-turn-timing"),
    rightStepsPanel: rightTurnEl.querySelector(".right-steps-panel"),
    rightStepsSpinner: rightTurnEl.querySelector(".right-steps-spinner"),
    rightStepsTitle: rightTurnEl.querySelector(".right-steps-title"),
    rightStepsCount: rightTurnEl.querySelector(".right-steps-count"),
    rightStepsBody: rightTurnEl.querySelector(".right-steps-body"),
    rightGlPanel: rightTurnEl.querySelector(".right-gl-panel"),
    rightGlTitle: rightTurnEl.querySelector(".right-gl-title"),
    rightGlMeta: rightTurnEl.querySelector(".right-gl-meta"),
    rightGlBody: rightTurnEl.querySelector(".right-gl-body"),
    rightProse: rightTurnEl.querySelector(".right-prose"),
    rightClaims: rightTurnEl.querySelector(".right-claims"),
    rightError: rightTurnEl.querySelector(".right-error"),
    rightFollowupSlot: rightTurnEl.querySelector(".right-followup-slot"),
  };

  turnEls.set(turn.turnId, refs);
  scrollPaneToBottom(dom.leftTurns);
  scrollPaneToBottom(dom.rightTurns);
  return refs;
}

function scrollPaneToBottom(scrollEl) {
  if (!scrollEl) return;
  scrollEl.scrollTop = scrollEl.scrollHeight;
}

function scheduleProseRender(turnId, side) {
  const key = `${turnId}:${side}`;
  if (pendingRenderFrames.has(key)) return;
  const rafId = requestAnimationFrame(() => {
    pendingRenderFrames.delete(key);
    const turn = state.turns.find((t) => t.turnId === turnId);
    const refs = turnEls.get(turnId);
    if (!turn || !refs) return;
    const text = side === "left" ? turn.left.text : turn.right.text;
    const targetEl = side === "left" ? refs.leftProse : refs.rightProse;
    if (text) {
      renderRichContent(targetEl, text);
    }
    scrollPaneToBottom(side === "left" ? dom.leftTurns : dom.rightTurns);
  });
  pendingRenderFrames.set(key, rafId);
}

function renderSteps(turn) {
  const refs = turnEls.get(turn.turnId);
  if (!refs) return;
  const steps = turn.right.steps;
  refs.rightStepsCount.textContent = `${steps.length} ${steps.length === 1 ? "step" : "steps"}`;

  const anyRunning = steps.some((s) => s.status === "running");
  refs.rightStepsSpinner.classList.toggle("hidden", !anyRunning);
  if (anyRunning) {
    const running = [...steps].reverse().find((s) => s.status === "running");
    refs.rightStepsTitle.textContent = running ? running.label : "Running…";
  } else if (turn.right.done) {
    refs.rightStepsTitle.textContent = "Pipeline trace";
    refs.rightStepsPanel.open = false;
  } else {
    refs.rightStepsTitle.textContent = "Pipeline progress";
  }

  refs.rightStepsBody.innerHTML = steps
    .map((s) => {
      let icon = '<span class="status-dot status-dot--muted"></span>';
      if (s.status === "running") {
        icon = '<span class="spinner"></span>';
      } else if (s.status === "done") {
        icon =
          '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="var(--accent-emerald)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8.5L6.5 11.5L12.5 4.5"/></svg>';
      } else if (s.status === "warn") {
        icon = '<span class="status-dot status-dot--amber"></span>';
      } else if (s.status === "error") {
        icon = '<span class="status-dot status-dot--red"></span>';
      }
      const ms = s.elapsed_ms != null ? formatMs(s.elapsed_ms) : "";
      return `
        <div class="step-row">
          <div class="step-left">
            <span class="step-icon">${icon}</span>
            <div>
              <span class="step-label">${escapeHtml(s.label || s.step_id)}</span>
              ${s.detail ? `<span class="step-detail">${escapeHtml(s.detail)}</span>` : ""}
            </div>
          </div>
          <span class="step-ms">${escapeHtml(ms)}</span>
        </div>
      `;
    })
    .join("");
}

function renderGigaLeanHitCard(hit) {
  const link = safeUrl(hit.url);
  const sorryDot =
    hit.sorry_free === true
      ? '<span class="badge badge--emerald" title="Static sorry scan passed">sorry-free</span>'
      : hit.sorry_free === false
      ? '<span class="badge badge--amber" title="File contains sorry">has sorry</span>'
      : "";
  const tierLabel = hit.tier || hit.trust_level || "";
  const tierBadge = tierLabel
    ? `<span class="badge ${tierBadgeClass(tierLabel)}">${escapeHtml(tierLabel)}</span>`
    : "";
  const sig = hit.type_sig || hit.source_header || hit.conclusion || "";

  return `
    <div class="gl-hit">
      <div class="gl-hit-top">
        <span class="gl-hit-name">${escapeHtml(hit.name)}</span>
        <span class="gl-hit-badges">
          ${tierBadge}
          ${sorryDot}
        </span>
      </div>
      ${sig ? `<div class="gl-hit-sig">${escapeHtml(sig)}</div>` : ""}
      <div class="gl-hit-foot">
        ${hit.repo ? `<span class="mono">${escapeHtml(hit.repo)}</span>` : ""}
        ${hit.domain ? `<span>${escapeHtml(hit.domain)}</span>` : ""}
        ${
          link
            ? `<a href="${escapeHtml(link)}" rel="noopener noreferrer" target="_blank">View source</a>`
            : ""
        }
      </div>
    </div>
  `;
}

function renderGigaLeanPaperCard(paper) {
  const link = safeUrl(paper.url);
  return `
    <div class="gl-hit">
      <div class="gl-hit-top">
        <span class="claim-title">${escapeHtml(paper.title)}</span>
        <span class="badge badge--neutral">Paper</span>
      </div>
      <div class="gl-hit-foot">
        ${paper.authors ? `<span>${escapeHtml(paper.authors)}</span>` : ""}
        ${paper.repo ? `<span class="mono">${escapeHtml(paper.repo)}</span>` : ""}
        ${
          link
            ? `<a href="${escapeHtml(link)}" rel="noopener noreferrer" target="_blank">Open paper</a>`
            : ""
        }
      </div>
    </div>
  `;
}

function renderGigaLeanEvidence(turn) {
  const refs = turnEls.get(turn.turnId);
  const gl = turn.right.gigalean;
  if (!refs || !gl) return;

  const hits = gl.hits || [];
  const papers = gl.papers || [];
  if (hits.length === 0 && papers.length === 0) return;

  refs.rightGlPanel.classList.remove("hidden");
  const totalLabel = `${hits.length} decl${hits.length === 1 ? "" : "s"}${
    papers.length ? ` · ${papers.length} paper${papers.length === 1 ? "" : "s"}` : ""
  }`;
  refs.rightGlTitle.textContent = `GigaLean Evidence (${totalLabel})`;

  const metaParts = [];
  if (gl.elapsed_ms != null) metaParts.push(formatMs(gl.elapsed_ms));
  if (gl.snapshot_id) metaParts.push(gl.snapshot_id);
  refs.rightGlMeta.textContent = metaParts.join(" · ");

  refs.rightGlBody.innerHTML = [
    ...hits.map(renderGigaLeanHitCard),
    ...papers.map(renderGigaLeanPaperCard),
  ].join("");
}

function renderClaims(turn) {
  const refs = turnEls.get(turn.turnId);
  if (!refs) return;
  const claims = turn.right.claims || [];
  if (claims.length === 0) {
    refs.rightClaims.innerHTML = "";
    return;
  }

  refs.rightClaims.innerHTML = "";
  for (const claim of claims) {
    const card = buildClaimCard(turn, claim);
    refs.rightClaims.appendChild(card);
  }
}

function buildClaimCard(turn, claim) {
  const trust = claim.trust_level || "UNVERIFIED";
  const meta = trustMeta(trust);
  const cardKey = `${turn.turnId}:${claim.claim_id}`;
  const isExpanded = expandedClaims.has(cardKey);

  const card = document.createElement("div");
  card.className = `claim-card claim-card--${trust}`;

  const subParts = [];
  if (claim.const_name) {
    subParts.push(`<span class="mono">${escapeHtml(claim.const_name)}</span>`);
  }
  if (claim.kernel_ms != null) {
    subParts.push(`<span class="mono">kernel ${escapeHtml(formatMs(claim.kernel_ms))}</span>`);
  } else if (claim.elapsed_ms != null) {
    subParts.push(`<span class="mono">${escapeHtml(formatMs(claim.elapsed_ms))}</span>`);
  }
  if (claim.cache_source && claim.cache_source !== "none") {
    subParts.push(`<span>cache: ${escapeHtml(claim.cache_source)}</span>`);
  }
  if (claim.proved_by_model) {
    subParts.push(`<span>${escapeHtml(claim.proved_by_model)}</span>`);
  }

  const reusedBadges = (claim.reused_blocks || [])
    .map((b) => `<span class="badge badge--cyan mono">reused ${escapeHtml(b)}</span>`)
    .join("");

  const canVerify =
    (trust === "T5_GIGALEAN" || trust === "T3_STATIC" || trust === "UNVERIFIED") &&
    Boolean(
      (claim.lean_code && claim.lean_code.trim()) ||
        (claim.summary && claim.summary.trim()) ||
        (claim.title && claim.title.trim())
    );
  const canWithdraw =
    (trust === "T0_KERNEL" || trust === "T0_CACHED") &&
    Boolean(claim.const_name || claim.block_id);

  const glLink = safeUrl(claim.gigalean_url);
  const axiomsText =
    Array.isArray(claim.axioms) && claim.axioms.length > 0
      ? claim.axioms.join(", ")
      : "None";
  const depsText =
    Array.isArray(claim.direct_deps) && claim.direct_deps.length > 0
      ? claim.direct_deps.join(", ")
      : "0 Stored deps";

  let staticAuditHtml = "";
  if (claim.static_audit) {
    const sa = claim.static_audit;
    staticAuditHtml = `
      <dl class="claim-kv-grid">
        <dt>Static Scan</dt>
        <dd>${sa.ok ? "Passed" : "Flagged"} · sorry-free: ${sa.sorry_free ? "yes" : "no"} · axiom-free: ${sa.axiom_free ? "yes" : "no"} (${escapeHtml(sa.sorry_scan_scope || "file_syntax")})</dd>
        ${sa.sha256 ? `<dt>Source SHA-256</dt><dd class="mono">${escapeHtml(sa.sha256)}</dd>` : ""}
        ${sa.axioms?.length ? `<dt>Scan Axioms</dt><dd class="mono">${escapeHtml(sa.axioms.join(", "))}</dd>` : ""}
        ${sa.sorry_lines?.length ? `<dt>Sorry Lines</dt><dd class="mono">${escapeHtml(sa.sorry_lines.join(", "))}</dd>` : ""}
      </dl>
    `;
  }

  card.innerHTML = `
    <div class="claim-header">
      <div class="claim-head-main">
        <div class="claim-title-row">
          <span class="badge ${meta.badgeClass}">${escapeHtml(meta.label)}</span>
          <span class="claim-title">${escapeHtml(claim.title || "Claim")}</span>
          ${reusedBadges}
        </div>
        <div class="claim-sub-row">
          ${subParts.join(" · ")}
          ${claim.summary ? `<span>${escapeHtml(claim.summary)}</span>` : ""}
        </div>
      </div>
      <div class="claim-actions">
        ${
          canVerify
            ? '<button type="button" class="claim-btn claim-btn--verify" data-action="verify">Verify in Lean 4 (T0)</button>'
            : ""
        }
        ${
          canWithdraw
            ? '<button type="button" class="claim-btn claim-btn--withdraw" data-action="withdraw">Withdraw</button>'
            : ""
        }
        <button type="button" class="claim-btn" data-action="toggle">${isExpanded ? "Hide" : "Inspect"}</button>
      </div>
    </div>
    <div class="claim-details ${isExpanded ? "" : "hidden"}">
      ${claim.pretty_type ? `<pre class="claim-code">${escapeHtml(claim.pretty_type)}</pre>` : ""}
      ${claim.lean_code ? `<pre class="claim-code">${escapeHtml(claim.lean_code)}</pre>` : ""}
      <dl class="claim-kv-grid">
        ${claim.olean_sha256 ? `<dt>.olean SHA-256</dt><dd class="mono">${escapeHtml(claim.olean_sha256)}</dd>` : ""}
        <dt>Axioms</dt><dd class="mono">${escapeHtml(axiomsText)}</dd>
        <dt>Dependencies</dt><dd class="mono">${escapeHtml(depsText)}</dd>
        ${claim.gigalean_repo ? `<dt>GigaLean Repo</dt><dd class="mono">${escapeHtml(claim.gigalean_repo)} ${claim.gigalean_tier ? `(${escapeHtml(claim.gigalean_tier)})` : ""}</dd>` : ""}
        ${glLink ? `<dt>Source Link</dt><dd><a href="${escapeHtml(glLink)}" rel="noopener noreferrer" target="_blank">${escapeHtml(glLink)}</a></dd>` : ""}
      </dl>
      ${staticAuditHtml}
      ${claim.diagnostic ? `<div class="claim-diagnostic">${escapeHtml(claim.diagnostic)}</div>` : ""}
    </div>
  `;

  const toggleBtn = card.querySelector('[data-action="toggle"]');
  const detailsEl = card.querySelector(".claim-details");
  toggleBtn?.addEventListener("click", () => {
    const nextOpen = detailsEl.classList.contains("hidden");
    detailsEl.classList.toggle("hidden", !nextOpen);
    toggleBtn.textContent = nextOpen ? "Hide" : "Inspect";
    if (nextOpen) expandedClaims.add(cardKey);
    else expandedClaims.delete(cardKey);
  });

  const verifyBtn = card.querySelector('[data-action="verify"]');
  verifyBtn?.addEventListener("click", () => handleVerifyClaim(turn, claim, verifyBtn));

  const withdrawBtn = card.querySelector('[data-action="withdraw"]');
  withdrawBtn?.addEventListener("click", () =>
    handleWithdraw({ const_name: claim.const_name || null, block_id: claim.block_id || null }, withdrawBtn)
  );

  return card;
}

function renderFollowUpChip(turn) {
  const refs = turnEls.get(turn.turnId);
  if (!refs || !turn.followUp) return;

  refs.rightFollowupSlot.innerHTML = "";
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = "followup-chip";
  chip.innerHTML = `
    <span class="followup-tag">Try follow-up (reuses verified blocks)</span>
    <span>${escapeHtml(turn.followUp)}</span>
  `;
  chip.addEventListener("click", () => {
    if (state.streaming) return;
    sendMessage(turn.followUp, "");
  });
  refs.rightFollowupSlot.appendChild(chip);
}

/* ---------- On-Demand Verification & Cascade Withdrawal ---------- */

async function handleVerifyClaim(turn, claim, buttonEl) {
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Verifying…";
  }

  try {
    const res = await verifyClaim(
      {
        session_id: state.sessionId,
        claim_id: claim.claim_id,
        title: claim.title || "Claim",
        summary: claim.summary || "",
        const_name: claim.const_name || "",
        lean_code:
          claim.lean_code && claim.lean_code.trim()
            ? claim.lean_code
            : [claim.title, claim.summary].filter(Boolean).join("\n"),
        model: state.model,
        model_override: getActiveModelOverride(),
        allow_repair: true,
        use_global_cache: state.useGlobalCache,
      },
      state.apiKeys
    );

    upsertClaim(turn, res.claim);
    renderClaims(turn);

    if (res.dag) {
      applyDagUpdate(res.dag);
    }

    const ok =
      res.claim.trust_level === "T0_KERNEL" || res.claim.trust_level === "T0_CACHED";
    showToast(
      ok
        ? `Admitted ${res.claim.const_name || res.claim.title} (${trustMeta(res.claim.trust_level).label})`
        : `Kernel rejected claim: ${(res.claim.diagnostic || "see inspector").slice(0, 110)}`,
      ok ? "success" : "warn"
    );
  } catch (err) {
    showToast(`Verification failed: ${err.message}`, "error");
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = "Verify in Lean 4 (T0)";
    }
  }
}

async function handleWithdraw(payload, buttonEl) {
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Withdrawing…";
  }

  try {
    const res = await withdrawBlock(state.sessionId, payload);
    const retiredIds = new Set(res.retired_block_ids || []);
    const retiredNames = new Set(res.retired_const_names || []);
    if (res.root_const_name) retiredNames.add(res.root_const_name);

    // Mark root and every cascaded dependent claim card across all turns as WITHDRAWN
    for (const turn of state.turns) {
      let touched = false;
      for (const c of turn.right.claims) {
        if (
          (c.block_id && retiredIds.has(c.block_id)) ||
          (c.const_name && retiredNames.has(c.const_name))
        ) {
          c.trust_level = "WITHDRAWN";
          touched = true;
        }
      }
      if (touched) {
        renderClaims(turn);
      }
    }

    if (res.dag) {
      applyDagUpdate(res.dag);
    }

    const count = Math.max(retiredIds.size, retiredNames.size, 1);
    const ms = formatMs(res.elapsed_ms);
    showToast(
      `Withdrew ${count} block${count === 1 ? "" : "s"} (cascade complete) in ${ms || "0 ms"}`,
      "warn"
    );
  } catch (err) {
    showToast(`Withdraw failed: ${err.message}`, "error");
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = "Withdraw";
    }
  }
}

/* ---------- DAG View ---------- */

function applyDagUpdate(dag) {
  if (!dag) return;
  state.dag = dag;
  updatePaneHeaders();
  if (!dom.dagDrawer.classList.contains("hidden")) {
    renderDagView();
  }
}

function renderDagView() {
  const dag = state.dag;
  renderDagSvg(dom.dagSvgWrap, dag, state.selectedDagNodeId, (nodeId) => {
    state.selectedDagNodeId = nodeId;
    renderDagView();
  });
  renderDagInspector(dom.dagInspector, dag, state.selectedDagNodeId, handleWithdraw);

  const scopePrefix = dag?.scope_sha256 ? dag.scope_sha256.slice(0, 12) : "—";
  dom.dagScopeHash.textContent = `scope: ${scopePrefix}`;
  dom.dagFooterCounts.textContent = `${dag?.active_count || 0} active · ${dag?.withdrawn_count || 0} withdrawn · ${dag?.cache_hits || 0} cache · ${dag?.receipt_verified_count || 0} receipts`;
}

async function refreshDag() {
  try {
    const dag = await fetchDag(state.sessionId);
    applyDagUpdate(dag);
  } catch {
    // Session may not have a store on disk until first block admission
  }
}

/* ---------- SSE Chat Streaming ---------- */

function upsertClaim(turn, incoming) {
  if (!incoming) return;
  const idx = turn.right.claims.findIndex((c) => c.claim_id === incoming.claim_id);
  if (idx === -1) {
    turn.right.claims.push(incoming);
  } else {
    turn.right.claims[idx] = { ...turn.right.claims[idx], ...incoming };
  }
}

function upsertStep(turn, step) {
  if (!step) return;
  const idx = turn.right.steps.findIndex((s) => s.step_id === step.step_id);
  if (idx === -1) {
    turn.right.steps.push(step);
  } else {
    turn.right.steps[idx] = { ...turn.right.steps[idx], ...step };
  }
}

async function sendMessage(rawMessage, followUp = "") {
  const message = rawMessage.trim();
  if (!message || state.streaming) return;

  const historyLeft = buildHistory("left");
  const historyRight = buildHistory("right");

  const tempTurnId = `turn_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`;
  const turn = createTurn({
    turnId: tempTurnId,
    question: message,
    model: state.model,
    verifyMode: state.verifyMode,
    followUp,
  });

  state.turns.push(turn);
  createTurnDOM(turn);

  dom.queryInput.value = "";
  autoResizeTextarea();
  setStreamingUI(true);

  const controller = new AbortController();
  state.abortController = controller;

  const payload = {
    session_id: state.sessionId,
    message,
    model: state.model,
    verify_mode: state.verifyMode,
    verified_only: state.verifiedOnly,
    use_global_cache: state.useGlobalCache,
    model_override: getActiveModelOverride(),
    history_left: historyLeft,
    history_right: historyRight,
  };

  const rekeyTurn = (serverTurnId) => {
    if (!serverTurnId || serverTurnId === turn.turnId) return;
    const refs = turnEls.get(turn.turnId);
    if (refs) {
      turnEls.delete(turn.turnId);
      turnEls.set(serverTurnId, refs);
      refs.leftTurnEl.dataset.turnId = serverTurnId;
      refs.rightTurnEl.dataset.turnId = serverTurnId;
    }
    turn.turnId = serverTurnId;
  };

  const handleEvent = (eventName, data) => {
    if (data && typeof data === "object" && data.turn_id && eventName === "turn.start") {
      rekeyTurn(data.turn_id);
    }

    const refs = turnEls.get(turn.turnId);
    if (!refs) return;

    switch (eventName) {
      case "turn.start": {
        if (data.model_name) {
          turn.modelName = data.model_name;
          turn.left.modelName = data.model_name;
          turn.right.modelName = data.model_name;
        }
        break;
      }

      case "left.delta": {
        turn.left.text += data.text || "";
        scheduleProseRender(turn.turnId, "left");
        break;
      }

      case "left.done": {
        turn.left.done = true;
        if (typeof data.text === "string" && data.text.length >= turn.left.text.length) {
          turn.left.text = data.text;
        }
        turn.left.elapsedMs = data.elapsed_ms ?? null;
        turn.left.inputTokens = data.input_tokens || 0;
        turn.left.outputTokens = data.output_tokens || 0;
        turn.left.error = data.error || null;

        if (turn.left.text) {
          renderRichContent(refs.leftProse, turn.left.text);
        } else if (turn.left.error) {
          refs.leftProse.innerHTML = "";
        }

        if (turn.left.error) {
          refs.leftError.textContent = turn.left.error;
          refs.leftError.classList.remove("hidden");
        }

        const parts = [];
        if (turn.left.elapsedMs != null) {
          parts.push(formatMs(turn.left.elapsedMs));
          state.totals.leftMs += Number(turn.left.elapsedMs) || 0;
        }
        if (turn.left.outputTokens) {
          parts.push(`${formatNumber(turn.left.outputTokens)} out tok`);
          state.totals.leftOutTokens += Number(turn.left.outputTokens) || 0;
        }
        refs.leftTiming.textContent = parts.join(" · ") || "Done";
        updatePaneHeaders();
        scrollPaneToBottom(dom.leftTurns);
        break;
      }

      case "right.step": {
        upsertStep(turn, data);
        renderSteps(turn);
        break;
      }

      case "right.gigalean": {
        turn.right.gigalean = data;
        renderGigaLeanEvidence(turn);
        break;
      }

      case "right.claim": {
        if (data.claim) {
          upsertClaim(turn, data.claim);
          renderClaims(turn);
          scrollPaneToBottom(dom.rightTurns);
        }
        break;
      }

      case "right.delta": {
        turn.right.text += data.text || "";
        scheduleProseRender(turn.turnId, "right");
        break;
      }

      case "right.done": {
        turn.right.done = true;
        if (typeof data.text === "string" && data.text.length >= turn.right.text.length) {
          turn.right.text = data.text;
        }
        turn.right.elapsedMs = data.elapsed_ms ?? null;
        turn.right.inputTokens = data.input_tokens || 0;
        turn.right.outputTokens = data.output_tokens || 0;
        turn.right.cacheHits = data.cache_hits || 0;
        turn.right.verifiedCount = data.verified_count || 0;
        turn.right.reusedCount = data.reused_count || 0;
        turn.right.error = data.error || null;

        if (Array.isArray(data.claims) && data.claims.length > 0) {
          for (const c of data.claims) {
            upsertClaim(turn, c);
          }
          renderClaims(turn);
        }

        if (turn.right.text) {
          renderRichContent(refs.rightProse, turn.right.text);
        } else if (turn.right.error) {
          refs.rightProse.innerHTML = "";
        }

        if (turn.right.error) {
          refs.rightError.textContent = turn.right.error;
          refs.rightError.classList.remove("hidden");
        }

        renderSteps(turn);

        const parts = [];
        if (turn.right.elapsedMs != null) {
          parts.push(formatMs(turn.right.elapsedMs));
          state.totals.rightMs += Number(turn.right.elapsedMs) || 0;
        }
        if (turn.right.outputTokens) {
          parts.push(`${formatNumber(turn.right.outputTokens)} out tok`);
          state.totals.rightOutTokens += Number(turn.right.outputTokens) || 0;
        }
        if (turn.right.verifiedCount) {
          parts.push(`${turn.right.verifiedCount} T0`);
        }
        if (turn.right.cacheHits) {
          parts.push(`${turn.right.cacheHits} cached`);
        }
        if (turn.right.reusedCount) {
          parts.push(`${turn.right.reusedCount} reused`);
          state.totals.reusedCount += Number(turn.right.reusedCount) || 0;
        }
        refs.rightTiming.textContent = parts.join(" · ") || "Done";

        renderFollowUpChip(turn);
        updatePaneHeaders();
        scrollPaneToBottom(dom.rightTurns);
        break;
      }

      case "dag.update": {
        applyDagUpdate(data);
        break;
      }

      case "turn.done": {
        break;
      }

      case "error": {
        const msg = data?.message || "Unexpected stream error";
        if (!turn.left.done) {
          refs.leftError.textContent = msg;
          refs.leftError.classList.remove("hidden");
        }
        if (!turn.right.done) {
          refs.rightError.textContent = msg;
          refs.rightError.classList.remove("hidden");
        }
        showToast(msg, "error");
        break;
      }

      default:
        break;
    }
  };

  try {
    await streamChat(payload, state.apiKeys, handleEvent, controller.signal);
  } catch (err) {
    const refs = turnEls.get(turn.turnId);
    if (err.name === "AbortError") {
      if (refs) {
        if (!turn.left.done) refs.leftTiming.textContent = "Stopped";
        if (!turn.right.done) {
          refs.rightTiming.textContent = "Stopped";
          refs.rightStepsSpinner.classList.add("hidden");
        }
      }
      showToast("Generation stopped", "warn");
    } else {
      const msg = err.message || "Request failed";
      if (refs) {
        refs.leftError.textContent = msg;
        refs.leftError.classList.remove("hidden");
        refs.rightError.textContent = msg;
        refs.rightError.classList.remove("hidden");
        refs.rightStepsSpinner.classList.add("hidden");
      }
      showToast(msg, "error");
    }
  } finally {
    state.abortController = null;
    setStreamingUI(false);
    dom.queryInput.focus();
  }
}

/* ---------- GigaLean Explorer ---------- */

async function handleExplorerSearch(ev) {
  ev.preventDefault();
  const q = dom.explorerQuery.value.trim();
  if (!q) return;

  dom.explorerSubmit.disabled = true;
  dom.explorerResults.innerHTML =
    '<div class="streaming-placeholder"><span class="spinner"></span>Querying GigaLean…</div>';

  try {
    const res = await searchGigaLean({
      q,
      mode: dom.explorerMode.value,
      domain: dom.explorerDomain.value,
      verifiedOnly: dom.explorerVerifiedOnly.checked,
      limit: 12,
    });

    const metaParts = [];
    metaParts.push(`${(res.hits || []).length} decls`);
    if ((res.papers || []).length) metaParts.push(`${res.papers.length} papers`);
    metaParts.push(formatMs(res.elapsed_ms));
    if (res.server_db_ms != null) metaParts.push(`DB ${formatMs(res.server_db_ms)}`);
    if (res.snapshot_id) metaParts.push(`snapshot ${res.snapshot_id}`);

    dom.explorerMeta.textContent = metaParts.join(" · ");
    dom.explorerMeta.classList.remove("hidden");

    if (res.error) {
      dom.explorerResults.innerHTML = `<div class="turn-error">${escapeHtml(res.error)}</div>`;
      return;
    }

    const cards = [
      ...(res.hits || []).map(renderGigaLeanHitCard),
      ...(res.papers || []).map(renderGigaLeanPaperCard),
    ];

    dom.explorerResults.innerHTML = cards.length
      ? cards.join("")
      : '<div class="dag-empty">No matching declarations or papers found.</div>';
  } catch (err) {
    dom.explorerResults.innerHTML = `<div class="turn-error">${escapeHtml(err.message)}</div>`;
  } finally {
    dom.explorerSubmit.disabled = false;
  }
}

/* ---------- Direct Lean 4 Theorem Form ---------- */

async function handleDirectVerify(ev) {
  ev.preventDefault();
  const leanCode = dom.directCode.value.trim();
  if (!leanCode) return;

  dom.directVerifySubmit.disabled = true;
  dom.directVerifyStatus.textContent = "Running Lean 4 kernel…";

  try {
    const res = await verifyClaim(
      {
        session_id: state.sessionId,
        title: dom.directTitle.value.trim() || "Custom theorem",
        const_name: dom.directConst.value.trim(),
        lean_code: leanCode,
        model: state.model,
        model_override: getActiveModelOverride(),
        allow_repair: false,
        use_global_cache: state.useGlobalCache,
      },
      state.apiKeys
    );

    if (res.dag) {
      applyDagUpdate(res.dag);
      if (res.claim?.block_id) {
        state.selectedDagNodeId = res.claim.block_id;
        renderDagView();
      }
    }

    const ok =
      res.claim.trust_level === "T0_KERNEL" || res.claim.trust_level === "T0_CACHED";
    dom.directVerifyStatus.textContent = ok
      ? `Admitted (${trustMeta(res.claim.trust_level).label}, ${formatMs(res.claim.kernel_ms ?? res.claim.elapsed_ms)})`
      : res.claim.diagnostic || "Rejected by Lean 4 kernel";
    showToast(
      ok
        ? `Verified ${res.claim.const_name || "theorem"} in Lean 4`
        : "Lean 4 kernel rejected theorem",
      ok ? "success" : "warn"
    );
  } catch (err) {
    dom.directVerifyStatus.textContent = err.message;
    showToast(`Direct verification error: ${err.message}`, "error");
  } finally {
    dom.directVerifySubmit.disabled = false;
  }
}

/* ---------- New Chat ---------- */

async function handleNewChat() {
  if (state.abortController) {
    state.abortController.abort();
  }
  const oldSessionId = state.sessionId;
  rotateSessionId();

  turnEls.clear();
  expandedClaims.clear();
  dom.leftTurns.innerHTML = "";
  dom.rightTurns.innerHTML = "";
  dom.splitWorkspace.classList.add("hidden");
  dom.mobilePaneTabs.classList.add("hidden");
  dom.emptyState.classList.remove("hidden");
  updatePaneHeaders();
  renderDagView();
  dom.queryInput.focus();

  deleteSession(oldSessionId).catch(() => {
    // Best-effort cleanup of prior ephemeral session
  });
}

/* ---------- Event Listeners & Bootstrap ---------- */

function bindEvents() {
  dom.themeToggleBtn.addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  dom.corpusPill.addEventListener("click", () => openExplorerDrawer());
  dom.explorerToggleBtn.addEventListener("click", () => openExplorerDrawer());
  dom.dagToggleBtn.addEventListener("click", () => openDagDrawer());
  dom.settingsBtn.addEventListener("click", () => openSettingsModal());
  dom.newChatBtn.addEventListener("click", () => handleNewChat());

  dom.backdrop.addEventListener("click", closeAllOverlays);
  dom.dagCloseBtn.addEventListener("click", closeAllOverlays);
  dom.explorerCloseBtn.addEventListener("click", closeAllOverlays);
  dom.settingsCloseBtn.addEventListener("click", closeAllOverlays);
  dom.dagRefreshBtn.addEventListener("click", refreshDag);

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeAllOverlays();
    }
  });

  document.querySelectorAll("[data-model]").forEach((btn) => {
    btn.addEventListener("click", () => setModel(btn.dataset.model));
  });

  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setVerifyMode(btn.dataset.mode));
  });

  dom.verifiedOnlyCheckbox.addEventListener("change", () => {
    state.verifiedOnly = dom.verifiedOnlyCheckbox.checked;
  });

  document.querySelectorAll(".mobile-tab").forEach((btn) => {
    btn.addEventListener("click", () => setMobilePane(btn.dataset.pane));
  });

  dom.queryInput.addEventListener("input", autoResizeTextarea);
  dom.queryInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      if (!state.streaming && dom.queryInput.value.trim()) {
        sendMessage(dom.queryInput.value);
      }
    }
  });

  dom.composerForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    sendMessage(dom.queryInput.value);
  });

  dom.stopBtn.addEventListener("click", () => {
    if (state.abortController) {
      state.abortController.abort();
    }
  });

  dom.explorerForm.addEventListener("submit", handleExplorerSearch);
  dom.directVerifyForm.addEventListener("submit", handleDirectVerify);

  dom.settingsForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    state.apiKeys = {
      gemini: dom.settingGeminiKey.value.trim(),
      openai: dom.settingOpenaiKey.value.trim(),
    };
    saveApiKeys(state.apiKeys);

    state.modelOverrides = {
      neon: dom.settingNeonOverride.value.trim(),
      astra: dom.settingAstraOverride.value.trim(),
    };
    saveModelOverrides(state.modelOverrides);

    state.useGlobalCache = dom.settingGlobalCache.checked;
    saveGlobalCachePref(state.useGlobalCache);

    updateModelDots();
    renderHealthSnapshotInSettings();
    closeAllOverlays();
    showToast("Settings saved for this tab", "success");
  });

  dom.settingsClearKeysBtn.addEventListener("click", () => {
    dom.settingGeminiKey.value = "";
    dom.settingOpenaiKey.value = "";
    state.apiKeys = { gemini: "", openai: "" };
    saveApiKeys(state.apiKeys);
    updateModelDots();
    renderHealthSnapshotInSettings();
    showToast("Cleared session API keys", "warn");
  });
}

async function bootstrap() {
  applyTheme(state.theme);
  setModel(state.model);
  setVerifyMode(state.verifyMode);
  setMobilePane("left");
  updatePaneHeaders();
  bindEvents();

  const [healthRes, statsRes, startersRes, dagRes] = await Promise.allSettled([
    fetchHealth(),
    fetchStats(),
    fetchStarters(),
    fetchDag(state.sessionId),
  ]);

  if (healthRes.status === "fulfilled") {
    state.health = healthRes.value;
    if (typeof state.health.use_global_cache === "boolean") {
      // Respect user sessionStorage override only if they saved one; otherwise align with server
    }
  }
  renderHealthPills();

  if (statsRes.status === "fulfilled") {
    state.stats = statsRes.value;
  }
  renderStatsPill();

  if (startersRes.status === "fulfilled" && Array.isArray(startersRes.value)) {
    state.starters = startersRes.value;
  }
  renderStarters();

  if (dagRes.status === "fulfilled") {
    applyDagUpdate(dagRes.value);
  }
}

bootstrap();
