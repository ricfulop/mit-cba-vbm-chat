/**
 * Interactive SVG visualizations for the Science paper companion drawer (Figs. 1–5).
 * Backed solely by /api/paper-results (generated from vbm-science-review-v1.0.0.zip).
 */

import { escapeHtml } from "./render.js";

const SVG_NS = "http://www.w3.org/2000/svg";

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

function buildLineChart({ width = 560, height = 220, xMin, xMax, yMin, yMax, xTicks, yTicks, xLabel, yLabel, formatX, formatY, series, band, vline }) {
  const padL = 48;
  const padR = 112;
  const padT = 18;
  const padB = 36;
  const pw = width - padL - padR;
  const ph = height - padT - padB;
  const sx = (x) => padL + ((x - xMin) / (xMax - xMin || 1)) * pw;
  const sy = (y) => padT + ph - ((y - yMin) / (yMax - yMin || 1)) * ph;

  const svg = svgEl("svg", {
    class: "paper-svg",
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
  });

  // Grid lines & ticks
  for (const yt of yTicks) {
    const y = sy(yt);
    svg.appendChild(svgEl("line", { x1: padL, y1: y, x2: padL + pw, y2: y, stroke: "var(--border-hairline)", "stroke-width": 1 }));
    svg.appendChild(svgEl("text", { x: padL - 7, y: y + 3.5, "text-anchor": "end", fill: "var(--text-muted)", "font-size": 10.5 }, formatY ? formatY(yt) : String(yt)));
  }
  for (const xt of xTicks) {
    const x = sx(xt);
    svg.appendChild(svgEl("text", { x, y: padT + ph + 15, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 10.5 }, formatX ? formatX(xt) : String(xt)));
  }
  svg.appendChild(svgEl("line", { x1: padL, y1: padT + ph, x2: padL + pw, y2: padT + ph, stroke: "var(--border-strong)", "stroke-width": 1 }));
  if (xLabel) {
    svg.appendChild(svgEl("text", { x: padL + pw / 2, y: height - 5, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5 }, xLabel));
  }
  if (yLabel) {
    svg.appendChild(svgEl("text", { x: 12, y: padT + ph / 2, "text-anchor": "middle", fill: "var(--text-secondary)", "font-size": 10.5, transform: `rotate(-90 12 ${padT + ph / 2})` }, yLabel));
  }

  if (vline) {
    const vx = sx(vline.x);
    svg.appendChild(svgEl("line", { x1: vx, y1: padT, x2: vx, y2: padT + ph, stroke: vline.color || "var(--accent-amber)", "stroke-width": 1.2, "stroke-dasharray": "4 3" }));
    if (vline.label) {
      svg.appendChild(svgEl("text", { x: vx + 4, y: padT + 10, fill: vline.color || "var(--accent-amber)", "font-size": 10, "font-weight": 600 }, vline.label));
    }
  }

  if (band && band.points.length > 1) {
    const upper = band.points.map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(1)},${sy(p.hi).toFixed(1)}`).join(" ");
    const lower = [...band.points].reverse().map((p) => `L${sx(p.x).toFixed(1)},${sy(p.lo).toFixed(1)}`).join(" ");
    svg.appendChild(svgEl("path", { d: `${upper} ${lower} Z`, fill: band.color, "fill-opacity": 0.14, stroke: "none" }));
  }

  for (const s of series) {
    if (!s.points.length) continue;
    const d = s.points.map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
    const attrs = { d, fill: "none", stroke: s.color, "stroke-width": s.width || 2 };
    if (s.dash) attrs["stroke-dasharray"] = s.dash;
    svg.appendChild(svgEl("path", attrs));

    for (const p of s.points) {
      if (s.dots === false) continue;
      const dot = svgEl("circle", {
        cx: sx(p.x),
        cy: sy(p.y),
        r: s.hollow ? 3.2 : 3.5,
        fill: s.hollow ? "var(--bg-canvas)" : s.color,
        stroke: s.hollow ? s.color : "var(--bg-canvas)",
        "stroke-width": 1.4,
      });
      if (p.tip) addTitle(dot, p.tip);
      svg.appendChild(dot);
    }

    if (s.endLabel) {
      const last = s.points[s.points.length - 1];
      const ly = Math.max(padT + 10, Math.min(padT + ph - 4, sy(last.y) + (s.labelOffset || 3)));
      svg.appendChild(svgEl("text", { x: padL + pw + 7, y: ly, fill: s.color, "font-size": 10.5, "font-weight": 600 }, s.endLabel));
    }
  }
  return svg;
}

export function renderPaperTab(container, data, activeTab, callbacks = {}) {
  if (!container) return;
  if (!data) {
    container.innerHTML = '<div class="dag-empty">Paper dataset unavailable.</div>';
    return;
  }
  const { onRunSandbox, onTabChange } = callbacks;
  const tab = activeTab || "overview";
  container.innerHTML = "";

  if (tab === "overview") {
    const meta = data.meta;
    const kpiHtml = (meta.kpis || [])
      .map(
        (k) => `
        <div class="paper-kpi">
          <div class="paper-kpi-val">${escapeHtml(k.value)}</div>
          <div class="paper-kpi-label">${escapeHtml(k.label)}</div>
          <div class="paper-kpi-detail">${escapeHtml(k.detail)}</div>
        </div>`
      )
      .join("");
    container.innerHTML = `
      <div class="paper-hero">
        <h3 class="paper-hero-title">${escapeHtml(meta.title)}</h3>
        <div class="paper-hero-authors">${escapeHtml(meta.authors)} · ${escapeHtml(meta.affiliation)}</div>
        <p class="paper-hero-one">${escapeHtml(meta.one_sentence)}</p>
        <p class="paper-hero-summary">${escapeHtml(meta.summary)}</p>
      </div>
      <div class="paper-kpi-grid">${kpiHtml}</div>
      <div class="paper-actions-row">
        <button type="button" class="primary-btn" data-launch="henon-chain">Run Fig. 1C Hénon Chain (Live Lean 4)</button>
        <button type="button" class="ghost-btn" data-launch="withdrawal-diamond">Run Fig. 5A Withdrawal Diamond</button>
        <button type="button" class="ghost-btn" data-jump="transfer">Explore 20 Chains</button>
      </div>
      <div class="paper-footnote mono">Data extracted verbatim from ${escapeHtml(meta.archive_name)} · SHA-256 ${escapeHtml((meta.archive_sha256 || "").slice(0, 16))}…</div>
    `;
    container.querySelectorAll("[data-launch]").forEach((btn) => {
      btn.addEventListener("click", () => onRunSandbox?.(btn.dataset.launch));
    });
    container.querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => onTabChange?.(btn.dataset.jump));
    });
    return;
  }

  if (tab === "scaling") {
    const f2 = data.fig2_scaling;
    const modeWrap = document.createElement("div");
    modeWrap.className = "paper-section";
    modeWrap.innerHTML = `
      <div class="paper-section-head">
        <div>
          <h4>Fig. 2A/B · Fixed-weight accumulation (25 theorems × 3 models)</h4>
          <p class="drawer-sub">Reuse yielded <strong>${escapeHtml(String(f2.reuse_speedup))}×</strong> proofs/solver-hr (95% CI ${escapeHtml(f2.reuse_speedup_ci.join("–"))}). Including library build time: ${escapeHtml(String(f2.first_use_speedup))}× (CI ${escapeHtml(f2.first_use_speedup_ci.join("–"))}).</p>
        </div>
        <div class="segmented">
          <button type="button" class="seg-btn is-active" data-fig2="success">Success %</button>
          <button type="button" class="seg-btn" data-fig2="time">Min / proof</button>
        </div>
      </div>
      <div id="paper-fig2-chart" class="paper-chart-box"></div>
    `;
    container.appendChild(modeWrap);

    const chartBox = modeWrap.querySelector("#paper-fig2-chart");
    const drawFig2 = (kind) => {
      chartBox.innerHTML = "";
      if (kind === "success") {
        chartBox.appendChild(
          buildLineChart({
            xMin: -0.1,
            xMax: 7.4,
            yMin: 0,
            yMax: 100,
            xTicks: [0, 2, 4, 6, 7.2],
            yTicks: [0, 25, 50, 75, 100],
            xLabel: "Mean verified lemmas available per problem",
            yLabel: "Success (%)",
            band: {
              color: "var(--accent-sky)",
              points: f2.later.map((p) => ({ x: p.mean_available, lo: p.blocks_ci_low, hi: p.blocks_ci_high })),
            },
            series: [
              {
                color: "var(--accent-sky)",
                width: 2.3,
                endLabel: `${f2.later[4].blocks_pct.toFixed(0)}% Blocks`,
                labelOffset: 2,
                points: f2.later.map((p) => ({
                  x: p.mean_available,
                  y: p.blocks_pct,
                  tip: `K=${p.k} (${p.mean_available} lemmas): ${p.blocks_solved}/75 (${p.blocks_pct}%), 95% CI [${p.blocks_ci_low}, ${p.blocks_ci_high}]`,
                })),
              },
              {
                color: "var(--accent-amber)",
                dash: "5 3",
                endLabel: `${f2.later[4].text_pct.toFixed(0)}% Search`,
                labelOffset: 10,
                points: f2.later.map((p) => ({
                  x: p.mean_available,
                  y: p.text_pct,
                  tip: `K=${p.k}: Searchable proofs ${p.text_solved}/75 (${p.text_pct}%)`,
                })),
              },
              {
                color: "var(--text-muted)",
                dash: "2 3",
                endLabel: `${f2.later[4].unlisted_pct.toFixed(0)}% Unlisted`,
                labelOffset: 4,
                points: f2.later.map((p) => ({
                  x: p.mean_available,
                  y: p.unlisted_pct,
                  tip: `K=${p.k}: Unlisted in Lean ${p.unlisted_solved}/75 (${p.unlisted_pct}%)`,
                })),
              },
            ],
          })
        );
      } else {
        chartBox.appendChild(
          buildLineChart({
            xMin: -0.1,
            xMax: 7.4,
            yMin: 0,
            yMax: 30,
            xTicks: [0, 2, 4, 6, 7.2],
            yTicks: [0, 10, 20, 30],
            xLabel: "Mean verified lemmas available per problem",
            yLabel: "Minutes / proof",
            series: [
              {
                color: "var(--text-muted)",
                dash: "5 3",
                endLabel: `${f2.later[4].build_use_min_per_proof.toFixed(1)} Build+use`,
                labelOffset: 2,
                points: f2.later.map((p) => ({
                  x: p.mean_available,
                  y: p.build_use_min_per_proof,
                  tip: `Current K=${p.k}: ${p.build_use_min_per_proof} min/proof (incl. build)`,
                })),
              },
              {
                color: "var(--text-muted)",
                dash: "2 3",
                width: 1.4,
                hollow: true,
                points: f2.earlier.map((p) => ({
                  x: p.mean_available,
                  y: p.build_use_min_per_proof,
                  tip: `Earlier study K=${p.k}: ${p.build_use_min_per_proof} min/proof (incl. build)`,
                })),
              },
              {
                color: "var(--accent-emerald)",
                width: 2.3,
                endLabel: `${f2.later[4].reuse_min_per_proof.toFixed(1)} Reuse`,
                labelOffset: 3,
                points: f2.later.map((p) => ({
                  x: p.mean_available,
                  y: p.reuse_min_per_proof,
                  tip: `Current K=${p.k}: ${p.reuse_min_per_proof} min/proof (reuse only)`,
                })),
              },
              {
                color: "var(--accent-emerald)",
                width: 1.4,
                hollow: true,
                points: f2.earlier.map((p) => ({
                  x: p.mean_available,
                  y: p.reuse_min_per_proof,
                  tip: `Earlier study K=${p.k}: ${p.reuse_min_per_proof} min/proof (reuse only)`,
                })),
              },
            ],
          })
        );
      }
    };
    drawFig2("success");
    modeWrap.querySelectorAll("[data-fig2]").forEach((btn) => {
      btn.addEventListener("click", () => {
        modeWrap.querySelectorAll("[data-fig2]").forEach((b) => b.classList.toggle("is-active", b === btn));
        drawFig2(btn.dataset.fig2);
      });
    });

    // Fig 2C constructed growth controls (log10 x)
    const gsWrap = document.createElement("div");
    gsWrap.className = "paper-section";
    gsWrap.innerHTML = `
      <h4>Fig. 2C · Useful vs. unrelated library additions (12 constructed problems)</h4>
      <div id="paper-fig2c-chart" class="paper-chart-box"></div>
    `;
    const gsChart = gsWrap.querySelector("#paper-fig2c-chart");
    gsChart.appendChild(
      buildLineChart({
        height: 175,
        xMin: 0.95,
        xMax: 3.05,
        yMin: 0,
        yMax: 12,
        xTicks: f2.growth_sizes.map((g) => Math.log10(g.size)),
        yTicks: [0, 3, 6, 9, 12],
        formatX: (lx) => String(Math.round(10 ** lx)),
        xLabel: "Records in supplied library (log scale)",
        yLabel: "Solved (of 12)",
        series: [
          {
            color: "var(--accent-sky)",
            width: 2.2,
            endLabel: "9 Useful",
            points: f2.growth_sizes.map((g) => ({ x: Math.log10(g.size), y: g.useful_solved, tip: `${g.size} records (useful): ${g.useful_solved}/12 solved` })),
          },
          {
            color: "var(--accent-red)",
            dash: "5 3",
            endLabel: "2 Unrelated",
            points: f2.growth_sizes.map((g) => ({ x: Math.log10(g.size), y: g.unrelated_solved, tip: `${g.size} records (unrelated): ${g.unrelated_solved}/12 solved` })),
          },
        ],
      })
    );
    container.appendChild(gsWrap);
    return;
  }

  if (tab === "speed") {
    const f3 = data.fig3_speed;
    const sec1 = document.createElement("div");
    sec1.className = "paper-section";
    sec1.innerHTML = `
      <h4>Fig. 3A · Proofs delivered vs. elapsed time (225 attempts per condition)</h4>
      <p class="drawer-sub">Within 60 s: <strong>${f3.counts_60s.blocks}</strong> blocks vs. ${f3.counts_60s.text} text search, ${f3.counts_60s.unlisted} unlisted, ${f3.counts_60s.unaided} unaided.</p>
      <div id="paper-fig3-chart" class="paper-chart-box"></div>
    `;
    const box = sec1.querySelector("#paper-fig3-chart");
    box.appendChild(
      buildLineChart({
        xMin: 0,
        xMax: 300,
        yMin: 0,
        yMax: 100,
        xTicks: [0, 60, 120, 180, 240, 300],
        yTicks: [0, 25, 50, 75, 100],
        xLabel: "Final-attempt elapsed time (s)",
        yLabel: "Success (%)",
        vline: { x: 60, label: "60 s", color: "var(--accent-emerald)" },
        band: {
          color: "var(--accent-sky)",
          points: f3.times_s.map((t, i) => ({ x: t, lo: f3.bands_pct.blocks.low[i], hi: f3.bands_pct.blocks.high[i] })),
        },
        series: [
          {
            color: "var(--accent-sky)",
            width: 2.3,
            dots: false,
            endLabel: `Blocks (${f3.counts_final.blocks})`,
            points: f3.times_s.map((t, i) => ({ x: t, y: f3.curves_pct.blocks[i] })),
          },
          {
            color: "var(--accent-amber)",
            dash: "5 3",
            dots: false,
            endLabel: `Search (${f3.counts_final.text})`,
            labelOffset: 10,
            points: f3.times_s.map((t, i) => ({ x: t, y: f3.curves_pct.text[i] })),
          },
          {
            color: "var(--accent-emerald)",
            dash: "3 3",
            dots: false,
            endLabel: `Unlisted (${f3.counts_final.unlisted})`,
            points: f3.times_s.map((t, i) => ({ x: t, y: f3.curves_pct.unlisted[i] })),
          },
          {
            color: "var(--text-muted)",
            dash: "2 3",
            dots: false,
            endLabel: `Unaided (${f3.counts_final.unaided})`,
            points: f3.times_s.map((t, i) => ({ x: t, y: f3.curves_pct.unaided[i] })),
          },
        ],
      })
    );
    container.appendChild(sec1);

    const costs = f3.costs_per_success_45;
    const sec2 = document.createElement("div");
    sec2.className = "paper-section";
    sec2.innerHTML = `
      <h4>Fig. 3B/C · Paired speedups &amp; model charge per verified proof (45 theorems)</h4>
      <div class="paper-kpi-grid paper-kpi-grid--2">
        <div class="paper-kpi">
          <div class="paper-kpi-val">${f3.paired_empty.median_before_s.toFixed(0)} s → ${f3.paired_empty.median_after_s.toFixed(0)} s</div>
          <div class="paper-kpi-label">vs. Empty library (${f3.paired_empty.faster} / ${f3.paired_empty.total} faster)</div>
          <div class="paper-kpi-detail">Excludes library build time</div>
        </div>
        <div class="paper-kpi">
          <div class="paper-kpi-val">${f3.paired_archive.median_before_s.toFixed(0)} s → ${f3.paired_archive.median_after_s.toFixed(0)} s</div>
          <div class="paper-kpi-label">vs. Searchable archive (${f3.paired_archive.faster} / ${f3.paired_archive.total} faster)</div>
          <div class="paper-kpi-detail">Across all 3 repetitions</div>
        </div>
      </div>
      <div class="paper-bar-list">
        ${[
          { label: "Unaided (1 attempt)", val: costs.unaided, color: "var(--text-muted)" },
          { label: "First use · Text search", val: costs.first_use_text, color: "var(--accent-amber)" },
          { label: "First use · Verified blocks", val: costs.first_use_blocks, color: "var(--accent-sky)" },
          { label: "Reuse · Text search", val: costs.reuse_text, color: "var(--accent-cyan)" },
          { label: "Reuse · Verified blocks", val: costs.reuse_blocks, color: "var(--accent-emerald)" },
        ]
          .map(
            (b) => `
          <div class="paper-bar-row">
            <span class="paper-bar-label">${escapeHtml(b.label)}</span>
            <div class="paper-bar-track"><div class="paper-bar-fill" style="width:${Math.round((b.val / 6.0) * 100)}%;background:${b.color};"></div></div>
            <span class="paper-bar-val mono">$${b.val.toFixed(2)}</span>
          </div>`
          )
          .join("")}
      </div>
      <p class="drawer-sub">On 25 theorems vs. 6 unaided attempts, charging the entire library once lowered cost per proof by ${costs.savings_range_pct[0]}–${costs.savings_range_pct[1]}%.</p>
    `;
    container.appendChild(sec2);
    return;
  }

  if (tab === "transfer") {
    const f4 = data.fig4_transfer;
    const sec1 = document.createElement("div");
    sec1.className = "paper-section";
    sec1.innerHTML = `
      <div class="paper-section-head">
        <div>
          <h4>Fig. 4A · 20 four-step proof chains across 6 model pairs</h4>
          <p class="drawer-sub"><strong>${f4.total_full_paths} / ${f4.total_attempts}</strong> traced all 3 links (step 4 → 3 → 2 → 1). Click any column to inspect.</p>
        </div>
        <button type="button" class="primary-btn btn-sm" data-launch="henon-chain">Run Hénon Live</button>
      </div>
      <div class="chain-matrix-wrap">
        <table class="chain-matrix">
          <thead>
            <tr>
              <th>Producer → Recipient</th>
              ${f4.chains
                .map(
                  (c, idx) =>
                    `<th><button type="button" class="chain-col-btn ${c.is_henon ? "is-henon" : ""}" data-chain-idx="${idx}" title="${escapeHtml(c.paper)} (${c.full_paths}/6 full paths)">${c.is_henon ? "H" : idx + 1}</button></th>`
                )
                .join("")}
              <th>Full</th>
            </tr>
          </thead>
          <tbody>
            ${f4.pairs
              .map((pair) => {
                const fullCnt = f4.chains.filter((c) => c.links[pair] === 3).length;
                return `<tr>
                  <td class="chain-pair mono">${escapeHtml(pair.replace("->", " → "))}</td>
                  ${f4.chains
                    .map((c) => {
                      const d = c.links[pair];
                      const cls = d === 3 ? "cell-full" : d >= 0 ? "cell-part" : "cell-miss";
                      const sym = d === 3 ? "■" : d >= 0 ? "○" : "×";
                      return `<td class="chain-cell ${cls}" title="${escapeHtml(c.paper)} · ${escapeHtml(pair)}: ${d >= 0 ? `${d} link(s)` : "unsolved"}">${sym}</td>`;
                    })
                    .join("")}
                  <td class="mono chain-total">${fullCnt}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
      <div id="chain-detail" class="chain-detail"></div>
    `;
    container.appendChild(sec1);

    const detailEl = sec1.querySelector("#chain-detail");
    const showChain = (idx) => {
      const c = f4.chains[idx];
      if (!c) return;
      sec1.querySelectorAll(".chain-col-btn").forEach((b) => b.classList.toggle("is-selected", Number(b.dataset.chainIdx) === idx));
      const rows = f4.pairs
        .map((p) => {
          const d = c.links[p];
          const label = d === 3 ? "3 links (full)" : d >= 0 ? `${d} link(s)` : "unsolved";
          return `<span class="badge ${d === 3 ? "badge--emerald" : d >= 0 ? "badge--sky" : "badge--neutral"} mono">${escapeHtml(p.replace("->", "→"))}: ${label}</span>`;
        })
        .join(" ");
      detailEl.innerHTML = `
        <div class="claim-title-row">
          <strong>${c.is_henon ? "Hénon map · Fig. 1C" : `Sequence ${idx + 1}`}</strong>
          <span class="mono drawer-sub">${escapeHtml(c.paper)} · ${escapeHtml(c.chain)}</span>
          <span class="badge badge--emerald">${c.full_paths}/6 full paths · ${c.solved}/6 solved</span>
        </div>
        <div class="chain-detail-badges">${rows}</div>
      `;
    };
    showChain(0);
    sec1.querySelectorAll("[data-chain-idx]").forEach((btn) => {
      btn.addEventListener("click", () => showChain(Number(btn.dataset.chainIdx)));
    });
    sec1.querySelector("[data-launch]")?.addEventListener("click", () => onRunSandbox?.("henon-chain"));

    // Fig 4B Heatmap
    const sec2 = document.createElement("div");
    sec2.className = "paper-section";
    sec2.innerHTML = `
      <h4>Fig. 4B · Cross-model library transfer (solved out of 25)</h4>
      <table class="transfer-heatmap">
        <thead>
          <tr><th>Library from</th>${f4.matrix_cols.map((col) => `<th>${escapeHtml(col)}</th>`).join("")}</tr>
        </thead>
        <tbody>
          ${f4.matrix
            .map(
              (row) => `
            <tr>
              <th class="hm-row-head">${escapeHtml(row.library)}</th>
              ${row.cells
                .map((cell) => {
                  const alpha = Math.max(0.06, Math.min(0.85, cell.accepted / cell.attempts));
                  return `<td class="hm-cell ${cell.is_self ? "hm-self" : ""}" style="background:rgba(59,130,246,${alpha.toFixed(2)});color:${alpha > 0.48 ? "#fff" : "var(--text-primary)"};" title="${escapeHtml(row.library)} → ${escapeHtml(cell.recipient)}: ${cell.accepted}/${cell.attempts}">${cell.accepted}</td>`;
                })
                .join("")}
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
    container.appendChild(sec2);
    return;
  }

  if (tab === "withdrawal") {
    const f5 = data.fig5_withdrawal;
    const rep = f5.replay;
    const sec1 = document.createElement("div");
    sec1.className = "paper-section";
    sec1.innerHTML = `
      <div class="paper-section-head">
        <div>
          <h4>Fig. 5A · Replay across 24,000 requests (0 stale served)</h4>
          <p class="drawer-sub">Three persistent systems agreed identically across 200 Lean families.</p>
        </div>
        <button type="button" class="primary-btn btn-sm" data-launch="withdrawal-diamond">Run Diamond Live</button>
      </div>
      <div class="paper-stack-list">
        <div class="paper-stack-row">
          <span class="paper-bar-label">Keep L</span>
          <div class="paper-stack-bar"><div style="width:100%;background:var(--accent-emerald);">1,000 kept</div></div>
        </div>
        <div class="paper-stack-row">
          <span class="paper-bar-label">Withdraw L</span>
          <div class="paper-stack-bar">
            <div style="width:80%;background:var(--accent-red);">${rep.withdraw.blocked} blocked</div>
            <div style="width:20%;background:var(--accent-emerald);">${rep.withdraw.kept} kept</div>
          </div>
        </div>
        <div class="paper-stack-row">
          <span class="paper-bar-label">Supply revised</span>
          <div class="paper-stack-bar">
            <div style="width:80%;background:var(--accent-sky);">${rep.revised.rebuilt} rebuilt</div>
            <div style="width:20%;background:var(--accent-emerald);">${rep.revised.kept} kept</div>
          </div>
        </div>
      </div>
    `;
    sec1.querySelector("[data-launch]")?.addEventListener("click", () => onRunSandbox?.("withdrawal-diamond"));
    container.appendChild(sec1);

    // Fig 5B dot plot (log scale 3..45 ms)
    const sec2 = document.createElement("div");
    sec2.className = "paper-section";
    sec2.innerHTML = `
      <h4>Fig. 5B · Live withdrawal latency (${f5.failed_count}/${f5.failed_count} failed Lean recheck)</h4>
      <p class="drawer-sub">Median <strong>${f5.median_ms.toFixed(1)} ms</strong> (range ${f5.min_ms.toFixed(1)}–${f5.max_ms.toFixed(1)} ms).</p>
      <div id="paper-fig5b-chart" class="paper-chart-box"></div>
    `;
    const dotSvg = svgEl("svg", { class: "paper-svg", viewBox: "0 0 540 130", role: "img" });
    const sx = (ms) => 92 + ((Math.log(ms) - Math.log(3)) / (Math.log(45) - Math.log(3))) * 410;
    for (const tick of [3, 5, 7, 10, 15, 20, 30, 40]) {
      const tx = sx(tick);
      dotSvg.appendChild(svgEl("line", { x1: tx, y1: 16, x2: tx, y2: 96, stroke: "var(--border-hairline)" }));
      dotSvg.appendChild(svgEl("text", { x: tx, y: 112, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 10 }, String(tick)));
    }
    const mx = sx(f5.median_ms);
    dotSvg.appendChild(svgEl("line", { x1: mx, y1: 14, x2: mx, y2: 98, stroke: "var(--accent-sky)", "stroke-dasharray": "4 3", "stroke-width": 1.3 }));
    dotSvg.appendChild(svgEl("text", { x: mx, y: 11, "text-anchor": "middle", fill: "var(--accent-sky)", "font-size": 9.5, "font-weight": 600 }, `median ${f5.median_ms.toFixed(1)} ms`));
    [
      { n: 3, y: 40, label: "3 premises" },
      { n: 8, y: 76, label: "8 premises" },
    ].forEach((grp) => {
      const pts = f5.live_checks.filter((c) => c.retired === grp.n).sort((a, b) => a.ms - b.ms);
      dotSvg.appendChild(svgEl("text", { x: 82, y: grp.y + 4, "text-anchor": "end", fill: "var(--text-secondary)", "font-size": 10.5, "font-weight": 600 }, grp.label));
      const lastX = {};
      for (const p of pts) {
        const x = sx(p.ms);
        let level = 0;
        for (const cand of [0, -1, 1, -2, 2, -3, 3]) {
          if (x - (lastX[cand] ?? -99) > 9) {
            level = cand;
            break;
          }
        }
        lastX[level] = x;
        const c = svgEl("circle", { cx: x, cy: grp.y + level * 6.5, r: 3.4, fill: "var(--accent-sky)", stroke: "var(--bg-canvas)", "stroke-width": 0.9 });
        addTitle(c, `${p.assignment}: ${p.ms.toFixed(2)} ms (${p.retired} premises)`);
        dotSvg.appendChild(c);
      }
    });
    dotSvg.appendChild(svgEl("text", { x: 297, y: 126, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 10 }, "Time to withdraw one set (ms, log scale)"));
    sec2.querySelector("#paper-fig5b-chart").appendChild(dotSvg);
    container.appendChild(sec2);

    // Fig 5C Clamp stream
    const cl = f5.clamp_stream;
    const sec3 = document.createElement("div");
    sec3.className = "paper-section";
    sec3.innerHTML = `
      <h4>Fig. 5C · Live replacement in a ${cl.total_tasks}-task program stream</h4>
      <p class="drawer-sub">Model calls fell <strong>${cl.model_calls_without_reuse} → ${cl.model_calls_with_reuse}</strong>; correct answers ${cl.correct_without_reuse} → <strong>${cl.correct_with_reuse}</strong>.</p>
      <div id="paper-fig5c-chart" class="paper-chart-box"></div>
    `;
    const tl = svgEl("svg", { class: "paper-svg", viewBox: "0 0 540 94", role: "img" });
    const tx = (pos) => 24 + (pos / 106) * 492;
    tl.appendChild(svgEl("line", { x1: tx(0), y1: 52, x2: tx(106), y2: 52, stroke: "var(--border-strong)" }));
    const wx = tx(cl.withdraw_after + 0.5);
    tl.appendChild(svgEl("line", { x1: wx, y1: 18, x2: wx, y2: 68, stroke: "var(--accent-amber)", "stroke-dasharray": "4 3", "stroke-width": 1.3 }));
    tl.appendChild(svgEl("text", { x: wx, y: 14, "text-anchor": "middle", fill: "var(--accent-amber)", "font-size": 10, "font-weight": 600 }, `Withdraw after ${cl.withdraw_after}`));
    for (const ev of cl.events) {
      const cx = tx(ev.position);
      if (ev.committed) {
        const d = svgEl("polygon", {
          points: `${cx},45 ${cx + 6.5},52 ${cx},59 ${cx - 6.5},52`,
          fill: "var(--accent-primary)",
          stroke: "var(--bg-canvas)",
          "stroke-width": 1,
        });
        addTitle(d, `Request #${ev.position}: model compiled & checked (${ev.wall_ms} ms)`);
        tl.appendChild(d);
        tl.appendChild(svgEl("text", { x: cx, y: 39, "text-anchor": "middle", fill: "var(--text-primary)", "font-size": 9.5, "font-weight": 600 }, ev.position < 50 ? "Store" : "Replace"));
      } else {
        const c = svgEl("circle", { cx, cy: 52, r: 4, fill: "var(--accent-sky)", stroke: "var(--bg-canvas)", "stroke-width": 1 });
        addTitle(c, `Request #${ev.position}: direct verified execution (${ev.wall_ms} ms)`);
        tl.appendChild(c);
      }
    }
    for (const tick of [2, 15, 29, 40, 50, 56, 70, 81, 95, 103]) {
      tl.appendChild(svgEl("text", { x: tx(tick), y: 78, "text-anchor": "middle", fill: "var(--text-muted)", "font-size": 9.5 }, String(tick)));
    }
    sec3.querySelector("#paper-fig5c-chart").appendChild(tl);
    container.appendChild(sec3);
  }
}
