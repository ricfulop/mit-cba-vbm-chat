/**
 * Persistent Projects & Chat History sidebar controller.
 * Supports isolated guest workspaces (X-Vbm-Client-Id) and GigaLean @handle sync,
 * plus optional shared VBM .olean proof libraries per project.
 */

import {
  claimGuestWorkspace,
  createProject,
  deleteChat,
  deleteProject,
  fetchGuestSummary,
  getChat,
  listChats,
  listProjects,
  updateChatMeta,
  updateProject,
  upsertChat,
} from "./api.js?v=20261219g";
import { escapeHtml } from "./render.js?v=20261219g";
import { generateChatId, saveSidebarPref } from "./state.js?v=20261219g";

const ws = {
  dom: null,
  state: null,
  callbacks: null,
  persistTimer: null,
  searchTimer: null,
  editingProjectId: null,
  customTitles: new Map(), // chatId -> true once user explicitly renames
};

function authCtx() {
  return {
    token: ws.state?.gigaleanSession?.token || "",
    clientId: ws.state?.clientId || "",
  };
}

function isSignedIn() {
  return Boolean(ws.state?.gigaleanSession?.token && ws.state?.gigaleanSession?.profile?.handle);
}

function compactTurnsForSave(turns) {
  return (turns || []).slice(-100).map((t) => ({
    turnId: t.turnId,
    question: t.question,
    model: t.model,
    verifyMode: t.verifyMode,
    sandboxId: t.sandboxId || null,
    defaultWithdrawConst: t.defaultWithdrawConst || "",
    left: {
      text: t.left?.text || "",
      done: Boolean(t.left?.done),
      elapsedMs: t.left?.elapsedMs ?? null,
      inputTokens: t.left?.inputTokens || 0,
      outputTokens: t.left?.outputTokens || 0,
      modelName: t.left?.modelName || "",
      error: t.left?.error || null,
    },
    right: {
      text: t.right?.text || "",
      done: Boolean(t.right?.done),
      elapsedMs: t.right?.elapsedMs ?? null,
      inputTokens: t.right?.inputTokens || 0,
      outputTokens: t.right?.outputTokens || 0,
      modelName: t.right?.modelName || "",
      steps: (t.right?.steps || []).slice(-30),
      gigalean: t.right?.gigalean || null,
      claims: (t.right?.claims || []).slice(-20),
      cacheHits: t.right?.cacheHits || 0,
      verifiedCount: t.right?.verifiedCount || 0,
      reusedCount: t.right?.reusedCount || 0,
      error: t.right?.error || null,
    },
  }));
}

function deriveChatTitle(turns) {
  const first = (turns || [])[0];
  if (!first?.question) return "Untitled Chat";
  const cleaned = String(first.question).replace(/\s+/g, " ").trim();
  return cleaned.length > 72 ? `${cleaned.slice(0, 69)}…` : cleaned;
}

