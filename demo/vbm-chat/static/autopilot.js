/**
 * Self-Driving VBM Autoresearch Studio (Scaling Laws x VBM x GigaLean).
 */

import {
  createAutopilotJob,
  fetchDag,
  listAutopilotJobs,
  pauseAutopilotJob,
  promoteJob,
  resumeAutopilotJob,
  stopAutopilotJob,
  streamAutopilot,
  streamAutopilotContinue,
  streamAutopilotExplain,
  streamAutopilotJobEvents,
  verifyClaim,
} from "./api.js?v=20261219v";
import { extractRelayPairId } from "./local_bridge.js?v=20261219q";
import {
  escapeHtml,
  formatCompactNumber,
  formatMs,
  renderInlineRichSafe,
  renderRichContent,
} from "./render.js?v=20261219h";

const SVG_NS = "http://www.w3.org/2000/svg";
const TEAM_COLORS = [
  "var(--accent-emerald)",
  "var(--accent-cyan)",
  "var(--accent-amber)",
  "var(--accent-violet)",
];

const LEVER_META = {
  decompose: { glyph: "◆", label: "Init", cls: "ap-badge--neutral" },
  attempt: { glyph: "→", label: "Attempt", cls: "ap-badge--neutral" },
  verified: { glyph: "✓", label: "T0 Verified", cls: "ap-badge--emerald", trust: "T0_KERNEL" },
  rejected: { glyph: "×", label: "Rejected", cls: "ap-badge--red" },
  refresh: { glyph: "↻", label: "Clean Refresh", cls: "ap-badge--cyan" },
  outside_review: { glyph: "◎", label: "Outside Review", cls: "ap-badge--amber" },
  escalate: { glyph: "↑", label: "Escalate", cls: "ap-badge--violet" },
  withdraw: { glyph: "⊘", label: "VBM Withdraw", cls: "ap-badge--amber", trust: "WITHDRAWN" },
  relay: { glyph: "⇄", label: "Cross-Model Relay", cls: "ap-badge--sky" },
  steer: { glyph: "🧭", label: "User Steer", cls: "ap-badge--sky" },
  synthesize: { glyph: "⚗", label: "Synthesize", cls: "ap-badge--violet" },
  t4_passed: { glyph: "✓", label: "T4 Passed", cls: "ap-badge--cyan", trust: "T4_NUMERIC" },
  t4_falsified: { glyph: "⊘", label: "T4 Falsified", cls: "ap-badge--red", trust: "T4_FALSIFIED" },
  promote: { glyph: "↑", label: "Promoted", cls: "ap-badge--emerald", trust: "T0_KERNEL" },
  solved: { glyph: "★", label: "Solved", cls: "ap-badge--emerald" },
};

const PHASE_LABEL = {
  starting: "Starting",
  gigalean_search: "Searching GigaLean",
  decomposing: "Decomposing",
  llm_generating: "Generating Lean 4",
  lean_verifying: "Kernel checking",
  fast_scanning: "Fast scanning",
  synthesizing: "T4 screening",
  outside_reviewing: "Outside review",
  idle: "Idle",
};

const FLOOR_LABEL = {
  none: "Clear",
  session: "Session Floor",
  idea: "Idea Floor",
  execution: "Execution Floor",
};

const ap = {
  dom: null,
  state: null,
  callbacks: null,
  running: false,
  abortController: null,
  explainAbort: null,
  explaining: false,
  explainerText: "",
  explainerMeta: "",
  runId: "",
  isBackgroundJob: false,
  selectedChallengeId: "henon-radius",
  mode: "kernel_demo",
  verificationMode: "verify",
  xAxis: "w",
  challenge: null,
  teams: new Map(),
  points: [],
  events: [],
  activities: new Map(),
  wireOpen: false,
  activityTimer: null,
  summary: null,
  error: null,
  renderQueued: false,
};

function svgEl(tag, attrs = {}, text = "") {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  if (text) el.textContent = text;
  return el;
}

function addTitle(el, msg) {
  const t = document.createElementNS(SVG_NS, "title");
  t.textContent = msg;
  el.appendChild(t);
}

function teamColor(team, idx) {
  if (team?.is_solo) return "var(--text-muted)";
  return TEAM_COLORS[idx % TEAM_COLORS.length];
}

