/**
 * Real-time multiplayer collaboration controller (Phases 2 & 3).
 *
 * Manages:
 * - Persistent WebSocket connection to /api/ws/collab with room switching & auto-reconnect
 * - Presence avatar bar (GigaLean avatars + initials fallback + active view indicator)
 * - Follow-teammate mode (scroll, DAG drawer, block selection, notes sync)
 * - Live per-user composer draft previews ("@handle is drafting: ...")
 * - Live broadcast consumption of colleague LLM streams, Lean T0 badges & DAG mutations
 * - Figma-style anchor-relative cursors across Chat panes and VBM DAG SVG
 * - Real-time OT collaborative editing for shared Project Instructions / scratchpad
 */

import { escapeHtml } from "./render.js?v=20261219h";

const CURSOR_THROTTLE_MS = 60;
const CURSOR_IDLE_MS = 5500;
const TYPING_DEBOUNCE_MS = 160;
const PING_INTERVAL_MS = 25000;

const ctx = {
  dom: null,
  state: null,
  callbacks: null,
  ws: null,
  connected: false,
  reconnectTimer: null,
  reconnectDelay: 1000,
  pingTimer: null,
  lastRoomKey: "",
  peers: new Map(), // peer_id -> peer dict
  drafts: new Map(), // peer_id -> { peer_id, handle, display_name, avatar_url, color, text }
  cursors: new Map(), // peer_id -> { ...cursorMsg, lastSeen }
  cursorEls: new Map(), // peer_id -> DOM node
  lastCursorSent: 0,
  typingTimer: null,
  idleSweepTimer: null,
  wsSyncTimer: null,
  // Phase 3 OT co-editor state
  docProjectId: "",
  docText: "",
  docRev: 0,
  docCarets: [],
  suppressNoteInput: false,
  suppressFollowScroll: false,
};

function initialsFor(nameOrHandle) {
  const s = String(nameOrHandle || "?").replace(/^@/, "").trim();
  const parts = s.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return s.slice(0, 2).toUpperCase() || "?";
}

function avatarHtml(peer, sizeClass = "") {
  const color = peer.color || "#10b981";
  const label = peer.display_name || peer.handle || "Researcher";
  const px = sizeClass === "collab-avatar--xs" ? 16 : sizeClass === "collab-avatar--sm" ? 18 : 20;
  if (peer.avatar_url) {
    return `<span class="collab-avatar ${sizeClass}" style="--peer-color:${escapeHtml(color)}"><img src="${escapeHtml(peer.avatar_url)}" alt="${escapeHtml(label)}" width="${px}" height="${px}"></span>`;
  }
  return `<span class="collab-avatar collab-avatar--initials ${sizeClass}" style="--peer-color:${escapeHtml(color)}">${escapeHtml(initialsFor(label))}</span>`;
}

