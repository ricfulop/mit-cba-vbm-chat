/**
 * Persistent Projects, Chat History & Research Teams sidebar controller.
 * Supports:
 * - Isolated guest workspaces (X-Vbm-Client-Id)
 * - Personal GigaLean @handle workspaces
 * - Shared Research Lab Teams (team:<id>) with roles (owner/member/viewer) & invite links
 * - Shared VBM .olean proof libraries per project + collapsible Shared Notes co-editor
 */

import {
  acceptTeamInvite,
  addTeamMember,
  claimGuestWorkspace,
  createProject,
  createTeam,
  createTeamInvite,
  deleteChat,
  deleteProject,
  deleteTeam,
  fetchGuestSummary,
  getChat,
  getTeamDetail,
  listChats,
  listProjects,
  listTeams,
  previewTeamInvite,
  removeTeamMember,
  revokeTeamInvite,
  updateChatMeta,
  updateProject,
  updateTeam,
  updateTeamMemberRole,
  upsertChat,
} from "./api.js?v=20261219h";
import { escapeHtml } from "./render.js?v=20261219h";
import { generateChatId, saveActiveTeamId, saveSidebarPref } from "./state.js?v=20261219j";

const ws = {
  dom: null,
  state: null,
  callbacks: null,
  persistTimer: null,
  searchTimer: null,
  editingProjectId: null,
  managingTeamId: null,
  pendingInviteToken: "",
  customTitles: new Map(), // chatId -> true once user explicitly renames
};

export function workspaceAuthCtx() {
  return {
    token: ws.state?.gigaleanSession?.token || "",
    clientId: ws.state?.clientId || "",
    teamId: ws.state?.activeTeamId || "",
    peerId: ws.state?.collab?.peerId || "",
  };
}

function isSignedIn() {
  return Boolean(ws.state?.gigaleanSession?.token && ws.state?.gigaleanSession?.profile?.handle);
}

function isViewer() {
  return Boolean(ws.state?.activeTeamId && ws.state?.activeTeamRole === "viewer");
}