function downloadFile(filename, content, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function topoSortNodes(nodes) {
  const active = (nodes || []).filter((n) => n.status === "active");
  const byId = new Map(active.map((n) => [n.block_id, n]));
  const indeg = new Map(active.map((n) => [n.block_id, 0]));
  const kids = new Map(active.map((n) => [n.block_id, []]));
  for (const n of active) {
    for (const d of n.direct_dep_ids || []) {
      if (byId.has(d)) {
        kids.get(d).push(n.block_id);
        indeg.set(n.block_id, (indeg.get(n.block_id) || 0) + 1);
      }
    }
  }
  const ready = active.filter((n) => indeg.get(n.block_id) === 0).sort((a, b) => (a.slot || 0) - (b.slot || 0));
  const out = [];
  const seen = new Set();
  while (ready.length) {
    const cur = ready.shift();
    if (seen.has(cur.block_id)) continue;
    seen.add(cur.block_id);
    out.push(cur);
    for (const cid of kids.get(cur.block_id) || []) {
      const next = (indeg.get(cid) || 1) - 1;
      indeg.set(cid, next);
      if (next === 0) ready.push(byId.get(cid));
    }
  }
  for (const n of active) {
    if (!seen.has(n.block_id)) out.push(n);
  }
  return out;
}

function buildLeanBundleFromDag(dag, title) {
  const ordered = topoSortNodes(dag?.nodes || []);
  const axioms = [...new Set(ordered.flatMap((n) => n.axioms || []))];
  const lines = [
    "/-!",
    `# ${title}`,
    `- Session: ${dag?.session_id || "n/a"}`,
    `- Active T0 blocks: ${ordered.length}`,
    `- Scope SHA-256: ${dag?.scope_sha256 || "n/a"}`,
    `- Axioms: ${axioms.length ? axioms.join(", ") : "none (pure kernel)"}`,
    "-/",
    "",
  ];
  for (let i = 0; i < ordered.length; i += 1) {
    const n = ordered[i];
    lines.push(
      `-- Block ${i + 1}: ${n.const_name} | model: ${n.proved_by_model || "kernel"} | deps: ${(n.direct_dep_names || []).join(", ") || "none"} | olean: ${(n.olean_sha256 || "").slice(0, 12)}`
    );
    lines.push((n.lean_code || `-- ${n.statement || ""}`).trim());
    lines.push("");
  }
  return lines.join("\n");
}

function scheduleRender() {
  if (ap.renderQueued) return;
  ap.renderQueued = true;
  requestAnimationFrame(() => {
    ap.renderQueued = false;
    renderLivePanels();
  });
}

function readCountControl(selectEl, customEl, min, max, fallback) {
  if (!selectEl) return fallback;
  if (selectEl.value === "custom") {
    const v = Math.round(Number(customEl?.value || fallback));
    if (!Number.isFinite(v)) return fallback;
    return Math.min(max, Math.max(min, v));
  }
  const v = Math.round(Number(selectEl.value || fallback));
  return Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : fallback;
}

function getSelectedModels() {
  const d = ap.dom;
  const out = [];
  if (d.apModelFable?.checked) out.push("fable");
  if (d.apModelNeon?.checked) out.push("neon");
  if (d.apModelAstra?.checked) out.push("astra");
  return out.length ? out : ["fable"];
}

function getAutopilotApiKeys() {
  const keys = { ...(ap.state?.apiKeys || {}) };
  const br = ap.state?.localBridge;
  if (br?.enabled && br?.connected && br?.token) {
    const pairId = extractRelayPairId(br.url);
    if (pairId) {
      keys.bridgePairId = pairId;
      keys.bridgeToken = br.token;
    }
  }
  return keys;
}

function anyModelReady() {
  const s = ap.state;
  const h = s?.health?.models || {};
  const keys = s?.apiKeys || {};
  const br = s?.localBridge;
  const brRelayReady = Boolean(
    br?.enabled &&
      br?.connected &&
      br?.token &&
      extractRelayPairId(br.url) &&
      Object.values(br.models || {}).some((m) => m?.ready)
  );
  return (
    brRelayReady ||
    Boolean(h.fable?.ready || keys.anthropic) ||
    Boolean(h.neon?.ready || keys.gemini) ||
    Boolean(h.astra?.ready || keys.openai)
  );
}

function pickPrimaryTeam() {
  const teams = Array.from(ap.teams.values());
  if (!teams.length) return null;
  if (ap.summary?.winner_team_id) {
    const w = ap.teams.get(ap.summary.winner_team_id);
    if (w) return w;
  }
  return teams.find((t) => t.solved && !t.is_solo) || teams.find((t) => !t.is_solo) || teams[0];
}

function startActivityTimer() {
  stopActivityTimer();
  ap.activityTimer = setInterval(() => {
    if (!ap.running) {
      stopActivityTimer();
      return;
    }
    renderActivityBar();
  }, 500);
}

function stopActivityTimer() {
  if (ap.activityTimer) {
    clearInterval(ap.activityTimer);
    ap.activityTimer = null;
  }
}

export function isAutopilotRunning() {
  return ap.running;
}

export function renderAutopilotChallenges() {
  if (!ap.dom?.apChallengeGrid) return;
  const list = ap.state.autopilotChallenges || [];
  if (!list.length) {
    ap.dom.apChallengeGrid.innerHTML = '<div class="starter-skeleton">Loading challenges…</div>';
    return;
  }
  ap.dom.apChallengeGrid.innerHTML = list
    .map((c) => {
      const active = c.id === ap.selectedChallengeId;
      const badge =
        c.goal_kind === "bound_tighten"
          ? `L: ${c.initial_metric} → ${c.target_metric}`
          : c.id === "custom"
            ? "Live LLM"
            : `${(c.seed_subgoals || []).length} subgoals`;
      return `
        <button type="button" class="ap-challenge-card ${active ? "is-active" : ""}" data-ap-challenge="${escapeHtml(c.id)}">
          <div class="ap-challenge-top">
            <span class="ap-challenge-cat">${escapeHtml(c.category)}</span>
            <span class="ap-challenge-badge mono">${escapeHtml(badge)}</span>
          </div>
          <div class="ap-challenge-title">${escapeHtml(c.title)}</div>
          <div class="ap-challenge-sub">${escapeHtml(c.subtitle)}</div>
        </button>
      `;
    })
    .join("");

  ap.dom.apChallengeGrid.querySelectorAll("[data-ap-challenge]").forEach((btn) => {
    btn.addEventListener("click", () => selectChallenge(btn.dataset.apChallenge));
  });

  const sel = list.find((c) => c.id === ap.selectedChallengeId) || list[0];
  if (sel && ap.dom.apProblemInput && !ap.dom.apProblemInput.dataset.dirty) {
    ap.dom.apProblemInput.value = sel.problem || "";
  }
  syncModeUI();
}

function selectChallenge(challengeId) {
  ap.selectedChallengeId = challengeId;
  const list = ap.state.autopilotChallenges || [];
  const sel = list.find((c) => c.id === challengeId);
  if (ap.dom.apProblemInput) {
    delete ap.dom.apProblemInput.dataset.dirty;
    ap.dom.apProblemInput.value = sel?.problem || "";
    ap.dom.apProblemInput.placeholder =
      challengeId === "custom"
        ? "Describe a mathematical theorem, inequality, or physics conjecture to decompose and verify in Lean 4.37.1…"
        : "Optional override of the challenge description…";
  }
  if (challengeId === "custom" && ap.mode === "kernel_demo") {
    ap.mode = "live";
  }
  renderAutopilotChallenges();
}

function syncModeUI() {
  if (!ap.dom) return;
  document.querySelectorAll("[data-ap-mode]").forEach((btn) => {
    const active = btn.dataset.apMode === ap.mode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
  document.querySelectorAll("[data-ap-verify]").forEach((btn) => {
    const active = btn.dataset.apVerify === ap.verificationMode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
  if (ap.dom.apModeHint) {
    const declCount = ap.state?.stats?.decl_count;
    const declLabel = declCount ? `${formatCompactNumber(declCount)} lemmas` : "live corpus";
    const mathlibLoaded = Boolean(ap.state?.health?.lean?.mathlib_loaded);
    const verifyLabel = mathlibLoaded
      ? "Full Lean 4 + Mathlib 4 kernel check & .olean admission (T0)"
      : "Full Lean 4.37.1 kernel check & .olean admission (T0)";
    if (ap.verificationMode === "fast") {
      ap.dom.apModeHint.textContent = `Fast: GigaLean ${declLabel} & VBM cache, no fresh kernel wait (T3/T5)`;
    } else if (ap.mode === "kernel_demo") {
      ap.dom.apModeHint.textContent = `Verify: ${verifyLabel} · zero API keys`;
    } else if (anyModelReady()) {
      ap.dom.apModeHint.textContent = `Verify: ${verifyLabel} · live LLM via CLI or API key`;
    } else {
      ap.dom.apModeHint.textContent = "No LLM ready yet — add an API key, install Local Bridge, or use Zero-Key Kernel Demo";
    }
  }
}

export function refreshAutopilotModeHint() {
  syncModeUI();
}

function syncRunButtons() {
  if (!ap.dom) return;
  ap.dom.apStartBtn.classList.toggle("hidden", ap.running);
  if (ap.dom.apBgStartBtn) ap.dom.apBgStartBtn.disabled = ap.running;
  ap.dom.apStopBtn.classList.toggle("hidden", !ap.running);
  ap.dom.autopilotDot?.classList.toggle("is-running", ap.running);
  if (ap.dom.apContinueBtn) ap.dom.apContinueBtn.disabled = ap.running;
  if (ap.dom.apStatusText) {
    if (ap.running) {
      ap.dom.apStatusText.textContent = "Running self-driving teams…";
    } else if (ap.error) {
      ap.dom.apStatusText.textContent = ap.error;
    } else if (ap.summary) {
      ap.dom.apStatusText.textContent = ap.summary.winner_label
        ? `Done in ${formatMs(ap.summary.elapsed_ms)} · Winner: ${ap.summary.winner_label}`
        : `Done in ${formatMs(ap.summary.elapsed_ms)}`;
    } else {
      ap.dom.apStatusText.textContent = "Ready";
    }
  }
}

function renderActivityBar() {
  const bar = ap.dom?.apActivityBar;
  const pillsEl = ap.dom?.apActivityPills;
  const wireEl = ap.dom?.apWirePreview;
  if (!bar || !pillsEl) return;

  const entries = Array.from(ap.activities.values()).filter((a) => ap.running || a.phase !== "idle");
  if (!ap.running && !entries.length) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  const now = Date.now();
  pillsEl.innerHTML = entries
    .map((a) => {
      const label = PHASE_LABEL[a.phase] || a.phase;
      const elapsed = a.phase === "idle" ? a.elapsed_ms : Math.max(a.elapsed_ms || 0, now - (a._at || now));
      const busy = a.phase !== "idle";
      const chars = a.chars_generated ? ` · ${formatCompactNumber(a.chars_generated)} chars` : "";
      return `
        <span class="ap-activity-pill ${busy ? "is-busy" : ""}" title="${escapeHtml(a.detail || "")}">
          ${busy ? '<span class="spinner spinner--xs"></span>' : ""}
          <strong>${escapeHtml(a.team_label || a.team_id)}</strong>
          <span>${escapeHtml(label)}</span>
          ${a.model ? `<span class="ap-model-pill">${escapeHtml(a.model.replace("Gemini 4 ", "").replace("Claude ", "").replace("GPT-6.3-", ""))}</span>` : ""}
          <span class="mono">${escapeHtml(formatMs(elapsed))}${escapeHtml(chars)}</span>
        </span>
      `;
    })
    .join("");

  if (wireEl) {
    wireEl.classList.toggle("hidden", !ap.wireOpen);
    if (ap.wireOpen) {
      const lines = entries
        .map((a) => `[${a.team_label}] ${a.phase} (${a.model || "sys"}): ${a.detail || ""}${a.preview ? `\n  > ${a.preview}` : ""}`)
        .join("\n");
      wireEl.textContent = lines || "No active wire traffic.";
    }
  }
}

function renderSolutionAndContinuePanels() {
  const teams = Array.from(ap.teams.values());
  const totalT0 = teams.reduce((acc, t) => acc + (t.verified_count || 0), 0);
  const hasRun = Boolean(ap.runId && teams.length);
  const anyUnsolved = teams.some((t) => !t.solved);

  if (ap.dom.apSolutionBar) {
    const show = hasRun && totalT0 > 0;
    ap.dom.apSolutionBar.classList.toggle("hidden", !show);
    if (show && ap.dom.apSolutionLabel) {
      const primary = pickPrimaryTeam();
      ap.dom.apSolutionLabel.textContent = primary?.solved
        ? `${primary.label} solved (${totalT0} total T0 blocks)`
        : `${totalT0} verified T0 block(s) across ${teams.length} store(s)`;
    }
  }

  if (ap.dom.apContinuePanel) {
    const showContinue = hasRun && !ap.running;
    ap.dom.apContinuePanel.classList.toggle("hidden", !showContinue);
    if (showContinue && ap.dom.apContinueBanner) {
      if (anyUnsolved) {
        const exhausted = teams.filter((t) => !t.solved).map((t) => t.label).join(", ");
        ap.dom.apContinueBanner.textContent = `Resume ${exhausted} on the exact same verified .olean stores with fresh rounds and optional steering.`;
      } else {
        ap.dom.apContinueBanner.textContent = "All teams reached target — authorize more rounds with a new steering hint or bridge subgoal to push further.";
      }
    }
  }
}

export function openAutopilotDrawer(challengeId = "") {
  if (challengeId) {
    selectChallenge(challengeId);
  }
  ap.callbacks.closeAllOverlays();
  ap.dom.backdrop.classList.remove("hidden");
  ap.dom.autopilotDrawer.classList.remove("hidden");
  syncModeUI();
  renderAutopilotChallenges();
  renderLivePanels();
  refreshJobsList();
}

function renderKpis() {
  const teams = Array.from(ap.teams.values());
  const nonSolo = teams.filter((t) => !t.is_solo);
  const totalW = teams.reduce((acc, t) => acc + (t.effective_work_w || 0), 0);
  const totalIn = teams.reduce((acc, t) => acc + (t.input_tokens || 0), 0);
  const totalT0 = teams.reduce((acc, t) => acc + (t.verified_count || 0), 0);
  const totalFast = teams.reduce((acc, t) => acc + (t.fast_checked_count || 0), 0);
  const totalRef = teams.reduce((acc, t) => acc + (t.refreshes || 0), 0);
  const totalRev = teams.reduce((acc, t) => acc + (t.outside_reviews || 0), 0);
  const totalWd = teams.reduce((acc, t) => acc + (t.withdrawals || 0), 0);
  const totalRel = teams.reduce((acc, t) => acc + (t.cross_model_relays || 0), 0);

  const ch = ap.challenge || (ap.state.autopilotChallenges || []).find((c) => c.id === ap.selectedChallengeId);
  let bestText = "—";
  if (ch?.goal_kind === "bound_tighten") {
    const vals = (nonSolo.length ? nonSolo : teams).map((t) => t.best_metric).filter((v) => v != null);
    if (vals.length) {
      const best = ch.metric_direction === "lower" ? Math.min(...vals) : Math.max(...vals);
      bestText = `${best}${ch.target_metric != null ? ` / ${ch.target_metric}` : ""}`;
    }
  } else if (teams.length) {
    const best = Math.max(
      ...teams.map((t) => (t.frontier || []).filter((s) => s.status === "verified").length)
    );
    const total = Math.max(...teams.map((t) => (t.frontier || []).length), 1);
    bestText = `${best} / ${total}`;
  }

  ap.dom.apKpiW.textContent = totalW ? `${formatCompactNumber(totalW)}` : "0";
  ap.dom.apKpiWSub.textContent = totalIn ? `vs ${formatCompactNumber(totalIn)} prompt` : "generated tok";
  ap.dom.apKpiBest.textContent = bestText;
  ap.dom.apKpiT0.textContent = totalFast > 0 ? `${totalT0} · ${totalFast}` : String(totalT0);
  const t0Sub = ap.dom.apKpiT0?.parentElement?.querySelector(".ap-kpi-sub");
  if (t0Sub) {
    t0Sub.textContent = totalFast > 0 ? "T0 · fast scan" : "admitted";
  }
  ap.dom.apKpiRefresh.textContent = String(totalRef);
  ap.dom.apKpiReview.textContent = String(totalRev);
  ap.dom.apKpiWithdraw.textContent = String(totalWd);
  ap.dom.apKpiRelay.textContent = String(totalRel);
}

function renderScalingChart() {
  const wrap = ap.dom.apChartWrap;
  if (!wrap) return;
  const ch = ap.challenge || (ap.state.autopilotChallenges || []).find((c) => c.id === ap.selectedChallengeId);
  if (!ap.points.length || !ch) {
    wrap.innerHTML = '<div class="dag-empty">Launch a run to plot certified progress versus Effective Work W (generated tokens) or Rounds.</div>';
    return;
  }

  const isBound = ch.goal_kind === "bound_tighten";
  const width = 680;
  const height = 225;
  const padL = 52;
  const padR = 132;
  const padT = 18;
  const padB = 34;
  const pw = width - padL - padR;
  const ph = height - padT - padB;

  const getX = (p) => (ap.xAxis === "w" ? p.effective_work_w : p.round);
  const getY = (p) => (isBound ? p.best_metric : p.verified_count);

  const validPoints = ap.points.filter((p) => getY(p) != null);
  if (!validPoints.length) {
    wrap.innerHTML = '<div class="dag-empty">Waiting for first kernel-verified block…</div>';
    return;
  }

  const maxX = Math.max(...validPoints.map(getX), ap.xAxis === "w" ? 500 : 2);
  let yMin = 0;
  let yMax = isBound
    ? Math.max(ch.initial_metric || 10, ...validPoints.map(getY))
    : Math.max(ch.target_metric || 4, ...validPoints.map(getY), 1);
  if (isBound && ch.target_metric != null) {
    yMin = Math.max(0, Math.min(ch.target_metric - 1, ...validPoints.map(getY)) - 0.5);
    yMax += Math.max(1, (yMax - yMin) * 0.08);
  } else {
    yMax = Math.ceil(yMax);
  }

  const sx = (x) => padL + (x / (maxX || 1)) * pw;
  const sy = (y) => padT + ph - ((y - yMin) / (yMax - yMin || 1)) * ph;

  const svg = svgEl("svg", { class: "paper-svg ap-svg", viewBox: `0 0 ${width} ${height}`, role: "img" });

  for (let i = 0; i <= 4; i += 1) {
    const val = yMin + ((yMax - yMin) * i) / 4;
    const y = sy(val);
    svg.appendChild(svgEl("line", { x1: padL, y1: y, x2: padL + pw, y2: y, stroke: "var(--border-hairline)", "stroke-width": 1 }));
    svg.appendChild(svgEl("text", { x: padL - 7, y: y + 3.5, "text-anchor": "end", fill: "var(--text-muted)", "font-size": 10.5 }, val.toFixed(0)));
  }
  for (let i = 0; i <= 4; i += 1) {
    const val = (maxX * i) / 4;
    const x = sx(val);
    const label = ap.xAxis === "w" ? formatCompactNumber(Math.round(val)) : `R${Math.round(val)}`;
    svg.appendChild(svgEl("text", { x, y: padT + ph + 15, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 10.5 }, label));
  }
  svg.appendChild(svgEl("line", { x1: padL, y1: padT + ph, x2: padL + pw, y2: padT + ph, stroke: "var(--border-strong)", "stroke-width": 1 }));
  svg.appendChild(
    svgEl("text", { x: padL + pw / 2, y: height - 4, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5 },
      ap.xAxis === "w" ? "Effective work W (newly generated tokens)" : "Round")
  );
  svg.appendChild(
    svgEl("text", { x: 13, y: padT + ph / 2, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5, transform: `rotate(-90 13 ${padT + ph / 2})` },
      isBound ? ch.metric_label.split("(")[0].trim() : "Verified subgoals")
  );

  if (ch.target_metric != null) {
    const ty = sy(ch.target_metric);
    svg.appendChild(svgEl("line", {
      x1: padL, y1: ty, x2: padL + pw, y2: ty,
      stroke: "var(--accent-emerald)", "stroke-width": 1.2, "stroke-dasharray": "4 3", "stroke-opacity": 0.7,
    }));
    svg.appendChild(svgEl("text", {
      x: padL + pw - 4, y: ty - 4, "text-anchor": "end", fill: "var(--accent-emerald)", "font-size": 9.8, "font-weight": 600,
    }, isBound ? `L* = ${ch.target_metric}` : `Target = ${ch.target_metric}`));
  }

  const teamOrder = Array.from(ap.teams.values());
  let legendY = padT + 10;
  let nonSoloIdx = 0;
  for (const team of teamOrder) {
    const color = teamColor(team, nonSoloIdx);
    if (!team.is_solo) nonSoloIdx += 1;
    const pts = validPoints.filter((p) => p.team_id === team.team_id).sort((a, b) => getX(a) - getX(b));
    if (pts.length) {
      const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${sx(getX(p)).toFixed(1)},${sy(getY(p)).toFixed(1)}`).join(" ");
      const attrs = { d, fill: "none", stroke: color, "stroke-width": team.is_solo ? 1.8 : 2.3 };
      if (team.is_solo) attrs["stroke-dasharray"] = "5 4";
      svg.appendChild(svgEl("path", attrs));
      for (const p of pts) {
        const meta = LEVER_META[p.event_kind];
        const isSpecial = ["refresh", "outside_review", "escalate", "steer", "solved"].includes(p.event_kind);
        const cx = sx(getX(p));
        const cy = sy(getY(p));
        const dot = svgEl("circle", {
          cx, cy, r: isSpecial ? 5.2 : 3.1,
          fill: isSpecial ? "var(--bg-surface)" : color,
          stroke: color, "stroke-width": isSpecial ? 1.8 : 1.1,
        });
        addTitle(dot, `${team.label} · R${p.round} · W=${p.effective_work_w} · ${meta?.label || p.event_kind} · ${isBound ? `L=${getY(p)}` : `${getY(p)}/${p.total_subgoals}`}`);
        svg.appendChild(dot);
        if (isSpecial && meta) {
          svg.appendChild(svgEl("text", { x: cx, y: cy + 3.2, "text-anchor": "middle", fill: color, "font-size": 8.5, "font-weight": 700 }, meta.glyph));
        }
      }
    }
    const lx = padL + pw + 12;
    svg.appendChild(svgEl("line", {
      x1: lx, y1: legendY, x2: lx + 14, y2: legendY, stroke: color, "stroke-width": 2.2,
      ...(team.is_solo ? { "stroke-dasharray": "4 3" } : {}),
    }));
    const valTag = team.best_metric != null && isBound ? ` (${team.best_metric})` : team.solved ? " (★)" : "";
    svg.appendChild(svgEl("text", { x: lx + 19, y: legendY + 3.5, fill: "var(--text-secondary)", "font-size": 10.5 }, `${team.label}${valTag}`));
    legendY += 18;
  }

  wrap.innerHTML = "";
  wrap.appendChild(svg);
}

function renderTeamsGrid() {
  const grid = ap.dom.apTeamsGrid;
  if (!grid) return;
  const teams = Array.from(ap.teams.values());
  if (!teams.length) {
    grid.innerHTML = '<div class="dag-empty">No active run yet. Pick a challenge and click <strong>Start Self-Driving</strong>.</div>';
    return;
  }
  const ch = ap.challenge;
  const isBound = ch?.goal_kind === "bound_tighten";

  grid.innerHTML = teams
    .map((t) => {
      const floor = t.last_stall_floor || "none";
      const floorCls =
        floor === "session" ? "ap-floor--cyan"
          : floor === "idea" ? "ap-floor--amber"
            : floor === "execution" ? "ap-floor--violet"
              : "ap-floor--clear";
      const statusCls =
        t.status === "solved" ? "ap-badge--emerald"
          : t.status === "running" ? "ap-badge--sky"
            : t.status === "error" ? "ap-badge--red"
              : "ap-badge--neutral";
      const metricLine = isBound
        ? `Best: <strong class="mono">${t.best_metric ?? "—"}</strong>${ch?.target_metric != null ? ` / ${ch.target_metric}` : ""}`
        : `Subgoals: <strong class="mono">${(t.frontier || []).filter((s) => s.status === "verified").length}/${(t.frontier || []).length}</strong>`;
      const sgs = (t.frontier || [])
        .map((sg) => {
          const stCls = sg.status === "verified" ? "is-verified" : sg.status === "withdrawn" ? "is-withdrawn" : "";
          return `<span class="ap-sg-chip ${stCls}" title="${escapeHtml(sg.statement || "")}">${sg.status === "verified" ? "✓ " : ""}${escapeHtml(sg.title)}</span>`;
        })
        .join("");

      return `
        <article class="ap-team-card ${t.is_solo ? "ap-team-card--solo" : ""} ${t.solved ? "is-solved" : ""}">
          <div class="ap-team-head">
            <div>
              <div class="ap-team-title">${escapeHtml(t.label)}</div>
              <div class="ap-team-basin">${escapeHtml(t.strategy_basin)}</div>
            </div>
            <span class="ap-badge ${statusCls}">${escapeHtml(t.status)}</span>
          </div>
          <div class="ap-team-meta mono">
            <span>${metricLine}</span>
            <span>W: ${formatCompactNumber(t.effective_work_w || 0)}</span>
            <span>T0: ${t.verified_count || 0}</span>
            <span>↻ ${t.refreshes || 0} · ◎ ${t.outside_reviews || 0} · ⊘ ${t.withdrawals || 0}</span>
          </div>
          <div class="ap-team-row">
            <span class="ap-floor ${floorCls}">${escapeHtml(FLOOR_LABEL[floor] || floor)}</span>
            <span class="ap-team-models">${(t.models || []).map((m) => `<span class="ap-model-pill">${escapeHtml(m.replace("Gemini 4 ", "").replace("Claude ", "").replace("GPT-6.3-", ""))}</span>`).join("")}</span>
          </div>
          ${sgs ? `<div class="ap-sg-list">${sgs}</div>` : ""}
          <div class="ap-team-actions">
            <button type="button" class="ghost-btn btn-sm" data-ap-inspect="${escapeHtml(t.session_id)}" data-ap-label="${escapeHtml(t.label)}">Inspect DAG</button>
            <button type="button" class="ghost-btn btn-sm" data-ap-explain-team="${escapeHtml(t.team_id)}" ${t.verified_count ? "" : "disabled"}>Explain</button>
            <button type="button" class="ghost-btn btn-sm" data-ap-publish-team="${escapeHtml(t.session_id)}" data-ap-label="${escapeHtml(t.label)}" ${t.verified_count ? "" : "disabled"}>Publish</button>
            <button type="button" class="ghost-btn btn-sm" data-ap-adopt="${escapeHtml(t.session_id)}" data-ap-label="${escapeHtml(t.label)}">Continue in Chat</button>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll("[data-ap-inspect]").forEach((btn) => {
    btn.addEventListener("click", () => ap.callbacks.openTeamDag(btn.dataset.apInspect, btn.dataset.apLabel));
  });
  grid.querySelectorAll("[data-ap-explain-team]").forEach((btn) => {
    btn.addEventListener("click", () => explainSolution(btn.dataset.apExplainTeam));
  });
  grid.querySelectorAll("[data-ap-publish-team]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ap.callbacks.openPublishModal(
        btn.dataset.apPublishTeam,
        `${ap.challenge?.title || "Verified Proof"} — ${btn.dataset.apLabel}`,
        ap.challenge?.problem || ""
      );
    });
  });
  grid.querySelectorAll("[data-ap-adopt]").forEach((btn) => {
    btn.addEventListener("click", () => ap.callbacks.adoptTeamSession(btn.dataset.apAdopt, btn.dataset.apLabel));
  });
}

function verifiedBadgeForEvent(ev, meta) {
  if (ev.action === "verified") {
    if (ev.trust_level === "T0_CACHED") {
      return { glyph: "✓", label: "T0 Cache", cls: "ap-badge--cyan", trust: "T0_CACHED" };
    }
    if (ev.trust_level === "T3_STATIC") {
      return { glyph: "≈", label: "T3 Fast", cls: "ap-badge--amber", trust: "T3_STATIC" };
    }
    if (ev.trust_level === "UNVERIFIED") {
      return { glyph: "○", label: "Draft", cls: "ap-badge--neutral", trust: "UNVERIFIED" };
    }
    return { glyph: "✓", label: "T0 Verified", cls: "ap-badge--emerald", trust: "T0_KERNEL" };
  }
  return meta;
}

function renderFeed() {
  const feed = ap.dom.apFeed;
  if (!feed) return;
  if (!ap.events.length) {
    feed.innerHTML = '<div class="dag-empty">Decision trail (refreshes, outside reviews, VBM withdrawals, cross-model relays, kernel verdicts) will stream here.</div>';
    return;
  }
  const items = [...ap.events].reverse().slice(0, 120);
  feed.innerHTML = items
    .map((ev) => {
      const baseMeta = LEVER_META[ev.action] || { glyph: "•", label: ev.action, cls: "ap-badge--neutral" };
      const meta = verifiedBadgeForEvent(ev, baseMeta);
      const badgeEl = meta.trust
        ? `<button type="button" class="ap-badge ${meta.cls} trust-clickable" data-trust-explainer="${meta.trust}" title="What does ${meta.label} mean?">${meta.glyph} ${escapeHtml(meta.label)}</button>`
        : `<span class="ap-badge ${meta.cls}">${meta.glyph} ${escapeHtml(meta.label)}</span>`;
      const isNonT0 = ev.action === "verified" && (ev.trust_level === "T3_STATIC" || ev.trust_level === "UNVERIFIED");
      const upgradeBtn = isNonT0 && ev.lean_code
        ? `<button type="button" class="ghost-btn btn-sm ap-verify-btn" data-ap-upgrade-seq="${ev.seq}">Verify in Lean 4 (T0)</button>`
        : "";
      const codeBlock = ev.lean_code
        ? `<details class="ap-ev-code"><summary>Lean 4 code${ev.const_name ? ` (${escapeHtml(ev.const_name)})` : ""}</summary><pre class="code-pre"><code>${escapeHtml(ev.lean_code)}</code></pre></details>`
        : "";
      const metricTag = ev.metric_value != null ? `<span class="ap-badge ap-badge--emerald mono">L=${ev.metric_value}</span>` : "";
      const defTag = ev.action === "synthesize" && ev.const_name
        ? `<span class="ap-def-pill mono">def</span>`
        : "";
      const kmTag = ev.kernel_ms != null && ev.kernel_ms > 0 ? `<span class="mono ap-ev-ms">${escapeHtml(formatMs(ev.kernel_ms))}</span>` : "";
      return `
        <div class="ap-ev-item">
          <div class="ap-ev-top">
            ${badgeEl}
            <strong class="ap-ev-team">${escapeHtml(ev.team_label)}</strong>
            <span class="mono ap-ev-round">R${ev.round} · W=${formatCompactNumber(ev.effective_work_w || 0)}</span>
            ${ev.model ? `<span class="ap-model-pill">${escapeHtml(ev.model.replace("Gemini 4 ", "").replace("Claude ", "").replace("GPT-6.3-", ""))}</span>` : ""}
            ${defTag}
            ${metricTag}
            ${kmTag}
            ${upgradeBtn}
          </div>
          <div class="ap-ev-title">${renderInlineRichSafe(ev.title || "")}</div>
          ${ev.detail ? `<div class="ap-ev-detail">${renderInlineRichSafe(ev.detail)}</div>` : ""}
          ${codeBlock}
        </div>
      `;
    })
    .join("");
}

function renderLivePanels() {
  syncRunButtons();
  renderActivityBar();
  renderKpis();
  renderSolutionAndContinuePanels();
  renderScalingChart();
  renderTeamsGrid();
  renderFeed();
}

function handleStreamEvent(eventName, data) {
  switch (eventName) {
    case "autopilot.start":
      ap.runId = data.run_id || "";
      ap.challenge = data.challenge || null;
      for (const t of data.teams || []) ap.teams.set(t.team_id, t);
      break;
    case "autopilot.resumed":
      if (data.run_id) ap.runId = data.run_id;
      for (const t of data.teams || []) ap.teams.set(t.team_id, t);
      break;
    case "autopilot.activity":
      if (data?.team_id) {
        if (data.team_id !== "system") {
          ap.activities.delete("system");
        }
        ap.activities.set(data.team_id, { ...data, _at: Date.now() });
      }
      break;
    case "autopilot.team":
      if (data?.team_id) ap.teams.set(data.team_id, data);
      break;
    case "autopilot.work_point":
      ap.points.push(data);
      break;
    case "autopilot.event":
      ap.events.push(data);
      break;
    case "autopilot.done":
      ap.summary = data;
      ap.activities.clear();
      if (data.run_id) ap.runId = data.run_id;
      for (const t of data.teams || []) ap.teams.set(t.team_id, t);
      break;
    case "error":
      ap.error = data?.message || "Autopilot error";
      ap.callbacks.showToast(ap.error, "error");
      break;
  }
  scheduleRender();
}

function buildRunPayload() {
  const challengeId = ap.selectedChallengeId;
  const customProblem = (ap.dom.apProblemInput?.value || "").trim();
  const teamCount = readCountControl(ap.dom.apTeamCount, ap.dom.apTeamCustom, 1, 10, 2);
  const maxRounds = readCountControl(ap.dom.apMaxRounds, ap.dom.apRoundsCustom, 1, 50, 6);
  return {
    challenge_id: challengeId,
    custom_problem: challengeId === "custom" ? customProblem : "",
    mode: ap.mode,
    verification_mode: ap.verificationMode,
    team_count: teamCount,
    max_rounds: maxRounds,
    max_work_tokens: Math.max(32000, teamCount * 16000),
    models: getSelectedModels(),
    reviewer_model: ap.dom.apReviewerModel?.value || "fable",
    enable_refresh: Boolean(ap.dom.apToggleRefresh?.checked),
    enable_outside_review: Boolean(ap.dom.apToggleReview?.checked),
    enable_escalation: Boolean(ap.dom.apToggleEscalate?.checked),
    include_solo_baseline: Boolean(ap.dom.apToggleSolo?.checked),
    verified_only: Boolean(ap.state.verifiedOnly),
    model_overrides: { ...ap.state.modelOverrides },
  };
}

export function syncAutopilotAuthUI() {
  const signedIn = Boolean(ap.state?.gigaleanSession?.token && ap.state?.gigaleanSession?.profile?.handle);
  ap.dom?.apJobsMineWrap?.classList.toggle("hidden", !signedIn);
  if (!signedIn && ap.dom?.apJobsMineToggle) {
    ap.dom.apJobsMineToggle.checked = false;
  }
}

export function refreshAutopilotJobs() {
  syncAutopilotAuthUI();
  return refreshJobsList();
}

async function refreshJobsList() {
  const listEl = ap.dom?.apJobsList;
  const countEl = ap.dom?.apJobsCount;
  if (!listEl) return;
  syncAutopilotAuthUI();
  const glToken = ap.state?.gigaleanSession?.token || "";
  const mineOnly = Boolean(glToken && ap.dom?.apJobsMineToggle?.checked);
  try {
    const jobs = await listAutopilotJobs(25, { owner: mineOnly ? "me" : "", token: glToken });
    if (countEl) countEl.textContent = String(jobs.length);
    if (!jobs.length) {
      listEl.innerHTML = mineOnly
        ? '<div class="dag-empty">No durable background jobs owned by your GigaLean profile yet.</div>'
        : '<div class="dag-empty">No durable background jobs yet.</div>';
      return;
    }
    listEl.innerHTML = jobs
      .map((j) => {
        const status = String(j.status || "paused");
        const statusCls = `ap-job-status ap-job-status--${escapeHtml(status)}`;
        const maxTeamRounds = Math.max(0, ...(j.teams || []).map((t) => t.rounds || 0));
        const t4Total = (j.t4_passed_count || 0) + (j.t4_falsified_count || 0);
        const canPause = status === "running";
        const canResume = status === "paused" || status === "budget_exhausted" || status === "stopped";
        const canStop = status === "running" || status === "paused";
        const shortId = escapeHtml(String(j.run_id || "").slice(0, 12));
        const ownerTag = j.owner_handle
          ? `<span class="ap-job-owner mono">@${escapeHtml(j.owner_handle)}</span>`
          : "";
        return `
          <div class="ap-job-row" data-job-id="${escapeHtml(j.run_id)}">
            <div class="ap-job-main">
              <div class="ap-job-head">
                <strong class="ap-job-title">${escapeHtml(j.title || j.challenge_id)}</strong>
                <span class="${statusCls}">${escapeHtml(status)}</span>
                <span class="ap-badge ap-badge--neutral mono">${escapeHtml(j.verification_mode || "verify")}</span>
                ${ownerTag}
                <span class="mono ap-ev-ms">${shortId}</span>
              </div>
              <div class="ap-job-meta mono">
                <span>R${maxTeamRounds}/${j.max_rounds || 0}</span>
                <span>T0: ${j.total_verified_blocks || 0}</span>
                <span>T4: ${t4Total} (${j.t4_passed_count || 0}✓/${j.t4_falsified_count || 0}⊘)</span>
                <span>Promoted: ${j.promoted_count || 0}</span>
                <span>W: ${formatCompactNumber(j.total_effective_work_w || 0)}</span>
                <span>Horizon: ${j.max_hours || 24}h</span>
              </div>
            </div>
            <div class="ap-job-actions">
              <button type="button" class="ghost-btn btn-sm" data-job-action="attach" data-job-id="${escapeHtml(j.run_id)}">Attach</button>
              ${canPause ? `<button type="button" class="ghost-btn btn-sm" data-job-action="pause" data-job-id="${escapeHtml(j.run_id)}">Pause</button>` : ""}
              ${canResume ? `<button type="button" class="ghost-btn btn-sm" data-job-action="resume" data-job-id="${escapeHtml(j.run_id)}">Resume</button>` : ""}
              <button type="button" class="ghost-btn btn-sm" data-job-action="promote" data-job-id="${escapeHtml(j.run_id)}">Promote T0</button>
              ${canStop ? `<button type="button" class="ghost-btn btn-sm" data-job-action="stop" data-job-id="${escapeHtml(j.run_id)}">Stop</button>` : ""}
            </div>
          </div>
        `;
      })
      .join("");
  } catch (err) {
    listEl.innerHTML = `<div class="dag-empty">Could not load jobs: ${escapeHtml(err.message || "error")}</div>`;
  }
}

async function attachJob(runId) {
  if (!runId) return;
  if (ap.abortController) {
    ap.abortController.abort();
    ap.abortController = null;
  }
  ap.running = true;
  ap.error = null;
  ap.summary = null;
  ap.runId = runId;
  ap.isBackgroundJob = true;
  ap.challenge = null;
  ap.teams.clear();
  ap.points = [];
  ap.events = [];
  ap.activities.clear();
  ap.explainerText = "";
  ap.dom.apExplainerCard?.classList.add("hidden");
  ap.abortController = new AbortController();
  startActivityTimer();
  renderLivePanels();

  try {
    await streamAutopilotJobEvents(runId, 0, handleStreamEvent, ap.abortController.signal);
  } catch (err) {
    if (err.name === "AbortError") {
      ap.error = "Detached";
    } else {
      ap.error = err.message || "Job event stream failed";
      ap.callbacks.showToast(ap.error, "error");
    }
  } finally {
    ap.running = false;
    ap.abortController = null;
    stopActivityTimer();
    renderLivePanels();
    refreshJobsList();
  }
}

async function startBackgroundJob() {
  if (ap.running) return;
  const challengeId = ap.selectedChallengeId;
  const customProblem = (ap.dom.apProblemInput?.value || "").trim();
  if (challengeId === "custom" && ap.mode === "kernel_demo") {
    ap.callbacks.showToast("Custom problems require Live LLM Agents mode", "warn");
    return;
  }
  if (challengeId === "custom" && !customProblem) {
    ap.callbacks.showToast("Enter a math or physics problem first", "warn");
    ap.dom.apProblemInput?.focus();
    return;
  }
  const base = buildRunPayload();
  const payload = {
    ...base,
    max_hours: Number(ap.dom.apJobHours?.value || 24),
    enable_t4_synthesis: Boolean(ap.dom.apToggleT4?.checked),
    auto_publish_gigalean: Boolean(ap.dom.apToggleAutopromote?.checked),
  };
  try {
    if (ap.dom.apBgStartBtn) ap.dom.apBgStartBtn.disabled = true;
    const glToken = ap.state?.gigaleanSession?.token || "";
    const job = await createAutopilotJob(payload, getAutopilotApiKeys(), glToken);
    if (ap.dom.apJobsPanel) ap.dom.apJobsPanel.open = true;
    ap.callbacks.showToast(`Started durable job ${String(job.run_id || "").slice(0, 12)}`, "success");
    await refreshJobsList();
    attachJob(job.run_id);
  } catch (err) {
    ap.callbacks.showToast(err.message || "Could not start background job", "error");
  } finally {
    if (ap.dom.apBgStartBtn) ap.dom.apBgStartBtn.disabled = ap.running;
  }
}

async function handleJobAction(action, runId, btn) {
  if (!runId) return;
  const glToken = ap.state?.gigaleanSession?.token || "";
  try {
    if (action === "attach") {
      await attachJob(runId);
      return;
    }
    if (btn) btn.disabled = true;
    if (action === "pause") {
      await pauseAutopilotJob(runId, glToken);
      ap.callbacks.showToast("Pause requested", "success");
      await refreshJobsList();
    } else if (action === "resume") {
      await resumeAutopilotJob(runId, {}, getAutopilotApiKeys(), glToken);
      ap.callbacks.showToast("Job resumed", "success");
      await refreshJobsList();
      attachJob(runId);
    } else if (action === "promote") {
      const recs = await promoteJob(runId, getAutopilotApiKeys(), glToken);
      const count = Array.isArray(recs) ? recs.length : 0;
      ap.callbacks.showToast(
        count ? `Processed ${count} promotion candidate(s)` : "No new qualifying T0 blocks to promote",
        count ? "success" : "warn"
      );
      await refreshJobsList();
    } else if (action === "stop") {
      await stopAutopilotJob(runId, glToken);
      ap.callbacks.showToast("Job stopped", "warn");
      await refreshJobsList();
    }
  } catch (err) {
    ap.callbacks.showToast(err.message || `Job ${action} failed`, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function startRun() {
  if (ap.running) return;
  const challengeId = ap.selectedChallengeId;
  const customProblem = (ap.dom.apProblemInput?.value || "").trim();
  if (challengeId === "custom" && ap.mode === "kernel_demo") {
    ap.callbacks.showToast("Custom problems require Live LLM Agents mode", "warn");
    return;
  }
  if (challengeId === "custom" && !customProblem) {
    ap.callbacks.showToast("Enter a math or physics problem first", "warn");
    ap.dom.apProblemInput?.focus();
    return;
  }

  ap.running = true;
  ap.error = null;
  ap.summary = null;
  ap.runId = "";
  ap.isBackgroundJob = false;
  ap.challenge = null;
  ap.teams.clear();
  ap.points = [];
  ap.events = [];
  ap.activities.clear();
  ap.activities.set("system", {
    team_id: "system",
    team_label: "Orchestrator",
    phase: "starting",
    detail: "Launching self-driving teams…",
    elapsed_ms: 0,
    _at: Date.now(),
  });
  ap.explainerText = "";
  ap.dom.apExplainerCard?.classList.add("hidden");
  ap.abortController = new AbortController();
  startActivityTimer();
  renderLivePanels();

  const payload = buildRunPayload();

  try {
    await streamAutopilot(payload, getAutopilotApiKeys(), handleStreamEvent, ap.abortController.signal);
  } catch (err) {
    if (err.name === "AbortError") {
      ap.error = "Stopped";
      ap.callbacks.showToast("Self-driving run stopped", "warn");
    } else {
      ap.error = err.message || "Autopilot stream failed";
      ap.callbacks.showToast(ap.error, "error");
    }
  } finally {
    ap.running = false;
    ap.abortController = null;
    stopActivityTimer();
    renderLivePanels();
  }
}

async function continueRun() {
  if (ap.running) return;
  if (!ap.runId) {
    ap.callbacks.showToast("Start a self-driving run first before continuing", "warn");
    return;
  }

  const extraRounds = readCountControl(ap.dom.apExtraRounds, ap.dom.apExtraRoundsCustom, 1, 30, 4);
  const extraWorkTokens = Number(ap.dom.apExtraBudget?.value || 24000);
  const payload = {
    run_id: ap.runId,
    extra_rounds: extraRounds,
    extra_work_tokens: extraWorkTokens,
    steering_note: (ap.dom.apSteerInput?.value || "").trim(),
    force_refresh: Boolean(ap.dom.apContinueRefresh?.checked),
    force_outside_review: Boolean(ap.dom.apContinueReview?.checked),
    add_subgoal_title: (ap.dom.apAddSgTitle?.value || "").trim(),
    add_subgoal_statement: (ap.dom.apAddSgStmt?.value || "").trim(),
    models: getSelectedModels(),
    reviewer_model: ap.dom.apReviewerModel?.value || "fable",
    verification_mode: ap.verificationMode,
    model_overrides: { ...ap.state.modelOverrides },
  };

  if (ap.isBackgroundJob) {
    const glToken = ap.state?.gigaleanSession?.token || "";
    try {
      if (ap.dom.apContinueBtn) ap.dom.apContinueBtn.disabled = true;
      await resumeAutopilotJob(ap.runId, payload, getAutopilotApiKeys(), glToken);
      if (ap.dom.apSteerInput) ap.dom.apSteerInput.value = "";
      if (ap.dom.apAddSgTitle) ap.dom.apAddSgTitle.value = "";
      if (ap.dom.apAddSgStmt) ap.dom.apAddSgStmt.value = "";
      ap.callbacks.showToast(`Authorized +${extraRounds} rounds on durable job`, "success");
      await refreshJobsList();
      ap.dom.apActivityBar?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      await attachJob(ap.runId);
    } catch (err) {
      ap.error = err.message || "Could not resume durable job";
      ap.callbacks.showToast(ap.error, "error");
    } finally {
      if (ap.dom.apContinueBtn) ap.dom.apContinueBtn.disabled = ap.running;
    }
    return;
  }

  ap.running = true;
  ap.error = null;
  ap.activities.clear();
  ap.activities.set("system", {
    team_id: "system",
    team_label: "Orchestrator",
    phase: "starting",
    detail: `Authorizing +${extraRounds} rounds (+${formatCompactNumber(extraWorkTokens)} W)…`,
    elapsed_ms: 0,
    _at: Date.now(),
  });
  ap.abortController = new AbortController();
  startActivityTimer();
  renderLivePanels();
  ap.dom.apActivityBar?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  ap.callbacks.showToast(`Authorizing +${extraRounds} rounds…`, "info");

  try {
    await streamAutopilotContinue(payload, getAutopilotApiKeys(), handleStreamEvent, ap.abortController.signal);
    if (ap.dom.apSteerInput) ap.dom.apSteerInput.value = "";
    if (ap.dom.apAddSgTitle) ap.dom.apAddSgTitle.value = "";
    if (ap.dom.apAddSgStmt) ap.dom.apAddSgStmt.value = "";
  } catch (err) {
    if (err.name === "AbortError") {
      ap.error = "Stopped";
      ap.callbacks.showToast("Continuation stopped", "warn");
    } else {
      ap.error = err.message || "Continue stream failed";
      ap.callbacks.showToast(ap.error, "error");
    }
  } finally {
    ap.running = false;
    ap.abortController = null;
    stopActivityTimer();
    renderLivePanels();
  }
}

async function explainSolution(teamId = "") {
  const team = teamId ? ap.teams.get(teamId) : pickPrimaryTeam();
  if (!team) {
    ap.callbacks.showToast("Run a session with verified blocks first", "warn");
    return;
  }
  if (ap.explainAbort) ap.explainAbort.abort();
  ap.explainAbort = new AbortController();
  ap.explaining = true;
  ap.explainerText = "";
  ap.explainerMeta = "";
  ap.dom.apExplainerCard?.classList.remove("hidden");
  ap.dom.apExplainerTitle.textContent = `Full Solution Walkthrough — ${team.label}`;
  ap.dom.apExplainerMeta.textContent = "Generating start-to-finish explanation…";
  ap.dom.apExplainerBody.innerHTML = '<span class="streaming-placeholder"><span class="spinner"></span>Reading verified .olean DAG in topological order…</span>';
  ap.dom.apExplainerCard?.scrollIntoView({ behavior: "smooth", block: "nearest" });

  let renderPending = false;
  const paint = () => {
    renderPending = false;
    renderRichContent(ap.dom.apExplainerBody, ap.explainerText, { streaming: ap.explaining });
  };

  try {
    await streamAutopilotExplain(
      {
        run_id: ap.runId || "",
        session_id: team.session_id,
        team_id: team.team_id,
        model: ap.dom.apReviewerModel?.value || "fable",
        model_override: ap.state.modelOverrides?.[ap.dom.apReviewerModel?.value || "fable"] || null,
      },
      getAutopilotApiKeys(),
      (ev, data) => {
        if (ev === "explain.delta") {
          ap.explainerText += data.text || "";
          if (!renderPending) {
            renderPending = true;
            requestAnimationFrame(paint);
          }
        } else if (ev === "explain.done") {
          ap.explainerText = data.text || ap.explainerText;
          ap.explainerMeta = `${data.model || "Walkthrough"} · ${data.source === "llm" ? "Live LLM" : "Kernel-verified deterministic"} · ${data.active_count || 0} T0 blocks · scope ${(data.scope_sha256 || "").slice(0, 12)}`;
          ap.dom.apExplainerMeta.textContent = ap.explainerMeta;
        } else if (ev === "error") {
          ap.callbacks.showToast(data.message || "Could not explain solution", "error");
        }
      },
      ap.explainAbort.signal
    );
  } catch (err) {
    if (err.name !== "AbortError") {
      ap.dom.apExplainerMeta.textContent = err.message || "Explanation failed";
      ap.callbacks.showToast(err.message || "Explanation failed", "error");
    }
  } finally {
    ap.explaining = false;
    ap.explainAbort = null;
    if (ap.explainerText) paint();
  }
}

async function exportAutoresearch(format) {
  const team = pickPrimaryTeam();
  if (!team) {
    ap.callbacks.showToast("Nothing to export yet", "warn");
    return;
  }
  const slug = (ap.challenge?.id || "autoresearch").replace(/[^a-z0-9_-]/gi, "-");
  let dag = null;
  try {
    dag = await fetchDag(team.session_id);
  } catch {
    dag = { session_id: team.session_id, nodes: [], edges: [], active_count: 0 };
  }
  if (format === "lean") {
    const lean = buildLeanBundleFromDag(dag, `${ap.challenge?.title || "Proof"} — ${team.label}`);
    downloadFile(`${slug}-${team.team_id}.lean`, lean, "text/plain;charset=utf-8");
    ap.callbacks.showToast("Exported topological Lean 4 file", "success");
    return;
  }
  if (format === "json") {
    const bundle = {
      run_id: ap.runId,
      challenge: ap.challenge,
      summary: ap.summary,
      teams: Array.from(ap.teams.values()),
      work_points: ap.points,
      events: ap.events,
      primary_dag: dag,
    };
    downloadFile(`${slug}-${team.team_id}.json`, JSON.stringify(bundle, null, 2), "application/json");
    ap.callbacks.showToast("Exported audit JSON bundle", "success");
    return;
  }
  // markdown paper draft
  const parts = [
    `# ${ap.challenge?.title || "Self-Driving VBM Proof"} (${team.label})`,
    "",
    `**Problem:** ${ap.challenge?.problem || ""}`,
    `**Session:** \`${team.session_id}\` · **Scope SHA-256:** \`${dag.scope_sha256 || "n/a"}\` · **Active T0:** ${dag.active_count || 0} · **Effective Work W:** ${team.effective_work_w || 0} tok`,
    "",
  ];
  if (ap.explainerText) {
    parts.push(ap.explainerText, "");
  } else {
    parts.push("## Verified Blocks (Topological Order)", "");
    for (const n of topoSortNodes(dag.nodes || [])) {
      parts.push(`### \`${n.const_name}\``, `- Model: ${n.proved_by_model || "kernel"} · Deps: ${(n.direct_dep_names || []).join(", ") || "none"} · Receipt: \`${(n.olean_sha256 || "").slice(0, 12)}\``, "", "```lean", (n.lean_code || "").trim(), "```", "");
    }
  }
  parts.push("## Scaling Log", "");
  for (const ev of ap.events.slice(0, 120)) {
    parts.push(`- **R${ev.round}** [${ev.team_label}] \`${ev.action}\` (W=${ev.effective_work_w}): ${ev.title}${ev.detail ? ` — ${ev.detail}` : ""}`);
  }
  downloadFile(`${slug}-${team.team_id}-paper.md`, parts.join("\n"), "text/markdown;charset=utf-8");
  ap.callbacks.showToast("Exported paper draft (.md)", "success");
}

function wireCustomSelect(selectEl, customEl) {
  if (!selectEl || !customEl) return;
  const sync = () => {
    const isCustom = selectEl.value === "custom";
    customEl.classList.toggle("hidden", !isCustom);
    if (isCustom) customEl.focus();
  };
  selectEl.addEventListener("change", sync);
}

export function initAutopilot({ dom, state, callbacks }) {
  ap.dom = dom;
  ap.state = state;
  ap.callbacks = callbacks;

  wireCustomSelect(dom.apTeamCount, dom.apTeamCustom);
  wireCustomSelect(dom.apMaxRounds, dom.apRoundsCustom);
  wireCustomSelect(dom.apExtraRounds, dom.apExtraRoundsCustom);

  dom.apStartBtn?.addEventListener("click", () => startRun());
  dom.apBgStartBtn?.addEventListener("click", () => startBackgroundJob());
  dom.apJobsRefreshBtn?.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    refreshJobsList();
  });
  dom.apJobsMineWrap?.addEventListener("click", (ev) => {
    ev.stopPropagation();
  });
  dom.apJobsMineToggle?.addEventListener("change", (ev) => {
    ev.stopPropagation();
    refreshJobsList();
  });
  dom.apJobsList?.addEventListener("click", (ev) => {
    const btn = ev.target.closest?.("[data-job-action]");
    if (!btn) return;
    handleJobAction(btn.dataset.jobAction, btn.dataset.jobId, btn);
  });
  dom.apStopBtn?.addEventListener("click", () => {
    if (ap.abortController) ap.abortController.abort();
  });
  dom.apContinueBtn?.addEventListener("click", () => continueRun());
  dom.apWireToggle?.addEventListener("click", () => {
    ap.wireOpen = !ap.wireOpen;
    dom.apWireToggle.textContent = ap.wireOpen ? "Hide Wire" : "Show Wire";
    renderActivityBar();
  });

  dom.apExplainBtn?.addEventListener("click", () => explainSolution(""));
  dom.apExportMdBtn?.addEventListener("click", () => exportAutoresearch("md"));
  dom.apExportLeanBtn?.addEventListener("click", () => exportAutoresearch("lean"));
  dom.apExportJsonBtn?.addEventListener("click", () => exportAutoresearch("json"));
  dom.apPublishBtn?.addEventListener("click", () => {
    const team = pickPrimaryTeam();
    if (!team) {
      callbacks.showToast("No verified team store to publish yet", "warn");
      return;
    }
    callbacks.openPublishModal(
      team.session_id,
      `${ap.challenge?.title || "Verified Proof"} — ${team.label}`,
      ap.challenge?.problem || ""
    );
  });

  dom.apExplainerCloseBtn?.addEventListener("click", () => dom.apExplainerCard?.classList.add("hidden"));
  dom.apExplainerCopyBtn?.addEventListener("click", () => {
    if (!ap.explainerText) return;
    navigator.clipboard?.writeText(ap.explainerText).then(
      () => callbacks.showToast("Copied walkthrough Markdown", "success"),
      () => callbacks.showToast("Clipboard unavailable", "warn")
    );
  });
  dom.apExplainerDownloadBtn?.addEventListener("click", () => {
    if (!ap.explainerText) return;
    const slug = (ap.challenge?.id || "solution").replace(/[^a-z0-9_-]/gi, "-");
    downloadFile(`${slug}-walkthrough.md`, ap.explainerText, "text/markdown;charset=utf-8");
    callbacks.showToast("Downloaded walkthrough (.md)", "success");
  });

  dom.apProblemInput?.addEventListener("input", () => {
    dom.apProblemInput.dataset.dirty = "1";
  });

  document.querySelectorAll("[data-ap-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.apMode;
      if (next === "kernel_demo" && ap.selectedChallengeId === "custom") {
        callbacks.showToast("Custom problem runs in Live LLM Agents mode", "warn");
        return;
      }
      ap.mode = next;
      syncModeUI();
    });
  });

  document.querySelectorAll("[data-ap-verify]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ap.verificationMode = btn.dataset.apVerify === "fast" ? "fast" : "verify";
      syncModeUI();
    });
  });

  dom.apFeed?.addEventListener("click", async (ev) => {
    const btn = ev.target.closest?.("[data-ap-upgrade-seq]");
    if (!btn) return;
    const seq = Number(btn.dataset.apUpgradeSeq);
    const entry = ap.events.find((e) => e.seq === seq);
    const team = entry ? ap.teams.get(entry.team_id) : null;
    if (!entry || !entry.lean_code || !team?.session_id) return;
    btn.disabled = true;
    btn.textContent = "Verifying…";
    try {
      const res = await verifyClaim(
        {
          session_id: team.session_id,
          title: entry.title || entry.const_name || "Autoresearch lemma",
          const_name: entry.const_name || "",
          lean_code: entry.lean_code,
          use_global_cache: Boolean(ap.state.useGlobalCache),
        },
        getAutopilotApiKeys()
      );
      if (res?.claim && (res.claim.trust_level === "T0_KERNEL" || res.claim.trust_level === "T0_CACHED")) {
        entry.trust_level = res.claim.trust_level;
        entry.kernel_ms = res.claim.kernel_ms ?? res.claim.elapsed_ms ?? entry.kernel_ms;
        entry.const_name = res.claim.const_name || entry.const_name;
        entry.detail = `Upgraded to ${res.claim.trust_level} via Lean 4.37.1 kernel`;
        if (res.dag) {
          team.verified_count = res.dag.active_count;
          team.withdrawn_count = res.dag.withdrawn_count;
        }
        ap.callbacks.showToast(`Kernel verified ${entry.const_name}`, "success");
        renderLivePanels();
      } else {
        const msg = res?.claim?.diagnostic || res?.error || "Kernel rejected candidate";
        ap.callbacks.showToast(msg, "error");
        btn.disabled = false;
        btn.textContent = "Retry Verify (T0)";
      }
    } catch (err) {
      ap.callbacks.showToast(err.message || "Kernel verification failed", "error");
      btn.disabled = false;
      btn.textContent = "Retry Verify (T0)";
    }
  });

  document.querySelectorAll("[data-ap-xaxis]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ap.xAxis = btn.dataset.apXaxis;
      document.querySelectorAll("[data-ap-xaxis]").forEach((b) => {
        b.classList.toggle("is-active", b.dataset.apXaxis === ap.xAxis);
      });
      renderScalingChart();
    });
  });

  syncModeUI();
  syncRunButtons();
}