function derivePreview(turns) {
  const last = (turns || [])[turns.length - 1];
  const raw = last?.right?.text || last?.left?.text || last?.question || "";
  const cleaned = String(raw).replace(/[#*`_$]+/g, "").replace(/\s+/g, " ").trim();
  return cleaned.slice(0, 180);
}

function countVerifiedInTurns(turns) {
  const seen = new Set();
  for (const t of turns || []) {
    for (const c of t.right?.claims || []) {
      if (c.trust_level === "T0_KERNEL" || c.trust_level === "T0_CACHED") {
        seen.add(c.const_name || c.block_id || c.claim_id);
      }
    }
  }
  return seen.size;
}

function groupLabelForTimestamp(tsSec) {
  const now = new Date();
  const d = new Date(Number(tsSec || 0) * 1000);
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfYesterday = startOfToday - 86_400_000;
  const startOf7d = startOfToday - 7 * 86_400_000;
  const ms = d.getTime();
  if (ms >= startOfToday) return "Today";
  if (ms >= startOfYesterday) return "Yesterday";
  if (ms >= startOf7d) return "Previous 7 Days";
  return "Older";
}

function activeProject() {
  if (!ws.state?.activeProjectId) return null;
  return (ws.state.projects || []).find((p) => p.project_id === ws.state.activeProjectId) || null;
}

export function applySidebarVisibility() {
  const open = Boolean(ws.state?.sidebarOpen);
  ws.dom?.workspaceSidebar?.classList.toggle("is-collapsed", !open);
  ws.dom?.workspaceSidebar?.classList.toggle("is-mobile-open", open && window.innerWidth < 960);
  ws.dom?.sidebarToggleBtn?.setAttribute("aria-expanded", open ? "true" : "false");
}

export function toggleSidebar(force) {
  ws.state.sidebarOpen = typeof force === "boolean" ? force : !ws.state.sidebarOpen;
  saveSidebarPref(ws.state.sidebarOpen);
  applySidebarVisibility();
}

export function syncWorkspaceAuthUI() {
  if (!ws.dom) return;
  const signedIn = isSignedIn();
  if (ws.dom.sbSyncStatus) {
    ws.dom.sbSyncStatus.textContent = signedIn
      ? `Synced to @${ws.state.gigaleanSession.profile.handle}`
      : "Saved to this browser";
  }
  const gc = ws.state.guestImportCounts || { projects: 0, chats: 0 };
  const totalGuest = (gc.projects || 0) + (gc.chats || 0);
  if (ws.dom.sbClaimGuestBtn) {
    ws.dom.sbClaimGuestBtn.classList.toggle("hidden", !(signedIn && totalGuest > 0));
    if (signedIn && totalGuest > 0) {
      ws.dom.sbClaimGuestBtn.textContent = `Import ${totalGuest} local item${totalGuest === 1 ? "" : "s"}`;
    }
  }
}

export function renderProjectBanner() {
  const banner = ws.dom?.projectBanner;
  if (!banner) return;
  const proj = activeProject();
  if (!proj) {
    banner.classList.add("hidden");
    return;
  }
  banner.classList.remove("hidden");
  if (ws.dom.projectBannerName) ws.dom.projectBannerName.textContent = proj.name;
  if (ws.dom.projectBannerMeta) {
    const blocks = Number(proj.active_blocks || ws.state.dag?.active_count || 0);
    ws.dom.projectBannerMeta.textContent = proj.shared_vbm
      ? `Shared VBM Library · ${blocks} T0 block${blocks === 1 ? "" : "s"} · ${proj.chat_count || 0} chat${proj.chat_count === 1 ? "" : "s"}`
      : `Isolated chat stores · ${proj.chat_count || 0} chat${proj.chat_count === 1 ? "" : "s"}`;
  }
}

function renderSidebarLists() {
  const projList = ws.dom?.sbProjectsList;
  const chatList = ws.dom?.sbChatsList;
  const projects = ws.state.projects || [];
  const chats = ws.state.chats || [];

  if (ws.dom?.sbAllChatsBtn) {
    ws.dom.sbAllChatsBtn.classList.toggle("is-active", !ws.state.activeProjectId);
  }
  if (ws.dom?.sbAllCount) {
    const totalChats = projects.reduce((acc, p) => acc + (p.chat_count || 0), 0);
    ws.dom.sbAllCount.textContent = String(
      ws.state.activeProjectId ? Math.max(totalChats, chats.length) : chats.length
    );
  }

  if (projList) {
    if (!projects.length) {
      projList.innerHTML = '<div class="sb-empty">No projects yet. Group chats and share a VBM proof library.</div>';
    } else {
      projList.innerHTML = projects
        .map((p) => {
          const isAct = p.project_id === ws.state.activeProjectId;
          const t0Pill = p.shared_vbm
            ? `<span class="sb-pill sb-pill--emerald mono">${p.active_blocks || 0} T0</span>`
            : "";
          return `
            <div class="sb-project-item ${isAct ? "is-active" : ""}" data-proj-select="${escapeHtml(p.project_id)}">
              <div class="sb-item-main">
                <span class="sb-item-title">${escapeHtml(p.name)}</span>
                <div class="sb-item-sub">
                  <span>${p.chat_count || 0} chat${p.chat_count === 1 ? "" : "s"}</span>
                  ${t0Pill}
                </div>
              </div>
              <div class="sb-item-actions">
                <button type="button" class="sb-icon-btn" data-proj-edit="${escapeHtml(p.project_id)}" title="Edit project">✎</button>
                <button type="button" class="sb-icon-btn sb-icon-btn--danger" data-proj-del="${escapeHtml(p.project_id)}" title="Delete project">×</button>
              </div>
            </div>
          `;
        })
        .join("");
    }
  }

  if (chatList) {
    if (!chats.length) {
      chatList.innerHTML = ws.state.chatSearch
        ? '<div class="sb-empty">No matching chats.</div>'
        : '<div class="sb-empty">Your conversations will appear here automatically.</div>';
    } else {
      const grouped = new Map();
      for (const c of chats) {
        const label = c.pinned ? "Pinned" : groupLabelForTimestamp(c.updated_at);
        if (!grouped.has(label)) grouped.set(label, []);
        grouped.get(label).push(c);
      }
      const order = ["Pinned", "Today", "Yesterday", "Previous 7 Days", "Older"];
      const chunks = [];
      for (const label of order) {
        const items = grouped.get(label);
        if (!items || !items.length) continue;
        chunks.push(`<div class="sb-group-label">${label}</div>`);
        for (const c of items) {
          const isAct = c.chat_id === ws.state.activeChatId;
          const proj = !ws.state.activeProjectId && c.project_id
            ? projects.find((p) => p.project_id === c.project_id)
            : null;
          const t0Badge = c.verified_count
            ? `<span class="sb-pill sb-pill--emerald mono">${c.verified_count} T0</span>`
            : "";
          const projTag = proj
            ? `<span class="sb-pill">${escapeHtml(proj.name)}</span>`
            : "";
          chunks.push(`
            <div class="sb-chat-item ${isAct ? "is-active" : ""}" data-chat-open="${escapeHtml(c.chat_id)}">
              <div class="sb-item-main">
                <span class="sb-item-title">${c.pinned ? "★ " : ""}${escapeHtml(c.title || "Untitled Chat")}</span>
                <div class="sb-item-sub">
                  <span>${c.turn_count || 0} turn${c.turn_count === 1 ? "" : "s"}</span>
                  ${t0Badge}
                  ${projTag}
                </div>
              </div>
              <div class="sb-item-actions">
                <button type="button" class="sb-icon-btn" data-chat-pin="${escapeHtml(c.chat_id)}" title="${c.pinned ? "Unpin" : "Pin"}">${c.pinned ? "★" : "☆"}</button>
                <button type="button" class="sb-icon-btn" data-chat-rename="${escapeHtml(c.chat_id)}" title="Rename">✎</button>
                ${projects.length ? `<button type="button" class="sb-icon-btn" data-chat-move="${escapeHtml(c.chat_id)}" title="Move to project">⇄</button>` : ""}
                <button type="button" class="sb-icon-btn sb-icon-btn--danger" data-chat-del="${escapeHtml(c.chat_id)}" title="Delete">×</button>
              </div>
            </div>
          `);
        }
      }
      chatList.innerHTML = chunks.join("");
    }
  }
}

export async function refreshWorkspace() {
  if (!ws.dom?.workspaceSidebar) return;
  const auth = authCtx();
  try {
    const [projects, chats] = await Promise.all([
      listProjects(auth),
      listChats(
        {
          project_id: ws.state.activeProjectId || "",
          q: ws.state.chatSearch || "",
          limit: 120,
        },
        auth
      ),
    ]);
    ws.state.projects = Array.isArray(projects) ? projects : [];
    ws.state.chats = Array.isArray(chats) ? chats : [];
    if (
      ws.state.activeProjectId &&
      !ws.state.projects.some((p) => p.project_id === ws.state.activeProjectId)
    ) {
      ws.state.activeProjectId = null;
    }
    if (isSignedIn() && auth.clientId) {
      try {
        ws.state.guestImportCounts = await fetchGuestSummary(auth.clientId);
      } catch {
        ws.state.guestImportCounts = { projects: 0, chats: 0 };
      }
    } else {
      ws.state.guestImportCounts = { projects: 0, chats: 0 };
    }
    syncWorkspaceAuthUI();
    renderProjectBanner();
    renderSidebarLists();
  } catch (err) {
    if (ws.dom.sbChatsList) {
      ws.dom.sbChatsList.innerHTML = `<div class="sb-empty">History unavailable: ${escapeHtml(err.message || "error")}</div>`;
    }
  }
}

async function persistActiveChatNow() {
  if (!ws.state?.turns?.length) return;
  if (!ws.state.activeChatId) {
    ws.state.activeChatId = generateChatId();
  }
  const chatId = ws.state.activeChatId;
  const existing = (ws.state.chats || []).find((c) => c.chat_id === chatId);
  const title =
    ws.customTitles.get(chatId) && existing?.title
      ? existing.title
      : existing?.title && existing.title !== "Untitled Chat"
        ? existing.title
        : deriveChatTitle(ws.state.turns);
  const payload = {
    session_id: ws.state.sessionId,
    project_id: ws.state.activeProjectId || null,
    title,
    model: ws.state.model || "neon",
    verify_mode: ws.state.verifyMode || "fast",
    turns: compactTurnsForSave(ws.state.turns),
    totals: ws.state.totals || {},
    verified_count: Math.max(
      countVerifiedInTurns(ws.state.turns),
      Number(ws.state.dag?.active_count || 0)
    ),
    preview: derivePreview(ws.state.turns),
  };
  try {
    await upsertChat(chatId, payload, authCtx());
    await refreshWorkspace();
  } catch {
    // Best-effort persistence; local sessionStorage copy remains intact
  }
}

export function scheduleChatPersist() {
  if (ws.persistTimer) clearTimeout(ws.persistTimer);
  ws.persistTimer = setTimeout(() => {
    ws.persistTimer = null;
    persistActiveChatNow();
  }, 300);
}

export async function flushChatPersist() {
  if (ws.persistTimer) {
    clearTimeout(ws.persistTimer);
    ws.persistTimer = null;
  }
  if (ws.state?.turns?.length) {
    await persistActiveChatNow();
  }
}

export function openProjectModal(projectToEdit = null) {
  ws.editingProjectId = projectToEdit ? projectToEdit.project_id : null;
  if (ws.dom.projectModalTitle) {
    ws.dom.projectModalTitle.textContent = projectToEdit ? "Edit Project" : "New Project";
  }
  if (ws.dom.projName) ws.dom.projName.value = projectToEdit?.name || "";
  if (ws.dom.projDesc) ws.dom.projDesc.value = projectToEdit?.description || "";
  if (ws.dom.projModel) ws.dom.projModel.value = projectToEdit?.default_model || ws.state.model || "neon";
  if (ws.dom.projMode) ws.dom.projMode.value = projectToEdit?.default_verify_mode || ws.state.verifyMode || "fast";
  if (ws.dom.projSharedVbm) {
    ws.dom.projSharedVbm.checked = projectToEdit ? Boolean(projectToEdit.shared_vbm) : true;
    ws.dom.projSharedVbm.disabled = Boolean(projectToEdit);
  }
  if (ws.dom.projSubmitBtn) {
    ws.dom.projSubmitBtn.textContent = projectToEdit ? "Save Changes" : "Create Project";
  }
  ws.dom.backdrop?.classList.remove("hidden");
  ws.dom.projectModal?.classList.remove("hidden");
  ws.dom.projName?.focus();
}

async function handleProjectSubmit(ev) {
  ev.preventDefault();
  const name = (ws.dom.projName?.value || "").trim();
  if (!name) return;
  const payload = {
    name,
    description: (ws.dom.projDesc?.value || "").trim(),
    default_model: ws.dom.projModel?.value || "neon",
    default_verify_mode: ws.dom.projMode?.value || "fast",
  };
  try {
    if (ws.dom.projSubmitBtn) ws.dom.projSubmitBtn.disabled = true;
    if (ws.editingProjectId) {
      await updateProject(ws.editingProjectId, payload, authCtx());
      ws.callbacks.showToast("Project updated", "success");
    } else {
      const created = await createProject(
        { ...payload, shared_vbm: Boolean(ws.dom.projSharedVbm?.checked) },
        authCtx()
      );
      ws.state.activeProjectId = created.project_id;
      ws.callbacks.showToast(`Created project "${created.name}"`, "success");
      await ws.callbacks.startNewChat(created.project_id);
    }
    ws.dom.projectModal?.classList.add("hidden");
    ws.callbacks.syncBackdrop?.();
    await refreshWorkspace();
  } catch (err) {
    ws.callbacks.showToast(err.message || "Could not save project", "error");
  } finally {
    if (ws.dom.projSubmitBtn) ws.dom.projSubmitBtn.disabled = false;
  }
}

async function handleOpenChat(chatId) {
  if (!chatId) return;
  try {
    await flushChatPersist();
    const detail = await getChat(chatId, authCtx());
    ws.callbacks.loadChatDetail(detail);
    if (window.innerWidth < 960) toggleSidebar(false);
    renderSidebarLists();
    renderProjectBanner();
  } catch (err) {
    ws.callbacks.showToast(err.message || "Could not open chat", "error");
  }
}

async function handleChatMove(chatId) {
  const projects = ws.state.projects || [];
  if (!projects.length) return;
  const chat = (ws.state.chats || []).find((c) => c.chat_id === chatId);
  const options = ["0: (No Project)", ...projects.map((p, i) => `${i + 1}: ${p.name}`)].join("\n");
  const choice = window.prompt(`Move "${chat?.title || "chat"}" to project:\n${options}`, "0");
  if (choice === null) return;
  const idx = Number.parseInt(choice.trim(), 10);
  if (!Number.isFinite(idx) || idx < 0 || idx > projects.length) {
    ws.callbacks.showToast("Invalid project selection", "warn");
    return;
  }
  const target = idx === 0 ? null : projects[idx - 1];
  try {
    await updateChatMeta(
      chatId,
      target ? { project_id: target.project_id } : { clear_project: true },
      authCtx()
    );
    ws.callbacks.showToast(
      target ? `Moved to "${target.name}"` : "Removed from project",
      "success"
    );
    await refreshWorkspace();
  } catch (err) {
    ws.callbacks.showToast(err.message || "Move failed", "error");
  }
}

export function initWorkspace({ dom, state, callbacks }) {
  ws.dom = dom;
  ws.state = state;
  ws.callbacks = callbacks;

  applySidebarVisibility();

  dom.sidebarToggleBtn?.addEventListener("click", () => toggleSidebar());
  dom.sbMobileCloseBtn?.addEventListener("click", () => toggleSidebar(false));
  dom.sbNewChatBtn?.addEventListener("click", async () => {
    await callbacks.startNewChat(state.activeProjectId || null);
    if (window.innerWidth < 960) toggleSidebar(false);
  });
  dom.sbNewProjectBtn?.addEventListener("click", () => openProjectModal(null));
  dom.projectBannerNewChatBtn?.addEventListener("click", () => callbacks.startNewChat(state.activeProjectId));
  dom.projectBannerDagBtn?.addEventListener("click", () => {
    const p = activeProject();
    if (p) callbacks.openProjectDag(p.vbm_session_id, p.name);
  });
  dom.projectBannerCloseBtn?.addEventListener("click", async () => {
    state.activeProjectId = null;
    renderProjectBanner();
    await refreshWorkspace();
  });

  dom.sbAllChatsBtn?.addEventListener("click", async () => {
    state.activeProjectId = null;
    renderProjectBanner();
    await refreshWorkspace();
  });

  dom.sbSearchInput?.addEventListener("input", () => {
    state.chatSearch = dom.sbSearchInput.value;
    if (ws.searchTimer) clearTimeout(ws.searchTimer);
    ws.searchTimer = setTimeout(() => refreshWorkspace(), 180);
  });

  dom.sbClaimGuestBtn?.addEventListener("click", async () => {
    try {
      const res = await claimGuestWorkspace(authCtx());
      callbacks.showToast(
        `Imported ${res.projects_moved} project(s) and ${res.chats_moved} chat(s) to @${state.gigaleanSession.profile.handle}`,
        "success"
      );
      await refreshWorkspace();
    } catch (err) {
      callbacks.showToast(err.message || "Import failed", "error");
    }
  });

  dom.sbProjectsList?.addEventListener("click", async (ev) => {
    const editBtn = ev.target.closest?.("[data-proj-edit]");
    if (editBtn) {
      ev.stopPropagation();
      const proj = (state.projects || []).find((p) => p.project_id === editBtn.dataset.projEdit);
      if (proj) openProjectModal(proj);
      return;
    }
    const delBtn = ev.target.closest?.("[data-proj-del]");
    if (delBtn) {
      ev.stopPropagation();
      const pid = delBtn.dataset.projDel;
      const proj = (state.projects || []).find((p) => p.project_id === pid);
      if (!proj) return;
      if (!window.confirm(`Delete project "${proj.name}"? Chats inside it will be kept unassigned.`)) return;
      try {
        await deleteProject(pid, false, authCtx());
        if (state.activeProjectId === pid) state.activeProjectId = null;
        callbacks.showToast(`Deleted project "${proj.name}"`, "warn");
        await refreshWorkspace();
      } catch (err) {
        callbacks.showToast(err.message || "Delete failed", "error");
      }
      return;
    }
    const row = ev.target.closest?.("[data-proj-select]");
    if (row) {
      state.activeProjectId = row.dataset.projSelect;
      renderProjectBanner();
      await refreshWorkspace();
    }
  });

  dom.sbChatsList?.addEventListener("click", async (ev) => {
    const pinBtn = ev.target.closest?.("[data-chat-pin]");
    if (pinBtn) {
      ev.stopPropagation();
      const cid = pinBtn.dataset.chatPin;
      const chat = (state.chats || []).find((c) => c.chat_id === cid);
      if (!chat) return;
      try {
        await updateChatMeta(cid, { pinned: !chat.pinned }, authCtx());
        await refreshWorkspace();
      } catch (err) {
        callbacks.showToast(err.message || "Pin update failed", "error");
      }
      return;
    }
    const renBtn = ev.target.closest?.("[data-chat-rename]");
    if (renBtn) {
      ev.stopPropagation();
      const cid = renBtn.dataset.chatRename;
      const chat = (state.chats || []).find((c) => c.chat_id === cid);
      const next = window.prompt("Rename chat:", chat?.title || "");
      if (next === null || !next.trim()) return;
      try {
        ws.customTitles.set(cid, true);
        await updateChatMeta(cid, { title: next.trim() }, authCtx());
        await refreshWorkspace();
      } catch (err) {
        callbacks.showToast(err.message || "Rename failed", "error");
      }
      return;
    }
    const moveBtn = ev.target.closest?.("[data-chat-move]");
    if (moveBtn) {
      ev.stopPropagation();
      await handleChatMove(moveBtn.dataset.chatMove);
      return;
    }
    const delBtn = ev.target.closest?.("[data-chat-del]");
    if (delBtn) {
      ev.stopPropagation();
      const cid = delBtn.dataset.chatDel;
      const chat = (state.chats || []).find((c) => c.chat_id === cid);
      if (!window.confirm(`Delete "${chat?.title || "this chat"}"?`)) return;
      try {
        await deleteChat(cid, authCtx());
        if (state.activeChatId === cid) {
          state.activeChatId = "";
          await callbacks.startNewChat(state.activeProjectId || null, { skipFlush: true });
        }
        callbacks.showToast("Chat deleted", "warn");
        await refreshWorkspace();
      } catch (err) {
        callbacks.showToast(err.message || "Delete failed", "error");
      }
      return;
    }
    const row = ev.target.closest?.("[data-chat-open]");
    if (row) {
      await handleOpenChat(row.dataset.chatOpen);
    }
  });

  dom.projectModalCloseBtn?.addEventListener("click", () => {
    dom.projectModal?.classList.add("hidden");
    callbacks.syncBackdrop?.();
  });
  dom.projectForm?.addEventListener("submit", handleProjectSubmit);

  window.addEventListener("resize", () => applySidebarVisibility());
  syncWorkspaceAuthUI();
}
