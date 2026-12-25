/**
 * Pure SVG layered DAG renderer for VBM session proof library.
 */

import { escapeHtml, formatMs } from "./render.js?v=20261219h";

const SVG_NS = "http://www.w3.org/2000/svg";

function shortConstName(name) {
  if (!name) return "Block";
  return name.replace(/^Stored\./, "");
}

export function shortModelLabel(model) {
  if (!model) return "";
  const lower = String(model).toLowerCase();
  if (lower.includes("fable") || lower.includes("claude")) return "Fable";
  if (lower.includes("astra") || lower.includes("gpt")) return "Astra";
  if (lower.includes("neon") || lower.includes("gemini")) return "Neon";
  return model.slice(0, 12);
}

function modelAccentColor(shortLabel) {
  if (shortLabel === "Fable") return "var(--accent-amber)";
  if (shortLabel === "Astra") return "var(--accent-violet)";
  if (shortLabel === "Neon") return "var(--accent-sky)";
  return "var(--accent-emerald)";
}

export function countCrossModelTransfers(dag) {
  const nodes = dag?.nodes || [];
  const edges = dag?.edges || [];
  const byId = new Map(nodes.map((n) => [n.block_id, n]));
  let count = 0;
  for (const e of edges) {
    const src = byId.get(e.source_id);
    const dst = byId.get(e.target_id);
    if (!src || !dst) continue;
    const sm = shortModelLabel(src.proved_by_model);
    const dm = shortModelLabel(dst.proved_by_model);
    if (sm && dm && sm !== dm) count += 1;
  }
  return count;
}

function truncateText(text, maxLen) {
  const s = String(text || "");
  return s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
}

/**
 * Compute topological layers (depth from roots) for nodes and directed edges.
 * Edges flow from source_id (dependency) -> target_id (dependent theorem).
 */
function computeLayeredLayout(nodes, edges) {
  const byId = new Map(nodes.map((n) => [n.block_id, n]));
  const inDegree = new Map();
  const children = new Map();
  const parents = new Map();

  for (const n of nodes) {
    inDegree.set(n.block_id, 0);
    children.set(n.block_id, []);
    parents.set(n.block_id, []);
  }

  for (const e of edges) {
    if (!byId.has(e.source_id) || !byId.has(e.target_id)) continue;
    children.get(e.source_id).push(e.target_id);
    parents.get(e.target_id).push(e.source_id);
    inDegree.set(e.target_id, (inDegree.get(e.target_id) || 0) + 1);
  }

  const queue = [];
  for (const n of nodes) {
    if ((inDegree.get(n.block_id) || 0) === 0) {
      queue.push(n.block_id);
    }
  }

  const depth = new Map();
  const visited = new Set();

  while (queue.length > 0) {
    const id = queue.shift();
    visited.add(id);
    const parentIds = parents.get(id) || [];
    let d = 0;
    for (const pid of parentIds) {
      d = Math.max(d, (depth.get(pid) || 0) + 1);
    }
    depth.set(id, d);

    for (const cid of children.get(id) || []) {
      const next = (inDegree.get(cid) || 1) - 1;
      inDegree.set(cid, next);
      if (next === 0) {
        queue.push(cid);
      }
    }
  }

  // Fallback for any node not reached (defensive against malformed cycles)
  for (const n of nodes) {
    if (!visited.has(n.block_id)) {
      depth.set(n.block_id, 0);
    }
  }

  const layers = new Map();
  for (const n of nodes) {
    const d = depth.get(n.block_id) || 0;
    if (!layers.has(d)) layers.set(d, []);
    layers.get(d).push(n);
  }

  const sortedDepths = Array.from(layers.keys()).sort((a, b) => a - b);
  for (const d of sortedDepths) {
    layers.get(d).sort((a, b) => (a.slot || 0) - (b.slot || 0));
  }

  const NODE_W = 196;
  const NODE_H = 62;
  const GAP_X = 22;
  const GAP_Y = 48;
  const PAD_X = 24;
  const PAD_Y = 22;

  let maxCols = 1;
  for (const d of sortedDepths) {
    maxCols = Math.max(maxCols, layers.get(d).length);
  }

  const width = Math.max(460, PAD_X * 2 + maxCols * NODE_W + (maxCols - 1) * GAP_X);
  const height = Math.max(
    180,
    PAD_Y * 2 + sortedDepths.length * NODE_H + Math.max(0, sortedDepths.length - 1) * GAP_Y
  );

  const positions = new Map();
  for (let rowIdx = 0; rowIdx < sortedDepths.length; rowIdx += 1) {
    const rowNodes = layers.get(sortedDepths[rowIdx]);
    const rowWidth = rowNodes.length * NODE_W + (rowNodes.length - 1) * GAP_X;
    const startX = (width - rowWidth) / 2;
    const y = PAD_Y + rowIdx * (NODE_H + GAP_Y);

    for (let colIdx = 0; colIdx < rowNodes.length; colIdx += 1) {
      const node = rowNodes[colIdx];
      positions.set(node.block_id, {
        x: startX + colIdx * (NODE_W + GAP_X),
        y,
        w: NODE_W,
        h: NODE_H,
        node,
      });
    }
  }

  return { width, height, positions };
}