function wsUrl() {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/api/ws/collab`;
}

function currentRoomPayload() {
  return {
    team_id: ctx.state?.activeTeamId || "",
    chat_id: ctx.state?.activeChatId || "",
    session_id: ctx.state?.dagSessionId || ctx.state?.sessionId || "",
    project_id: ctx.state?.activeProjectId || "",
  };
}

function roomKey(p) {
  return `${p.team_id}|${p.chat_id}|${p.session_id}|${p.project_id}`;
}

function sendFrame(frame) {
  if (!ctx.ws || ctx.ws.readyState !== WebSocket.OPEN) return false;
  try {
    ctx.ws.send(JSON.stringify(frame));
    return true;
  } catch {
    return false;
  }
}

export function getPeerId() {
  return ctx.state?.collab?.peerId || "";
}

// ------------------------------------------------------------------ Presence & Follow UI
function renderPresenceBar() {
  const bar = ctx.dom?.collabPresenceBar;
  if (!bar) return;
  const selfId = ctx.state?.collab?.peerId || "";
  const all = Array.from(ctx.peers.values());
  const others = all.filter((p) => p.peer_id !== selfId);
  const inTeam = Boolean(ctx.state?.activeTeamId);

  if (others.length === 0 && !inTeam) {
    bar.classList.add("hidden");
    bar.innerHTML = "";
    renderFollowBanner();
    return;
  }

  bar.classList.remove("hidden");
  const visible = others.slice(0, 6);
  const extra = others.length - visible.length;
  const followingId = ctx.state?.collab?.followingPeerId || null;

  const chips = visible
    .map((p) => {
      const isFollowing = followingId === p.peer_id;
      const handleLabel = p.authenticated ? `@${p.handle}` : p.display_name || "Guest";
      const viewLabel =
        p.active_view === "dag"
          ? "viewing Library DAG"
          : p.active_view === "instructions"
            ? "editing Shared Notes"
            : p.chat_id && p.chat_id === ctx.state.activeChatId
              ? "in this chat"
              : "online in team";
      const typingDot = p.is_typing ? '<span class="collab-typing-pip" title="Typing"></span>' : "";
      return `
        <button type="button"
          class="collab-peer-btn ${isFollowing ? "is-following" : ""}"
          data-follow-peer="${escapeHtml(p.peer_id)}"
          title="${escapeHtml(handleLabel)} · ${escapeHtml(viewLabel)} · Click to ${isFollowing ? "stop following" : "follow"}"
          style="--peer-color:${escapeHtml(p.color || "#10b981")}">
          ${avatarHtml(p)}
          ${typingDot}
        </button>
      `;
    })
    .join("");

  const extraHtml = extra > 0 ? `<span class="collab-extra-pill">+${extra}</span>` : "";
  const countLabel =
    others.length === 0
      ? '<span class="collab-live-label"><span class="status-dot status-dot--emerald"></span>Live</span>'
      : `<span class="collab-live-label"><span class="status-dot status-dot--emerald"></span>${others.length + 1} live</span>`;

  bar.innerHTML = `${countLabel}<div class="collab-avatar-stack">${chips}${extraHtml}</div>`;
  renderFollowBanner();
}

function renderFollowBanner() {
  const banner = ctx.dom?.collabFollowBanner;
  if (!banner) return;
  const fid = ctx.state?.collab?.followingPeerId;
  const peer = fid ? ctx.peers.get(fid) : null;
  if (!peer) {
    if (fid) ctx.state.collab.followingPeerId = null;
    banner.classList.add("hidden");
    return;
  }
  const handle = peer.authenticated ? `@${peer.handle}` : peer.display_name || "Colleague";
  banner.style.setProperty("--peer-color", peer.color || "#10b981");
  banner.classList.remove("hidden");
  if (ctx.dom.collabFollowLabel) {
    ctx.dom.collabFollowLabel.textContent = `Following ${handle}`;
  }
}

export function setFollowPeer(targetPeerId) {
  const next =
    targetPeerId && targetPeerId === ctx.state.collab.followingPeerId ? null : targetPeerId || null;
  ctx.state.collab.followingPeerId = next;
  sendFrame({ type: "follow.set", target_peer_id: next });
  renderPresenceBar();
  if (next) {
    const p = ctx.peers.get(next);
    if (p) {
      const lbl = p.authenticated ? `@${p.handle}` : p.display_name || "colleague";
      ctx.callbacks?.showToast?.(`Following ${lbl} — scroll or click Stop to exit`, "success");
    }
  }
}

function applyFollowedPeerState(peer, scrollAnchor) {
  if (!peer || peer.peer_id !== ctx.state?.collab?.followingPeerId) return;
  if (peer.active_view === "dag") {
    ctx.callbacks?.openDagForFollow?.(peer.selected_dag_node_id || "");
    return;
  }
  if (peer.active_view === "instructions" && peer.project_id === ctx.state.activeProjectId) {
    ctx.callbacks?.openProjectNotesForFollow?.();
    return;
  }
  if (peer.chat_id && peer.chat_id !== ctx.state.activeChatId) {
    ctx.callbacks?.openChatForFollow?.(peer.chat_id);
    return;
  }
  if (scrollAnchor && scrollAnchor.turn_id) {
    const paneEl = scrollAnchor.pane === "left" ? ctx.dom?.leftTurns : ctx.dom?.rightTurns;
    const turnEl = paneEl?.querySelector?.(`[data-turn-id="${CSS.escape(scrollAnchor.turn_id)}"]`);
    if (turnEl && paneEl) {
      ctx.suppressFollowScroll = true;
      turnEl.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => {
        ctx.suppressFollowScroll = false;
      }, 400);
    }
  }
}

// ------------------------------------------------------------------ Live Typing Drafts (Phase 2)
function renderDraftsBar() {
  const bar = ctx.dom?.collabDraftsBar;
  if (!bar) return;
  const selfId = ctx.state?.collab?.peerId || "";
  const active = Array.from(ctx.drafts.values()).filter(
    (d) => d.peer_id !== selfId && d.text && d.text.trim()
  );
  if (!active.length) {
    bar.classList.add("hidden");
    bar.innerHTML = "";
    return;
  }
  bar.classList.remove("hidden");
  bar.innerHTML = active
    .slice(0, 3)
    .map((d) => {
      const handle = d.handle?.startsWith("guest_") ? d.display_name || "Guest" : `@${d.handle}`;
      const snippet = d.text.length > 140 ? `${d.text.slice(0, 137)}…` : d.text;
      return `
        <div class="collab-draft-pill" style="--peer-color:${escapeHtml(d.color || "#10b981")}">
          ${avatarHtml(d, "collab-avatar--xs")}
          <span class="collab-draft-author">${escapeHtml(handle)}</span>
          <span class="collab-draft-verb">is drafting</span>
          <span class="collab-draft-text">“${escapeHtml(snippet)}”</span>
        </div>
      `;
    })
    .join("");
}

export function notifyLocalTyping(text) {
  if (!ctx.connected || ctx.state?.activeTeamRole === "viewer") return;
  if (!ctx.state?.activeChatId) return;
  if (ctx.typingTimer) clearTimeout(ctx.typingTimer);
  const cleaned = String(text || "");
  if (!cleaned.trim()) {
    sendFrame({ type: "typing.update", is_typing: false, text: "" });
    return;
  }
  ctx.typingTimer = setTimeout(() => {
    ctx.typingTimer = null;
    sendFrame({ type: "typing.update", is_typing: true, text: cleaned.slice(0, 500) });
  }, TYPING_DEBOUNCE_MS);
}

export function clearLocalTyping() {
  if (ctx.typingTimer) {
    clearTimeout(ctx.typingTimer);
    ctx.typingTimer = null;
  }
  if (ctx.connected) {
    sendFrame({ type: "typing.update", is_typing: false, text: "" });
  }
}

export function notifyViewState(payload) {
  if (!ctx.connected) return;
  sendFrame({ type: "view.state", ...payload });
}

// ------------------------------------------------------------------ Figma Anchor-Relative Cursors (Phase 3)
function removeCursorEl(peerId) {
  const el = ctx.cursorEls.get(peerId);
  if (el) {
    el.remove();
    ctx.cursorEls.delete(peerId);
  }
  ctx.cursors.delete(peerId);
}

function getOrCreateCursorEl(peerId, data, layerEl) {
  let el = ctx.cursorEls.get(peerId);
  if (el && el.parentElement !== layerEl) {
    el.remove();
    el = null;
  }
  if (!el) {
    el = document.createElement("div");
    el.className = "collab-cursor";
    el.dataset.peerId = peerId;
    const color = data.color || "#10b981";
    const handle = data.handle?.startsWith("guest_") ? data.display_name || "Guest" : `@${data.handle}`;
    el.style.setProperty("--peer-color", color);
    el.innerHTML = `
      <svg class="collab-cursor-arrow" viewBox="0 0 18 18" width="16" height="16" aria-hidden="true">
        <path d="M2 1.5L15.5 7.5L9.2 9.7L6.8 15.8L2 1.5Z" fill="${escapeHtml(color)}" stroke="#0b0d10" stroke-width="1.2" stroke-linejoin="round"/>
      </svg>
      <span class="collab-cursor-tag">${escapeHtml(handle)}</span>
    `;
    layerEl.appendChild(el);
    ctx.cursorEls.set(peerId, el);
  }
  return el;
}

function resolveCursorPixels(cur) {
  if (!cur) return null;
  if (cur.surface === "dag") {
    const wrap = ctx.dom?.dagSvgWrap;
    if (!wrap || ctx.dom?.dagDrawer?.classList.contains("hidden")) return null;
    const svg = wrap.querySelector("svg.dag-svg");
    if (!svg) return null;
    const layer = ctx.dom?.dagCursorLayer;
    if (!layer) return null;
    const svgRect = svg.getBoundingClientRect();
    const layerRect = layer.getBoundingClientRect();
    return {
      layer,
      x: svgRect.left - layerRect.left + cur.rx * svgRect.width,
      y: svgRect.top - layerRect.top + cur.ry * svgRect.height,
    };
  }

  const layer = ctx.dom?.collabCursorLayer;
  if (!layer || ctx.dom?.splitWorkspace?.classList.contains("hidden")) return null;
  const pane = cur.surface === "left" ? ctx.dom?.paneLeft : ctx.dom?.paneRight;
  if (!pane) return null;

  let targetEl = null;
  if (cur.sub_anchor) {
    targetEl = pane.querySelector(`[data-claim-id="${CSS.escape(cur.sub_anchor)}"]`);
  }
  if (!targetEl && cur.anchor_id) {
    targetEl = pane.querySelector(`[data-turn-id="${CSS.escape(cur.anchor_id)}"]`);
  }
  if (!targetEl) {
    targetEl = pane;
  }
  const rect = targetEl.getBoundingClientRect();
  const paneRect = pane.getBoundingClientRect();
  const layerRect = layer.getBoundingClientRect();
  const absX = rect.left + cur.rx * rect.width;
  const absY = rect.top + cur.ry * rect.height;
  // Hide cursor if scrolled outside visible pane bounds
  if (absY < paneRect.top - 12 || absY > paneRect.bottom + 12) {
    return null;
  }
  return {
    layer,
    x: absX - layerRect.left,
    y: absY - layerRect.top,
  };
}

function projectAllCursors() {
  const now = Date.now();
  for (const [peerId, entry] of ctx.cursors.entries()) {
    if (now - entry.lastSeen > CURSOR_IDLE_MS) {
      removeCursorEl(peerId);
      continue;
    }
    const pos = resolveCursorPixels(entry.cursor);
    const existing = ctx.cursorEls.get(peerId);
    if (!pos) {
      if (existing) existing.classList.add("is-hidden");
      continue;
    }
    const el = getOrCreateCursorEl(peerId, entry, pos.layer);
    el.classList.remove("is-hidden");
    el.style.transform = `translate3d(${Math.round(pos.x)}px, ${Math.round(pos.y)}px, 0)`;
    const tagEl = el.querySelector(".collab-cursor-tag");
    if (tagEl) {
      const baseHandle = entry.handle?.startsWith("guest_")
        ? entry.display_name || "Guest"
        : `@${entry.handle}`;
      tagEl.textContent = entry.cursor.label ? `${baseHandle} · ${entry.cursor.label}` : baseHandle;
    }
  }
}

function handleSurfacePointerMove(surface, ev) {
  if (!ctx.connected) return;
  const now = performance.now();
  if (now - ctx.lastCursorSent < CURSOR_THROTTLE_MS) return;

  if (surface === "dag") {
    const svg = ctx.dom?.dagSvgWrap?.querySelector("svg.dag-svg");
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const rx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    const ry = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
    const nodeEl = ev.target?.closest?.(".dag-node");
    const blockId = nodeEl?.getAttribute("data-block-id") || "";
    const constName = nodeEl?.getAttribute("data-const-name") || "";
    ctx.lastCursorSent = now;
    sendFrame({
      type: "cursor.move",
      surface: "dag",
      anchor_id: blockId,
      rx,
      ry,
      label: constName ? constName.replace(/^Stored\./, "") : "",
    });
    return;
  }

  const pane = surface === "left" ? ctx.dom?.paneLeft : ctx.dom?.paneRight;
  if (!pane) return;
  const claimEl = ev.target?.closest?.("[data-claim-id]");
  const turnEl = ev.target?.closest?.("[data-turn-id]");
  const targetEl = claimEl || turnEl || pane;
  const rect = targetEl.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const rx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
  const ry = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
  ctx.lastCursorSent = now;
  sendFrame({
    type: "cursor.move",
    surface,
    anchor_id: turnEl?.dataset?.turnId || "",
    sub_anchor: claimEl?.dataset?.claimId || "",
    rx,
    ry,
    label: "",
  });
}

// ------------------------------------------------------------------ Phase 3: OT Co-Editor for Project Instructions
function computeSingleSplice(oldText, newText) {
  let start = 0;
  const minLen = Math.min(oldText.length, newText.length);
  while (start < minLen && oldText.charCodeAt(start) === newText.charCodeAt(start)) {
    start += 1;
  }
  let oldEnd = oldText.length;
  let newEnd = newText.length;
  while (
    oldEnd > start &&
    newEnd > start &&
    oldText.charCodeAt(oldEnd - 1) === newText.charCodeAt(newEnd - 1)
  ) {
    oldEnd -= 1;
    newEnd -= 1;
  }
  return {
    pos: start,
    del_len: oldEnd - start,
    ins_text: newText.slice(start, newEnd),
  };
}

function transformClientIndex(idx, op) {
  if (!op) return idx;
  if (idx <= op.pos) return idx;
  const delEnd = op.pos + (op.del_len || 0);
  const insLen = (op.ins_text || "").length;
  if (idx <= delEnd) return op.pos + insLen;
  return idx - (op.del_len || 0) + insLen;
}

function lineColForOffset(text, offset) {
  const safe = Math.max(0, Math.min(offset, text.length));
  const before = text.slice(0, safe);
  const lines = before.split("\n");
  return { line: lines.length, col: lines[lines.length - 1].length + 1 };
}

function renderCoEditorCarets() {
  const strip = ctx.dom?.projectNotesCarets;
  if (!strip) return;
  const selfId = ctx.state?.collab?.peerId || "";
  const others = (ctx.docCarets || []).filter((c) => c.peer_id !== selfId);
  if (!others.length) {
    strip.innerHTML = '<span class="mini-status">Live OT sync ready</span>';
    return;
  }
  strip.innerHTML = others
    .map((c) => {
      const lc = lineColForOffset(ctx.docText, c.start || 0);
      const handle = c.handle?.startsWith("guest_") ? c.display_name || "Guest" : `@${c.handle}`;
      return `<span class="coedit-caret-pill" style="--peer-color:${escapeHtml(c.color || "#10b981")}"><span class="coedit-caret-dot"></span>${escapeHtml(handle)} · Ln ${lc.line}:${lc.col}</span>`;
    })
    .join("");
}