function compactTurnsForSave(turns) {
  return (turns || []).slice(-100).map((t) => ({
    turnId: t.turnId,
    question: t.question,
    model: t.model,
    verifyMode: t.verifyMode,
    sandboxId: t.sandboxId || null,
    defaultWithdrawConst: t.defaultWithdrawConst || "",
    author: t.author || null,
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

export function getActiveProject() {
  if (!ws.state?.activeProjectId) return null;
  return (ws.state.projects || []).find((p) => p.project_id === ws.state.activeProjectId) || null;
}

export function getActiveTeam() {
  if (!ws.state?.activeTeamId) return null;
  return (ws.state.teams || []).find((t) => t.team_id === ws.state.activeTeamId) || null;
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

function renderTeamSwitcher() {
  const sel = ws.dom?.sbWorkspaceSelect;
  const manageBtn = ws.dom?.sbTeamManageBtn;
  const roleBadge = ws.dom?.sbTeamRoleBadge;
  const teams = ws.state.teams || [];
  const activeTid = ws.state.activeTeamId || "";

  if (sel) {
    const personalLabel = isSignedIn()
      ? `Personal (@${ws.state.gigaleanSession.profile.handle})`
      : "Personal (This Browser)";
    const opts = [`<option value="">${escapeHtml(personalLabel)}</option>`];
    for (const t of teams) {
      const selected = t.team_id === activeTid ? "selected" : "";
      opts.push(
        `<option value="${escapeHtml(t.team_id)}" ${selected}>Team: ${escapeHtml(t.name)} (${t.member_count})</option>`
      );
    }
    sel.innerHTML = opts.join("");
    sel.value = activeTid;
  }

  const activeTeam = getActiveTeam();
  ws.state.activeTeamRole = activeTeam ? activeTeam.my_role || "member" : "owner";
  manageBtn?.classList.toggle("hidden", !activeTeam);
  if (roleBadge) {
    if (activeTeam) {
      roleBadge.classList.remove("hidden");
      roleBadge.textContent = `${activeTeam.my_role} · ${activeTeam.member_count} member${activeTeam.member_count === 1 ? "" : "s"}`;
    } else {
      roleBadge.classList.add("hidden");
    }
  }

  const readOnly = isViewer();
  if (ws.dom?.sbNewChatBtn) ws.dom.sbNewChatBtn.disabled = readOnly;
  if (ws.dom?.sbNewProjectBtn) ws.dom.sbNewProjectBtn.disabled = readOnly;
  if (ws.dom?.queryInput) {
    ws.dom.queryInput.placeholder = readOnly
      ? "Read-only viewer in this team — ask a team owner for member access to send prompts."
      : "Ask any math or physics question, or paste a Lean 4 theorem…";
    ws.dom.queryInput.readOnly = readOnly;
  }
  if (ws.dom?.sendBtn && !ws.state.streaming) {
    ws.dom.sendBtn.disabled = readOnly;
  }
}

export function syncWorkspaceAuthUI() {
  if (!ws.dom) return;
  const signedIn = isSignedIn();
  const team = getActiveTeam();
  if (ws.dom.sbSyncStatus) {
    if (team) {
      ws.dom.sbSyncStatus.textContent = `Shared team · ${team.name}`;
    } else {
      ws.dom.sbSyncStatus.textContent = signedIn
        ? `Synced to @${ws.state.gigaleanSession.profile.handle}`
        : "Saved to this browser";
    }
  }
  const gc = ws.state.guestImportCounts || { projects: 0, chats: 0 };
  const totalGuest = (gc.projects || 0) + (gc.chats || 0);
  if (ws.dom.sbClaimGuestBtn) {
    ws.dom.sbClaimGuestBtn.classList.toggle("hidden", !(signedIn && !team && totalGuest > 0));
    if (signedIn && !team && totalGuest > 0) {
      ws.dom.sbClaimGuestBtn.textContent = `Import ${totalGuest} local item${totalGuest === 1 ? "" : "s"}`;
    }
  }
  renderTeamSwitcher();
}

export function renderProjectBanner() {
  const banner = ws.dom?.projectBanner;
  const notesPanel = ws.dom?.projectNotesPanel;
  if (!banner) return;
  const proj = getActiveProject();
  if (!proj) {
    banner.classList.add("hidden");
    notesPanel?.classList.add("hidden");
    return;
  }
  banner.classList.remove("hidden");
  if (ws.dom.projectBannerName) ws.dom.projectBannerName.textContent = proj.name;
  if (ws.dom.projectBannerMeta) {
    const blocks = Number(proj.active_blocks || ws.state.dag?.active_count || 0);
    const team = getActiveTeam();
    const teamPrefix = team ? `${team.name} · ` : "";
    ws.dom.projectBannerMeta.textContent = proj.shared_vbm
      ? `${teamPrefix}Shared VBM Library · ${blocks} T0 block${blocks === 1 ? "" : "s"} · ${proj.chat_count || 0} chat${proj.chat_count === 1 ? "" : "s"}`
      : `${teamPrefix}Isolated chat stores · ${proj.chat_count || 0} chat${proj.chat_count === 1 ? "" : "s"}`;
  }
  if (ws.dom.projectBannerNewChatBtn) {
    ws.dom.projectBannerNewChatBtn.disabled = isViewer();
  }
  if (ws.dom.projectNotesBtn) {
    const hasNotes = Boolean((proj.instructions || "").trim());
    ws.dom.projectNotesBtn.textContent = hasNotes ? "Shared Notes ●" : "Shared Notes";
  }
}

export function toggleProjectNotesPanel(forceOpen) {
  const panel = ws.dom?.projectNotesPanel;
  const proj = getActiveProject();
  if (!panel || !proj) return;
  const open = typeof forceOpen === "boolean" ? forceOpen : panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !open);
  if (open) {
    ws.callbacks?.onOpenProjectNotes?.(proj);
  }
}

function renderSidebarLists() {
  const projList = ws.dom?.sbProjectsList;
  const chatList = ws.dom?.sbChatsList;
  const projects = ws.state.projects || [];
  const chats = ws.state.chats || [];
  const readOnly = isViewer();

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
          const actions = readOnly
            ? ""
            : `<div class="sb-item-actions">
                <button type="button" class="sb-icon-btn" data-proj-edit="${escapeHtml(p.project_id)}" title="Edit project">✎</button>
                <button type="button" class="sb-icon-btn sb-icon-btn--danger" data-proj-del="${escapeHtml(p.project_id)}" title="Delete project">×</button>
              </div>`;
          return `
            <div class="sb-project-item ${isAct ? "is-active" : ""}" data-proj-select="${escapeHtml(p.project_id)}">
              <div class="sb-item-main">
                <span class="sb-item-title">${escapeHtml(p.name)}</span>
                <div class="sb-item-sub">
                  <span>${p.chat_count || 0} chat${p.chat_count === 1 ? "" : "s"}</span>
                  ${t0Pill}
                </div>
              </div>
              ${actions}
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
          const proj =
            !ws.state.activeProjectId && c.project_id
              ? projects.find((p) => p.project_id === c.project_id)
              : null;
          const t0Badge = c.verified_count
            ? `<span class="sb-pill sb-pill--emerald mono">${c.verified_count} T0</span>`
            : "";
          const projTag = proj ? `<span class="sb-pill">${escapeHtml(proj.name)}</span>` : "";
          const actions = readOnly
            ? ""
            : `<div class="sb-item-actions">
                <button type="button" class="sb-icon-btn" data-chat-pin="${escapeHtml(c.chat_id)}" title="${c.pinned ? "Unpin" : "Pin"}">${c.pinned ? "★" : "☆"}</button>
                <button type="button" class="sb-icon-btn" data-chat-rename="${escapeHtml(c.chat_id)}" title="Rename">✎</button>
                ${projects.length ? `<button type="button" class="sb-icon-btn" data-chat-move="${escapeHtml(c.chat_id)}" title="Move to project">⇄</button>` : ""}
                <button type="button" class="sb-icon-btn sb-icon-btn--danger" data-chat-del="${escapeHtml(c.chat_id)}" title="Delete">×</button>
              </div>`;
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
              ${actions}
            </div>
          `);
        }
      }
      chatList.innerHTML = chunks.join("");
    }
  }
}

