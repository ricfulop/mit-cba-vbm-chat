/**
 * Main UI controller for VBM x GigaLean split-screen math & physics chat.
 */

import {
  createShareSnapshot,
  deleteSession,
  fetchAutopilotChallenges,
  fetchDag,
  fetchHealth,
  fetchPaperResults,
  fetchSandboxScenarios,
  fetchShareSnapshot,
  fetchStarters,
  fetchStats,
  gigaleanLogin,
  gigaleanLogout,
  gigaleanMe,
  probeRetiredBlock,
  publishSessionToGigaLean,
  restoreBlock,
  runWhatIfSurgery,
  searchGigaLean,
  streamChat,
  streamSandboxRun,
  updateProject,
  verifyClaim,
  withdrawBlock,
} from "./api.js?v=20261219v";
import {
  initAutopilot,
  openAutopilotDrawer,
  refreshAutopilotJobs,
  refreshAutopilotModeHint,
  renderAutopilotChallenges,
  syncAutopilotAuthUI,
} from "./autopilot.js?v=20261219v";
import {
  clearLocalTyping,
  getPeerId,
  initCollab,
  loadProjectNotesSnapshot,
  notifyLocalTyping,
  notifyViewState,
  reconnectCollab,
  syncCollabRoom,
} from "./collab.js?v=20261219i";
import { countCrossModelTransfers, renderDagInspector, renderDagSvg, shortModelLabel } from "./dag.js?v=20261219r";
import { renderPaperTab } from "./paper.js?v=20261219h";
import {
  escapeHtml,
  formatCompactNumber,
  formatMs,
  formatNumber,
  renderInlineRichSafe,
  renderRichContent,
  safeUrl,
  tierBadgeClass,
  trustMeta,
} from "./render.js?v=20261219h";
import {
  BRIDGE_LEFT_SYSTEM_PROMPT,
  SANDBOX_NARRATION_SYSTEM_PROMPT,
  checkBridgeHealth,
  createBridgePairing,
  disconnectBridgeRelay,
  extractRelayPairId,
  normalizeBridgeUrl,
  pollBridgePairing,
  runLocalBridgeChatTurn,
  streamSandboxLeftViaBridge,
  streamSandboxRightViaBridge,
} from "./local_bridge.js?v=20261219x";
import {
  flushChatPersist,
  getActiveProject,
  handlePendingJoinInvite,
  initWorkspace,
  openChatById,
  refreshTeams,
  refreshWorkspace,
  renderProjectBanner,
  scheduleChatPersist,
  syncWorkspaceAuthUI,
  toggleProjectNotesPanel,
  workspaceAuthCtx,
} from "./workspace.js?v=20261219j";
import {
  MODE_HINTS,
  MODEL_LABELS,
  adoptSessionId,
  buildHistory,
  clearGigaLeanSession,
  clearLocalBridgeToken,
  createTurn,
  generateChatId,
  getActiveDagSessionId,
  getActiveModelOverride,
  getModeHint,
  getModelServerStatus,
  hasExplicitGlobalCachePref,
  loadSessionTurns,
  rotateSessionId,
  saveApiKeys,
  saveGigaLeanSession,
  saveGlobalCachePref,
  saveLocalBridge,
  saveModelOverrides,
  saveSessionTurns,
  saveTheme,
  state,
} from "./state.js?v=20261219j";

const $ = (id) => document.getElementById(id);

const dom = {
  corpusPill: $("corpus-pill"),
  corpusDot: $("corpus-dot"),
  corpusPillText: $("corpus-pill-text"),
  leanPill: $("lean-pill"),
  leanDot: $("lean-dot"),
  leanPillText: $("lean-pill-text"),
  autopilotToggleBtn: $("autopilot-toggle-btn"),
  autopilotDot: $("autopilot-dot"),
  emptyAutopilotBtn: $("empty-autopilot-btn"),
  paperToggleBtn: $("paper-toggle-btn"),
  emptyPaperBtn: $("empty-paper-btn"),
  dagToggleBtn: $("dag-toggle-btn"),
  dagCountBadge: $("dag-count-badge"),
  apiToggleBtn: $("api-toggle-btn"),
  emptyApiBtn: $("empty-api-btn"),
  footerApiLink: $("footer-api-link"),
  footerWolframLink: $("footer-wolfram-link"),
  newChatBtn: $("new-chat-btn"),
  brandVbmBtn: $("brand-vbm-btn"),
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
  modelDotFable: $("model-dot-fable"),
  modelDotAstra: $("model-dot-astra"),

  emptyState: $("empty-state"),
  sandboxRaceToggle: $("sandbox-race-toggle"),
  sandboxFilterBar: $("sandbox-filter-bar"),
  sandboxGrid: $("sandbox-grid"),
  startersGrid: $("starters-grid"),
  comparisonBar: $("comparison-bar"),
  compLeftMs: $("comp-left-ms"),
  compRightMs: $("comp-right-ms"),
  compSpeedup: $("comp-speedup"),
  compActive: $("comp-active"),
  compModels: $("comp-models"),
  compTransfers: $("comp-transfers"),
  compCache: $("comp-cache"),
  compWithdrawn: $("comp-withdrawn"),
  compDagBtn: $("comp-dag-btn"),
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
  autopilotDrawer: $("autopilot-drawer"),
  autopilotCloseBtn: $("autopilot-close-btn"),
  apStatusText: $("ap-status-text"),
  apChallengeGrid: $("ap-challenge-grid"),
  apProblemInput: $("ap-problem-input"),
  apTeamCount: $("ap-team-count"),
  apTeamCustom: $("ap-team-custom"),
  apMaxRounds: $("ap-max-rounds"),
  apRoundsCustom: $("ap-rounds-custom"),
  apModelFable: $("ap-model-fable"),
  apModelNeon: $("ap-model-neon"),
  apModelAstra: $("ap-model-astra"),
  apReviewerModel: $("ap-reviewer-model"),
  apJobHours: $("ap-job-hours"),
  apStartBtn: $("ap-start-btn"),
  apBgStartBtn: $("ap-bg-start-btn"),
  apStopBtn: $("ap-stop-btn"),
  apToggleRefresh: $("ap-toggle-refresh"),
  apToggleReview: $("ap-toggle-review"),
  apToggleEscalate: $("ap-toggle-escalate"),
  apToggleSolo: $("ap-toggle-solo"),
  apToggleT4: $("ap-toggle-t4"),
  apToggleAutopromote: $("ap-toggle-autopromote"),
  apJobsPanel: $("ap-jobs-panel"),
  apJobsCount: $("ap-jobs-count"),
  apJobsMineWrap: $("ap-jobs-mine-wrap"),
  apJobsMineToggle: $("ap-jobs-mine-toggle"),
  apJobsRefreshBtn: $("ap-jobs-refresh-btn"),
  apJobsList: $("ap-jobs-list"),
  apModeHint: $("ap-mode-hint"),
  apActivityBar: $("ap-activity-bar"),
  apActivityPills: $("ap-activity-pills"),
  apWireToggle: $("ap-wire-toggle"),
  apWirePreview: $("ap-wire-preview"),
  apKpiW: $("ap-kpi-w"),
  apKpiWSub: $("ap-kpi-w-sub"),
  apKpiBest: $("ap-kpi-best"),
  apKpiT0: $("ap-kpi-t0"),
  apKpiRefresh: $("ap-kpi-refresh"),
  apKpiReview: $("ap-kpi-review"),
  apKpiWithdraw: $("ap-kpi-withdraw"),
  apKpiRelay: $("ap-kpi-relay"),
  apSolutionBar: $("ap-solution-bar"),
  apSolutionLabel: $("ap-solution-label"),
  apExplainBtn: $("ap-explain-btn"),
  apExportMdBtn: $("ap-export-md-btn"),
  apExportLeanBtn: $("ap-export-lean-btn"),
  apExportJsonBtn: $("ap-export-json-btn"),
  apPublishBtn: $("ap-publish-btn"),
  apExplainerCard: $("ap-explainer-card"),
  apExplainerTitle: $("ap-explainer-title"),
  apExplainerMeta: $("ap-explainer-meta"),
  apExplainerCopyBtn: $("ap-explainer-copy-btn"),
  apExplainerDownloadBtn: $("ap-explainer-download-btn"),
  apExplainerCloseBtn: $("ap-explainer-close-btn"),
  apExplainerBody: $("ap-explainer-body"),
  apContinuePanel: $("ap-continue-panel"),
  apContinueBanner: $("ap-continue-banner"),
  apSteerInput: $("ap-steer-input"),
  apExtraRounds: $("ap-extra-rounds"),
  apExtraRoundsCustom: $("ap-extra-rounds-custom"),
  apExtraBudget: $("ap-extra-budget"),
  apContinueRefresh: $("ap-continue-refresh"),
  apContinueReview: $("ap-continue-review"),
  apContinueBtn: $("ap-continue-btn"),
  apAddSgTitle: $("ap-add-sg-title"),
  apAddSgStmt: $("ap-add-sg-stmt"),
  apChartWrap: $("ap-chart-wrap"),
  apTeamsGrid: $("ap-teams-grid"),
  apFeed: $("ap-feed"),
  exportChatBtn: $("export-chat-btn"),
  trustHelpBtn: $("trust-help-btn"),
  trustModal: $("trust-modal"),
  trustCloseBtn: $("trust-close-btn"),
  trustLadder: $("trust-ladder"),
  sandboxPromptModal: $("sandbox-prompt-modal"),
  sandboxPromptCloseBtn: $("sandbox-prompt-close-btn"),
  sandboxPromptTitle: $("sandbox-prompt-title"),
  sandboxPromptMeta: $("sandbox-prompt-meta"),
  sandboxPromptUser: $("sandbox-prompt-user"),
  sandboxPromptSysLeft: $("sandbox-prompt-sys-left"),
  sandboxPromptSysRight: $("sandbox-prompt-sys-right"),
  sandboxPromptStepsLabel: $("sandbox-prompt-steps-label"),
  sandboxPromptSteps: $("sandbox-prompt-steps"),
  sandboxPromptCopyUserBtn: $("sandbox-prompt-copy-user-btn"),
  sandboxPromptCopySysLeftBtn: $("sandbox-prompt-copy-sys-left-btn"),
  sandboxPromptCopySysRightBtn: $("sandbox-prompt-copy-sys-right-btn"),
  sandboxPromptCopyLeanBtn: $("sandbox-prompt-copy-lean-btn"),
  sandboxPromptRunBtn: $("sandbox-prompt-run-btn"),
  publishModal: $("publish-modal"),
  publishCloseBtn: $("publish-close-btn"),
  publishForm: $("publish-form"),
  pubSessionMeta: $("pub-session-meta"),
  pubGlAttr: $("pub-gl-attr"),
  pubTitle: $("pub-title"),
  pubAuthor: $("pub-author"),
  pubAffiliation: $("pub-affiliation"),
  pubDomain: $("pub-domain"),
  pubNotes: $("pub-notes"),
  pubRegisterVbm: $("pub-register-vbm"),
  pubGigaleanKey: $("pub-gigalean-key"),
  pubPreviewCode: $("pub-preview-code"),
  pubResult: $("pub-result"),
  pubSubmitBtn: $("pub-submit-btn"),
  glProfileBtn: $("gl-profile-btn"),
  glProfileAvatar: $("gl-profile-avatar"),
  glProfileLabel: $("gl-profile-label"),
  glAuthModal: $("gl-auth-modal"),
  glAuthCloseBtn: $("gl-auth-close-btn"),
  glAuthGuest: $("gl-auth-guest"),
  glAuthSigned: $("gl-auth-signed"),
  glLoginForm: $("gl-login-form"),
  glLoginHandle: $("gl-login-handle"),
  glLoginKey: $("gl-login-key"),
  glLoginSubmit: $("gl-login-submit"),
  glAuthStatus: $("gl-auth-status"),
  glCardAvatar: $("gl-card-avatar"),
  glCardName: $("gl-card-name"),
  glCardHandle: $("gl-card-handle"),
  glCardVerified: $("gl-card-verified"),
  glCardAffiliation: $("gl-card-affiliation"),
  glCardStats: $("gl-card-stats"),
  glCardLink: $("gl-card-link"),
  glLogoutBtn: $("gl-logout-btn"),
  collabPresenceBar: $("collab-presence-bar"),
  collabFollowBanner: $("collab-follow-banner"),
  collabFollowLabel: $("collab-follow-label"),
  collabFollowStopBtn: $("collab-follow-stop-btn"),
  collabDraftsBar: $("collab-drafts-bar"),
  collabCursorLayer: $("collab-cursor-layer"),
  dagCursorLayer: $("dag-cursor-layer"),
  sidebarToggleBtn: $("sidebar-toggle-btn"),
  workspaceSidebar: $("workspace-sidebar"),
  sbWorkspaceSelect: $("sb-workspace-select"),
  sbNewTeamBtn: $("sb-new-team-btn"),
  sbTeamManageBtn: $("sb-team-manage-btn"),
  sbTeamRoleBadge: $("sb-team-role-badge"),
  sbNewChatBtn: $("sb-new-chat-btn"),
  sbNewProjectBtn: $("sb-new-project-btn"),
  sbMobileCloseBtn: $("sb-mobile-close-btn"),
  sbSearchInput: $("sb-search-input"),
  sbAllChatsBtn: $("sb-all-chats-btn"),
  sbAllCount: $("sb-all-count"),
  sbProjectsList: $("sb-projects-list"),
  sbChatsList: $("sb-chats-list"),
  sbSyncStatus: $("sb-sync-status"),
  sbClaimGuestBtn: $("sb-claim-guest-btn"),
  projectBanner: $("project-banner"),
  projectBannerName: $("project-banner-name"),
  projectBannerMeta: $("project-banner-meta"),
  projectNotesBtn: $("project-notes-btn"),
  projectBannerDagBtn: $("project-banner-dag-btn"),
  projectBannerNewChatBtn: $("project-banner-new-chat-btn"),
  projectBannerCloseBtn: $("project-banner-close-btn"),
  projectNotesPanel: $("project-notes-panel"),
  projectNotesRev: $("project-notes-rev"),
  projectNotesCarets: $("project-notes-carets"),
  projectNotesCloseBtn: $("project-notes-close-btn"),
  projectNotesTextarea: $("project-notes-textarea"),
  projectModal: $("project-modal"),
  projectModalTitle: $("project-modal-title"),
  projectModalCloseBtn: $("project-modal-close-btn"),
  projectForm: $("project-form"),
  projName: $("proj-name"),
  projDesc: $("proj-desc"),
  projModel: $("proj-model"),
  projMode: $("proj-mode"),
  projSharedVbm: $("proj-shared-vbm"),
  projSubmitBtn: $("proj-submit-btn"),
  teamModal: $("team-modal"),
  teamModalTitle: $("team-modal-title"),
  teamModalCloseBtn: $("team-modal-close-btn"),
  teamCreateSection: $("team-create-section"),
  teamCreateForm: $("team-create-form"),
  teamNameInput: $("team-name-input"),
  teamDescInput: $("team-desc-input"),
  teamCreateSubmitBtn: $("team-create-submit-btn"),
  teamManageSection: $("team-manage-section"),
  teamManageForm: $("team-manage-form"),
  teamManageName: $("team-manage-name"),
  teamManageDesc: $("team-manage-desc"),
  teamManageSaveBtn: $("team-manage-save-btn"),
  teamOwnerAddWrap: $("team-owner-add-wrap"),
  teamAddMemberForm: $("team-add-member-form"),
  teamAddHandle: $("team-add-handle"),
  teamAddRole: $("team-add-role"),
  teamMembersList: $("team-members-list"),
  teamOwnerInvitesWrap: $("team-owner-invites-wrap"),
  teamCreateInviteForm: $("team-create-invite-form"),
  teamInviteRole: $("team-invite-role"),
  teamInviteTarget: $("team-invite-target"),
  teamInvitesList: $("team-invites-list"),
  teamDeleteBtn: $("team-delete-btn"),
  joinInviteModal: $("join-invite-modal"),
  joinInviteCloseBtn: $("join-invite-close-btn"),
  joinInviteTeamName: $("join-invite-team-name"),
  joinInviteDesc: $("join-invite-desc"),
  joinInviteMeta: $("join-invite-meta"),
  joinInviteAcceptBtn: $("join-invite-accept-btn"),
  exportModal: $("export-modal"),
  exportCloseBtn: $("export-close-btn"),
  expSummary: $("exp-summary"),
  expMdBtn: $("exp-md-btn"),
  expLeanBtn: $("exp-lean-btn"),
  expJsonBtn: $("exp-json-btn"),
  expPublishBtn: $("exp-publish-btn"),
  paperDrawer: $("paper-drawer"),
  paperCloseBtn: $("paper-close-btn"),
  paperDrawerBody: $("paper-drawer-body"),
  apiDrawer: $("api-drawer"),
  apiCloseBtn: $("api-close-btn"),
  apiDrawerBody: $("api-drawer-body"),
  dagDrawer: $("dag-drawer"),
  dagSessionPill: $("dag-session-pill"),
  dagSessionPillText: $("dag-session-pill-text"),
  dagReturnChatBtn: $("dag-return-chat-btn"),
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
  settingAnthropicKey: $("setting-anthropic-key"),
  settingOpenaiKey: $("setting-openai-key"),
  settingNeonOverride: $("setting-neon-override"),
  settingFableOverride: $("setting-fable-override"),
  settingAstraOverride: $("setting-astra-override"),
  settingGlobalCache: $("setting-global-cache"),
  bridgeCmdCode: $("bridge-cmd-code"),
  bridgeCopyCmdBtn: $("bridge-copy-cmd-btn"),
  settingBridgeUrl: $("setting-bridge-url"),
  settingBridgeToken: $("setting-bridge-token"),
  settingBridgeEnabled: $("setting-bridge-enabled"),
  settingBridgeStatus: $("setting-bridge-status"),
  settingBridgeTestBtn: $("setting-bridge-test-btn"),
  settingsClearKeysBtn: $("settings-clear-keys-btn"),
  serverNeonStatus: $("server-neon-status"),
  serverFableStatus: $("server-fable-status"),
  serverAstraStatus: $("server-astra-status"),
  healthLeanCommit: $("health-lean-commit"),
  healthBaseMods: $("health-base-mods"),
  healthBaseConsts: $("health-base-consts"),
  healthGlSnapshot: $("health-gl-snapshot"),
  healthSessionId: $("health-session-id"),

  bridgeToggleBtn: $("bridge-toggle-btn"),
  bridgeDot: $("bridge-dot"),
  emptyBridgeBtn: $("empty-bridge-btn"),
  footerBridgeLink: $("footer-bridge-link"),
  workspaceBridgeLink: $("workspace-bridge-link"),
  bridgeModal: $("bridge-modal"),
  bridgeModalCloseBtn: $("bridge-modal-close-btn"),
  bridgeModalCmdCode: $("bridge-modal-cmd-code"),
  bridgeModalCopyCmdBtn: $("bridge-modal-copy-cmd-btn"),
  bridgeModalRefreshCodeBtn: $("bridge-modal-refresh-code-btn"),
  bridgeModalDisconnectBtn: $("bridge-modal-disconnect-btn"),
  bridgePairBanner: $("bridge-pair-banner"),
  bridgePairDot: $("bridge-pair-dot"),
  bridgePairHint: $("bridge-pair-hint"),
  bridgeModalUrl: $("bridge-modal-url"),
  bridgeModalToken: $("bridge-modal-token"),
  bridgeModalEnabled: $("bridge-modal-enabled"),
  bridgeModalStatus: $("bridge-modal-status"),
  bridgeModalTestBtn: $("bridge-modal-test-btn"),
  bridgeModalLocalCode: $("bridge-modal-local-code"),
  bridgeModalCopyLocalBtn: $("bridge-modal-copy-local-btn"),
  toastContainer: $("toast-container"),
};