export function loadProjectNotesSnapshot(snapshot) {
  const ta = ctx.dom?.projectNotesTextarea;
  if (!snapshot) {
    ctx.docProjectId = "";
    ctx.docText = "";
    ctx.docRev = 0;
    ctx.docCarets = [];
    if (ta) ta.value = "";
    renderCoEditorCarets();
    return;
  }
  ctx.docProjectId = snapshot.project_id || "";
  ctx.docText = snapshot.text || "";
  ctx.docRev = Number(snapshot.rev || 0);
  ctx.docCarets = Array.isArray(snapshot.carets) ? snapshot.carets : [];
  if (ctx.state?.collab) {
    ctx.state.collab.instructionsRev = ctx.docRev;
    ctx.state.collab.instructionsCarets = ctx.docCarets;
  }
  if (ta) {
    ctx.suppressNoteInput = true;
    ta.value = ctx.docText;
    ta.readOnly = ctx.state?.activeTeamRole === "viewer";
    ctx.suppressNoteInput = false;
  }
  if (ctx.dom?.projectNotesRev) {
    ctx.dom.projectNotesRev.textContent = `rev ${ctx.docRev}`;
  }
  renderCoEditorCarets();
}

function handleRemoteInstructionsUpdate(msg) {
  if (!msg || msg.project_id !== ctx.docProjectId) return;
  const ta = ctx.dom?.projectNotesTextarea;
  const selfId = ctx.state?.collab?.peerId || "";
  const isSelf = msg.editor?.peer_id === selfId;

  ctx.docRev = Number(msg.rev || ctx.docRev);
  ctx.docCarets = Array.isArray(msg.carets) ? msg.carets : ctx.docCarets;

  // Update cached instructions on active project in state
  const proj = (ctx.state?.projects || []).find((p) => p.project_id === msg.project_id);
  if (proj) {
    proj.instructions = msg.text;
    proj.instructions_rev = ctx.docRev;
  }

  if (ta && !isSelf && typeof msg.text === "string" && ta.value !== msg.text) {
    const oldStart = ta.selectionStart ?? 0;
    const oldEnd = ta.selectionEnd ?? 0;
    const nextStart = transformClientIndex(oldStart, msg.op);
    const nextEnd = transformClientIndex(oldEnd, msg.op);
    ctx.suppressNoteInput = true;
    ta.value = msg.text;
    if (document.activeElement === ta) {
      ta.setSelectionRange(
        Math.max(0, Math.min(msg.text.length, nextStart)),
        Math.max(0, Math.min(msg.text.length, nextEnd))
      );
    }
    ctx.suppressNoteInput = false;
  }
  ctx.docText = typeof msg.text === "string" ? msg.text : ctx.docText;
  if (ctx.dom?.projectNotesRev) {
    const who =
      msg.editor && !isSelf
        ? ` · @${msg.editor.handle}`
        : "";
    ctx.dom.projectNotesRev.textContent = `rev ${ctx.docRev}${who}`;
  }
  renderCoEditorCarets();
}