/**
 * Compact serpentine layout for large graphs (>14 blocks) so 20- and 100-step
 * chains remain readable and interactive inside the DAG drawer.
 */
function computeSerpentineLayout(nodes, edges) {
  const byId = new Map(nodes.map((n) => [n.block_id, n]));
  const inDegree = new Map();
  const children = new Map();

  for (const n of nodes) {
    inDegree.set(n.block_id, 0);
    children.set(n.block_id, []);
  }
  for (const e of edges) {
    if (!byId.has(e.source_id) || !byId.has(e.target_id)) continue;
    children.get(e.source_id).push(e.target_id);
    inDegree.set(e.target_id, (inDegree.get(e.target_id) || 0) + 1);
  }

  const ready = nodes
    .filter((n) => (inDegree.get(n.block_id) || 0) === 0)
    .sort((a, b) => (a.slot || 0) - (b.slot || 0));
  const ordered = [];
  const seen = new Set();

  while (ready.length > 0) {
    const cur = ready.shift();
    if (seen.has(cur.block_id)) continue;
    seen.add(cur.block_id);
    ordered.push(cur);
    const nextReady = [];
    for (const cid of children.get(cur.block_id) || []) {
      const deg = (inDegree.get(cid) || 1) - 1;
      inDegree.set(cid, deg);
      if (deg === 0) {
        nextReady.push(byId.get(cid));
      }
    }
    if (nextReady.length > 0) {
      ready.push(...nextReady);
      ready.sort((a, b) => (a.slot || 0) - (b.slot || 0));
    }
  }
  for (const n of [...nodes].sort((a, b) => (a.slot || 0) - (b.slot || 0))) {
    if (!seen.has(n.block_id)) ordered.push(n);
  }

  const COLS = 5;
  const NODE_W = 126;
  const NODE_H = 40;
  const GAP_X = 14;
  const GAP_Y = 22;
  const PAD_X = 16;
  const PAD_Y = 16;
  const rows = Math.ceil(ordered.length / COLS);
  const width = PAD_X * 2 + COLS * NODE_W + (COLS - 1) * GAP_X;
  const height = PAD_Y * 2 + rows * NODE_H + Math.max(0, rows - 1) * GAP_Y;

  const positions = new Map();
  for (let idx = 0; idx < ordered.length; idx += 1) {
    const node = ordered[idx];
    const row = Math.floor(idx / COLS);
    const rawCol = idx % COLS;
    const col = row % 2 === 0 ? rawCol : COLS - 1 - rawCol;
    positions.set(node.block_id, {
      x: PAD_X + col * (NODE_W + GAP_X),
      y: PAD_Y + row * (NODE_H + GAP_Y),
      w: NODE_W,
      h: NODE_H,
      row,
      col,
      node,
    });
  }

  return { width, height, positions, compact: true };
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

/**
 * Render the interactive SVG DAG into `container`.
 */
export function renderDagSvg(container, dag, selectedNodeId, onSelectNode) {
  if (!container) return;
  const nodes = dag?.nodes || [];
  const edges = dag?.edges || [];

  if (nodes.length === 0) {
    container.innerHTML =
      '<div class="dag-empty">No verified blocks admitted in this session yet. Run a query in <strong>Verify</strong> mode, click <strong>Verify in Lean 4</strong> on any claim, or submit a theorem below.</div>';
    return;
  }

  const isCompact = nodes.length > 14;
  const { width, height, positions } = isCompact
    ? computeSerpentineLayout(nodes, edges)
    : computeLayeredLayout(nodes, edges);

  const svg = svgEl("svg", {
    class: "dag-svg",
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": `Session VBM DAG with ${nodes.length} blocks`,
  });

  // Arrowhead markers
  const defs = svgEl("defs");

  const mkMarker = (id, color) => {
    const marker = svgEl("marker", {
      id,
      viewBox: "0 0 10 10",
      refX: 8,
      refY: 5,
      markerWidth: isCompact ? 5 : 6,
      markerHeight: isCompact ? 5 : 6,
      orient: "auto-start-reverse",
    });
    marker.appendChild(svgEl("path", { d: "M 0 1.5 L 8.5 5 L 0 8.5 z", fill: color }));
    return marker;
  };

  defs.appendChild(mkMarker("arrow-active", "var(--accent-emerald)"));
  defs.appendChild(mkMarker("arrow-cross", "var(--accent-cyan)"));
  defs.appendChild(mkMarker("arrow-withdrawn", "var(--accent-red)"));
  svg.appendChild(defs);

  // Edges layer
  const edgesGroup = svgEl("g");
  for (const e of edges) {
    const src = positions.get(e.source_id);
    const dst = positions.get(e.target_id);
    if (!src || !dst) continue;

    let pathD;
    let midX;
    let midY;
    if (isCompact && src.row === dst.row && Math.abs(src.col - dst.col) === 1) {
      const goingRight = dst.col > src.col;
      const x1 = goingRight ? src.x + src.w : src.x;
      const x2 = goingRight ? dst.x - 1 : dst.x + dst.w + 1;
      const y = src.y + src.h / 2;
      pathD = `M ${x1} ${y} L ${x2} ${y}`;
      midX = (x1 + x2) / 2;
      midY = y;
    } else if (isCompact && dst.row === src.row + 1 && src.col === dst.col) {
      const x = src.x + src.w / 2;
      const y1 = src.y + src.h;
      const y2 = dst.y - 2;
      pathD = `M ${x} ${y1} L ${x} ${y2}`;
      midX = x;
      midY = (y1 + y2) / 2;
    } else {
      const x1 = src.x + src.w / 2;
      const y1 = src.y + src.h;
      const x2 = dst.x + dst.w / 2;
      const y2 = dst.y - 2;
      midY = (y1 + y2) / 2;
      midX = (x1 + x2) / 2;
      pathD = `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`;
    }

    const isWithdrawn =
      src.node.status !== "active" || dst.node.status !== "active";
    const srcModel = shortModelLabel(src.node.proved_by_model);
    const dstModel = shortModelLabel(dst.node.proved_by_model);
    const isCross = !isWithdrawn && Boolean(srcModel && dstModel && srcModel !== dstModel);

    const stroke = isWithdrawn
      ? "var(--accent-red)"
      : isCross
      ? "var(--accent-cyan)"
      : "var(--accent-emerald)";
    const marker = isWithdrawn
      ? "url(#arrow-withdrawn)"
      : isCross
      ? "url(#arrow-cross)"
      : "url(#arrow-active)";

    const path = svgEl("path", {
      d: pathD,
      fill: "none",
      stroke,
      "stroke-width": isCompact ? 1.4 : isCross ? 2.0 : 1.6,
      "stroke-opacity": isWithdrawn ? 0.55 : isCross ? 0.92 : 0.72,
      "marker-end": marker,
    });
    if (isWithdrawn) {
      path.setAttribute("stroke-dasharray", "4 3");
    }
    edgesGroup.appendChild(path);

    if (isCross && !isCompact) {
      const label = `${srcModel} → ${dstModel}`;
      const pillW = Math.max(66, label.length * 6.1 + 10);
      edgesGroup.appendChild(
        svgEl("rect", {
          x: midX - pillW / 2,
          y: midY - 9,
          width: pillW,
          height: 17,
          rx: 8,
          fill: "var(--bg-canvas)",
          stroke: "var(--accent-cyan-border)",
          "stroke-width": 1,
        })
      );
      const t = svgEl("text", {
        x: midX,
        y: midY + 3,
        "text-anchor": "middle",
        fill: "var(--accent-cyan)",
        "font-family": "var(--font-sans)",
        "font-size": 9.5,
        "font-weight": 600,
      });
      t.textContent = label;
      edgesGroup.appendChild(t);
    }
  }
  svg.appendChild(edgesGroup);

  // Nodes layer
  const nodesGroup = svgEl("g");
  for (const { x, y, w, h, node } of positions.values()) {
    const active = node.status === "active";
    const selected = node.block_id === selectedNodeId;

    const g = svgEl("g", {
      class: "dag-node",
      tabindex: "0",
      role: "button",
      "data-block-id": node.block_id,
      "data-const-name": node.const_name,
      "aria-label": `${node.const_name} (${node.status})`,
    });

    const rect = svgEl("rect", {
      x,
      y,
      width: w,
      height: h,
      rx: isCompact ? 7 : 9,
      ry: isCompact ? 7 : 9,
      fill: active ? "var(--bg-surface)" : "var(--accent-red-bg)",
      stroke: selected
        ? "var(--accent-sky)"
        : active
        ? "var(--accent-emerald)"
        : "var(--accent-red)",
      "stroke-width": selected ? 2.2 : 1.3,
    });
    if (!active) {
      rect.setAttribute("stroke-dasharray", "5 3");
    }
    g.appendChild(rect);

    // Model dot & color accent
    const modelTag = shortModelLabel(node.proved_by_model);
    const dotColor = active ? modelAccentColor(modelTag) : "var(--accent-red)";
    g.appendChild(
      svgEl("circle", {
        cx: x + (isCompact ? 10 : 14),
        cy: y + (isCompact ? 14 : 21),
        r: isCompact ? 3.2 : 4,
        fill: dotColor,
      })
    );

    // Constant short name
    const titleEl = svgEl("text", {
      x: x + (isCompact ? 18 : 25),
      y: y + (isCompact ? 17.5 : 25),
      fill: "var(--text-primary)",
      "font-family": "var(--font-mono)",
      "font-size": isCompact ? 10.2 : 11.5,
      "font-weight": 600,
    });
    titleEl.textContent = truncateText(shortConstName(node.const_name), isCompact ? 15 : 22);
    g.appendChild(titleEl);

    // Subtitle: model + kernel time / status
    const metaParts = [];
    if (modelTag) metaParts.push(modelTag);
    if (active && node.kernel_ms != null) {
      metaParts.push(formatMs(node.kernel_ms));
    } else if (!active) {
      metaParts.push("withdrawn");
    }
    const subEl = svgEl("text", {
      x: x + (isCompact ? 10 : 14),
      y: y + (isCompact ? 31.5 : 45),
      fill: "var(--text-muted)",
      "font-family": "var(--font-sans)",
      "font-size": isCompact ? 9.2 : 10.5,
    });
    subEl.textContent = truncateText(metaParts.join(" · ") || node.mod_name || "", isCompact ? 20 : 28);
    g.appendChild(subEl);

    const handleSelect = () => onSelectNode(node.block_id);
    g.addEventListener("click", handleSelect);
    g.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        handleSelect();
      }
    });

    nodesGroup.appendChild(g);
  }
  svg.appendChild(nodesGroup);

  container.innerHTML = "";
  if (isCompact) {
    const activeCount = nodes.filter((n) => n.status === "active").length;
    const withdrawnCount = nodes.length - activeCount;
    const crossCount = countCrossModelTransfers(dag);
    const meta = document.createElement("div");
    meta.className = "dag-compact-meta";
    meta.textContent = `${nodes.length} blocks · ${activeCount} active · ${withdrawnCount} withdrawn · ${crossCount} cross-model edges · Click any block to inspect or withdraw`;
    container.appendChild(meta);
  }
  container.appendChild(svg);
}