// Track per-turn DOM elements, rAF render schedulers, and warm-up polling
const turnEls = new Map();
const pendingRenderFrames = new Map();
const pendingUiFrames = new Map();
const expandedClaims = new Set();
const expandedClaimLists = new Set();
let raceToggleUserChanged = false;
let warmupPollTimer = null;
let warmupAttempts = 0;

function showToast(message, variant = "success", action = null) {
  const el = document.createElement("div");
  el.className = `toast toast--${variant}${action ? " toast--with-action" : ""}`;
  if (action && action.label && typeof action.onClick === "function") {
    const msgSpan = document.createElement("span");
    msgSpan.textContent = message;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "toast-action-btn";
    btn.textContent = action.label;
    let dismissed = false;
    const remove = () => {
      if (dismissed) return;
      dismissed = true;
      el.remove();
    };
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await action.onClick(btn);
      } finally {
        remove();
      }
    });
    el.appendChild(msgSpan);
    el.appendChild(btn);
    dom.toastContainer.appendChild(el);
    setTimeout(remove, action.durationMs || 10000);
    return;
  }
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

let publishTargetSessionId = "";

function syncBackdropVisibility() {
  const anyOpen = [
    dom.autopilotDrawer,
    dom.paperDrawer,
    dom.apiDrawer,
    dom.dagDrawer,
    dom.explorerDrawer,
    dom.settingsModal,
    dom.publishModal,
    dom.trustModal,
    dom.exportModal,
    dom.bridgeModal,
    dom.glAuthModal,
    dom.projectModal,
    dom.teamModal,
    dom.joinInviteModal,
  ].some((e) => e && !e.classList.contains("hidden"));
  dom.backdrop?.classList.toggle("hidden", !anyOpen);
}

function closeTopStackedModal() {
  for (const el of [dom.joinInviteModal, dom.teamModal, dom.projectModal, dom.glAuthModal, dom.bridgeModal, dom.publishModal, dom.trustModal, dom.exportModal]) {
    if (el && !el.classList.contains("hidden")) {
      el.classList.add("hidden");
      syncBackdropVisibility();
      return true;
    }
  }
  return false;
}

function closeAllOverlays() {
  const dagWasOpen = dom.dagDrawer && !dom.dagDrawer.classList.contains("hidden");
  dom.joinInviteModal?.classList.add("hidden");
  dom.teamModal?.classList.add("hidden");
  dom.projectModal?.classList.add("hidden");
  dom.glAuthModal?.classList.add("hidden");
  dom.bridgeModal?.classList.add("hidden");
  dom.publishModal?.classList.add("hidden");
  dom.trustModal?.classList.add("hidden");
  dom.sandboxPromptModal?.classList.add("hidden");
  dom.exportModal?.classList.add("hidden");
  dom.autopilotDrawer?.classList.add("hidden");
  dom.paperDrawer.classList.add("hidden");
  dom.apiDrawer?.classList.add("hidden");
  dom.dagDrawer.classList.add("hidden");
  dom.explorerDrawer.classList.add("hidden");
  dom.settingsModal.classList.add("hidden");
  dom.backdrop.classList.add("hidden");
  if (dagWasOpen) {
    notifyViewState({ active_view: "chat" });
  }
}

