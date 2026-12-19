/**
 * Self-Driving VBM Autoresearch Studio (Nonlinearity Scaling Laws x VBM v8 x GigaLean).
 */

import { streamAutopilot } from "./api.js";
import { escapeHtml, formatCompactNumber, formatMs, renderInlineRichSafe } from "./render.js";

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
  verified: { glyph: "✓", label: "T0 Verified", cls: "ap-badge--emerald" },
  rejected: { glyph: "×", label: "Rejected", cls: "ap-badge--red" },
  refresh: { glyph: "↻", label: "Clean Refresh", cls: "ap-badge--cyan" },
  outside_review: { glyph: "◎", label: "Outside Review", cls: "ap-badge--amber" },
  escalate: { glyph: "↑", label: "Escalate", cls: "ap-badge--violet" },
  withdraw: { glyph: "⊘", label: "VBM Withdraw", cls: "ap-badge--amber" },
  relay: { glyph: "⇄", label: "Cross-Model Relay", cls: "ap-badge--sky" },
  solved: { glyph: "★", label: "Solved", cls: "ap-badge--emerald" },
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
  selectedChallengeId: "henon-radius",
  mode: "kernel_demo",
  xAxis: "w", // "w" (effective work) | "round"
  challenge: null,
  teams: new Map(),
  points: [],
  events: [],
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

function scheduleRender() {
  if (ap.renderQueued) return;
  ap.renderQueued = true;
  requestAnimationFrame(() => {
    ap.renderQueued = false;
    renderLivePanels();
  });
}

function getSelectedModels() {
  const d = ap.dom;
  const out = [];
  if (d.apModelFable?.checked) out.push("fable");
  if (d.apModelNeon?.checked) out.push("neon");
  if (d.apModelAstra?.checked) out.push("astra");
  return out.length ? out : ["fable"];
}

function anyModelReady() {
  const s = ap.state;
  const h = s?.health?.models || {};
  const keys = s?.apiKeys || {};
  return (
    Boolean(h.fable?.ready || keys.anthropic) ||
    Boolean(h.neon?.ready || keys.gemini) ||
    Boolean(h.astra?.ready || keys.openai)
  );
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
    btn.addEventListener("click", () => {
      selectChallenge(btn.dataset.apChallenge);
    });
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
        ? "Describe a mathematical theorem, inequality, or physics conjecture to decompose and verify in Lean 4.36…"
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
  if (ap.dom.apModeHint) {
    if (ap.mode === "kernel_demo") {
      ap.dom.apModeHint.textContent = "Runs real Lean 4.36 kernel, .olean admission, stalls & withdrawals with zero API keys";
    } else if (anyModelReady()) {
      ap.dom.apModeHint.textContent = "Live autonomous multi-model proof search via your CLI subscription or API key";
    } else {
      ap.dom.apModeHint.textContent = "No LLM ready yet — add an API key in Settings, run local CLI, or use Zero-Key Kernel Demo";
    }
  }
}