export async function refreshTeams() {
  if (!isSignedIn()) {
    ws.state.teams = [];
    if (ws.state.activeTeamId) {
      ws.state.activeTeamId = "";
      saveActiveTeamId("");
    }
    ws.state.activeTeamRole = "owner";
    renderTeamSwitcher();
    return;
  }
  try {
    const teams = await listTeams(ws.state.gigaleanSession.token);
    ws.state.teams = Array.isArray(teams) ? teams : [];
    if (
      ws.state.activeTeamId &&
      !ws.state.teams.some((t) => t.team_id === ws.state.activeTeamId)
    ) {
      ws.state.activeTeamId = "";
      saveActiveTeamId("");
    }
  } catch {
    ws.state.teams = [];
  }
  renderTeamSwitcher();
}

export async function refreshWorkspace({ reloadTeams = false } = {}) {
  if (!ws.dom?.workspaceSidebar) return;
  if (reloadTeams) {
    await refreshTeams();
  }
  const auth = workspaceAuthCtx();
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
    if (isSignedIn() && !ws.state.activeTeamId && auth.clientId) {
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

export async function switchWorkspaceTeam(teamId) {
  const nextTid = (teamId || "").trim();
  if (nextTid === (ws.state.activeTeamId || "")) return;
  await flushChatPersist();
  ws.state.activeTeamId = nextTid;
  saveActiveTeamId(nextTid);
  ws.state.activeProjectId = null;
  ws.state.activeChatId = "";
  renderTeamSwitcher();
  await refreshWorkspace();
  await ws.callbacks.startNewChat(null, { skipFlush: true });
  ws.callbacks?.onRoomChanged?.();
  const team = getActiveTeam();
  ws.callbacks.showToast(
    team ? `Switched to team "${team.name}"` : "Switched to Personal workspace",
    "success"
  );
}

async function persistActiveChatNow() {
  if (!ws.state?.turns?.length || isViewer()) return;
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
    await upsertChat(chatId, payload, workspaceAuthCtx());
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
  if (isViewer()) {
    ws.callbacks.showToast("Viewers cannot create or edit projects", "warn");
    return;
  }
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
      await updateProject(ws.editingProjectId, payload, workspaceAuthCtx());
      ws.callbacks.showToast("Project updated", "success");
    } else {
      const created = await createProject(
        { ...payload, shared_vbm: Boolean(ws.dom.projSharedVbm?.checked) },
        workspaceAuthCtx()
      );
      ws.state.activeProjectId = created.project_id;
      ws.callbacks.showToast(`Created project "${created.name}"`, "success");
      await ws.callbacks.startNewChat(created.project_id);
    }
    ws.dom.projectModal?.classList.add("hidden");
    ws.callbacks.syncBackdrop?.();
    await refreshWorkspace();
    ws.callbacks?.onRoomChanged?.();
  } catch (err) {
    ws.callbacks.showToast(err.message || "Could not save project", "error");
  } finally {
    if (ws.dom.projSubmitBtn) ws.dom.projSubmitBtn.disabled = false;
  }
}