function openTrustModal(level = "OVERVIEW") {
  const norm = level === "T0" ? "T0_KERNEL" : level === "T3" ? "T3_STATIC" : level === "T5" ? "T5_GIGALEAN" : level;
  if (dom.trustLadder) {
    dom.trustLadder.querySelectorAll("[data-trust-row]").forEach((row) => {
      row.classList.toggle("is-highlighted", norm !== "OVERVIEW" && row.dataset.trustRow === norm);
    });
  }
  dom.backdrop.classList.remove("hidden");
  dom.trustModal?.classList.remove("hidden");
  if (norm && norm !== "OVERVIEW") {
    dom.trustLadder?.querySelector(`[data-trust-row="${norm}"]`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

let activeInspectedScenario = null;

function buildScenarioLeanPreview(sc) {
  const header = [
    `-- ${sc.title} (${sc.figure})`,
    `-- Prompt: ${sc.race_prompt || sc.description || ""}`,
    "",
  ];
  const body = (sc.steps || []).map((st) => {
    const tag = st.expect_reject
      ? `-- Step ${st.step_num}: ${st.title} [EXPECTED KERNEL REJECT (${st.expect_reject})]`
      : `-- Step ${st.step_num}: ${st.title} (${st.author_model})`;
    const deps = st.depends_on?.length ? `-- Depends on: ${st.depends_on.join(", ")}` : "";
    return [tag, deps, st.lean_code || ""].filter(Boolean).join("\n");
  });
  return [...header, ...body].join("\n\n");
}

function openSandboxPromptModal(scenarioOrId) {
  const sc =
    typeof scenarioOrId === "string"
      ? (state.sandboxScenarios || []).find((s) => s.id === scenarioOrId)
      : scenarioOrId;
  if (!sc || !dom.sandboxPromptModal) {
    showToast("Sandbox prompt details unavailable", "warn");
    return;
  }
  activeInspectedScenario = sc;
  const promptText =
    sc.race_prompt ||
    `${sc.title}: ${sc.description || ""} Provide a complete, step-by-step mathematical derivation with all hypotheses stated explicitly.`;
  const traps = (sc.steps || []).filter((st) => Boolean(st.expect_reject)).length;
  const verified = (sc.steps || []).length - traps;

  if (dom.sandboxPromptTitle) dom.sandboxPromptTitle.textContent = sc.title;
  if (dom.sandboxPromptMeta) {
    dom.sandboxPromptMeta.textContent = `${sc.figure} · ${verified} verified Lean 4.37.1 blocks${traps ? ` · ${traps} soundness trap${traps > 1 ? "s" : ""}` : ""}`;
  }
  if (dom.sandboxPromptUser) dom.sandboxPromptUser.textContent = promptText;
  if (dom.sandboxPromptSysLeft) dom.sandboxPromptSysLeft.textContent = BRIDGE_LEFT_SYSTEM_PROMPT;
  if (dom.sandboxPromptSysRight) dom.sandboxPromptSysRight.textContent = SANDBOX_NARRATION_SYSTEM_PROMPT;
  if (dom.sandboxPromptStepsLabel) {
    dom.sandboxPromptStepsLabel.textContent = `Lean 4.37.1 Proof Chain (${(sc.steps || []).length} steps verified by kernel)`;
  }
  if (dom.sandboxPromptSteps) {
    dom.sandboxPromptSteps.innerHTML = (sc.steps || [])
      .map((st) => {
        const isTrap = Boolean(st.expect_reject);
        const badgeHtml = isTrap
          ? `<span class="badge badge--red">Soundness Trap · Rejected (${escapeHtml(st.expect_reject)})</span>`
          : `<span class="badge badge--emerald">${escapeHtml(st.author_model || "Lean 4.37.1")}</span>`;
        const depsHtml =
          st.depends_on && st.depends_on.length > 0
            ? `<div class="prompt-step-deps mono">depends on: ${st.depends_on.map((d) => escapeHtml(d)).join(", ")}</div>`
            : "";
        return `
          <div class="prompt-step-card${isTrap ? " is-trap" : ""}">
            <div class="prompt-step-head">
              <span class="prompt-step-title">${escapeHtml(st.title)}</span>
              ${badgeHtml}
            </div>
            ${depsHtml}
            <pre class="prompt-step-code"><code>${escapeHtml(st.lean_code || "")}</code></pre>
          </div>
        `;
      })
      .join("");
  }
  if (dom.sandboxPromptRunBtn) {
    dom.sandboxPromptRunBtn.disabled = state.streaming;
  }

  dom.backdrop.classList.remove("hidden");
  dom.sandboxPromptModal.classList.remove("hidden");
}

function triggerDownload(filename, content, mime = "text/plain;charset=utf-8") {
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

function buildSessionLeanBundle(dag, title = "Verified Proof Library") {
  const active = (dag?.nodes || []).filter((n) => n.status === "active");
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
  const ordered = [];
  const seen = new Set();
  while (ready.length) {
    const cur = ready.shift();
    if (seen.has(cur.block_id)) continue;
    seen.add(cur.block_id);
    ordered.push(cur);
    for (const cid of kids.get(cur.block_id) || []) {
      const next = (indeg.get(cid) || 1) - 1;
      indeg.set(cid, next);
      if (next === 0) ready.push(byId.get(cid));
    }
  }
  for (const n of active) if (!seen.has(n.block_id)) ordered.push(n);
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

function renderGigaLeanProfileUI() {
  const sess = state.gigaleanSession || { token: "", profile: null };
  const p = sess.token && sess.profile?.handle ? sess.profile : null;
  if (dom.glProfileBtn) {
    dom.glProfileBtn.classList.toggle("is-signed-in", Boolean(p));
    dom.glProfileBtn.title = p
      ? `Signed in as @${p.handle} (${p.display_name || p.handle})`
      : "Sign in with your GigaLean @handle profile";
  }
  if (dom.glProfileLabel) {
    dom.glProfileLabel.textContent = p ? `@${p.handle}` : "Sign in";
  }
  if (dom.glProfileAvatar) {
    if (p && p.avatar_url) {
      dom.glProfileAvatar.src = safeUrl(p.avatar_url);
      dom.glProfileAvatar.classList.remove("hidden");
    } else {
      dom.glProfileAvatar.removeAttribute("src");
      dom.glProfileAvatar.classList.add("hidden");
    }
  }
  dom.glAuthGuest?.classList.toggle("hidden", Boolean(p));
  dom.glAuthSigned?.classList.toggle("hidden", !p);
  if (p) {
    if (dom.glCardName) dom.glCardName.textContent = p.display_name || `@${p.handle}`;
    if (dom.glCardHandle) dom.glCardHandle.textContent = `@${p.handle}`;
    if (dom.glCardAffiliation) dom.glCardAffiliation.textContent = p.affiliation || "";
    if (dom.glCardStats) {
      dom.glCardStats.textContent = `${p.repo_count || 0} repos · ${p.paper_count || 0} papers`;
    }
    if (dom.glCardVerified) {
      const vl = (p.verified_level || "").replace(/_/g, " ");
      dom.glCardVerified.textContent = vl || "verified";
      dom.glCardVerified.classList.toggle("hidden", !vl);
    }
    if (dom.glCardAvatar) {
      if (p.avatar_url) {
        dom.glCardAvatar.src = safeUrl(p.avatar_url);
        dom.glCardAvatar.classList.remove("hidden");
      } else {
        dom.glCardAvatar.removeAttribute("src");
        dom.glCardAvatar.classList.add("hidden");
      }
    }
    if (dom.glCardLink) {
      dom.glCardLink.href = safeUrl(p.profile_url) || `https://gigalean.org/@${encodeURIComponent(p.handle)}`;
    }
  }
  syncAutopilotAuthUI();
}

function openGigaLeanAuthModal() {
  renderGigaLeanProfileUI();
  if (dom.glAuthStatus) {
    dom.glAuthStatus.textContent = "";
    dom.glAuthStatus.classList.add("hidden");
  }
  dom.backdrop.classList.remove("hidden");
  dom.glAuthModal?.classList.remove("hidden");
  if (!state.gigaleanSession?.profile) {
    dom.glLoginHandle?.focus();
  }
}

async function restoreGigaLeanSession() {
  renderGigaLeanProfileUI();
  const tok = state.gigaleanSession?.token || "";
  if (!tok) return;
  try {
    const res = await gigaleanMe(tok);
    if (res?.authenticated && res.profile?.handle) {
      state.gigaleanSession = { token: tok, profile: res.profile };
      saveGigaLeanSession(state.gigaleanSession);
    } else {
      state.gigaleanSession = { token: "", profile: null };
      clearGigaLeanSession();
    }
  } catch {
    // Keep current UI gracefully on transient network issue
  }
  renderGigaLeanProfileUI();
}

async function handleGigaLeanLoginSubmit(ev) {
  ev.preventDefault();
  const handle = (dom.glLoginHandle?.value || "").trim().replace(/^@/, "");
  const loginKey = (dom.glLoginKey?.value || "").trim();
  if (!handle || !loginKey) return;
  if (dom.glLoginSubmit) {
    dom.glLoginSubmit.disabled = true;
    dom.glLoginSubmit.textContent = "Signing in…";
  }
  if (dom.glAuthStatus) {
    dom.glAuthStatus.textContent = "";
    dom.glAuthStatus.classList.add("hidden");
  }
  try {
    const res = await gigaleanLogin(handle, loginKey);
    if (!res?.authenticated || !res.session_token || !res.profile) {
      throw new Error("Invalid @handle or sign-in key.");
    }
    state.gigaleanSession = { token: res.session_token, profile: res.profile };
    saveGigaLeanSession(state.gigaleanSession);
    if (dom.glLoginKey) dom.glLoginKey.value = "";
    renderGigaLeanProfileUI();
    refreshAutopilotJobs();
    syncWorkspaceAuthUI();
    await refreshWorkspace({ reloadTeams: true });
    reconnectCollab();
    showToast(`Signed in as @${res.profile.handle}`, "success");
  } catch (err) {
    if (dom.glAuthStatus) {
      dom.glAuthStatus.textContent = err.message || "Could not sign in.";
      dom.glAuthStatus.classList.remove("hidden");
    }
  } finally {
    if (dom.glLoginSubmit) {
      dom.glLoginSubmit.disabled = false;
      dom.glLoginSubmit.textContent = "Sign in";
    }
  }
}

async function handleGigaLeanLogout() {
  const tok = state.gigaleanSession?.token || "";
  if (dom.glLogoutBtn) dom.glLogoutBtn.disabled = true;
  try {
    if (tok) await gigaleanLogout(tok);
  } catch {
    // Always clear local session
  } finally {
    if (dom.glLogoutBtn) dom.glLogoutBtn.disabled = false;
  }
  state.gigaleanSession = { token: "", profile: null };
  clearGigaLeanSession();
  renderGigaLeanProfileUI();
  refreshAutopilotJobs();
  syncWorkspaceAuthUI();
  await refreshWorkspace({ reloadTeams: true });
  reconnectCollab();
  showToast("Signed out of GigaLean", "success");
}

async function openPublishModal(sessionId, defaultTitle = "", defaultNotes = "") {
  const target = sessionId || getActiveDagSessionId();
  publishTargetSessionId = target;
  if (dom.pubTitle) dom.pubTitle.value = defaultTitle || `VBM verified proofs (${target})`;
  if (dom.pubNotes) dom.pubNotes.value = defaultNotes.slice(0, 600);
  const glProfile = state.gigaleanSession?.token ? state.gigaleanSession?.profile : null;
  if (glProfile?.handle) {
    if (dom.pubAuthor && !dom.pubAuthor.value.trim()) {
      dom.pubAuthor.value = glProfile.display_name || `@${glProfile.handle}`;
    }
    if (dom.pubAffiliation && !dom.pubAffiliation.value.trim() && glProfile.affiliation) {
      dom.pubAffiliation.value = glProfile.affiliation;
    }
    if (dom.pubGlAttr) {
      dom.pubGlAttr.textContent = `Signed in as @${glProfile.handle} — submission will be attributed to your GigaLean profile.`;
      dom.pubGlAttr.classList.remove("hidden");
    }
  } else if (dom.pubGlAttr) {
    dom.pubGlAttr.textContent = "";
    dom.pubGlAttr.classList.add("hidden");
  }
  if (dom.pubResult) {
    dom.pubResult.classList.add("hidden");
    dom.pubResult.innerHTML = "";
  }
  if (dom.pubGigaleanKey) {
    const serverHasWriteKey = Boolean(state.health?.gigalean_write_key_configured);
    const needsKeyField = !serverHasWriteKey || Boolean(dom.pubRegisterVbm?.checked);
    dom.pubGigaleanKey.classList.toggle("hidden", !needsKeyField);
    dom.pubGigaleanKey.placeholder = serverHasWriteKey
      ? "Optional X-GigaLean-Key override (server write key configured)"
      : "X-GigaLean-Key (required by api.gigalean.org write auth; sent once, never stored)";
  }
  if (dom.pubSessionMeta) dom.pubSessionMeta.textContent = `Loading session ${target}…`;
  if (dom.pubPreviewCode) dom.pubPreviewCode.textContent = "Loading active T0 blocks…";
  dom.backdrop.classList.remove("hidden");
  dom.publishModal?.classList.remove("hidden");
  try {
    const dag = await fetchDag(target);
    if (dom.pubSessionMeta) {
      dom.pubSessionMeta.textContent = `Session: ${target} · ${dag.active_count} active T0 block(s) · scope ${(dag.scope_sha256 || "").slice(0, 12) || "—"}`;
    }
    if (dom.pubPreviewCode) {
      dom.pubPreviewCode.textContent = dag.active_count
        ? buildSessionLeanBundle(dag, dom.pubTitle?.value || "Verified Proof Library")
        : "-- No active T0-verified blocks in this session yet.";
    }
    if (dom.pubSubmitBtn) dom.pubSubmitBtn.disabled = dag.active_count === 0;
  } catch (err) {
    if (dom.pubSessionMeta) dom.pubSessionMeta.textContent = `Error: ${err.message}`;
  }
}

async function handlePublishSubmit(ev) {
  ev.preventDefault();
  if (!publishTargetSessionId) return;
  dom.pubSubmitBtn.disabled = true;
  dom.pubSubmitBtn.textContent = "Publishing…";
  dom.pubResult.classList.add("hidden");
  try {
    const res = await publishSessionToGigaLean(
      publishTargetSessionId,
      {
        title: dom.pubTitle.value.trim(),
        author: dom.pubAuthor.value.trim(),
        affiliation: dom.pubAffiliation.value.trim(),
        domain: dom.pubDomain.value.trim() || "formalized-papers-general",
        notes: dom.pubNotes.value.trim(),
        register_vbm_block: Boolean(dom.pubRegisterVbm.checked),
      },
      dom.pubGigaleanKey.value.trim(),
      state.gigaleanSession?.token || ""
    );
    const warnHtml = (res.warnings || [])
      .map((w) => `<div class="pub-warn">${escapeHtml(w)}</div>`)
      .join("");
    const yamlHtml = res.formalization_yaml
      ? `<details class="ap-ev-code"><summary>Generated formalization.yaml</summary><pre class="code-pre"><code>${escapeHtml(res.formalization_yaml)}</code></pre></details>`
      : "";
    dom.pubResult.innerHTML = `
      <div class="pub-ok">
        <strong>Submitted to GigaLean!</strong>
        <div class="mono">submission_id: ${escapeHtml(res.submission_id || "queued")} · status: ${escapeHtml(res.submission_status || "queued")} · blocks: ${res.published_blocks}</div>
        ${res.vbm_block_id ? `<div class="mono">vbm_block_id: ${escapeHtml(res.vbm_block_id)}</div>` : ""}
      </div>
      ${warnHtml}
      ${yamlHtml}
    `;
    dom.pubResult.classList.remove("hidden");
    showToast(`Published ${res.published_blocks} block(s) to GigaLean`, "success");
  } catch (err) {
    dom.pubResult.innerHTML = `<div class="turn-error">${escapeHtml(err.message)}</div>`;
    dom.pubResult.classList.remove("hidden");
    showToast(`Publish failed: ${err.message}`, "error");
  } finally {
    dom.pubSubmitBtn.disabled = false;
    dom.pubSubmitBtn.textContent = "Submit to GigaLean";
  }
}

function openExportModal() {
  const activeBlocks = state.dag?.active_count || 0;
  if (dom.expSummary) {
    dom.expSummary.textContent = `Session: ${state.sessionId} · ${state.turns.length} turn(s) · ${activeBlocks} active T0 block(s)`;
  }
  dom.backdrop.classList.remove("hidden");
  dom.exportModal?.classList.remove("hidden");
}

async function exportChatSession(format) {
  let dag = state.dag;
  try {
    dag = await fetchDag(state.sessionId);
  } catch {
    // keep current snapshot
  }
  const stamp = state.sessionId.slice(0, 12);
  if (format === "lean") {
    const lean = buildSessionLeanBundle(dag, `VBM Session ${state.sessionId}`);
    triggerDownload(`vbm-${stamp}.lean`, lean, "text/plain;charset=utf-8");
    showToast("Exported Lean 4 library (.lean)", "success");
    return;
  }
  if (format === "json") {
    const bundle = { session_id: state.sessionId, totals: state.totals, turns: state.turns, dag };
    triggerDownload(`vbm-${stamp}.json`, JSON.stringify(bundle, null, 2), "application/json");
    showToast("Exported audit JSON bundle", "success");
    return;
  }
  const lines = [
    `# VBM Research Session — ${state.sessionId}`,
    "",
    `**Scope SHA-256:** \`${dag?.scope_sha256 || "n/a"}\` · **Active T0 blocks:** ${dag?.active_count || 0} · **Withdrawn:** ${dag?.withdrawn_count || 0}`,
    "",
  ];
  for (let i = 0; i < state.turns.length; i += 1) {
    const t = state.turns[i];
    lines.push(`## Turn ${i + 1}: ${t.question}`, "");
    if (t.right?.text) {
      lines.push("### Verified Pipeline Answer (VBM + GigaLean)", "", t.right.text, "");
    }
    if (t.right?.claims?.length) {
      lines.push("### Claims & Verification Labels", "");
      for (const c of t.right.claims) {
        lines.push(`- **[${c.trust_level}]** \`${c.const_name || c.title}\`${c.olean_sha256 ? ` (receipt \`${c.olean_sha256.slice(0, 12)}\`)` : ""}`);
      }
      lines.push("");
    }
    if (t.left?.text) {
      lines.push(`<details><summary>Stateless LLM Baseline (${t.left.modelName || t.model})</summary>\n\n${t.left.text}\n\n</details>`, "");
    }
  }
  if (dag?.active_count) {
    lines.push("## Active T0 Verified Lean 4 Library", "", "```lean", buildSessionLeanBundle(dag, `Session ${state.sessionId}`), "```", "");
  }
  triggerDownload(`vbm-${stamp}-paper.md`, lines.join("\n"), "text/markdown;charset=utf-8");
  showToast("Exported paper draft (.md)", "success");
}

function openPaperDrawer(tab = "") {
  closeAllOverlays();
  if (tab) state.activePaperTab = tab;
  dom.backdrop.classList.remove("hidden");
  dom.paperDrawer.classList.remove("hidden");
  renderPaperView();
}

function openApiDrawer(tab = "mcp") {
  closeAllOverlays();
  dom.backdrop.classList.remove("hidden");
  dom.apiDrawer?.classList.remove("hidden");
  setApiDrawerTab(tab || "mcp");
}

function setApiDrawerTab(tab) {
  document.querySelectorAll("[data-api-tab]").forEach((btn) => {
    const active = btn.dataset.apiTab === tab;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll("[data-api-panel]").forEach((panel) => {
    panel.classList.toggle("hidden", panel.dataset.apiPanel !== tab);
  });
}

function renderPaperView() {
  document.querySelectorAll("[data-paper-tab]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.paperTab === state.activePaperTab);
  });
  renderPaperTab(dom.paperDrawerBody, state.paperResults, state.activePaperTab, {
    onRunSandbox: (scenarioId) => {
      closeAllOverlays();
      const sc = (state.sandboxScenarios || []).find((s) => s.id === scenarioId);
      if (sc) runSandboxScenario(sc);
    },
    onTabChange: (nextTab) => {
      state.activePaperTab = nextTab;
      renderPaperView();
    },
  });
}

function syncDagSessionPill() {
  if (!dom.dagSessionPill || !dom.dagSessionPillText) return;
  if (state.dagSessionId && state.dagSessionId !== state.sessionId) {
    dom.dagSessionPillText.textContent = `Viewing: ${state.dagSessionLabel || "Team"} (${state.dagSessionId})`;
    dom.dagSessionPill.classList.remove("hidden");
  } else {
    dom.dagSessionPill.classList.add("hidden");
  }
}

function openDagDrawer(overrideSessionId = null, label = "") {
  if (overrideSessionId && overrideSessionId !== state.sessionId) {
    state.dagSessionId = overrideSessionId;
    state.dagSessionLabel = label || "Autoresearch Team";
    state.selectedDagNodeId = null;
  } else if (overrideSessionId === "") {
    state.dagSessionId = null;
    state.dagSessionLabel = "";
    state.selectedDagNodeId = null;
  }
  closeAllOverlays();
  syncDagSessionPill();
  dom.backdrop.classList.remove("hidden");
  dom.dagDrawer.classList.remove("hidden");
  renderDagView();
  refreshDag();
  notifyViewState({ active_view: "dag", selected_dag_node_id: state.selectedDagNodeId || "" });
}

async function adoptTeamSession(sessionId, label) {
  if (!sessionId) return;
  if (state.abortController) {
    state.abortController.abort();
  }
  adoptSessionId(sessionId);
  turnEls.clear();
  expandedClaims.clear();
  expandedClaimLists.clear();
  dom.leftTurns.innerHTML = "";
  dom.rightTurns.innerHTML = "";
  dom.comparisonBar.classList.add("hidden");
  dom.splitWorkspace.classList.add("hidden");
  dom.mobilePaneTabs.classList.add("hidden");
  dom.emptyState.classList.remove("hidden");
  syncDagSessionPill();
  syncCollabRoom();
  closeAllOverlays();
  try {
    const dag = await fetchDag(sessionId);
    applyDagUpdate(dag);
  } catch {
    updatePaneHeaders();
  }
  dom.queryInput.focus();
  showToast(`Adopted ${label || sessionId}'s verified .olean library into chat`, "success");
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

let bridgePairing = {
  pairId: "",
  pairCode: "",
  browserToken: "",
  expiresAt: 0,
  pollTimer: null,
  inFlight: null,
};

function defaultBridgeUrl() {
  return "http://127.0.0.1:8787";
}

function bridgeCommandText() {
  const origin = window.location.origin;
  if (bridgePairing.pairCode) {
    return `curl -fsSL ${origin}/api/local-bridge/install.sh | bash -s -- --pair ${bridgePairing.pairCode}`;
  }
  return `curl -fsSL ${origin}/api/local-bridge/install.sh | bash`;
}

function stopBridgePairingPoll() {
  if (bridgePairing.pollTimer) {
    clearTimeout(bridgePairing.pollTimer);
    bridgePairing.pollTimer = null;
  }
}

function updateBridgePairBanner() {
  const banner = dom.bridgePairBanner;
  const dot = dom.bridgePairDot;
  const hint = dom.bridgePairHint;
  const discBtn = dom.bridgeModalDisconnectBtn;
  if (discBtn) {
    discBtn.classList.toggle("hidden", !state.localBridge.connected);
  }
  if (!banner || !dot || !hint) return;
  if (state.localBridge.connected) {
    const ready = Object.entries(state.localBridge.models || {})
      .filter(([, meta]) => meta?.ready)
      .map(([id]) => MODEL_LABELS[id] || id);
    banner.classList.add("is-connected");
    dot.className = "status-dot status-dot--emerald";
    hint.textContent = ready.length
      ? `Paired automatically (${ready.join(", ")}) — you can close this window and start chatting.`
      : "Bridge connected, but no CLI tools (agy, claude, codex) were found in PATH.";
    return;
  }
  banner.classList.remove("is-connected");
  if (bridgePairing.pairCode && Date.now() < bridgePairing.expiresAt) {
    dot.className = "status-dot status-dot--amber";
    hint.textContent = `Waiting for pairing code ${bridgePairing.pairCode} — run the command in Terminal to connect automatically.`;
  } else {
    dot.className = "status-dot status-dot--muted";
    hint.textContent = "Click New Code to generate a one-time pairing command.";
  }
}

function scheduleBridgePairingPoll() {
  stopBridgePairingPoll();
  if (!bridgePairing.pairId || !bridgePairing.browserToken || state.localBridge.connected) {
    return;
  }
  if (Date.now() >= bridgePairing.expiresAt) {
    bridgePairing.pairCode = "";
    updateBridgePairBanner();
    return;
  }
  const modalOpen = dom.bridgeModal && !dom.bridgeModal.classList.contains("hidden");
  const delayMs = modalOpen ? 1500 : 2500;
  bridgePairing.pollTimer = setTimeout(async () => {
    bridgePairing.pollTimer = null;
    if (!bridgePairing.pairId || state.localBridge.connected) return;
    try {
      const st = await pollBridgePairing({
        pairId: bridgePairing.pairId,
        token: bridgePairing.browserToken,
      });
      if (st?.connected) {
        const relayUrl = `${window.location.origin}/api/local-bridge/relay/${bridgePairing.pairId}`;
        const token = bridgePairing.browserToken;
        state.localBridge = {
          ...state.localBridge,
          url: relayUrl,
          token,
          enabled: true,
          connected: true,
          models: st.models || {},
          error: "",
        };
        bridgePairing = {
          pairId: "",
          pairCode: "",
          browserToken: "",
          expiresAt: 0,
          pollTimer: null,
          inFlight: null,
        };
        if (dom.bridgeModalEnabled) dom.bridgeModalEnabled.checked = true;
        if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = true;
        if (dom.bridgeModalUrl) dom.bridgeModalUrl.value = relayUrl;
        if (dom.bridgeModalToken) dom.bridgeModalToken.value = token;
        if (dom.settingBridgeUrl) dom.settingBridgeUrl.value = relayUrl;
        if (dom.settingBridgeToken) dom.settingBridgeToken.value = token;
        saveLocalBridge(state.localBridge);
        updateModelDots();
        renderBridgeStatus();
        renderHealthSnapshotInSettings();
        const ready = Object.entries(state.localBridge.models || {})
          .filter(([, meta]) => meta?.ready)
          .map(([id]) => MODEL_LABELS[id] || id);
        showToast(
          ready.length ? `Local CLI bridge paired (${ready.join(", ")})` : "Local CLI bridge paired",
          "success"
        );
        return;
      }
      if (st?.claimed && !st?.connected) {
        // Claimed earlier and already disconnected
        bridgePairing.pairCode = "";
        updateBridgePairBanner();
        return;
      }
    } catch {
      // Transient network hiccup or expired pairing; retry until expiresAt
    }
    scheduleBridgePairingPoll();
  }, delayMs);
}

async function ensureBridgePairing({ forceNew = false } = {}) {
  const validExisting =
    !forceNew &&
    bridgePairing.pairId &&
    bridgePairing.pairCode &&
    Date.now() + 30_000 < bridgePairing.expiresAt;
  if (validExisting) {
    if (dom.bridgeModalCmdCode) dom.bridgeModalCmdCode.textContent = bridgeCommandText();
    if (dom.bridgeCmdCode) dom.bridgeCmdCode.textContent = bridgeCommandText();
    updateBridgePairBanner();
    scheduleBridgePairingPoll();
    return bridgePairing.pairCode;
  }
  if (bridgePairing.inFlight && !forceNew) {
    return bridgePairing.inFlight;
  }
  stopBridgePairingPoll();
  if (dom.bridgeModalCmdCode) dom.bridgeModalCmdCode.textContent = "Generating one-time pairing command…";
  const req = (async () => {
    try {
      const data = await createBridgePairing();
      bridgePairing.pairId = data.pair_id;
      bridgePairing.pairCode = data.pair_code;
      bridgePairing.browserToken = data.browser_token;
      bridgePairing.expiresAt = Date.now() + Number(data.expires_in_s || 600) * 1000;
      if (dom.bridgeModalCmdCode) dom.bridgeModalCmdCode.textContent = bridgeCommandText();
      if (dom.bridgeCmdCode) dom.bridgeCmdCode.textContent = bridgeCommandText();
      updateBridgePairBanner();
      scheduleBridgePairingPoll();
      return data.pair_code;
    } catch (err) {
      if (dom.bridgeModalCmdCode) dom.bridgeModalCmdCode.textContent = bridgeCommandText();
      if (dom.bridgePairHint) {
        dom.bridgePairHint.textContent = err?.message || "Could not create pairing code — try New Code or manual loopback below.";
      }
      return "";
    } finally {
      bridgePairing.inFlight = null;
    }
  })();
  bridgePairing.inFlight = req;
  return req;
}

async function disconnectLocalBridge() {
  stopBridgePairingPoll();
  const relayId = extractRelayPairId(state.localBridge.url);
  if (relayId && state.localBridge.token) {
    await disconnectBridgeRelay({ pairId: relayId, token: state.localBridge.token });
  }
  state.localBridge = {
    ...state.localBridge,
    url: defaultBridgeUrl(),
    token: "",
    enabled: false,
    connected: false,
    models: {},
    error: "",
  };
  saveLocalBridge(state.localBridge);
  if (dom.bridgeModalEnabled) dom.bridgeModalEnabled.checked = false;
  if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = false;
  if (dom.bridgeModalUrl) dom.bridgeModalUrl.value = defaultBridgeUrl();
  if (dom.bridgeModalToken) dom.bridgeModalToken.value = "";
  if (dom.settingBridgeUrl) dom.settingBridgeUrl.value = defaultBridgeUrl();
  if (dom.settingBridgeToken) dom.settingBridgeToken.value = "";
  updateModelDots();
  renderBridgeStatus();
  renderHealthSnapshotInSettings();
  showToast("Disconnected local CLI bridge", "info");
  if (dom.bridgeModal && !dom.bridgeModal.classList.contains("hidden")) {
    await ensureBridgePairing({ forceNew: true });
  }
}

function bridgeLocalComputeText() {
  return (dom.bridgeModalLocalCode?.textContent || "").trim() || [
    "git clone https://github.com/ricfulop/mit-cba-vbm-chat.git && cd mit-cba-vbm-chat",
    "./demo/vbm-chat/scripts/build_lean.sh",
    "cd demo/vbm-chat && VBM_CHAT_ALLOW_LOCAL_CLI=1 VBM_CHAT_LEAN_WORKERS=4 uvicorn backend.app:app --port 8080",
  ].join("\n");
}

function openBridgeModal() {
  closeAllOverlays();
  if (dom.bridgeModalUrl) dom.bridgeModalUrl.value = state.localBridge.url || defaultBridgeUrl();
  if (dom.bridgeModalToken) dom.bridgeModalToken.value = state.localBridge.token;
  if (dom.bridgeModalEnabled) dom.bridgeModalEnabled.checked = state.localBridge.enabled;
  renderBridgeStatus();
  dom.backdrop.classList.remove("hidden");
  dom.bridgeModal?.classList.remove("hidden");
  if (!state.localBridge.connected) {
    ensureBridgePairing({ forceNew: false });
  } else {
    if (dom.bridgeModalCmdCode) dom.bridgeModalCmdCode.textContent = bridgeCommandText();
    updateBridgePairBanner();
  }
}

function isBridgeReadyForModel(modelId) {
  return Boolean(
    state.localBridge.enabled &&
      state.localBridge.connected &&
      state.localBridge.models?.[modelId]?.ready
  );
}

function hasByokForModel(modelId) {
  if (modelId === "neon") return Boolean(state.apiKeys.gemini);
  if (modelId === "fable") return Boolean(state.apiKeys.anthropic);
  if (modelId === "astra") return Boolean(state.apiKeys.openai);
  return false;
}

function shouldUseLocalBridge(modelId) {
  return !hasByokForModel(modelId) && isBridgeReadyForModel(modelId);
}

function renderBridgeStatus() {
  const b = state.localBridge;
  let text = "Disconnected";
  let isReady = false;
  if (b.connected) {
    const ready = Object.entries(b.models || {})
      .filter(([, meta]) => meta?.ready)
      .map(([id]) => MODEL_LABELS[id] || id);
    text = ready.length
      ? `Connected · ${ready.join(", ")}`
      : "Connected · no CLIs detected";
    isReady = ready.length > 0;
  } else {
    const localCliModels = ["neon", "fable", "astra"]
      .filter((id) => getModelServerStatus(state.health, id).cli)
      .map((id) => MODEL_LABELS[id] || id);
    if (localCliModels.length > 0) {
      text = `Local CLI active · ${localCliModels.join(", ")}`;
      isReady = true;
    } else if (b.error) {
      text = b.error;
    }
  }
  for (const el of [dom.settingBridgeStatus, dom.bridgeModalStatus]) {
    if (!el) continue;
    el.textContent = text;
    el.classList.toggle("mini-status--ready", isReady);
  }
  const isDisconnected = !isReady && !b.connected;
  if (dom.bridgeDot) {
    dom.bridgeDot.className = isReady
      ? "status-dot status-dot--emerald"
      : b.connected
        ? "status-dot status-dot--amber"
        : "status-dot status-dot--red";
  }
  if (dom.bridgeToggleBtn) {
    dom.bridgeToggleBtn.classList.toggle("is-disconnected", isDisconnected);
  }
  updateBridgePairBanner();
  refreshAutopilotModeHint();
}

async function testBridgeConnection({ silent = false, source = "settings" } = {}) {
  const urlEl = source === "modal" ? dom.bridgeModalUrl : dom.settingBridgeUrl;
  const tokEl = source === "modal" ? dom.bridgeModalToken : dom.settingBridgeToken;
  const rawUrl = silent ? state.localBridge.url : (urlEl?.value.trim() || "");
  const token = silent ? state.localBridge.token : (tokEl?.value.trim() || "");
  try {
    const res = await checkBridgeHealth({ url: rawUrl, token });
    state.localBridge = {
      ...state.localBridge,
      url: res.origin,
      token,
      enabled: silent ? state.localBridge.enabled : true,
      connected: true,
      models: res.models || {},
      error: "",
    };
    if (!silent) {
      if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = true;
      if (dom.settingBridgeUrl) dom.settingBridgeUrl.value = res.origin;
      if (dom.settingBridgeToken) dom.settingBridgeToken.value = token;
      if (dom.bridgeModalEnabled) dom.bridgeModalEnabled.checked = true;
      if (dom.bridgeModalUrl) dom.bridgeModalUrl.value = res.origin;
      if (dom.bridgeModalToken) dom.bridgeModalToken.value = token;
    }
    saveLocalBridge(state.localBridge);
    updateModelDots();
    renderHealthSnapshotInSettings();
    if (!silent) showToast("Connected to local CLI bridge", "success");
    return true;
  } catch (err) {
    state.localBridge = {
      ...state.localBridge,
      connected: false,
      models: {},
      error: err.message || "Connection failed",
    };
    updateModelDots();
    renderBridgeStatus();
    if (!silent) showToast(err.message || "Could not connect to local CLI bridge", "error");
    return false;
  }
}

function openSettingsModal() {
  closeAllOverlays();
  dom.settingGeminiKey.value = state.apiKeys.gemini;
  dom.settingAnthropicKey.value = state.apiKeys.anthropic;
  dom.settingOpenaiKey.value = state.apiKeys.openai;
  dom.settingNeonOverride.value = state.modelOverrides.neon;
  dom.settingFableOverride.value = state.modelOverrides.fable;
  dom.settingAstraOverride.value = state.modelOverrides.astra;
  dom.settingGlobalCache.checked = state.useGlobalCache;
  if (dom.bridgeCmdCode) dom.bridgeCmdCode.textContent = bridgeCommandText();
  if (dom.settingBridgeUrl) dom.settingBridgeUrl.value = state.localBridge.url;
  if (dom.settingBridgeToken) dom.settingBridgeToken.value = state.localBridge.token;
  if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = state.localBridge.enabled;
  renderHealthSnapshotInSettings();
  dom.backdrop.classList.remove("hidden");
  dom.settingsModal.classList.remove("hidden");
}

/* ---------- Header, Controls & Metrics ---------- */

function updateModelDots() {
  const neonSrv = getModelServerStatus(state.health, "neon");
  const fableSrv = getModelServerStatus(state.health, "fable");
  const astraSrv = getModelServerStatus(state.health, "astra");
  dom.modelDotNeon.classList.toggle("is-ready", neonSrv.ready || Boolean(state.apiKeys.gemini) || isBridgeReadyForModel("neon"));
  dom.modelDotFable.classList.toggle("is-ready", fableSrv.ready || Boolean(state.apiKeys.anthropic) || isBridgeReadyForModel("fable"));
  dom.modelDotAstra.classList.toggle("is-ready", astraSrv.ready || Boolean(state.apiKeys.openai) || isBridgeReadyForModel("astra"));
  if (!raceToggleUserChanged && dom.sandboxRaceToggle) {
    const anyReady =
      neonSrv.ready ||
      fableSrv.ready ||
      astraSrv.ready ||
      isBridgeReadyForModel("neon") ||
      isBridgeReadyForModel("fable") ||
      isBridgeReadyForModel("astra") ||
      Boolean(state.apiKeys.gemini || state.apiKeys.anthropic || state.apiKeys.openai);
    dom.sandboxRaceToggle.checked = anyReady;
  }
}

function scheduleWarmupPoll() {
  if (warmupPollTimer) {
    clearTimeout(warmupPollTimer);
    warmupPollTimer = null;
  }
  if (state.health?.lean_starting && warmupAttempts < 60) {
    warmupAttempts += 1;
    warmupPollTimer = setTimeout(async () => {
      warmupPollTimer = null;
      try {
        state.health = await fetchHealth();
        renderHealthPills();
      } catch {
        scheduleWarmupPoll();
      }
    }, 3000);
  }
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
    warmupAttempts = 0;
    dom.leanDot.className = "status-dot status-dot--emerald";
    const label = h.mathlib_loaded ? "Lean 4.37.1 + Mathlib 4" : "Lean 4.37.1 Core";
    dom.leanPillText.textContent = label;
    const mods = (h.base_mods || []).join(", ") || "Init";
    const consts = h.base_const_count ? ` · ${formatNumber(h.base_const_count)} consts` : "";
    dom.leanPill.title = `Warm verifier ready (${mods}${consts}, commit ${(h.lean_commit || "").slice(0, 10)})`;
  } else if (h.lean_starting) {
    dom.leanDot.className = "status-dot status-dot--amber status-dot--pulse";
    dom.leanPillText.textContent = "Warming Lean kernel…";
    dom.leanPill.title = "Lean 4.37.1 verifier daemon is starting up";
    scheduleWarmupPoll();
  } else {
    warmupAttempts = 0;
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
  const fableSrv = getModelServerStatus(h, "fable");
  const astraSrv = getModelServerStatus(h, "astra");

  const describeSrv = (modelId, srv, hasByok) => {
    const parts = [];
    if (srv.api) parts.push("server key active");
    if (srv.cli) parts.push("local CLI active");
    if (isBridgeReadyForModel(modelId)) parts.push("local CLI bridge");
    if (hasByok) parts.push("BYOK set");
    if (parts.length === 0) return { text: "No key configured", ready: false };
    return { text: parts.join(" · "), ready: true };
  };

  const nDesc = describeSrv("neon", neonSrv, Boolean(state.apiKeys.gemini));
  dom.serverNeonStatus.textContent = nDesc.text;
  dom.serverNeonStatus.classList.toggle("mini-status--ready", nDesc.ready);

  const fDesc = describeSrv("fable", fableSrv, Boolean(state.apiKeys.anthropic));
  dom.serverFableStatus.textContent = fDesc.text;
  dom.serverFableStatus.classList.toggle("mini-status--ready", fDesc.ready);

  const aDesc = describeSrv("astra", astraSrv, Boolean(state.apiKeys.openai));
  dom.serverAstraStatus.textContent = aDesc.text;
  dom.serverAstraStatus.classList.toggle("mini-status--ready", aDesc.ready);
  renderBridgeStatus();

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

  dom.corpusDot.className = s.stale ? "status-dot status-dot--amber" : "status-dot status-dot--emerald";
  const compactDecls = formatCompactNumber(s.decl_count);
  const compactFiles = formatCompactNumber(s.formal_files);
  dom.corpusPillText.textContent = `${compactDecls} Lemmas, ${compactFiles} Formal Proofs`;

  const fastBtn = document.querySelector('[data-mode="fast"]');
  if (fastBtn) {
    fastBtn.title = `GigaLean ${compactDecls} corpus search + instant VBM T0 cache hits, no fresh Lean kernel run`;
  }
  if (dom.explorerToggleBtn) {
    dom.explorerToggleBtn.title = `Search ${compactDecls} GigaLean declarations directly`;
  }
  if (state.verifyMode === "fast" && dom.modeHint) {
    dom.modeHint.textContent = getModeHint("fast", `${compactDecls} lemmas`);
  }
  refreshAutopilotModeHint();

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
      .map(([k, v]) => `${k}: ${formatNumber(v?.repositories ?? v?.repos ?? v?.count ?? 0)}`)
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

  // Update session comparison telemetry bar
  dom.compLeftMs.textContent = state.totals.leftMs > 0 ? formatMs(state.totals.leftMs) : "—";
  dom.compRightMs.textContent = state.totals.rightMs > 0 ? formatMs(state.totals.rightMs) : "—";
  if (dom.compSpeedup) {
    if (
      state.totals.leftMs > 500 &&
      state.totals.rightMs > 0 &&
      state.totals.leftMs > state.totals.rightMs * 1.5
    ) {
      dom.compSpeedup.textContent = `${(state.totals.leftMs / state.totals.rightMs).toFixed(1)}× faster`;
      dom.compSpeedup.classList.remove("hidden");
    } else {
      dom.compSpeedup.classList.add("hidden");
    }
  }
  dom.compActive.textContent = String(activeBlocks);
  dom.compCache.textContent = String(cacheHits);
  dom.compWithdrawn.textContent = String(state.dag?.withdrawn_count || 0);
  dom.compTransfers.textContent = String(countCrossModelTransfers(state.dag));

  const counts = {};
  for (const n of state.dag?.nodes || []) {
    if (n.status !== "active") continue;
    const tag = shortModelLabel(n.proved_by_model) || "Other";
    counts[tag] = (counts[tag] || 0) + 1;
  }
  const modelSummary = Object.entries(counts)
    .map(([k, v]) => `${k} ${v}`)
    .join(" · ");
  dom.compModels.textContent = modelSummary || "—";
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
  const declLabel = state.stats?.decl_count ? `${formatCompactNumber(state.stats.decl_count)} lemmas` : "";
  dom.modeHint.textContent = getModeHint(mode, declLabel);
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

/* ---------- Sandboxes & Starters ---------- */

const SANDBOX_CATEGORIES = [
  { id: "all", label: "All" },
  { id: "mega-demos", label: "Mega-Demos (50–60+ Blocks)" },
  { id: "cba-innovations", label: "MIT CBA Innovations" },
  { id: "physics", label: "Physics" },
  { id: "cslib", label: "CSLib (Lean CS Library)" },
  { id: "code", label: "Pre-Verified Code" },
  { id: "blind-spots", label: "LLM Blind Spots" },
  { id: "killer-apps", label: "Killer Apps" },
  { id: "scale", label: "Scale & Corpus" },
  { id: "paper", label: "MIT CBA Paper" },
  { id: "hardware", label: "Hardware & Chips" },
  { id: "aerospace", label: "Aerospace & Robotics" },
  { id: "biomed", label: "Biomedical" },
  { id: "energy", label: "Energy & Grid" },
  { id: "ai-safety", label: "AI Safety" },
  { id: "zk-finance-rf", label: "ZK, Insurance & RF" },
  { id: "gnc-orbital", label: "Guidance & Orbital" },
];

function categoryBadgeClass(category) {
  if (category === "mega-demos") return "badge--amber";
  if (category === "physics" || category === "zk-finance-rf") return "badge--violet";
  if (category === "code" || category === "aerospace" || category === "gnc-orbital") return "badge--sky";
  if (category === "blind-spots" || category === "energy") return "badge--amber";
  if (category === "scale" || category === "hardware" || category === "cslib") return "badge--cyan";
  if (category === "biomed" || category === "ai-safety") return "badge--red";
  return "badge--emerald";
}

function renderSandboxScenarios() {
  const scenarios = state.sandboxScenarios || [];
  if (scenarios.length === 0) {
    if (dom.sandboxFilterBar) dom.sandboxFilterBar.innerHTML = "";
    dom.sandboxGrid.innerHTML =
      '<div class="starter-skeleton">Zero-key Lean 4.37.1 sandboxes unavailable.</div>';
    return;
  }

  const counts = { all: scenarios.length };
  for (const sc of scenarios) {
    const cat = sc.category || "paper";
    counts[cat] = (counts[cat] || 0) + 1;
  }

  if (dom.sandboxFilterBar) {
    dom.sandboxFilterBar.innerHTML = "";
    for (const cat of SANDBOX_CATEGORIES) {
      const count = counts[cat.id] || 0;
      if (cat.id !== "all" && count === 0) continue;
      const btn = document.createElement("button");
      btn.type = "button";
      const active = state.activeSandboxCategory === cat.id;
      btn.className = `filter-pill${active ? " is-active" : ""}`;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", active ? "true" : "false");
      btn.innerHTML = `<span>${escapeHtml(cat.label)}</span><span class="filter-count">${count}</span>`;
      btn.addEventListener("click", () => {
        state.activeSandboxCategory = cat.id;
        renderSandboxScenarios();
      });
      dom.sandboxFilterBar.appendChild(btn);
    }
  }

  const visible =
    state.activeSandboxCategory === "all"
      ? scenarios
      : scenarios.filter((sc) => (sc.category || "paper") === state.activeSandboxCategory);

  dom.sandboxGrid.innerHTML = "";
  for (const sc of visible) {
    const card = document.createElement("div");
    card.className = "sandbox-card";
    const needsRecipient = sc.id === "henon-chain";
    const figClass = categoryBadgeClass(sc.category || "paper");
    card.innerHTML = `
      <div class="starter-meta">
        <span class="badge ${figClass}">${escapeHtml(sc.figure)}</span>
        <span class="badge badge--cyan">${sc.steps.length} steps</span>
        <span class="starter-category">Live Lean 4.37.1 · No API key</span>
      </div>
      <div class="sandbox-title">${escapeHtml(sc.title)}</div>
      <div class="sandbox-sub">${escapeHtml(sc.subtitle)}</div>
      <div class="sandbox-actions">
        <button type="button" class="primary-btn btn-sm" data-run-sandbox>Run in Lean 4</button>
        <button type="button" class="ghost-btn btn-sm" data-inspect-prompt="${escapeHtml(sc.id)}" title="Inspect exact LLM prompt and Lean 4.37.1 theorems">Inspect prompt</button>
        ${
          needsRecipient
            ? `<select class="select-input select-sm" data-recipient aria-label="Recipient model">
                 <option value="neon">Recipient: Neon</option>
                 <option value="astra">Recipient: Astra 6.3</option>
               </select>`
            : ""
        }
      </div>
    `;
    card.querySelector("[data-run-sandbox]")?.addEventListener("click", () => {
      if (state.streaming) return;
      const sel = card.querySelector("[data-recipient]");
      runSandboxScenario(sc, sel ? sel.value : state.model);
    });
    dom.sandboxGrid.appendChild(card);
  }
}

function renderStarters() {
  const starters = state.starters || [];
  if (starters.length === 0) {
    dom.startersGrid.innerHTML =
      '<div class="starter-skeleton">Ask any math or physics question above to compare Standard LLM vs. VBM + GigaLean.</div>';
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
  dom.comparisonBar.classList.remove("hidden");
  dom.splitWorkspace.classList.remove("hidden");
  dom.mobilePaneTabs.classList.remove("hidden");
}

function isNearBottom(el, threshold = 80) {
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold;
}

function renderAuthorChipHtml(author) {
  if (!author || (!author.handle && !author.display_name)) return "";
  const label = author.handle ? `@${author.handle}` : author.display_name;
  const av = author.avatar_url
    ? `<img class="turn-author-avatar" src="${escapeHtml(safeUrl(author.avatar_url))}" alt="">`
    : `<span class="turn-author-initials">${escapeHtml((author.handle || author.display_name || "?").slice(0, 2).toUpperCase())}</span>`;
  return `<div class="turn-author-chip">${av}<span class="mono">${escapeHtml(label)}</span></div>`;
}

function createTurnDOM(turn) {
  showWorkspace();
  const authorChip = renderAuthorChipHtml(turn.author);
  const promptBtnHtml = turn.sandboxId
    ? `<button type="button" class="turn-prompt-btn" data-inspect-prompt="${escapeHtml(turn.sandboxId)}" title="Inspect the exact LLM prompt &amp; Lean 4.37.1 theorems">Inspect prompt</button>`
    : "";

  // Left pane turn
  const leftTurnEl = document.createElement("article");
  leftTurnEl.className = "turn";
  leftTurnEl.dataset.turnId = turn.turnId;
  leftTurnEl.innerHTML = `
    <div class="user-bubble">${authorChip}<div class="user-bubble-row"><div class="user-bubble-text">${escapeHtml(turn.question)}</div>${promptBtnHtml}</div></div>
    <div class="assistant-block">
      <div class="turn-meta-bar">
        <span class="badge badge--neutral left-model-badge">${escapeHtml(turn.modelName)}</span>
        <span class="left-turn-timing">Streaming…</span>
      </div>
      <div class="prose left-prose">
        <span class="streaming-placeholder"><span class="spinner"></span>Generating answer…</span>
      </div>
      <div class="turn-error hidden left-error"></div>
      <div class="turn-actions hidden left-actions"></div>
    </div>
  `;
  dom.leftTurns.appendChild(leftTurnEl);

  // Right pane turn
  const rightTurnEl = document.createElement("article");
  rightTurnEl.className = "turn";
  rightTurnEl.dataset.turnId = turn.turnId;
  rightTurnEl.innerHTML = `
    <div class="user-bubble">${authorChip}<div class="user-bubble-row"><div class="user-bubble-text">${escapeHtml(turn.question)}</div>${promptBtnHtml}</div></div>
    <div class="assistant-block">
      <div class="turn-meta-bar">
        <span class="badge badge--emerald right-model-badge">${escapeHtml(turn.modelName)} · ${escapeHtml(turn.verifyMode)}</span>
        <span class="right-turn-timing">Starting pipeline…</span>
      </div>
      <details class="panel-collapsible right-steps-panel" open>
        <summary class="panel-summary">
          <span class="panel-summary-left">
            <span class="spinner right-steps-spinner"></span>
            <span class="right-steps-title">VBM pipeline running…</span>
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
      <div class="turn-actions hidden right-actions"></div>
      <div class="right-followup-slot"></div>
    </div>
  `;
  dom.rightTurns.appendChild(rightTurnEl);

  const refs = {
    leftTurnEl,
    leftModelBadge: leftTurnEl.querySelector(".left-model-badge"),
    leftTiming: leftTurnEl.querySelector(".left-turn-timing"),
    leftProse: leftTurnEl.querySelector(".left-prose"),
    leftError: leftTurnEl.querySelector(".left-error"),
    leftActions: leftTurnEl.querySelector(".left-actions"),
    rightTurnEl,
    rightModelBadge: rightTurnEl.querySelector(".right-model-badge"),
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
    rightActions: rightTurnEl.querySelector(".right-actions"),
    rightFollowupSlot: rightTurnEl.querySelector(".right-followup-slot"),
  };

  turnEls.set(turn.turnId, refs);
  scrollPaneToBottom(dom.leftTurns, true);
  scrollPaneToBottom(dom.rightTurns, true);
  return refs;
}

function scrollPaneToBottom(scrollEl, force = false) {
  if (!scrollEl) return;
  if (force || isNearBottom(scrollEl)) {
    scrollEl.scrollTop = scrollEl.scrollHeight;
  }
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

function finalizeRunningSteps(turn, fallbackStatus = "warn", fallbackDetail = "skipped") {
  const steps = turn?.right?.steps;
  if (!Array.isArray(steps) || !steps.length) return false;
  let changed = false;
  for (const s of steps) {
    if (s && s.status === "running") {
      s.status = fallbackStatus;
      if (!s.detail || s.step_id === "gigalean") {
        s.detail = fallbackDetail;
      }
      changed = true;
    }
  }
  return changed;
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

function scheduleStepsRender(turnId) {
  const key = `steps:${turnId}`;
  if (pendingUiFrames.has(key)) return;
  const rafId = requestAnimationFrame(() => {
    pendingUiFrames.delete(key);
    const turn = state.turns.find((t) => t.turnId === turnId);
    if (!turn) return;
    renderSteps(turn);
  });
  pendingUiFrames.set(key, rafId);
}

function scheduleClaimsRender(turnId) {
  const key = `claims:${turnId}`;
  if (pendingUiFrames.has(key)) return;
  const rafId = requestAnimationFrame(() => {
    pendingUiFrames.delete(key);
    const turn = state.turns.find((t) => t.turnId === turnId);
    if (!turn) return;
    renderClaims(turn);
    scrollPaneToBottom(dom.rightTurns);
  });
  pendingUiFrames.set(key, rafId);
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
  const isLarge = claims.length > 12;
  const isExpanded = expandedClaimLists.has(turn.turnId);

  if (isLarge && isExpanded) {
    const collapseBtn = document.createElement("button");
    collapseBtn.type = "button";
    collapseBtn.className = "claims-collapse-btn";
    collapseBtn.textContent = "Collapse middle blocks";
    collapseBtn.addEventListener("click", () => {
      expandedClaimLists.delete(turn.turnId);
      renderClaims(turn);
    });
    refs.rightClaims.appendChild(collapseBtn);
    for (const claim of claims) {
      refs.rightClaims.appendChild(buildClaimCard(turn, claim));
    }
    return;
  }

  if (isLarge && !isExpanded) {
    for (const claim of claims.slice(0, 4)) {
      refs.rightClaims.appendChild(buildClaimCard(turn, claim));
    }
    const hiddenCount = claims.length - 8;
    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = "claims-collapse-btn";
    expandBtn.textContent = `Show all ${claims.length} blocks (+${hiddenCount} hidden)`;
    expandBtn.addEventListener("click", () => {
      expandedClaimLists.add(turn.turnId);
      renderClaims(turn);
    });
    refs.rightClaims.appendChild(expandBtn);
    for (const claim of claims.slice(-4)) {
      refs.rightClaims.appendChild(buildClaimCard(turn, claim));
    }
    return;
  }

  for (const claim of claims) {
    const card = buildClaimCard(turn, claim);
    refs.rightClaims.appendChild(card);
  }
}

function buildClaimCard(turn, claim) {
  const trust = claim.trust_level || "UNVERIFIED";
  const isExpectedReject = Boolean(claim.expected_reject && trust === "UNVERIFIED");
  const meta = isExpectedReject
    ? { label: "Blocked by Kernel (Expected)", badgeClass: "badge--amber" }
    : trustMeta(trust);
  const cardKey = `${turn.turnId}:${claim.claim_id}`;
  const isExpanded = expandedClaims.has(cardKey);

  const card = document.createElement("div");
  card.className = `claim-card claim-card--${isExpectedReject ? "BLOCKED_EXPECTED" : trust}`;
  card.dataset.claimId = claim.claim_id || claim.const_name || "";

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
    !isExpectedReject &&
    (trust === "T5_GIGALEAN" || trust === "T3_STATIC" || trust === "UNVERIFIED") &&
    Boolean(
      (claim.lean_code && claim.lean_code.trim()) ||
        (claim.summary && claim.summary.trim()) ||
        (claim.title && claim.title.trim())
    );
  const canWithdraw =
    (trust === "T0_KERNEL" || trust === "T0_CACHED") &&
    Boolean(claim.const_name || claim.block_id);
  const canRestore =
    trust === "WITHDRAWN" &&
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
          <button type="button" class="badge ${meta.badgeClass} trust-clickable" data-trust-explainer="${escapeHtml(trust)}" title="Click to explain verification levels (T0–T5)">${escapeHtml(meta.label)}</button>
          <span class="claim-title">${escapeHtml(claim.title || "Claim")}</span>
          ${reusedBadges}
        </div>
        <div class="claim-sub-row">
          ${subParts.join(" · ")}
          ${claim.summary ? `<span>${renderInlineRichSafe(claim.summary)}</span>` : ""}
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
        ${
          canRestore
            ? '<button type="button" class="claim-btn claim-btn--restore" data-action="restore">Restore</button>'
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

  const restoreBtn = card.querySelector('[data-action="restore"]');
  restoreBtn?.addEventListener("click", () =>
    handleRestore(
      { const_name: claim.const_name || null, block_id: claim.block_id || null, include_dependents: true },
      restoreBtn
    )
  );

  return card;
}

const ICON_COPY = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;
const ICON_LINK = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`;
const ICON_CHECK = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;

async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to execCommand fallback
    }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  ta.remove();
  return ok;
}

function flashActionCopied(btn, originalIcon) {
  if (!btn) return;
  btn.classList.add("is-copied");
  btn.innerHTML = ICON_CHECK;
  if (btn._copyResetTimer) clearTimeout(btn._copyResetTimer);
  btn._copyResetTimer = setTimeout(() => {
    btn.classList.remove("is-copied");
    btn.innerHTML = originalIcon;
    btn._copyResetTimer = null;
  }, 1800);
}

function formatTurnResponseForCopy(turn, side) {
  if (side === "left") {
    return (turn.left?.text || "").trim();
  }
  const body = (turn.right?.text || "").trim();
  const leanClaims = (turn.right?.claims || []).filter(
    (c) => c && typeof c.lean_code === "string" && c.lean_code.trim()
  );
  if (!leanClaims.length || body.includes("```lean")) {
    return body;
  }
  const blocks = leanClaims.map((c) => {
    const label = [c.title, c.trust_level ? `[${c.trust_level}]` : "", c.const_name ? `\`${c.const_name}\`` : ""]
      .filter(Boolean)
      .join(" ");
    return `#### ${label}\n\`\`\`lean\n${c.lean_code.trim()}\n\`\`\``;
  });
  return [body, "### Verified Lean 4 Blocks", ...blocks].filter(Boolean).join("\n\n");
}

async function handleCopyResponse(turn, side, btn) {
  const text = formatTurnResponseForCopy(turn, side);
  if (!text) {
    showToast("Nothing to copy yet", "warn");
    return;
  }
  const ok = await copyTextToClipboard(text);
  if (ok) {
    flashActionCopied(btn, ICON_COPY);
    showToast("Response copied", "success");
  } else {
    showToast("Could not copy response", "error");
  }
}

async function handleCopyShareLink(turn, btn) {
  const idx = state.turns.indexOf(turn);
  const slice = idx >= 0 ? state.turns.slice(0, idx + 1) : [turn];
  const cacheKey = `${idx}:${state.dag?.scope_sha256 || ""}:${(turn.right?.text || "").length}:${(turn.right?.claims || []).length}`;
  let url = "";

  if (turn._shareId && turn._shareKey === cacheKey) {
    url = `${window.location.origin}/?share=${encodeURIComponent(turn._shareId)}`;
  } else {
    if (btn) btn.disabled = true;
    try {
      const cleanTurns = slice.map((t) => {
        const copy = { ...t };
        delete copy._shareId;
        delete copy._shareKey;
        return copy;
      });
      const res = await createShareSnapshot({
        title: (turn.question || "").slice(0, 200),
        sandbox_id: turn.sandboxId || "",
        turns: cleanTurns,
        dag: state.dag || null,
        totals: state.totals || null,
      });
      turn._shareId = res.share_id;
      turn._shareKey = cacheKey;
      url = `${window.location.origin}/?share=${encodeURIComponent(res.share_id)}`;
    } catch {
      if (turn.sandboxId) {
        const params = new URLSearchParams({
          sandbox: turn.sandboxId,
          model: turn.model || state.model,
          race: dom.sandboxRaceToggle?.checked ? "1" : "0",
        });
        url = `${window.location.origin}/?${params.toString()}`;
      } else {
        const params = new URLSearchParams({
          q: turn.question || "",
          mode: turn.verifyMode || state.verifyMode,
          model: turn.model || state.model,
        });
        url = `${window.location.origin}/?${params.toString()}`;
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  const ok = await copyTextToClipboard(url);
  if (ok) {
    flashActionCopied(btn, ICON_LINK);
    showToast(url.includes("?share=") ? "Shareable link copied" : "Runnable link copied", "success");
  } else {
    showToast("Could not copy link", "error");
  }
}

function renderTurnActions(turn, side) {
  const refs = turnEls.get(turn.turnId);
  if (!refs) return;
  const container = side === "left" ? refs.leftActions : refs.rightActions;
  if (!container) return;

  if (side === "left") {
    if (!turn.left?.text?.trim()) {
      container.classList.add("hidden");
      container.innerHTML = "";
      return;
    }
    container.innerHTML = "";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "turn-action-btn";
    copyBtn.dataset.action = "copy-response";
    copyBtn.title = "Copy response";
    copyBtn.setAttribute("aria-label", "Copy response");
    copyBtn.innerHTML = ICON_COPY;
    copyBtn.addEventListener("click", () => handleCopyResponse(turn, "left", copyBtn));
    container.appendChild(copyBtn);
    container.classList.remove("hidden");
    return;
  }

  const hasContent = Boolean(
    turn.right?.text?.trim() || (turn.right?.claims && turn.right.claims.length > 0) || turn.right?.done
  );
  if (!hasContent) {
    container.classList.add("hidden");
    container.innerHTML = "";
    return;
  }
  container.innerHTML = "";

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "turn-action-btn";
  copyBtn.dataset.action = "copy-response";
  copyBtn.title = "Copy VBM response";
  copyBtn.setAttribute("aria-label", "Copy response");
  copyBtn.innerHTML = ICON_COPY;
  copyBtn.addEventListener("click", () => handleCopyResponse(turn, "right", copyBtn));
  container.appendChild(copyBtn);

  const linkBtn = document.createElement("button");
  linkBtn.type = "button";
  linkBtn.className = "turn-action-btn";
  linkBtn.dataset.action = "copy-link";
  linkBtn.title = "Copy shareable link";
  linkBtn.setAttribute("aria-label", "Copy link");
  linkBtn.innerHTML = ICON_LINK;
  linkBtn.addEventListener("click", () => handleCopyShareLink(turn, linkBtn));
  container.appendChild(linkBtn);

  container.classList.remove("hidden");
}

function renderFollowUpChip(turn) {
  const refs = turnEls.get(turn.turnId);
  if (!refs) return;
  refs.rightFollowupSlot.innerHTML = "";

  if (turn.sandboxId) {
    const row = document.createElement("div");
    row.className = "action-chip-row";
    let probeSlot = null;
    if (turn.defaultWithdrawConst) {
      const target = turn.defaultWithdrawConst;
      const claimWithdrawn = (turn.right.claims || []).some(
        (c) => c.const_name === target && c.trust_level === "WITHDRAWN"
      );
      const dagNode = (state.dag?.nodes || []).find((n) => n.const_name === target);
      const isWithdrawn = claimWithdrawn || (dagNode && dagNode.status !== "active");

      if (isWithdrawn) {
        const restoreChip = document.createElement("button");
        restoreChip.type = "button";
        restoreChip.className = "followup-chip";
        restoreChip.innerHTML = `<span class="followup-tag">Undo withdraw</span><span>Restore <code>${escapeHtml(target)}</code></span>`;
        restoreChip.addEventListener("click", () =>
          handleRestore({ const_name: target, include_dependents: true }, restoreChip)
        );
        row.appendChild(restoreChip);

        const probeBtn = document.createElement("button");
        probeBtn.type = "button";
        probeBtn.className = "followup-chip followup-chip--cyan";
        probeBtn.innerHTML = `<span class="followup-tag">Verify enforcement</span><span>Test Kernel Rejection on <code>${escapeHtml(target)}</code></span>`;
        probeSlot = document.createElement("div");
        probeSlot.className = "dag-probe-slot hidden";
        probeBtn.addEventListener("click", () => handleProbeRetired(target, probeBtn, probeSlot));
        row.appendChild(probeBtn);
      } else {
        const wdBtn = document.createElement("button");
        wdBtn.type = "button";
        wdBtn.className = "followup-chip followup-chip--danger";
        wdBtn.innerHTML = `<span class="followup-tag">Live cascade test</span><span>Withdraw <code>${escapeHtml(target)}</code></span>`;
        wdBtn.addEventListener("click", () => handleWithdraw({ const_name: target }, wdBtn));
        row.appendChild(wdBtn);
      }
    }
    const dagBtn = document.createElement("button");
    dagBtn.type = "button";
    dagBtn.className = "followup-chip";
    dagBtn.innerHTML = `<span class="followup-tag">Library DAG</span><span>Inspect cross-model edges &amp; receipts</span>`;
    dagBtn.addEventListener("click", () => openDagDrawer());
    row.appendChild(dagBtn);
    refs.rightFollowupSlot.appendChild(row);
    if (probeSlot) {
      refs.rightFollowupSlot.appendChild(probeSlot);
    }
    return;
  }

  if (!turn.followUp) return;

  const row = document.createElement("div");
  row.className = "action-chip-row";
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
  row.appendChild(chip);

  const otherModel = turn.model === "neon" ? "fable" : turn.model === "fable" ? "astra" : "neon";
  const crossBtn = document.createElement("button");
  crossBtn.type = "button";
  crossBtn.className = "followup-chip followup-chip--cyan";
  crossBtn.innerHTML = `<span class="followup-tag">Cross-model reuse</span><span>Switch to ${escapeHtml(MODEL_LABELS[otherModel])} &amp; run follow-up</span>`;
  crossBtn.addEventListener("click", () => {
    if (state.streaming) return;
    setModel(otherModel);
    sendMessage(turn.followUp, "");
  });
  row.appendChild(crossBtn);

  refs.rightFollowupSlot.appendChild(row);
}

/* ---------- On-Demand Verification & Cascade Withdrawal ---------- */

function collabRequestCtx() {
  return {
    ...workspaceAuthCtx(),
    peerId: getPeerId(),
  };
}

function isTeamViewerReadOnly() {
  return Boolean(state.activeTeamId && state.activeTeamRole === "viewer");
}

function currentAuthorObj() {
  const p = state.gigaleanSession?.token ? state.gigaleanSession?.profile : null;
  if (!p?.handle) return null;
  return {
    handle: p.handle,
    display_name: p.display_name || p.handle,
    avatar_url: p.avatar_url || "",
  };
}

function ensureActiveChatId() {
  if (!state.activeChatId) {
    state.activeChatId = generateChatId();
    syncCollabRoom();
  }
  return state.activeChatId;
}

function activeProjectInstructions() {
  const proj = getActiveProject();
  if (!proj) return "";
  if (dom.projectNotesTextarea && !dom.projectNotesPanel?.classList.contains("hidden")) {
    return (dom.projectNotesTextarea.value || "").trim();
  }
  return (proj.instructions || "").trim();
}

async function handleVerifyClaim(turn, claim, buttonEl) {
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Verifying…";
  }

  try {
    const res = await verifyClaim(
      {
        session_id: getActiveDagSessionId(),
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
      state.apiKeys,
      collabRequestCtx()
    );

    upsertClaim(turn, res.claim);
    renderClaims(turn);

    if (res.dag) {
      applyDagUpdate(res.dag);
    }
    saveSessionTurns(state.sessionId, state.turns, state.totals);
    scheduleChatPersist();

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
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Withdrawing…";
  }

  const targetSession = getActiveDagSessionId();
  const isChatSession = targetSession === state.sessionId;
  try {
    const res = await withdrawBlock(targetSession, payload, collabRequestCtx());
    const retiredIds = new Set(res.retired_block_ids || []);
    const retiredNames = new Set(res.retired_const_names || []);
    if (res.root_const_name) retiredNames.add(res.root_const_name);

    // Mark root and every cascaded dependent claim card across all turns as WITHDRAWN
    if (isChatSession) {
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
        if (touched || (turn.defaultWithdrawConst && retiredNames.has(turn.defaultWithdrawConst))) {
          renderFollowUpChip(turn);
        }
      }
      saveSessionTurns(state.sessionId, state.turns, state.totals);
      scheduleChatPersist();
    }

    if (res.dag) {
      applyDagUpdate(res.dag);
    }

    const count = Math.max(retiredIds.size, retiredNames.size, 1);
    const ms = formatMs(res.elapsed_ms);
    const undoPayload =
      res.retired_block_ids && res.retired_block_ids.length
        ? { block_ids: res.retired_block_ids, const_name: res.root_const_name || null, include_dependents: true }
        : { const_name: res.root_const_name || payload.const_name || null, block_id: payload.block_id || null, include_dependents: true };
    showToast(
      `Withdrew ${count} block${count === 1 ? "" : "s"} (cascade complete) in ${ms || "0 ms"}`,
      "warn",
      {
        label: "Undo",
        durationMs: 10000,
        onClick: (undoBtn) => handleRestore(undoPayload, undoBtn, targetSession),
      }
    );
  } catch (err) {
    showToast(`Withdraw failed: ${err.message}`, "error");
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = "Withdraw";
    }
  }
}

async function handleRestore(payload, buttonEl, sessionOverride = null) {
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  const prevText = buttonEl ? buttonEl.textContent : "";
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Restoring…";
  }

  const targetSession = sessionOverride || getActiveDagSessionId();
  const isChatSession = targetSession === state.sessionId;
  try {
    const res = await restoreBlock(targetSession, payload, collabRequestCtx());
    const restoredIds = new Set(res.restored_block_ids || []);
    const restoredNames = new Set(res.restored_const_names || []);
    if (res.root_const_name) restoredNames.add(res.root_const_name);

    if (isChatSession) {
      for (const turn of state.turns) {
        let touched = false;
        for (const c of turn.right.claims) {
          if (
            c.trust_level === "WITHDRAWN" &&
            ((c.block_id && restoredIds.has(c.block_id)) ||
              (c.const_name && restoredNames.has(c.const_name)))
          ) {
            c.trust_level = c.cache_source && c.cache_source !== "none" ? "T0_CACHED" : "T0_KERNEL";
            touched = true;
          }
        }
        if (touched) {
          renderClaims(turn);
        }
        if (touched || (turn.defaultWithdrawConst && restoredNames.has(turn.defaultWithdrawConst))) {
          renderFollowUpChip(turn);
        }
      }
      saveSessionTurns(state.sessionId, state.turns, state.totals);
      scheduleChatPersist();
    }

    if (res.dag) {
      applyDagUpdate(res.dag);
    }

    const count = Math.max(restoredIds.size, restoredNames.size, 1);
    const ms = formatMs(res.elapsed_ms);
    showToast(
      `Restored ${count} block${count === 1 ? "" : "s"} (receipts verified) in ${ms || "0 ms"}`,
      "success"
    );
  } catch (err) {
    showToast(`Restore failed: ${err.message}`, "error");
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = prevText || "Restore";
    }
  }
}

async function handleProbeRetired(constName, buttonEl, slotEl) {
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = "Probing Lean 4…";
  }
  slotEl.classList.remove("hidden");
  slotEl.innerHTML = '<span class="streaming-placeholder"><span class="spinner"></span>Asking Lean 4.37.1 kernel to cite withdrawn constant…</span>';
  try {
    const res = await probeRetiredBlock(getActiveDagSessionId(), constName);
    slotEl.innerHTML = `
      <div class="probe-result ${res.blocked ? "probe-result--blocked" : "probe-result--warn"}">
        <strong>${res.blocked ? "Kernel blocked citation" : "Unexpectedly accepted"}</strong>
        <span class="mono"> · stage=${escapeHtml(res.stage)} · ${escapeHtml(formatMs(res.elapsed_ms))}</span>
        <div class="mono probe-diag">${escapeHtml(res.diagnostic || "")}</div>
      </div>
    `;
    showToast(
      res.blocked
        ? `Lean 4.37.1 rejected retired block ${constName}`
        : `Warning: probe was not blocked`,
      res.blocked ? "success" : "warn"
    );
  } catch (err) {
    slotEl.innerHTML = `<div class="turn-error">${escapeHtml(err.message)}</div>`;
  } finally {
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = "Test Kernel Rejection";
    }
  }
}

async function handleWhatIf(constName, newCode, btnEl, resultEl) {
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  const trimmed = (newCode || "").trim();
  if (!trimmed) return;
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Running Surgery…";
  }
  resultEl.classList.remove("hidden");
  resultEl.innerHTML = '<span class="streaming-placeholder"><span class="spinner"></span>Withdrawing premise and re-verifying downstream cone in Lean 4.37.1…</span>';

  try {
    const res = await runWhatIfSurgery(
      getActiveDagSessionId(),
      {
        const_name: constName,
        new_lean_code: trimmed,
      },
      collabRequestCtx()
    );
    if (res.dag) {
      applyDagUpdate(res.dag);
    }
    const revCount = (res.results || []).filter((r) => r.status === "reverified").length;
    const brkCount = (res.results || []).filter((r) => r.status === "broken").length;
    const skipCount = (res.results || []).filter((r) => r.status === "skipped").length;
    const rowsHtml = (res.results || [])
      .map((r) => {
        const cls = r.status === "reverified" ? "whatif-row--reverified" : "whatif-row--broken";
        const detail = r.status === "reverified"
          ? `→ <code>${escapeHtml(r.new_const_name)}</code> (${escapeHtml(formatMs(r.kernel_ms ?? 0))})`
          : `[${escapeHtml(r.stage || r.status)}] ${escapeHtml((r.diagnostic || "").slice(0, 180))}`;
        return `<div class="whatif-row ${cls}"><code>${escapeHtml(r.old_const_name)}</code> · <strong>${escapeHtml(r.status)}</strong> · ${detail}</div>`;
      })
      .join("");
    resultEl.innerHTML = `
      <div class="whatif-summary">
        <strong>${res.root_ok ? "Root edited &amp; verified" : `Root rejected (${escapeHtml(res.root_stage)})`}</strong>
        · ${escapeHtml(formatMs(res.elapsed_ms))} · retired ${res.retired_count} · reverified ${revCount} · broken ${brkCount}${skipCount ? ` · skipped ${skipCount}` : ""} · unaffected ${res.surviving_unchanged_count}
      </div>
      ${res.root_diagnostic ? `<div class="claim-diagnostic">${escapeHtml(res.root_diagnostic)}</div>` : ""}
      ${rowsHtml}
    `;
    showToast(
      res.root_ok
        ? `What-If complete in ${formatMs(res.elapsed_ms)}: ${revCount} reverified, ${brkCount} broken, ${res.surviving_unchanged_count} unaffected`
        : `Edited premise rejected at ${res.root_stage} in ${formatMs(res.elapsed_ms)}`,
      res.root_ok && brkCount === 0 ? "success" : "warn"
    );
  } catch (err) {
    resultEl.innerHTML = `<div class="turn-error">${escapeHtml(err.message)}</div>`;
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "Run What-If Surgery (Lean 4)";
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
    notifyViewState({ active_view: "dag", selected_dag_node_id: nodeId || "" });
  });
  renderDagInspector(
    dom.dagInspector,
    dag,
    state.selectedDagNodeId,
    handleWithdraw,
    handleProbeRetired,
    handleWhatIf,
    handleRestore
  );

  const scopePrefix = dag?.scope_sha256 ? dag.scope_sha256.slice(0, 12) : "—";
  dom.dagScopeHash.textContent = `scope: ${scopePrefix}`;
  dom.dagFooterCounts.textContent = `${dag?.active_count || 0} active · ${dag?.withdrawn_count || 0} withdrawn · ${dag?.cache_hits || 0} cache · ${dag?.receipt_verified_count || 0} receipts`;
}

async function refreshDag() {
  try {
    const dag = await fetchDag(getActiveDagSessionId());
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

const remoteTurnHandlers = new Map();

function makeStreamEventHandler(turn, turnElsMap, { isRemote = false } = {}) {
  const rekeyTurn = (serverTurnId) => {
    if (!serverTurnId || serverTurnId === turn.turnId) return;
    const refs = turnElsMap.get(turn.turnId);
    if (refs) {
      turnElsMap.delete(turn.turnId);
      turnElsMap.set(serverTurnId, refs);
      refs.leftTurnEl.dataset.turnId = serverTurnId;
      refs.rightTurnEl.dataset.turnId = serverTurnId;
    }
    turn.turnId = serverTurnId;
  };

  return (eventName, data) => {
    if (data && typeof data === "object" && data.turn_id && eventName === "turn.start") {
      rekeyTurn(data.turn_id);
    }

    const refs = turnElsMap.get(turn.turnId);
    if (!refs) return;

    switch (eventName) {
      case "turn.start": {
        if (data.author && !turn.author) {
          turn.author = data.author;
        }
        if (data.model_name) {
          turn.modelName = data.model_name;
          turn.left.modelName = data.model_name;
          turn.right.modelName = data.model_name;
          if (refs.leftModelBadge) refs.leftModelBadge.textContent = data.model_name;
          if (refs.rightModelBadge) {
            refs.rightModelBadge.textContent = `${data.model_name} · ${data.verify_mode || turn.verifyMode}`;
          }
        }
        if (data.sandbox_id) turn.sandboxId = data.sandbox_id;
        if (data.default_withdraw_const) turn.defaultWithdrawConst = data.default_withdraw_const;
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
        if (data.model_name) {
          turn.left.modelName = data.model_name;
          if (refs.leftModelBadge) refs.leftModelBadge.textContent = data.model_name;
        }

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
        renderTurnActions(turn, "left");
        updatePaneHeaders();
        saveSessionTurns(state.sessionId, state.turns, state.totals);
        if (!isRemote) scheduleChatPersist();
        scrollPaneToBottom(dom.leftTurns);
        break;
      }

      case "right.step": {
        upsertStep(turn, data);
        scheduleStepsRender(turn.turnId);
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
          scheduleClaimsRender(turn.turnId);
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
        if (data.sandbox_id) turn.sandboxId = data.sandbox_id;
        if (data.default_withdraw_const) turn.defaultWithdrawConst = data.default_withdraw_const;
        if (data.model_name) {
          turn.right.modelName = data.model_name;
          if (refs.rightModelBadge) {
            refs.rightModelBadge.textContent = `${data.model_name} · ${turn.verifyMode || "verify"}`;
          }
        }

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

        renderTurnActions(turn, "right");
        renderFollowUpChip(turn);
        updatePaneHeaders();
        saveSessionTurns(state.sessionId, state.turns, state.totals);
        if (!isRemote) scheduleChatPersist();
        scrollPaneToBottom(dom.rightTurns);
        break;
      }

      case "dag.update": {
        applyDagUpdate(data);
        break;
      }

      case "turn.done": {
        if (finalizeRunningSteps(turn, "warn", "skipped (timed out)")) {
          renderSteps(turn);
        }
        saveSessionTurns(state.sessionId, state.turns, state.totals);
        if (!isRemote) scheduleChatPersist();
        break;
      }

      case "error": {
        const msg = data?.message || "Unexpected stream error";
        if (finalizeRunningSteps(turn, "error", "interrupted")) {
          renderSteps(turn);
        }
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
}

function handleRemoteStreamEvent(msg) {
  if (!msg || !msg.event) return;
  const ev = msg.event;
  const data = msg.data && typeof msg.data === "object" ? msg.data : {};
  const turnId = data.turn_id || msg.turn_id || "";
  if (!turnId && ev !== "dag.update") return;
  if (ev === "dag.update") {
    applyDagUpdate(data);
    return;
  }

  let turn = state.turns.find((t) => t.turnId === turnId);
  let handler = remoteTurnHandlers.get(turnId);
  if (!turn) {
    turn = createTurn({
      turnId,
      question: data.question || msg.question || "Teammate query",
      model: data.model || state.model,
      verifyMode: data.verify_mode || "verify",
      sandboxId: data.sandbox_id || "",
      defaultWithdrawConst: data.default_withdraw_const || "",
      author: data.author || msg.author || null,
    });
    state.turns.push(turn);
    createTurnDOM(turn);
  }
  if (!handler) {
    handler = makeStreamEventHandler(turn, turnEls, { isRemote: true });
    remoteTurnHandlers.set(turnId, handler);
  }
  handler(ev, data);
  if (ev === "turn.done") {
    remoteTurnHandlers.delete(turnId);
  }
}

function handleRemoteDagSync(msg) {
  if (!msg || !msg.dag) return;
  applyDagUpdate(msg.dag);
  const actorLabel = msg.actor?.handle ? `@${msg.actor.handle}` : msg.actor?.display_name || "A teammate";

  if (msg.action === "verify_claim" && msg.claim) {
    let touched = false;
    for (const turn of state.turns) {
      const idx = (turn.right?.claims || []).findIndex(
        (c) =>
          (msg.claim.claim_id && c.claim_id === msg.claim.claim_id) ||
          (msg.claim.const_name && c.const_name === msg.claim.const_name)
      );
      if (idx >= 0) {
        turn.right.claims[idx] = { ...turn.right.claims[idx], ...msg.claim };
        renderClaims(turn);
        touched = true;
      }
    }
    if (touched) saveSessionTurns(state.sessionId, state.turns, state.totals);
    if (msg.claim.const_name) {
      showToast(`${actorLabel} verified ${msg.claim.const_name}`, "success");
    }
  } else if (msg.action === "withdraw") {
    const retiredIds = new Set(msg.retired_block_ids || []);
    const retiredNames = new Set(msg.retired_const_names || []);
    if (msg.root_const_name) retiredNames.add(msg.root_const_name);
    for (const turn of state.turns) {
      let touched = false;
      for (const c of turn.right?.claims || []) {
        if (
          (c.block_id && retiredIds.has(c.block_id)) ||
          (c.const_name && retiredNames.has(c.const_name))
        ) {
          c.trust_level = "WITHDRAWN";
          touched = true;
        }
      }
      if (touched) renderClaims(turn);
      if (touched || (turn.defaultWithdrawConst && retiredNames.has(turn.defaultWithdrawConst))) {
        renderFollowUpChip(turn);
      }
    }
    saveSessionTurns(state.sessionId, state.turns, state.totals);
    showToast(`${actorLabel} withdrew ${msg.root_const_name || "a block"}`, "warn");
  } else if (msg.action === "restore") {
    const restoredIds = new Set(msg.restored_block_ids || []);
    const restoredNames = new Set(msg.restored_const_names || []);
    if (msg.root_const_name) restoredNames.add(msg.root_const_name);
    for (const turn of state.turns) {
      let touched = false;
      for (const c of turn.right?.claims || []) {
        if (
          c.trust_level === "WITHDRAWN" &&
          ((c.block_id && restoredIds.has(c.block_id)) ||
            (c.const_name && restoredNames.has(c.const_name)))
        ) {
          c.trust_level = c.cache_source && c.cache_source !== "none" ? "T0_CACHED" : "T0_KERNEL";
          touched = true;
        }
      }
      if (touched) renderClaims(turn);
      if (touched || (turn.defaultWithdrawConst && restoredNames.has(turn.defaultWithdrawConst))) {
        renderFollowUpChip(turn);
      }
    }
    saveSessionTurns(state.sessionId, state.turns, state.totals);
    showToast(`${actorLabel} restored ${msg.root_const_name || "a block"}`, "success");
  } else if (msg.action === "what_if") {
    showToast(`${actorLabel} ran What-If surgery on ${msg.const_name || "a block"}`, "warn");
  }
}

async function runSandboxScenario(scenario, recipientModel = "neon") {
  if (!scenario || state.streaming) return;
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  const chatId = ensureActiveChatId();
  clearLocalTyping();
  const tempTurnId = `sb_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`;
  const turn = createTurn({
    turnId: tempTurnId,
    question: `[${scenario.figure}] ${scenario.title}`,
    model: recipientModel,
    verifyMode: "verify",
    sandboxId: scenario.id,
    defaultWithdrawConst: scenario.default_withdraw_const || "",
    author: currentAuthorObj(),
  });
  state.turns.push(turn);
  createTurnDOM(turn);
  setStreamingUI(true);
  const controller = new AbortController();
  state.abortController = controller;
  const handleEvent = makeStreamEventHandler(turn, turnEls);

  try {
    const useBridgeRace = Boolean(dom.sandboxRaceToggle?.checked) && shouldUseLocalBridge(recipientModel);
    if (useBridgeRace) {
      let verifiedDone = null;
      const leftPromise = streamSandboxLeftViaBridge({
        bridge: state.localBridge,
        model: recipientModel,
        scenario,
        modelOverride: getActiveModelOverride(recipientModel),
        turnId: tempTurnId,
        signal: controller.signal,
        onEvent: handleEvent,
      });
      const rightPromise = (async () => {
        await streamSandboxRun(
          {
            session_id: state.sessionId,
            scenario_id: scenario.id,
            recipient_model: recipientModel,
            use_global_cache: false,
            race_llm: false,
            skip_left: true,
            skip_right_prose: true,
            model_override: getActiveModelOverride(recipientModel),
            chat_id: chatId,
            project_id: state.activeProjectId || null,
            team_id: state.activeTeamId || null,
          },
          state.apiKeys,
          (ev, data) => {
            if (ev === "turn.done") return;
            if (ev === "right.done") {
              verifiedDone = data;
              return;
            }
            handleEvent(ev, data);
          },
          controller.signal,
          collabRequestCtx()
        );
        if (verifiedDone && !verifiedDone.error) {
          await streamSandboxRightViaBridge({
            bridge: state.localBridge,
            model: recipientModel,
            scenario,
            verifiedDone,
            modelOverride: getActiveModelOverride(recipientModel),
            turnId: turn.turnId,
            signal: controller.signal,
            onEvent: handleEvent,
          });
        } else if (verifiedDone) {
          handleEvent("right.done", verifiedDone);
        }
      })();
      await Promise.all([leftPromise, rightPromise]);
      handleEvent("turn.done", { turn_id: turn.turnId });
    } else {
      await streamSandboxRun(
        {
          session_id: state.sessionId,
          scenario_id: scenario.id,
          recipient_model: recipientModel,
          use_global_cache: false,
          race_llm: Boolean(dom.sandboxRaceToggle?.checked),
          model_override: getActiveModelOverride(recipientModel),
          chat_id: chatId,
          project_id: state.activeProjectId || null,
          team_id: state.activeTeamId || null,
        },
        state.apiKeys,
        handleEvent,
        controller.signal,
        collabRequestCtx()
      );
    }
  } catch (err) {
    const refs = turnEls.get(turn.turnId);
    if (err.name === "AbortError") {
      if (finalizeRunningSteps(turn, "warn", "stopped")) {
        renderSteps(turn);
      }
      showToast("Sandbox run stopped", "warn");
    } else {
      const msg = err.message || "Sandbox failed";
      if (finalizeRunningSteps(turn, "error", "interrupted")) {
        renderSteps(turn);
      }
      if (refs) {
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

async function sendMessage(rawMessage, followUp = "") {
  const message = rawMessage.trim();
  if (!message || state.streaming) return;
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }

  const chatId = ensureActiveChatId();
  clearLocalTyping();
  const historyLeft = buildHistory("left");
  const historyRight = buildHistory("right");

  const tempTurnId = `turn_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`;
  const turn = createTurn({
    turnId: tempTurnId,
    question: message,
    model: state.model,
    verifyMode: state.verifyMode,
    followUp,
    author: currentAuthorObj(),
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
    chat_id: chatId,
    project_id: state.activeProjectId || null,
    team_id: state.activeTeamId || null,
    instructions: activeProjectInstructions(),
  };

  const handleEvent = makeStreamEventHandler(turn, turnEls);

  try {
    if (shouldUseLocalBridge(state.model)) {
      await runLocalBridgeChatTurn({
        bridge: state.localBridge,
        sessionId: state.sessionId,
        message,
        model: state.model,
        verifyMode: state.verifyMode,
        verifiedOnly: state.verifiedOnly,
        useGlobalCache: state.useGlobalCache,
        modelOverride: getActiveModelOverride(),
        historyLeft,
        historyRight,
        activeBlocks: state.dag?.nodes || [],
        mathlibLoaded: Boolean(state.health?.mathlib_loaded),
        signal: controller.signal,
        onEvent: handleEvent,
      });
    } else {
      await streamChat(payload, state.apiKeys, handleEvent, controller.signal, collabRequestCtx());
    }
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
  if (isTeamViewerReadOnly()) {
    showToast("Viewers have read-only access in this team", "warn");
    return;
  }
  const leanCode = dom.directCode.value.trim();
  if (!leanCode) return;

  dom.directVerifySubmit.disabled = true;
  dom.directVerifyStatus.textContent = "Running Lean 4 kernel…";

  try {
    const res = await verifyClaim(
      {
        session_id: getActiveDagSessionId(),
        title: dom.directTitle.value.trim() || "Custom theorem",
        const_name: dom.directConst.value.trim(),
        lean_code: leanCode,
        model: state.model,
        model_override: getActiveModelOverride(),
        allow_repair: false,
        use_global_cache: state.useGlobalCache,
      },
      state.apiKeys,
      collabRequestCtx()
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

async function loadChatDetail(detail) {
  if (!detail) return;
  if (state.abortController) {
    state.abortController.abort();
    state.abortController = null;
  }
  state.activeChatId = detail.chat_id || "";
  state.activeProjectId = detail.project_id || null;
  if (detail.session_id) {
    adoptSessionId(detail.session_id);
  }
  if (detail.model) setModel(detail.model);
  if (detail.verify_mode) setVerifyMode(detail.verify_mode);

  expandedClaims.clear();
  expandedClaimLists.clear();
  dom.emptyState.classList.add("hidden");
  dom.comparisonBar.classList.remove("hidden");
  dom.splitWorkspace.classList.remove("hidden");
  dom.mobilePaneTabs.classList.remove("hidden");
  renderRestoredTurns(Array.isArray(detail.turns) ? detail.turns : [], detail.totals || null);
  if (detail.dag) {
    applyDagUpdate(detail.dag);
  } else if (detail.session_id) {
    try {
      applyDagUpdate(await fetchDag(detail.session_id));
    } catch {
      renderDagView();
    }
  }
  renderProjectBanner();
  syncCollabRoom();
}

async function handleNewChat(targetProjectId = undefined, { skipFlush = false } = {}) {
  if (state.abortController) {
    state.abortController.abort();
  }
  const hadTurns = state.turns.length > 0;
  const oldSessionId = state.sessionId;
  if (!skipFlush && hadTurns) {
    await flushChatPersist();
  }
  const nextProjectId =
    targetProjectId === undefined ? state.activeProjectId : targetProjectId;
  state.activeProjectId = nextProjectId || null;
  state.activeChatId = "";
  state.turns = [];
  state.totals = {
    leftMs: 0,
    leftOutTokens: 0,
    rightMs: 0,
    cacheHits: 0,
    verifiedCount: 0,
    reusedCount: 0,
  };

  const proj = nextProjectId
    ? (state.projects || []).find((p) => p.project_id === nextProjectId) || null
    : null;
  if (proj) {
    if (proj.default_model) setModel(proj.default_model);
    if (proj.default_verify_mode) setVerifyMode(proj.default_verify_mode);
  }

  const sharedProjSession = Boolean(proj?.shared_vbm && proj.vbm_session_id);
  if (sharedProjSession) {
    adoptSessionId(proj.vbm_session_id);
    try {
      applyDagUpdate(await fetchDag(proj.vbm_session_id));
    } catch {
      // Keep empty DAG if not yet initialized
    }
  } else {
    rotateSessionId();
  }

  turnEls.clear();
  expandedClaims.clear();
  expandedClaimLists.clear();
  dom.leftTurns.innerHTML = "";
  dom.rightTurns.innerHTML = "";
  dom.comparisonBar.classList.add("hidden");
  dom.splitWorkspace.classList.add("hidden");
  dom.mobilePaneTabs.classList.add("hidden");
  dom.emptyState.classList.remove("hidden");
  updatePaneHeaders();
  renderProjectBanner();
  renderDagView();
  syncCollabRoom();
  if (window.location.search) {
    window.history.replaceState(null, "", window.location.pathname);
  }
  dom.queryInput.focus();

  // Only delete prior ephemeral session if it had zero persisted turns and isn't a shared project store.
  if (!hadTurns && oldSessionId !== state.sessionId && !oldSessionId.startsWith("proj_")) {
    deleteSession(oldSessionId).catch(() => {
      // Best-effort cleanup
    });
  }
}

/* ---------- Event Listeners & Bootstrap ---------- */

function bindEvents() {
  dom.themeToggleBtn.addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  dom.corpusPill.addEventListener("click", () => openExplorerDrawer());
  dom.explorerToggleBtn.addEventListener("click", () => openExplorerDrawer());
  dom.bridgeToggleBtn?.addEventListener("click", () => openBridgeModal());
  dom.emptyBridgeBtn?.addEventListener("click", () => openBridgeModal());
  dom.footerBridgeLink?.addEventListener("click", (ev) => {
    ev.preventDefault();
    openBridgeModal();
  });
  dom.workspaceBridgeLink?.addEventListener("click", (ev) => {
    ev.preventDefault();
    openBridgeModal();
  });
  dom.bridgeModalCloseBtn?.addEventListener("click", () => {
    dom.bridgeModal?.classList.add("hidden");
    if ([dom.autopilotDrawer, dom.paperDrawer, dom.dagDrawer, dom.explorerDrawer, dom.settingsModal, dom.trustModal, dom.publishModal, dom.exportModal].every((e) => !e || e.classList.contains("hidden"))) {
      dom.backdrop.classList.add("hidden");
    }
  });
  dom.bridgeModalCopyCmdBtn?.addEventListener("click", async () => {
    try {
      if (!state.localBridge.connected && !bridgePairing.pairCode) {
        await ensureBridgePairing({ forceNew: false });
      }
      await navigator.clipboard.writeText(bridgeCommandText());
      showToast("Copied 1-command bridge installer — paste in Terminal to auto-pair", "success");
    } catch {
      showToast("Copy failed — select the command text manually", "warn");
    }
  });
  dom.bridgeModalRefreshCodeBtn?.addEventListener("click", async () => {
    if (state.localBridge.connected) {
      await disconnectLocalBridge();
    } else {
      await ensureBridgePairing({ forceNew: true });
      showToast("Generated a fresh pairing code", "info");
    }
  });
  dom.bridgeModalDisconnectBtn?.addEventListener("click", () => {
    disconnectLocalBridge();
  });
  dom.bridgeModalCopyLocalBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(bridgeLocalComputeText());
      showToast("Copied local compute setup commands", "success");
    } catch {
      showToast("Copy failed — select the command text manually", "warn");
    }
  });
  dom.bridgeModalTestBtn?.addEventListener("click", () => {
    testBridgeConnection({ silent: false, source: "modal" });
  });
  dom.bridgeModalEnabled?.addEventListener("change", () => {
    const enabled = Boolean(dom.bridgeModalEnabled.checked);
    state.localBridge = { ...state.localBridge, enabled };
    if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = enabled;
    saveLocalBridge(state.localBridge);
    updateModelDots();
  });

  dom.autopilotToggleBtn?.addEventListener("click", () => openAutopilotDrawer());
  dom.emptyAutopilotBtn?.addEventListener("click", () => openAutopilotDrawer());
  dom.autopilotCloseBtn?.addEventListener("click", closeAllOverlays);
  dom.dagReturnChatBtn?.addEventListener("click", () => openDagDrawer("", ""));
  dom.paperToggleBtn.addEventListener("click", () => openPaperDrawer());
  dom.emptyPaperBtn.addEventListener("click", () => openPaperDrawer("overview"));
  dom.paperCloseBtn.addEventListener("click", closeAllOverlays);
  dom.apiToggleBtn?.addEventListener("click", () => openApiDrawer("mcp"));
  dom.emptyApiBtn?.addEventListener("click", () => openApiDrawer("mcp"));
  dom.footerApiLink?.addEventListener("click", (ev) => {
    ev.preventDefault();
    openApiDrawer("mcp");
  });
  dom.footerWolframLink?.addEventListener("click", (ev) => {
    ev.preventDefault();
    openApiDrawer("wolfram");
  });
  dom.apiCloseBtn?.addEventListener("click", closeAllOverlays);
  document.querySelectorAll("[data-api-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setApiDrawerTab(btn.dataset.apiTab || "mcp"));
  });
  dom.apiDrawer?.addEventListener("click", async (ev) => {
    const copyBtn = ev.target.closest?.("[data-copy-code]");
    if (!copyBtn) return;
    const targetId = copyBtn.getAttribute("data-copy-code");
    const el = targetId ? document.getElementById(targetId) : null;
    const txt = el?.textContent?.trim() || "";
    if (!txt) return;
    const ok = await copyTextToClipboard(txt);
    showToast(ok ? "Copied to clipboard" : "Copy failed", ok ? "ok" : "error");
  });
  dom.compDagBtn.addEventListener("click", () => openDagDrawer("", ""));
  dom.dagToggleBtn.addEventListener("click", () => openDagDrawer("", ""));
  dom.settingsBtn.addEventListener("click", () => openSettingsModal());
  dom.newChatBtn.addEventListener("click", () => handleNewChat());
  dom.brandVbmBtn?.addEventListener("click", () => handleNewChat());
  dom.exportChatBtn?.addEventListener("click", () => openExportModal());
  dom.exportCloseBtn?.addEventListener("click", () => {
    dom.exportModal?.classList.add("hidden");
    syncBackdropVisibility();
  });
  dom.expMdBtn?.addEventListener("click", () => exportChatSession("md"));
  dom.expLeanBtn?.addEventListener("click", () => exportChatSession("lean"));
  dom.expJsonBtn?.addEventListener("click", () => exportChatSession("json"));
  dom.expPublishBtn?.addEventListener("click", () => {
    dom.exportModal?.classList.add("hidden");
    openPublishModal(state.sessionId, `VBM Session ${state.sessionId}`, "");
  });
  dom.trustCloseBtn?.addEventListener("click", () => {
    dom.trustModal?.classList.add("hidden");
    syncBackdropVisibility();
  });
  dom.publishCloseBtn?.addEventListener("click", () => {
    dom.publishModal?.classList.add("hidden");
    syncBackdropVisibility();
  });
  dom.pubRegisterVbm?.addEventListener("change", () => {
    const serverHasWriteKey = Boolean(state.health?.gigalean_write_key_configured);
    const needsKeyField = !serverHasWriteKey || Boolean(dom.pubRegisterVbm.checked);
    dom.pubGigaleanKey?.classList.toggle("hidden", !needsKeyField);
  });
  dom.publishForm?.addEventListener("submit", handlePublishSubmit);
  dom.glProfileBtn?.addEventListener("click", openGigaLeanAuthModal);
  dom.glAuthCloseBtn?.addEventListener("click", () => {
    dom.glAuthModal?.classList.add("hidden");
    if ([dom.autopilotDrawer, dom.paperDrawer, dom.dagDrawer, dom.explorerDrawer, dom.settingsModal, dom.publishModal, dom.trustModal, dom.exportModal, dom.bridgeModal].every((e) => !e || e.classList.contains("hidden"))) {
      dom.backdrop.classList.add("hidden");
    }
  });
  dom.glLoginForm?.addEventListener("submit", handleGigaLeanLoginSubmit);
  dom.glLogoutBtn?.addEventListener("click", handleGigaLeanLogout);

  initWorkspace({
    dom,
    state,
    callbacks: {
      showToast,
      syncBackdrop: syncBackdropVisibility,
      startNewChat: (pid, opts) => handleNewChat(pid, opts),
      loadChatDetail: (detail) => loadChatDetail(detail),
      openProjectDag: (sessionId, label) => openDagDrawer(sessionId, label),
      openGigaLeanAuth: () => openGigaLeanAuthModal(),
      onRoomChanged: () => syncCollabRoom(),
      onOpenProjectNotes: (proj) => {
        loadProjectNotesSnapshot({
          project_id: proj.project_id,
          text: proj.instructions || "",
          rev: proj.instructions_rev || 0,
        });
        syncCollabRoom();
      },
    },
  });

  initCollab({
    dom,
    state,
    callbacks: {
      showToast,
      onRemoteStreamEvent: handleRemoteStreamEvent,
      onRemoteDagSync: handleRemoteDagSync,
      onWorkspaceSync: () => {
        refreshWorkspace();
      },
      onTeamSync: () => {
        refreshTeams();
      },
      openDagForFollow: (nodeId) => {
        if (dom.dagDrawer?.classList.contains("hidden")) {
          openDagDrawer();
        }
        if (nodeId && state.selectedDagNodeId !== nodeId) {
          state.selectedDagNodeId = nodeId;
          renderDagView();
        }
      },
      openProjectNotesForFollow: () => {
        if (state.activeProjectId) {
          toggleProjectNotesPanel(true);
        }
      },
      openChatForFollow: (chatId) => {
        if (chatId && chatId !== state.activeChatId) {
          openChatById(chatId);
        }
      },
      saveProjectInstructionsFallback: async (projectId, text) => {
        try {
          await updateProject(projectId, { instructions: text }, workspaceAuthCtx());
        } catch {
          // Best-effort offline/disconnected fallback
        }
      },
    },
  });

  initAutopilot({
    dom,
    state,
    callbacks: {
      closeAllOverlays,
      showToast,
      openTeamDag: (sessionId, label) => openDagDrawer(sessionId, label),
      adoptTeamSession: (sessionId, label) => adoptTeamSession(sessionId, label),
      openPublishModal: (sessionId, title, notes) => openPublishModal(sessionId, title, notes),
    },
  });

  document.querySelectorAll("[data-paper-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activePaperTab = btn.dataset.paperTab;
      renderPaperView();
    });
  });

  dom.backdrop.addEventListener("click", closeAllOverlays);
  dom.dagCloseBtn.addEventListener("click", closeAllOverlays);
  dom.explorerCloseBtn.addEventListener("click", closeAllOverlays);
  dom.settingsCloseBtn.addEventListener("click", closeAllOverlays);
  dom.sandboxPromptCloseBtn?.addEventListener("click", closeAllOverlays);
  dom.sandboxPromptCopyUserBtn?.addEventListener("click", async () => {
    const txt = dom.sandboxPromptUser?.textContent || "";
    if (!txt) return;
    const ok = await copyTextToClipboard(txt);
    showToast(ok ? "Copied full user prompt" : "Copy failed", ok ? "ok" : "error");
  });
  dom.sandboxPromptCopySysLeftBtn?.addEventListener("click", async () => {
    const ok = await copyTextToClipboard(BRIDGE_LEFT_SYSTEM_PROMPT);
    showToast(ok ? "Copied left-pane system prompt" : "Copy failed", ok ? "ok" : "error");
  });
  dom.sandboxPromptCopySysRightBtn?.addEventListener("click", async () => {
    const ok = await copyTextToClipboard(SANDBOX_NARRATION_SYSTEM_PROMPT);
    showToast(ok ? "Copied right-pane system prompt" : "Copy failed", ok ? "ok" : "error");
  });
  dom.sandboxPromptCopyLeanBtn?.addEventListener("click", async () => {
    if (!activeInspectedScenario) return;
    const ok = await copyTextToClipboard(buildScenarioLeanPreview(activeInspectedScenario));
    showToast(ok ? "Copied Lean 4.37.1 proof chain" : "Copy failed", ok ? "ok" : "error");
  });
  dom.sandboxPromptRunBtn?.addEventListener("click", () => {
    const sc = activeInspectedScenario;
    if (!sc || state.streaming) return;
    closeAllOverlays();
    runSandboxScenario(sc, state.model);
  });
  dom.dagRefreshBtn.addEventListener("click", refreshDag);

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (!closeTopStackedModal()) {
        closeAllOverlays();
      }
    }
  });

  document.addEventListener("click", (ev) => {
    const inspectBtn = ev.target.closest?.("[data-inspect-prompt]");
    if (inspectBtn) {
      ev.stopPropagation();
      openSandboxPromptModal(inspectBtn.dataset.inspectPrompt || "");
      return;
    }
    const trustBtn = ev.target.closest?.("[data-trust-explainer]");
    if (trustBtn) {
      ev.stopPropagation();
      openTrustModal(trustBtn.dataset.trustExplainer || "OVERVIEW");
      return;
    }
    const btn = ev.target.closest?.(".math-copy-btn");
    if (!btn) return;
    const tex = btn.closest(".math-block")?.getAttribute("data-latex") || "";
    if (!tex) return;
    const markCopied = () => {
      if (btn._copyTimer) clearTimeout(btn._copyTimer);
      btn.textContent = "Copied ✓";
      btn.classList.add("is-copied");
      btn._copyTimer = setTimeout(() => {
        btn.textContent = "TeX";
        btn.classList.remove("is-copied");
        btn._copyTimer = null;
      }, 1400);
    };
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(tex).then(markCopied).catch(() => {
        const ta = document.createElement("textarea");
        ta.value = tex;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {
          document.execCommand("copy");
          markCopied();
        } catch {
          // ignore clipboard failures
        }
        ta.remove();
      });
    } else {
      const ta = document.createElement("textarea");
      ta.value = tex;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        markCopied();
      } catch {
        // ignore clipboard failures
      }
      ta.remove();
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

  dom.sandboxRaceToggle?.addEventListener("change", () => {
    raceToggleUserChanged = true;
  });

  document.querySelectorAll(".mobile-tab").forEach((btn) => {
    btn.addEventListener("click", () => setMobilePane(btn.dataset.pane));
  });

  dom.queryInput.addEventListener("input", () => {
    autoResizeTextarea();
    notifyLocalTyping(dom.queryInput.value);
  });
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

  dom.bridgeCopyCmdBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(bridgeCommandText());
      showToast("Copied bridge launch command", "success");
    } catch {
      showToast("Copy failed — select the command text manually", "warn");
    }
  });

  dom.settingBridgeTestBtn?.addEventListener("click", () => {
    testBridgeConnection({ silent: false });
  });

  dom.settingsForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    let bridgeOrigin = state.localBridge.url;
    const rawBridgeUrl = dom.settingBridgeUrl?.value.trim() || "http://127.0.0.1:8787";
    const bridgeToken = dom.settingBridgeToken?.value.trim() || "";
    const bridgeEnabled = Boolean(dom.settingBridgeEnabled?.checked);
    try {
      if (bridgeEnabled || dom.settingBridgeUrl?.value.trim()) {
        bridgeOrigin = normalizeBridgeUrl(rawBridgeUrl);
      }
    } catch (err) {
      showToast(err.message || "Invalid bridge URL", "error");
      return;
    }

    state.apiKeys = {
      gemini: dom.settingGeminiKey.value.trim(),
      anthropic: dom.settingAnthropicKey.value.trim(),
      openai: dom.settingOpenaiKey.value.trim(),
    };
    saveApiKeys(state.apiKeys);

    state.modelOverrides = {
      neon: dom.settingNeonOverride.value.trim(),
      fable: dom.settingFableOverride.value.trim(),
      astra: dom.settingAstraOverride.value.trim(),
    };
    saveModelOverrides(state.modelOverrides);

    state.localBridge = {
      ...state.localBridge,
      url: bridgeOrigin,
      token: bridgeToken,
      enabled: bridgeEnabled,
    };
    saveLocalBridge(state.localBridge);

    state.useGlobalCache = dom.settingGlobalCache.checked;
    saveGlobalCachePref(state.useGlobalCache, true);

    updateModelDots();
    renderHealthSnapshotInSettings();
    closeAllOverlays();
    showToast("Settings saved for this tab", "success");
  });

  dom.settingsClearKeysBtn.addEventListener("click", () => {
    dom.settingGeminiKey.value = "";
    dom.settingAnthropicKey.value = "";
    dom.settingOpenaiKey.value = "";
    if (dom.settingBridgeToken) dom.settingBridgeToken.value = "";
    if (dom.settingBridgeEnabled) dom.settingBridgeEnabled.checked = false;
    state.apiKeys = { gemini: "", anthropic: "", openai: "" };
    saveApiKeys(state.apiKeys);
    clearLocalBridgeToken();
    state.localBridge = {
      ...state.localBridge,
      token: "",
      enabled: false,
      connected: false,
      models: {},
      error: "",
    };
    updateModelDots();
    renderHealthSnapshotInSettings();
    showToast("Cleared session API keys and bridge token", "warn");
  });
}

function renderRestoredTurns(turns, totals) {
  state.turns = turns;
  if (totals) state.totals = { ...state.totals, ...totals };
  turnEls.clear();
  dom.leftTurns.innerHTML = "";
  dom.rightTurns.innerHTML = "";
  for (const turn of state.turns) {
    const refs = createTurnDOM(turn);
    if (turn.left?.modelName && refs.leftModelBadge) refs.leftModelBadge.textContent = turn.left.modelName;
    if (turn.left?.text) renderRichContent(refs.leftProse, turn.left.text);
    if (turn.left?.error) {
      refs.leftError.textContent = turn.left.error;
      refs.leftError.classList.remove("hidden");
    }
    refs.leftTiming.textContent = turn.left?.elapsedMs != null ? formatMs(turn.left.elapsedMs) : "Done";
    if (turn.left?.done || turn.left?.text) renderTurnActions(turn, "left");

    if (turn.right?.modelName && refs.rightModelBadge) {
      refs.rightModelBadge.textContent = `${turn.right.modelName} · ${turn.verifyMode || "verify"}`;
    }
    if (turn.right?.done || turn.right?.text || turn.right?.error) {
      finalizeRunningSteps(turn, "warn", "completed");
    }
    renderSteps(turn);
    renderGigaLeanEvidence(turn);
    if (turn.right?.text) renderRichContent(refs.rightProse, turn.right.text);
    renderClaims(turn);
    if (turn.right?.error) {
      refs.rightError.textContent = turn.right.error;
      refs.rightError.classList.remove("hidden");
    }
    refs.rightTiming.textContent = turn.right?.elapsedMs != null ? formatMs(turn.right.elapsedMs) : "Done";
    if (turn.right?.done || turn.right?.text) renderTurnActions(turn, "right");
    renderFollowUpChip(turn);
  }
  updatePaneHeaders();
}

function restorePersistedTurns() {
  const saved = loadSessionTurns(state.sessionId);
  if (!saved || !saved.turns.length) return;
  renderRestoredTurns(saved.turns, saved.totals);
}

async function bootstrap() {
  const params = new URLSearchParams(window.location.search);
  const shareParam = (params.get("share") || "").trim();
  const sandboxParam = (params.get("sandbox") || "").trim();
  const queryParam = (params.get("q") || "").trim();
  const joinParam = (params.get("join") || "").trim();
  const modelParam = (params.get("model") || "").trim().toLowerCase();
  const modeParam = (params.get("mode") || "").trim().toLowerCase();
  const raceParam = params.get("race");

  applyTheme(state.theme);
  setModel(modelParam && ["neon", "fable", "astra"].includes(modelParam) ? modelParam : state.model);
  setVerifyMode(modeParam && ["fast", "scan", "verify"].includes(modeParam) ? modeParam : state.verifyMode);
  setMobilePane("left");
  updatePaneHeaders();
  bindEvents();
  if (!shareParam && !sandboxParam) {
    restorePersistedTurns();
  }

  const [healthRes, statsRes, startersRes, sandboxRes, autopilotRes, paperRes, dagRes] = await Promise.allSettled([
    fetchHealth(),
    fetchStats(),
    fetchStarters(),
    fetchSandboxScenarios(),
    fetchAutopilotChallenges(),
    fetchPaperResults(),
    fetchDag(state.sessionId),
  ]);

  if (healthRes.status === "fulfilled") {
    state.health = healthRes.value;
    if (typeof state.health.use_global_cache === "boolean" && !hasExplicitGlobalCachePref()) {
      state.useGlobalCache = state.health.use_global_cache;
      saveGlobalCachePref(state.useGlobalCache, false);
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

  if (sandboxRes.status === "fulfilled" && Array.isArray(sandboxRes.value)) {
    state.sandboxScenarios = sandboxRes.value;
  }
  renderSandboxScenarios();

  if (autopilotRes.status === "fulfilled" && Array.isArray(autopilotRes.value)) {
    state.autopilotChallenges = autopilotRes.value;
  }
  renderAutopilotChallenges();

  if (paperRes.status === "fulfilled") {
    state.paperResults = paperRes.value;
  }

  if (dagRes.status === "fulfilled") {
    applyDagUpdate(dagRes.value);
  }

  if (shareParam) {
    try {
      const snap = await fetchShareSnapshot(shareParam);
      if (Array.isArray(snap?.turns) && snap.turns.length) {
        renderRestoredTurns(snap.turns, snap.totals || null);
        if (snap.dag) applyDagUpdate(snap.dag);
        showToast("Loaded shared VBM chat", "success");
      }
    } catch (err) {
      showToast(err.message || "Shared link not found", "warn");
      restorePersistedTurns();
    }
  } else if (sandboxParam) {
    if (raceParam === "1" || raceParam === "0") {
      raceToggleUserChanged = true;
      if (dom.sandboxRaceToggle) dom.sandboxRaceToggle.checked = raceParam === "1";
    }
    const sc = (state.sandboxScenarios || []).find((s) => s.id === sandboxParam);
    if (sc) {
      runSandboxScenario(sc, state.model);
    } else {
      restorePersistedTurns();
    }
  } else if (queryParam) {
    dom.queryInput.value = queryParam;
    autoResizeTextarea();
    dom.queryInput.focus();
  }

  if (state.localBridge.enabled && state.localBridge.token) {
    testBridgeConnection({ silent: true });
  }
  await restoreGigaLeanSession();
  await refreshWorkspace({ reloadTeams: true });
  reconnectCollab();
  if (joinParam) {
    handlePendingJoinInvite(joinParam);
  }

  // Periodically refresh live GigaLean corpus counts in visible tabs
  setInterval(async () => {
    if (document.visibilityState !== "visible" || state.health?.gigalean_offline) return;
    try {
      state.stats = await fetchStats();
      renderStatsPill();
    } catch {
      // keep existing live stats pill
    }
  }, 120_000);
}

bootstrap();