function syncRunButtons() {
  if (!ap.dom) return;
  ap.dom.apStartBtn.classList.toggle("hidden", ap.running);
  ap.dom.apStopBtn.classList.toggle("hidden", !ap.running);
  ap.dom.autopilotDot?.classList.toggle("is-running", ap.running);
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

export function openAutopilotDrawer(challengeId = "") {
  if (challengeId) {
    selectChallenge(challengeId);
  }
  ap.callbacks.closeAllOverlays();
  ap.dom.backdrop.classList.remove("hidden");
  ap.dom.autopilotDrawer.classList.remove("hidden");
  renderAutopilotChallenges();
  renderLivePanels();
}

function renderKpis() {
  const teams = Array.from(ap.teams.values());
  const nonSolo = teams.filter((t) => !t.is_solo);
  const totalW = teams.reduce((acc, t) => acc + (t.effective_work_w || 0), 0);
  const totalIn = teams.reduce((acc, t) => acc + (t.input_tokens || 0), 0);
  const totalT0 = teams.reduce((acc, t) => acc + (t.verified_count || 0), 0);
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
  ap.dom.apKpiT0.textContent = String(totalT0);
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
    yMax = yMax + Math.max(1, (yMax - yMin) * 0.08);
  } else {
    yMax = Math.ceil(yMax);
  }

  const sx = (x) => padL + (x / (maxX || 1)) * pw;
  const sy = (y) => padT + ph - ((y - yMin) / (yMax - yMin || 1)) * ph;

  const svg = svgEl("svg", { class: "paper-svg ap-svg", viewBox: `0 0 ${width} ${height}`, role: "img" });

  // Horizontal grid
  for (let i = 0; i <= 4; i += 1) {
    const val = yMin + ((yMax - yMin) * i) / 4;
    const y = sy(val);
    svg.appendChild(svgEl("line", { x1: padL, y1: y, x2: padL + pw, y2: y, stroke: "var(--border-hairline)", "stroke-width": 1 }));
    svg.appendChild(
      svgEl("text", { x: padL - 7, y: y + 3.5, "text-anchor": "end", fill: "var(--text-muted)", "font-size": 10.5 }, val.toFixed(0))
    );
  }
  // X ticks
  for (let i = 0; i <= 4; i += 1) {
    const val = (maxX * i) / 4;
    const x = sx(val);
    const label = ap.xAxis === "w" ? formatCompactNumber(Math.round(val)) : `R${Math.round(val)}`;
    svg.appendChild(
      svgEl("text", { x, y: padT + ph + 15, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 10.5 }, label)
    );
  }
  svg.appendChild(svgEl("line", { x1: padL, y1: padT + ph, x2: padL + pw, y2: padT + ph, stroke: "var(--border-strong)", "stroke-width": 1 }));
  svg.appendChild(
    svgEl(
      "text",
      { x: padL + pw / 2, y: height - 4, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5 },
      ap.xAxis === "w" ? "Effective work W (newly generated tokens)" : "Round"
    )
  );
  svg.appendChild(
    svgEl(
      "text",
      { x: 13, y: padT + ph / 2, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5, transform: `rotate(-90 13 ${padT + ph / 2})` },
      isBound ? ch.metric_label.split("(")[0].trim() : "Verified subgoals"
    )
  );

  // Target floor line L*
  if (ch.target_metric != null) {
    const ty = sy(ch.target_metric);
    svg.appendChild(
      svgEl("line", {
        x1: padL, y1: ty, x2: padL + pw, y2: ty,
        stroke: "var(--accent-emerald)", "stroke-width": 1.2, "stroke-dasharray": "4 3", "stroke-opacity": 0.7,
      })
    );
    svg.appendChild(
      svgEl(
        "text",
        { x: padL + pw - 4, y: ty - 4, "text-anchor": "end", fill: "var(--accent-emerald)", "font-size": 9.8, "font-weight": 600 },
        isBound ? `L* = ${ch.target_metric}` : `Target = ${ch.target_metric}`
      )
    );
  }

  // Group points by team
  const teamOrder = Array.from(ap.teams.values());
  let legendY = padT + 10;
  let nonSoloIdx = 0;
  for (const team of teamOrder) {
    const color = teamColor(team, nonSoloIdx);
    if (!team.is_solo) nonSoloIdx += 1;

    const pts = validPoints
      .filter((p) => p.team_id === team.team_id)
      .sort((a, b) => getX(a) - getX(b));
    if (pts.length) {
      const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${sx(getX(p)).toFixed(1)},${sy(getY(p)).toFixed(1)}`).join(" ");
      const lineAttrs = { d, fill: "none", stroke: color, "stroke-width": team.is_solo ? 1.8 : 2.3 };
      if (team.is_solo) lineAttrs["stroke-dasharray"] = "5 4";
      svg.appendChild(svgEl("path", lineAttrs));

      for (const p of pts) {
        const meta = LEVER_META[p.event_kind];
        const isSpecial = ["refresh", "outside_review", "escalate", "solved"].includes(p.event_kind);
        const cx = sx(getX(p));
        const cy = sy(getY(p));
        const dot = svgEl("circle", {
          cx, cy, r: isSpecial ? 5.2 : 3.1,
          fill: isSpecial ? "var(--bg-surface)" : color,
          stroke: color, "stroke-width": isSpecial ? 1.8 : 1.1,
        });
        addTitle(
          dot,
          `${team.label} · R${p.round} · W=${p.effective_work_w} · ${meta?.label || p.event_kind} · ${isBound ? `L=${getY(p)}` : `${getY(p)}/${p.total_subgoals}`}`
        );
        svg.appendChild(dot);
        if (isSpecial && meta) {
          const g = svgEl("text", { x: cx, y: cy + 3.2, "text-anchor": "middle", fill: color, "font-size": 8.5, "font-weight": 700 }, meta.glyph);
          svg.appendChild(g);
        }
      }
    }

    // Legend item
    const lx = padL + pw + 12;
    svg.appendChild(
      svgEl("line", {
        x1: lx, y1: legendY, x2: lx + 14, y2: legendY,
        stroke: color, "stroke-width": 2.2,
        ...(team.is_solo ? { "stroke-dasharray": "4 3" } : {}),
      })
    );
    const valTag = team.best_metric != null && isBound
      ? ` (${team.best_metric})`
      : team.solved ? " (★)" : "";
    svg.appendChild(
      svgEl("text", { x: lx + 19, y: legendY + 3.5, fill: "var(--text-secondary)", "font-size": 10.5 }, `${team.label}${valTag}`)
    );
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
            <button type="button" class="ghost-btn btn-sm" data-ap-inspect="${escapeHtml(t.session_id)}" data-ap-label="${escapeHtml(t.label)}">Inspect Team DAG</button>
            <button type="button" class="ghost-btn btn-sm" data-ap-adopt="${escapeHtml(t.session_id)}" data-ap-label="${escapeHtml(t.label)}">Continue in Chat</button>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll("[data-ap-inspect]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ap.callbacks.openTeamDag(btn.dataset.apInspect, btn.dataset.apLabel);
    });
  });
  grid.querySelectorAll("[data-ap-adopt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ap.callbacks.adoptTeamSession(btn.dataset.apAdopt, btn.dataset.apLabel);
    });
  });
}

function renderFeed() {
  const feed = ap.dom.apFeed;
  if (!feed) return;
  if (!ap.events.length) {
    feed.innerHTML = '<div class="dag-empty">Decision trail (refreshes, outside reviews, VBM withdrawals, cross-model relays, kernel verdicts) will stream here.</div>';
    return;
  }
  const items = [...ap.events].reverse().slice(0, 80);
  feed.innerHTML = items
    .map((ev) => {
      const meta = LEVER_META[ev.action] || { glyph: "•", label: ev.action, cls: "ap-badge--neutral" };
      const codeBlock = ev.lean_code
        ? `<details class="ap-ev-code"><summary>Lean 4 code${ev.const_name ? ` (${escapeHtml(ev.const_name)})` : ""}</summary><pre class="code-pre"><code>${escapeHtml(ev.lean_code)}</code></pre></details>`
        : "";
      const metricTag = ev.metric_value != null ? `<span class="ap-badge ap-badge--emerald mono">L=${ev.metric_value}</span>` : "";
      const kmTag = ev.kernel_ms != null ? `<span class="mono ap-ev-ms">${escapeHtml(formatMs(ev.kernel_ms))}</span>` : "";
      return `
        <div class="ap-ev-item">
          <div class="ap-ev-top">
            <span class="ap-badge ${meta.cls}">${meta.glyph} ${escapeHtml(meta.label)}</span>
            <strong class="ap-ev-team">${escapeHtml(ev.team_label)}</strong>
            <span class="mono ap-ev-round">R${ev.round} · W=${formatCompactNumber(ev.effective_work_w || 0)}</span>
            ${ev.model ? `<span class="ap-model-pill">${escapeHtml(ev.model.replace("Gemini 4 ", "").replace("Claude ", "").replace("GPT-6.3-", ""))}</span>` : ""}
            ${metricTag}
            ${kmTag}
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
  renderKpis();
  renderScalingChart();
  renderTeamsGrid();
  renderFeed();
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
  ap.challenge = null;
  ap.teams.clear();
  ap.points = [];
  ap.events = [];
  ap.abortController = new AbortController();
  renderLivePanels();

  const payload = {
    challenge_id: challengeId,
    custom_problem: challengeId === "custom" ? customProblem : "",
    mode: ap.mode,
    team_count: Number(ap.dom.apTeamCount?.value || 2),
    max_rounds: Number(ap.dom.apMaxRounds?.value || 6),
    max_work_tokens: 32000,
    models: getSelectedModels(),
    reviewer_model: ap.dom.apReviewerModel?.value || "fable",
    enable_refresh: Boolean(ap.dom.apToggleRefresh?.checked),
    enable_outside_review: Boolean(ap.dom.apToggleReview?.checked),
    enable_escalation: Boolean(ap.dom.apToggleEscalate?.checked),
    include_solo_baseline: Boolean(ap.dom.apToggleSolo?.checked),
    verified_only: Boolean(ap.state.verifiedOnly),
    model_overrides: { ...ap.state.modelOverrides },
  };

  try {
    await streamAutopilot(
      payload,
      ap.state.apiKeys,
      (eventName, data) => {
        switch (eventName) {
          case "autopilot.start":
            ap.challenge = data.challenge || null;
            for (const t of data.teams || []) {
              ap.teams.set(t.team_id, t);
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
            for (const t of data.teams || []) {
              ap.teams.set(t.team_id, t);
            }
            break;
          case "error":
            ap.error = data?.message || "Autopilot error";
            ap.callbacks.showToast(ap.error, "error");
            break;
        }
        scheduleRender();
      },
      ap.abortController.signal
    );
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
    renderLivePanels();
  }
}

export function initAutopilot({ dom, state, callbacks }) {
  ap.dom = dom;
  ap.state = state;
  ap.callbacks = callbacks;

  dom.apStartBtn?.addEventListener("click", () => startRun());
  dom.apStopBtn?.addEventListener("click", () => {
    if (ap.abortController) ap.abortController.abort();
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