/**
 * Render the selected DAG node details into `inspectorEl`.
 */
export function renderDagInspector(inspectorEl, dag, selectedNodeId, onWithdraw, onProbeRetired, onWhatIf, onRestore) {
  if (!inspectorEl) return;
  const nodes = dag?.nodes || [];
  const node = nodes.find((n) => n.block_id === selectedNodeId);
  if (!node) {
    inspectorEl.classList.add("hidden");
    inspectorEl.innerHTML = "";
    return;
  }

  const active = node.status === "active";
  const statusBadge = active
    ? '<button type="button" class="badge badge--emerald trust-clickable" data-trust-explainer="T0_KERNEL" title="What does T0 mean?">Active · T0</button>'
    : '<button type="button" class="badge badge--red trust-clickable" data-trust-explainer="WITHDRAWN" title="What does Withdrawn mean?">Withdrawn</button>';

  const myModel = shortModelLabel(node.proved_by_model);
  const byName = new Map(nodes.map((n) => [n.const_name, n]));
  const crossParents = (node.direct_dep_names || [])
    .map((dn) => shortModelLabel(byName.get(dn)?.proved_by_model))
    .filter((m) => m && myModel && m !== myModel);
  const uniqueCross = [...new Set(crossParents)];
  const transferBadge = uniqueCross.length
    ? `<span class="badge badge--cyan">Transfer: ${escapeHtml(uniqueCross.join(", "))} → ${escapeHtml(myModel)}</span>`
    : "";

  const axiomsText =
    Array.isArray(node.axioms) && node.axioms.length > 0
      ? node.axioms.join(", ")
      : "None (pure kernel)";
  const depsText =
    Array.isArray(node.direct_dep_names) && node.direct_dep_names.length > 0
      ? node.direct_dep_names.join(", ")
      : "Self-contained (0 Stored deps)";

  const actionHtml = active
    ? `<div class="dag-inspector-actions">
         ${onWhatIf ? `<button type="button" class="claim-btn" data-dag-whatif-toggle>What-If Edit</button>` : ""}
         <button type="button" class="claim-btn claim-btn--withdraw" data-dag-withdraw="${escapeHtml(node.const_name)}">Withdraw</button>
       </div>`
    : `<div class="dag-inspector-actions">
         ${onRestore ? `<button type="button" class="claim-btn claim-btn--restore" data-dag-restore="${escapeHtml(node.const_name)}">Restore</button>` : ""}
         ${onProbeRetired ? `<button type="button" class="claim-btn" data-dag-probe="${escapeHtml(node.const_name)}">Test Kernel Rejection</button>` : ""}
       </div>`;

  const whatIfHtml =
    active && onWhatIf
      ? `<div class="whatif-editor hidden" id="whatif-editor">
           <label class="field-label" for="whatif-code">Edit premise &amp; re-verify downstream cone live in Lean 4.37.1</label>
           <textarea id="whatif-code" class="text-input mono code-textarea" rows="5"></textarea>
           <div class="form-actions">
             <button type="button" class="primary-btn btn-sm" id="whatif-run-btn">Run What-If Surgery (Lean 4)</button>
           </div>
           <div class="whatif-result hidden" id="whatif-result"></div>
         </div>`
      : "";

  inspectorEl.classList.remove("hidden");
  inspectorEl.innerHTML = `
    <div class="dag-inspector-head">
      <div>
        <div class="claim-title-row">
          <span class="mono" style="font-weight:600;font-size:12.5px;">${escapeHtml(node.const_name)}</span>
          ${statusBadge}
          ${transferBadge}
        </div>
        ${node.title ? `<div class="drawer-sub">${escapeHtml(node.title)}</div>` : ""}
      </div>
      ${actionHtml}
    </div>
    <div class="dag-probe-slot hidden" id="dag-probe-slot"></div>
    ${whatIfHtml}
    ${
      node.pretty_type
        ? `<pre class="claim-code">${escapeHtml(node.pretty_type)}</pre>`
        : ""
    }
    ${
      node.lean_code
        ? `<pre class="claim-code">${escapeHtml(node.lean_code)}</pre>`
        : ""
    }
    <dl class="claim-kv-grid">
      <dt>Module</dt><dd class="mono">${escapeHtml(node.mod_name || "—")}</dd>
      <dt>.olean SHA-256</dt><dd class="mono">${escapeHtml(node.olean_sha256 || "—")}</dd>
      <dt>Scope SHA-256</dt><dd class="mono">${escapeHtml(dag?.scope_sha256 || "—")}</dd>
      <dt>Proved by</dt><dd>${escapeHtml(node.proved_by_model || "—")}</dd>
      <dt>Axioms</dt><dd class="mono">${escapeHtml(axiomsText)}</dd>
      <dt>Dependencies</dt><dd class="mono">${escapeHtml(depsText)}</dd>
    </dl>
  `;

  const withdrawBtn = inspectorEl.querySelector("[data-dag-withdraw]");
  if (withdrawBtn) {
    withdrawBtn.addEventListener("click", () => {
      onWithdraw({ const_name: node.const_name, block_id: node.block_id }, withdrawBtn);
    });
  }

  const restoreBtn = inspectorEl.querySelector("[data-dag-restore]");
  if (restoreBtn && onRestore) {
    restoreBtn.addEventListener("click", () => {
      onRestore(
        { const_name: node.const_name, block_id: node.block_id, include_dependents: true },
        restoreBtn
      );
    });
  }

  const probeBtn = inspectorEl.querySelector("[data-dag-probe]");
  const probeSlot = inspectorEl.querySelector("#dag-probe-slot");
  if (probeBtn && probeSlot && onProbeRetired) {
    probeBtn.addEventListener("click", () => {
      onProbeRetired(node.const_name, probeBtn, probeSlot);
    });
  }

  const wiToggle = inspectorEl.querySelector("[data-dag-whatif-toggle]");
  const wiEditor = inspectorEl.querySelector("#whatif-editor");
  const wiCode = inspectorEl.querySelector("#whatif-code");
  const wiRunBtn = inspectorEl.querySelector("#whatif-run-btn");
  const wiResult = inspectorEl.querySelector("#whatif-result");
  if (wiToggle && wiEditor && wiCode && wiRunBtn && wiResult && onWhatIf) {
    wiCode.value = node.lean_code || "";
    wiToggle.addEventListener("click", () => {
      const hidden = wiEditor.classList.contains("hidden");
      wiEditor.classList.toggle("hidden", !hidden);
      wiToggle.textContent = hidden ? "Close What-If" : "What-If Edit";
    });
    wiRunBtn.addEventListener("click", () => {
      onWhatIf(node.const_name, wiCode.value, wiRunBtn, wiResult);
    });
  }
}