function bindCoEditorEvents() {
  const ta = ctx.dom?.projectNotesTextarea;
  if (!ta) return;

  ta.addEventListener("input", () => {
    if (ctx.suppressNoteInput || ctx.state?.activeTeamRole === "viewer") return;
    if (!ctx.docProjectId) return;
    const nextText = ta.value;
    const op = computeSingleSplice(ctx.docText, nextText);
    ctx.docText = nextText;
    // Update cached project copy immediately for prompts
    const proj = (ctx.state?.projects || []).find((p) => p.project_id === ctx.docProjectId);
    if (proj) proj.instructions = nextText;

    if (ctx.connected) {
      sendFrame({
        type: "instructions.patch",
        project_id: ctx.docProjectId,
        base_rev: ctx.docRev,
        pos: op.pos,
        del_len: op.del_len,
        ins_text: op.ins_text,
        caret_start: ta.selectionStart ?? 0,
        caret_end: ta.selectionEnd ?? 0,
      });
    } else {
      ctx.callbacks?.saveProjectInstructionsFallback?.(ctx.docProjectId, nextText);
    }
  });

  const sendCaret = () => {
    if (!ctx.connected || !ctx.docProjectId || ctx.state?.activeTeamRole === "viewer") return;
    sendFrame({
      type: "instructions.patch",
      project_id: ctx.docProjectId,
      caret_only: true,
      caret_start: ta.selectionStart ?? 0,
      caret_end: ta.selectionEnd ?? 0,
    });
  };
  ta.addEventListener("keyup", sendCaret);
  ta.addEventListener("click", sendCaret);
  ta.addEventListener("select", sendCaret);
  ta.addEventListener("focus", () => notifyViewState({ active_view: "instructions" }));
}