export async function openChatById(chatId) {
  if (!chatId) return;
  try {
    await flushChatPersist();
    const detail = await getChat(chatId, workspaceAuthCtx());
    await ws.callbacks.loadChatDetail(detail);
    if (window.innerWidth < 960) toggleSidebar(false);
    renderSidebarLists();
    renderProjectBanner();
    ws.callbacks?.onRoomChanged?.();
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
      workspaceAuthCtx()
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

// ------------------------------------------------------------------ Team Modal (Create / Manage / Invites)
export async function openTeamModal(mode = "create") {
  if (!isSignedIn()) {
    ws.callbacks.showToast("Sign in with your GigaLean @handle to create or manage teams", "warn");
    ws.callbacks.openGigaLeanAuth?.();
    return;
  }
  const createView = ws.dom?.teamCreateSection;
  const manageView = ws.dom?.teamManageSection;
  if (mode === "manage" && ws.state.activeTeamId) {
    ws.managingTeamId = ws.state.activeTeamId;
    createView?.classList.add("hidden");
    manageView?.classList.remove("hidden");
    if (ws.dom.teamModalTitle) ws.dom.teamModalTitle.textContent = "Manage Research Team";
    ws.dom.backdrop?.classList.remove("hidden");
    ws.dom.teamModal?.classList.remove("hidden");
    await renderTeamDetailInModal(ws.managingTeamId);
  } else {
    ws.managingTeamId = null;
    manageView?.classList.add("hidden");
    createView?.classList.remove("hidden");
    if (ws.dom.teamModalTitle) ws.dom.teamModalTitle.textContent = "Create Research Team";
    if (ws.dom.teamNameInput) ws.dom.teamNameInput.value = "";
    if (ws.dom.teamDescInput) ws.dom.teamDescInput.value = "";
    ws.dom.backdrop?.classList.remove("hidden");
    ws.dom.teamModal?.classList.remove("hidden");
    ws.dom.teamNameInput?.focus();
  }
}

async function renderTeamDetailInModal(teamId) {
  if (!teamId || !isSignedIn()) return;
  const tok = ws.state.gigaleanSession.token;
  const myHandle = ws.state.gigaleanSession.profile.handle;
  try {
    const detail = await getTeamDetail(teamId, tok);
    const isOwner = detail.my_role === "owner";
    if (ws.dom.teamManageName) ws.dom.teamManageName.value = detail.name;
    if (ws.dom.teamManageDesc) ws.dom.teamManageDesc.value = detail.description || "";
    if (ws.dom.teamManageName) ws.dom.teamManageName.disabled = !isOwner;
    if (ws.dom.teamManageDesc) ws.dom.teamManageDesc.disabled = !isOwner;
    ws.dom.teamManageSaveBtn?.classList.toggle("hidden", !isOwner);
    ws.dom.teamDeleteBtn?.classList.toggle("hidden", !isOwner);
    ws.dom.teamOwnerAddWrap?.classList.toggle("hidden", !isOwner);
    ws.dom.teamOwnerInvitesWrap?.classList.toggle("hidden", !isOwner);

    if (ws.dom.teamMembersList) {
      ws.dom.teamMembersList.innerHTML = (detail.members || [])
        .map((m) => {
          const isMe = m.handle === myHandle;
          const roleCtrl = isOwner
            ? `<select class="select-input select-sm" data-member-role="${escapeHtml(m.handle)}" aria-label="Role for @${escapeHtml(m.handle)}">
                 <option value="owner" ${m.role === "owner" ? "selected" : ""}>Owner</option>
                 <option value="member" ${m.role === "member" ? "selected" : ""}>Member</option>
                 <option value="viewer" ${m.role === "viewer" ? "selected" : ""}>Viewer</option>
               </select>`
            : `<span class="badge badge--neutral">${escapeHtml(m.role)}</span>`;
          const removeBtn =
            isOwner || isMe
              ? `<button type="button" class="ghost-btn btn-sm" data-member-remove="${escapeHtml(m.handle)}">${isMe ? "Leave" : "Remove"}</button>`
              : "";
          const av = m.avatar_url
            ? `<img class="team-member-avatar" src="${escapeHtml(m.avatar_url)}" alt="">`
            : `<span class="team-member-avatar team-member-avatar--init">${escapeHtml((m.display_name || m.handle).slice(0, 2).toUpperCase())}</span>`;
          return `
            <div class="team-member-row">
              <div class="team-member-info">
                ${av}
                <div>
                  <div class="team-member-name">${escapeHtml(m.display_name || m.handle)} <span class="mono team-member-handle">@${escapeHtml(m.handle)}</span></div>
                  ${m.affiliation ? `<div class="mini-status">${escapeHtml(m.affiliation)}</div>` : ""}
                </div>
              </div>
              <div class="team-member-actions">
                ${roleCtrl}
                ${removeBtn}
              </div>
            </div>
          `;
        })
        .join("");
    }

    if (ws.dom.teamInvitesList && isOwner) {
      const invites = detail.invites || [];
      if (!invites.length) {
        ws.dom.teamInvitesList.innerHTML = '<div class="sb-empty">No active invite links yet.</div>';
      } else {
        ws.dom.teamInvitesList.innerHTML = invites
          .map((inv) => {
            const url = `${window.location.origin}/?join=${encodeURIComponent(inv.token)}`;
            const targetNote = inv.target_handle ? ` · @${inv.target_handle} only` : "";
            return `
              <div class="team-invite-row">
                <div class="team-invite-meta">
                  <code class="mono team-invite-url">${escapeHtml(url)}</code>
                  <span class="mini-status">Role: <strong>${escapeHtml(inv.role)}</strong> · Uses: ${inv.uses}${inv.max_uses ? `/${inv.max_uses}` : ""}${escapeHtml(targetNote)}</span>
                </div>
                <div class="team-member-actions">
                  <button type="button" class="ghost-btn btn-sm" data-invite-copy="${escapeHtml(url)}">Copy Link</button>
                  <button type="button" class="ghost-btn btn-sm" data-invite-revoke="${escapeHtml(inv.token)}">Revoke</button>
                </div>
              </div>
            `;
          })
          .join("");
      }
    }
  } catch (err) {
    ws.callbacks.showToast(err.message || "Could not load team details", "error");
  }
}

export async function handlePendingJoinInvite(token) {
  if (!token) return;
  ws.pendingInviteToken = token;
  try {
    const preview = await previewTeamInvite(token);
    if (!ws.dom.joinInviteModal) return;
    if (!preview.valid) {
      ws.callbacks.showToast(preview.reason || "Invalid team invite link", "warn");
      return;
    }
    if (ws.dom.joinInviteTeamName) ws.dom.joinInviteTeamName.textContent = preview.team_name;
    if (ws.dom.joinInviteDesc) {
      ws.dom.joinInviteDesc.textContent =
        preview.team_description || "Shared projects, chat history, and cumulative Lean 4.37.1 VBM library.";
    }
    if (ws.dom.joinInviteMeta) {
      ws.dom.joinInviteMeta.textContent = `Invited by @${preview.created_by} · Role: ${preview.role} · ${preview.member_count} member${preview.member_count === 1 ? "" : "s"}`;
    }
    if (ws.dom.joinInviteAcceptBtn) {
      ws.dom.joinInviteAcceptBtn.textContent = isSignedIn()
        ? `Join ${preview.team_name}`
        : "Sign in with GigaLean to Join";
    }
    ws.dom.backdrop?.classList.remove("hidden");
    ws.dom.joinInviteModal.classList.remove("hidden");
  } catch (err) {
    ws.callbacks.showToast(err.message || "Could not load team invite", "error");
  }
}

export function initWorkspace({ dom, state, callbacks }) {
  ws.dom = dom;
  ws.state = state;
  ws.callbacks = callbacks;

  applySidebarVisibility();

  dom.sidebarToggleBtn?.addEventListener("click", () => toggleSidebar());
  dom.sbMobileCloseBtn?.addEventListener("click", () => toggleSidebar(false));
  dom.sbWorkspaceSelect?.addEventListener("change", () => {
    switchWorkspaceTeam(dom.sbWorkspaceSelect.value);
  });
  dom.sbNewTeamBtn?.addEventListener("click", () => openTeamModal("create"));
  dom.sbTeamManageBtn?.addEventListener("click", () => openTeamModal("manage"));

  dom.sbNewChatBtn?.addEventListener("click", async () => {
    if (isViewer()) return;
    await callbacks.startNewChat(state.activeProjectId || null);
    if (window.innerWidth < 960) toggleSidebar(false);
  });
  dom.sbNewProjectBtn?.addEventListener("click", () => openProjectModal(null));
  dom.projectBannerNewChatBtn?.addEventListener("click", () => {
    if (!isViewer()) callbacks.startNewChat(state.activeProjectId);
  });
  dom.projectBannerDagBtn?.addEventListener("click", () => {
    const p = getActiveProject();
    if (p) callbacks.openProjectDag(p.vbm_session_id, p.name);
  });
  dom.projectNotesBtn?.addEventListener("click", () => toggleProjectNotesPanel());
  dom.projectNotesCloseBtn?.addEventListener("click", () => toggleProjectNotesPanel(false));
  dom.projectBannerCloseBtn?.addEventListener("click", async () => {
    state.activeProjectId = null;
    renderProjectBanner();
    await refreshWorkspace();
    callbacks.onRoomChanged?.();
  });

  dom.sbAllChatsBtn?.addEventListener("click", async () => {
    state.activeProjectId = null;
    renderProjectBanner();
    await refreshWorkspace();
    callbacks.onRoomChanged?.();
  });

  dom.sbSearchInput?.addEventListener("input", () => {
    state.chatSearch = dom.sbSearchInput.value;
    if (ws.searchTimer) clearTimeout(ws.searchTimer);
    ws.searchTimer = setTimeout(() => refreshWorkspace(), 180);
  });

  dom.sbClaimGuestBtn?.addEventListener("click", async () => {
    try {
      const res = await claimGuestWorkspace(workspaceAuthCtx());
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
        await deleteProject(pid, false, workspaceAuthCtx());
        if (state.activeProjectId === pid) state.activeProjectId = null;
        callbacks.showToast(`Deleted project "${proj.name}"`, "warn");
        await refreshWorkspace();
        callbacks.onRoomChanged?.();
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
      callbacks.onRoomChanged?.();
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
        await updateChatMeta(cid, { pinned: !chat.pinned }, workspaceAuthCtx());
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
        await updateChatMeta(cid, { title: next.trim() }, workspaceAuthCtx());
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
        await deleteChat(cid, workspaceAuthCtx());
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
      await openChatById(row.dataset.chatOpen);
    }
  });

  // Project modal
  dom.projectModalCloseBtn?.addEventListener("click", () => {
    dom.projectModal?.classList.add("hidden");
    callbacks.syncBackdrop?.();
  });
  dom.projectForm?.addEventListener("submit", handleProjectSubmit);

  // Team modal events
  dom.teamModalCloseBtn?.addEventListener("click", () => {
    dom.teamModal?.classList.add("hidden");
    callbacks.syncBackdrop?.();
  });

  dom.teamCreateForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = (dom.teamNameInput?.value || "").trim();
    if (!name || !isSignedIn()) return;
    try {
      if (dom.teamCreateSubmitBtn) dom.teamCreateSubmitBtn.disabled = true;
      const created = await createTeam(
        { name, description: (dom.teamDescInput?.value || "").trim() },
        state.gigaleanSession.token
      );
      await refreshTeams();
      dom.teamModal?.classList.add("hidden");
      callbacks.syncBackdrop?.();
      await switchWorkspaceTeam(created.team_id);
      callbacks.showToast(`Created team "${created.name}"`, "success");
    } catch (err) {
      callbacks.showToast(err.message || "Could not create team", "error");
    } finally {
      if (dom.teamCreateSubmitBtn) dom.teamCreateSubmitBtn.disabled = false;
    }
  });

  dom.teamManageForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!ws.managingTeamId || !isSignedIn()) return;
    try {
      await updateTeam(
        ws.managingTeamId,
        {
          name: (dom.teamManageName?.value || "").trim(),
          description: (dom.teamManageDesc?.value || "").trim(),
        },
        state.gigaleanSession.token
      );
      await refreshTeams();
      callbacks.showToast("Team details saved", "success");
    } catch (err) {
      callbacks.showToast(err.message || "Could not update team", "error");
    }
  });

  dom.teamAddMemberForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!ws.managingTeamId || !isSignedIn()) return;
    const handle = (dom.teamAddHandle?.value || "").trim().replace(/^@/, "");
    if (!handle) return;
    try {
      await addTeamMember(
        ws.managingTeamId,
        { handle, role: dom.teamAddRole?.value || "member" },
        state.gigaleanSession.token
      );
      if (dom.teamAddHandle) dom.teamAddHandle.value = "";
      callbacks.showToast(`Added @${handle} to team`, "success");
      await refreshTeams();
      await renderTeamDetailInModal(ws.managingTeamId);
    } catch (err) {
      callbacks.showToast(err.message || "Could not add member", "error");
    }
  });

  dom.teamCreateInviteForm?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!ws.managingTeamId || !isSignedIn()) return;
    try {
      const inv = await createTeamInvite(
        ws.managingTeamId,
        {
          role: dom.teamInviteRole?.value || "member",
          target_handle: (dom.teamInviteTarget?.value || "").trim().replace(/^@/, ""),
          expires_in_hours: 168,
        },
        state.gigaleanSession.token
      );
      if (dom.teamInviteTarget) dom.teamInviteTarget.value = "";
      const link = `${window.location.origin}/?join=${encodeURIComponent(inv.token)}`;
      try {
        await navigator.clipboard.writeText(link);
        callbacks.showToast("Invite link created & copied to clipboard", "success");
      } catch {
        callbacks.showToast("Invite link created", "success");
      }
      await renderTeamDetailInModal(ws.managingTeamId);
    } catch (err) {
      callbacks.showToast(err.message || "Could not create invite", "error");
    }
  });

  dom.teamMembersList?.addEventListener("change", async (ev) => {
    const sel = ev.target.closest?.("[data-member-role]");
    if (!sel || !ws.managingTeamId || !isSignedIn()) return;
    try {
      await updateTeamMemberRole(
        ws.managingTeamId,
        sel.dataset.memberRole,
        sel.value,
        state.gigaleanSession.token
      );
      callbacks.showToast(`Updated @${sel.dataset.memberRole} to ${sel.value}`, "success");
      await refreshTeams();
      await renderTeamDetailInModal(ws.managingTeamId);
    } catch (err) {
      callbacks.showToast(err.message || "Could not update role", "error");
      await renderTeamDetailInModal(ws.managingTeamId);
    }
  });

  dom.teamMembersList?.addEventListener("click", async (ev) => {
    const btn = ev.target.closest?.("[data-member-remove]");
    if (!btn || !ws.managingTeamId || !isSignedIn()) return;
    const handle = btn.dataset.memberRemove;
    const isMe = handle === state.gigaleanSession.profile.handle;
    if (!window.confirm(isMe ? "Leave this team?" : `Remove @${handle} from this team?`)) return;
    try {
      await removeTeamMember(ws.managingTeamId, handle, state.gigaleanSession.token);
      callbacks.showToast(isMe ? "Left team" : `Removed @${handle}`, "warn");
      if (isMe) {
        dom.teamModal?.classList.add("hidden");
        callbacks.syncBackdrop?.();
        await refreshTeams();
        await switchWorkspaceTeam("");
      } else {
        await refreshTeams();
        await renderTeamDetailInModal(ws.managingTeamId);
      }
    } catch (err) {
      callbacks.showToast(err.message || "Could not remove member", "error");
    }
  });

  dom.teamInvitesList?.addEventListener("click", async (ev) => {
    const copyBtn = ev.target.closest?.("[data-invite-copy]");
    if (copyBtn) {
      try {
        await navigator.clipboard.writeText(copyBtn.dataset.inviteCopy);
        callbacks.showToast("Invite link copied", "success");
      } catch {
        callbacks.showToast("Copy failed", "warn");
      }
      return;
    }
    const revBtn = ev.target.closest?.("[data-invite-revoke]");
    if (revBtn && ws.managingTeamId && isSignedIn()) {
      try {
        await revokeTeamInvite(ws.managingTeamId, revBtn.dataset.inviteRevoke, state.gigaleanSession.token);
        callbacks.showToast("Invite revoked", "warn");
        await renderTeamDetailInModal(ws.managingTeamId);
      } catch (err) {
        callbacks.showToast(err.message || "Revoke failed", "error");
      }
    }
  });

  dom.teamDeleteBtn?.addEventListener("click", async () => {
    if (!ws.managingTeamId || !isSignedIn()) return;
    const team = getActiveTeam();
    if (!window.confirm(`Permanently delete team "${team?.name || ws.managingTeamId}" and all its shared chats & projects?`)) return;
    try {
      await deleteTeam(ws.managingTeamId, state.gigaleanSession.token);
      dom.teamModal?.classList.add("hidden");
      callbacks.syncBackdrop?.();
      callbacks.showToast("Team deleted", "warn");
      await refreshTeams();
      await switchWorkspaceTeam("");
    } catch (err) {
      callbacks.showToast(err.message || "Delete failed", "error");
    }
  });

  // Join Invite modal
  dom.joinInviteCloseBtn?.addEventListener("click", () => {
    ws.pendingInviteToken = "";
    dom.joinInviteModal?.classList.add("hidden");
    callbacks.syncBackdrop?.();
  });

  dom.joinInviteAcceptBtn?.addEventListener("click", async () => {
    if (!ws.pendingInviteToken) return;
    if (!isSignedIn()) {
      dom.joinInviteModal?.classList.add("hidden");
      callbacks.openGigaLeanAuth?.();
      return;
    }
    try {
      dom.joinInviteAcceptBtn.disabled = true;
      const team = await acceptTeamInvite(ws.pendingInviteToken, state.gigaleanSession.token);
      ws.pendingInviteToken = "";
      dom.joinInviteModal?.classList.add("hidden");
      callbacks.syncBackdrop?.();
      if (window.location.search.includes("join=")) {
        window.history.replaceState(null, "", window.location.pathname);
      }
      await refreshTeams();
      await switchWorkspaceTeam(team.team_id);
      callbacks.showToast(`Joined team "${team.name}"`, "success");
    } catch (err) {
      callbacks.showToast(err.message || "Could not accept invite", "error");
    } finally {
      dom.joinInviteAcceptBtn.disabled = false;
    }
  });

  window.addEventListener("resize", () => applySidebarVisibility());
  syncWorkspaceAuthUI();
}