// ------------------------------------------------------------------ WebSocket Handling
function handleWsMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  switch (msg.type) {
    case "welcome":
    case "room.ready": {
      ctx.state.collab.connected = true;
      ctx.state.collab.selfPeer = msg.peer || null;
      ctx.state.collab.peerId = msg.peer?.peer_id || "";
      ctx.peers.clear();
      ctx.drafts.clear();
      for (const pid of Array.from(ctx.cursorEls.keys())) removeCursorEl(pid);
      for (const p of msg.peers || []) {
        ctx.peers.set(p.peer_id, p);
        if (p.is_typing && p.draft_text) {
          ctx.drafts.set(p.peer_id, {
            peer_id: p.peer_id,
            handle: p.handle,
            display_name: p.display_name,
            avatar_url: p.avatar_url,
            color: p.color,
            text: p.draft_text,
          });
        }
      }
      if (msg.instructions) {
        loadProjectNotesSnapshot(msg.instructions);
      }
      renderPresenceBar();
      renderDraftsBar();
      break;
    }

    case "presence.join": {
      if (msg.peer?.peer_id) {
        ctx.peers.set(msg.peer.peer_id, msg.peer);
        renderPresenceBar();
      }
      break;
    }

    case "presence.leave": {
      if (msg.peer_id) {
        ctx.peers.delete(msg.peer_id);
        ctx.drafts.delete(msg.peer_id);
        removeCursorEl(msg.peer_id);
        if (ctx.state.collab.followingPeerId === msg.peer_id) {
          ctx.state.collab.followingPeerId = null;
        }
        renderPresenceBar();
        renderDraftsBar();
      }
      break;
    }

    case "presence.update": {
      if (msg.peer?.peer_id) {
        ctx.peers.set(msg.peer.peer_id, msg.peer);
        renderPresenceBar();
        applyFollowedPeerState(msg.peer, msg.scroll_anchor || null);
      }
      break;
    }

    case "typing.update": {
      if (msg.chat_id && msg.chat_id !== ctx.state.activeChatId) break;
      if (msg.is_typing && msg.text) {
        ctx.drafts.set(msg.peer_id, {
          peer_id: msg.peer_id,
          handle: msg.handle,
          display_name: msg.display_name,
          avatar_url: msg.avatar_url,
          color: msg.color,
          text: msg.text,
        });
      } else {
        ctx.drafts.delete(msg.peer_id);
      }
      const p = ctx.peers.get(msg.peer_id);
      if (p) p.is_typing = Boolean(msg.is_typing && msg.text);
      renderPresenceBar();
      renderDraftsBar();
      break;
    }

    case "cursor.move": {
      if (!msg.peer_id || !msg.cursor) break;
      if (msg.cursor.surface !== "dag" && msg.chat_id && msg.chat_id !== ctx.state.activeChatId) break;
      ctx.cursors.set(msg.peer_id, {
        ...msg,
        lastSeen: Date.now(),
      });
      projectAllCursors();
      break;
    }

    case "cursor.leave": {
      if (msg.peer_id) removeCursorEl(msg.peer_id);
      break;
    }

    case "turn.stream": {
      if (msg.chat_id && msg.chat_id === ctx.state.activeChatId) {
        ctx.callbacks?.onRemoteStreamEvent?.(msg);
      }
      break;
    }

    case "dag.sync": {
      const activeSid = ctx.state.dagSessionId || ctx.state.sessionId;
      if (msg.session_id && msg.session_id === activeSid && msg.dag) {
        ctx.callbacks?.onRemoteDagSync?.(msg);
      }
      break;
    }

    case "workspace.sync": {
      if (ctx.wsSyncTimer) clearTimeout(ctx.wsSyncTimer);
      ctx.wsSyncTimer = setTimeout(() => {
        ctx.wsSyncTimer = null;
        ctx.callbacks?.onWorkspaceSync?.(msg);
      }, 250);
      break;
    }

    case "team.sync": {
      ctx.callbacks?.onTeamSync?.(msg);
      break;
    }

    case "instructions.update": {
      handleRemoteInstructionsUpdate(msg);
      break;
    }

    case "instructions.resync": {
      if (msg.project_id === ctx.docProjectId) {
        loadProjectNotesSnapshot(msg);
      }
      break;
    }

    case "instructions.caret": {
      if (msg.project_id === ctx.docProjectId && msg.caret?.peer_id) {
        const idx = ctx.docCarets.findIndex((c) => c.peer_id === msg.caret.peer_id);
        if (idx >= 0) ctx.docCarets[idx] = msg.caret;
        else ctx.docCarets.push(msg.caret);
        renderCoEditorCarets();
      }
      break;
    }

    default:
      break;
  }
}

export function syncCollabRoom() {
  const payload = currentRoomPayload();
  const nextKey = roomKey(payload);
  ctx.lastRoomKey = nextKey;
  if (ctx.connected && ctx.ws && ctx.ws.readyState === WebSocket.OPEN) {
    sendFrame({ type: "room.switch", ...payload });
  } else {
    connectCollab();
  }
}

export function reconnectCollab() {
  if (ctx.reconnectTimer) {
    clearTimeout(ctx.reconnectTimer);
    ctx.reconnectTimer = null;
  }
  if (ctx.ws) {
    try {
      ctx.ws.onclose = null;
      ctx.ws.close();
    } catch {
      // ignore
    }
    ctx.ws = null;
  }
  ctx.connected = false;
  ctx.reconnectDelay = 1000;
  connectCollab();
}

function connectCollab() {
  if (typeof WebSocket === "undefined") return;
  if (ctx.ws && (ctx.ws.readyState === WebSocket.OPEN || ctx.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const clientId = ctx.state?.clientId || "";
  const token = ctx.state?.gigaleanSession?.token || "";
  if (!clientId && !token) return;

  try {
    const sock = new WebSocket(wsUrl());
    ctx.ws = sock;

    sock.addEventListener("open", () => {
      ctx.connected = true;
      ctx.reconnectDelay = 1000;
      const room = currentRoomPayload();
      ctx.lastRoomKey = roomKey(room);
      sendFrame({
        type: "hello",
        token: ctx.state?.gigaleanSession?.token || "",
        client_id: ctx.state?.clientId || "",
        ...room,
      });
      if (ctx.pingTimer) clearInterval(ctx.pingTimer);
      ctx.pingTimer = setInterval(() => {
        sendFrame({ type: "ping" });
      }, PING_INTERVAL_MS);
    });

    sock.addEventListener("message", (ev) => {
      try {
        handleWsMessage(JSON.parse(ev.data));
      } catch {
        // Ignore malformed frame
      }
    });

    sock.addEventListener("close", () => {
      ctx.connected = false;
      ctx.state.collab.connected = false;
      if (ctx.pingTimer) {
        clearInterval(ctx.pingTimer);
        ctx.pingTimer = null;
      }
      ctx.ws = null;
      if (ctx.reconnectTimer) clearTimeout(ctx.reconnectTimer);
      ctx.reconnectTimer = setTimeout(() => {
        ctx.reconnectTimer = null;
        ctx.reconnectDelay = Math.min(12000, ctx.reconnectDelay * 1.8);
        connectCollab();
      }, ctx.reconnectDelay);
    });

    sock.addEventListener("error", () => {
      // Close handler schedules reconnect
    });
  } catch {
    // WebSocket blocked or unavailable
  }
}

export function initCollab({ dom, state, callbacks }) {
  ctx.dom = dom;
  ctx.state = state;
  ctx.callbacks = callbacks;

  dom.collabPresenceBar?.addEventListener("click", (ev) => {
    const btn = ev.target.closest?.("[data-follow-peer]");
    if (btn) {
      setFollowPeer(btn.dataset.followPeer);
    }
  });

  dom.collabFollowStopBtn?.addEventListener("click", () => setFollowPeer(null));

  // Anchor-relative pointer tracking on Chat panes and DAG SVG
  dom.paneLeft?.addEventListener("pointermove", (ev) => handleSurfacePointerMove("left", ev));
  dom.paneRight?.addEventListener("pointermove", (ev) => handleSurfacePointerMove("right", ev));
  dom.dagSvgWrap?.addEventListener("pointermove", (ev) => handleSurfacePointerMove("dag", ev));

  const onLeave = () => {
    if (ctx.connected) sendFrame({ type: "cursor.leave" });
  };
  dom.splitWorkspace?.addEventListener("pointerleave", onLeave);
  dom.dagSvgWrap?.addEventListener("pointerleave", onLeave);

  // Re-project cursors on scroll and cancel follow if user manually scrolls
  let scrollBroadcastTimer = null;
  const onPaneScroll = (paneName, scrollEl) => {
    projectAllCursors();
    if (!ctx.suppressFollowScroll && state.collab.followingPeerId) {
      setFollowPeer(null);
    }
    if (!ctx.connected) return;
    if (scrollBroadcastTimer) return;
    scrollBroadcastTimer = setTimeout(() => {
      scrollBroadcastTimer = null;
      const turns = scrollEl?.querySelectorAll?.("[data-turn-id]");
      if (!turns || !turns.length) return;
      const midY = scrollEl.getBoundingClientRect().top + scrollEl.clientHeight * 0.4;
      let bestId = turns[turns.length - 1].dataset.turnId || "";
      for (const t of turns) {
        const r = t.getBoundingClientRect();
        if (r.top <= midY && r.bottom >= midY) {
          bestId = t.dataset.turnId || bestId;
          break;
        }
      }
      notifyViewState({
        active_view: "chat",
        scroll_anchor: { pane: paneName, turn_id: bestId, ratio: 0.5 },
      });
    }, 240);
  };
  dom.leftTurns?.addEventListener("scroll", () => onPaneScroll("left", dom.leftTurns), { passive: true });
  dom.rightTurns?.addEventListener("scroll", () => onPaneScroll("right", dom.rightTurns), { passive: true });
  dom.dagSvgWrap?.addEventListener("scroll", projectAllCursors, { passive: true });
  window.addEventListener("resize", projectAllCursors);

  // Sweep stale cursors periodically
  ctx.idleSweepTimer = setInterval(projectAllCursors, 1200);

  bindCoEditorEvents();
  connectCollab();
}
