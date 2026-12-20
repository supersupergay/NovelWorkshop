"use strict";
const $ = id => document.getElementById(id);
const BUILD_VERSION = "v1.4";
let project = "main", state = {}, active = null, busy = false, draft = null;
let cardBaseline = "", bodyBaseline = "", rulesBaseline = "", notesBaseline = "";
let styleBaseline = "", reviewBaseline = "", personaBaseline = "";
const roles = {writer:"创作助手", reviewer:"审稿", commentator:"定稿评论"};
const applied = {};
const buttonIds = ["project-rename", "confirm-rename", "cancel-rename", "save-rules", "new-card", "save-card",
  "generate", "manual", "review", "revise", "approve", "save-style", "project-new", "project-delete", "project-save", "project-open", "save-review-requirements", "apply-directory", "comment", "create-project", "cancel-project", "save-commentator-persona", "send-comment-reply", "delete-comment"];
let statusVersion = 0, refreshProgress = null;
let foregroundProgress = null;
const replyPendingText = "创作助手正在回复";
let foregroundModel = null;
function currentModel() {
  return foregroundModel || pendingRequests.get(project)?.model;
}
let latestStatus = {message:"正在加载……", error:false};
function statusText(message) {
  return message.trimEnd().replace(/。+$|(?<!\.)\.$/u, "");
}
function renderStatus() {
  const waiting = pendingRequests.get(project)?.replying;
  const running = currentModel();
  const message = !latestStatus.error && waiting && !foregroundModel ? replyPendingText :
    latestStatus.error ? latestStatus.message : foregroundProgress || latestStatus.message;
  const animate = running && !latestStatus.error;
  $("status").textContent = animate ? message.replace(/[.…]+$/u, "") : message;
  $("work-status").textContent = message;
  $("model-dots").hidden = !animate;
  $("stop-generation").hidden = !running || running.test;
  $("stop-generation").disabled = !running?.started || running.stopping;
  if (waiting) $("chat-status").dataset.running = "true";
  else delete $("chat-status").dataset.running;
  $("status").dataset.tone = latestStatus.error ? "error" : "normal";
}
function status(message, error = false) {
  statusVersion++;
  latestStatus = {message:statusText(message), error};
  if (foregroundProgress !== null && !error) foregroundProgress = latestStatus.message;
  renderStatus();
}
function clearPreviousError() {
  if ($("status").dataset.tone === "error") status("就绪。");
}

function resumeStatus() {
  if (!document.hidden && refreshProgress) void refreshProgress();
}
document.addEventListener("visibilitychange", resumeStatus);
window.addEventListener("focus", resumeStatus);
window.addEventListener("pageshow", resumeStatus);
function el(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}
let pendingRefs = [], displayedProject, displayedEpoch, chatRequest = null, refRequest = 0;
let previewAction = null;
const composers = new Map(), pendingRequests = new Map();
let renderedChat = null;
const conversation = () => state.writer_chat || {epoch:0, turns:[]};
let activeTool = "review";
const toolPanels = {review:"review-panel", chat:"writer-panel", ledger:"ledger-panel"};
const defaultAiFeatures = {writer:"none", review:false, comment:false};
const aiFeatures = () => state.ai_features ?? defaultAiFeatures;
function toolVisible(tool) {
  const {writer,review} = aiFeatures();
  return tool === "ledger" || (tool === "chat" ? writer !== "none" : review || writer === "write");
}
function paintToolPanels() {
  if (!toolVisible(activeTool)) activeTool = toolVisible("chat") ? "chat" : "ledger";
  for (const [tool, id] of Object.entries(toolPanels)) {
    $(id).hidden = tool !== activeTool;
    $("tab-" + tool).hidden = !toolVisible(tool);
    $("tab-" + tool).setAttribute("aria-pressed", String(tool === activeTool));
  }
  $("tool-tabs").hidden = !toolVisible("chat") && !toolVisible("review");
}
function showPage(page) {
  if (page === "commentary" && !aiFeatures().comment) page = "desk";
  $("workspace").hidden = page !== "desk";
  if (page !== "settings" && !$("settings-page").hidden) concealKeys();
  $("settings-page").hidden = page !== "settings";
  $("commentary-section").hidden = page !== "commentary";
  $("home-link").setAttribute("aria-current", page === "desk" ? "page" : "false");
  $("open-commentary").setAttribute("aria-current", page === "commentary" ? "page" : "false");
  $("settings-link").setAttribute("aria-current", page === "settings" ? "page" : "false");
}
let sidebarTimer;
function foldSidebar(side, folded) {
  const workspace = $("workspace"), button = $("toggle-" + side);
  if ((workspace.dataset[side] === "folded") === folded) return;
  workspace.dataset.animating = "true";
  clearTimeout(sidebarTimer);
  sidebarTimer = setTimeout(() => { delete workspace.dataset.animating; }, 230);
  workspace.dataset[side] = folded ? "folded" : "open";
  button.setAttribute("aria-expanded", String(!folded));
  button.title = (folded ? "展开" : "收起") + (side === "library" ? "左边栏" : "右边栏");
  button.setAttribute("aria-label", button.title);
  if (side === "library") {
    $("chapter-search").value = "";
    $("chapter-search").oninput();
  }
}
for (const side of ["library","inspector"]) {
  $("toggle-" + side).onclick = () => foldSidebar(side, $("workspace").dataset[side] !== "folded");
}
$("go-card").onclick = () => $("open-card-editor").click();
$("go-review").onclick = () => switchPanel("review");
$("go-ledger").onclick = () => switchPanel("ledger");
function switchPanel(panel) {
  showPage("desk");
  if (toolPanels[panel] && toolVisible(panel)) activeTool = panel;
  const view = panel === "body" || panel === "library" ? panel : "tools";
  if (view === "tools") foldSidebar("inspector", false);
  $("workspace").dataset.panel = view;
  paintToolPanels();
  for (const mode of ["body","tools","library"]) $("tab-" + mode).setAttribute("aria-pressed", String(mode === view));
  syncMarks();
}
for (const panel of ["chat","body","review","ledger","library","tools"]) $("tab-" + panel).onclick = () => switchPanel(panel);
$("to-ledger").onclick = () => switchPanel("ledger");
$("home-link").onclick = () => switchPanel("body");
const settingsSections = ["ai-settings","config","font-settings","night-settings"];
function selectSettings(section) {
  if (section !== "config") concealKeys();
  for (const id of settingsSections) {
    $(id).hidden = id !== section;
    $("settings-" + id + "-link").setAttribute("aria-current", id === section ? "page" : "false");
  }
  $("settings-scroll").scrollTop = 0;
}
function concealKeys() {
  for (const role of Object.keys(roles)) {
    if ($(role + "-key")) setKeyVisibility(role, false);
  }
}
function openSettings(section = "ai-settings") {
  showPage("settings");
  selectSettings(section);
}
for (const section of settingsSections) $("settings-" + section + "-link").onclick = () => selectSettings(section);
function chapterLabel(number) {
  const retired = state.deleted_chapters?.[number];
  if (retired) return "已删除章节（原第 " + retired + " 章）";
  const chapter = state.chapters.find(c => c.number === Number(number));
  return chapter ? "第 " + (chapter.position ?? chapter.number) + " 章" : "章节不存在";
}
function displayed(number) { return state.chapters?.find(c => c.number === Number(number))?.position ?? number; }
$("settings-link").onclick = () => openSettings();
$("open-commentary").onclick = () => showPage("commentary");
function openEditor(id, field) {
  $(id).showModal();
  $(field).focus();
}
$("project-link").onclick = () => openEditor("project-settings", "project-select");
$("close-project-settings").onclick = () => $("project-settings").close();
for (const key of ["rules","style","review_requirements"]) {
  const id = key + "-dialog";
  $("open-" + key).onclick = () => openEditor(id, key);
  $("close-" + id).onclick = () => $(id).close();
}
function closeMenusOutside(target) {
  for (const id of ["export-menu","chat-menu","comment-menu"]) {
    const menu = $(id);
    if (menu.open && (!target || !menu.contains(target))) menu.open = false;
  }
}
document.addEventListener("pointerdown", event => closeMenusOutside(event.target), true);
document.addEventListener("click", event => closeMenusOutside(event?.target), true);
function returnToDesk() {
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  closeMenusOutside();
  const chapterMenu = $("chapter-menu");
  if (chapterMenu.matches?.(":popover-open")) chapterMenu.hidePopover();
  switchPanel("body");
}
// Keep one same-document entry above the desk, including after reload.
if (window.history) {
  const history = window.history;
  function armBack() {
    if (history.state?.workbench !== "active") {
      history.replaceState({workbench:"desk"}, "");
      history.pushState({workbench:"active"}, "");
    }
  }
  armBack();
  window.addEventListener("popstate", () => {
    returnToDesk();
    armBack();
  });
  window.addEventListener("keydown", event => {
    if ((event.altKey && event.key === "ArrowLeft") || (event.metaKey && event.key === "[")) {
      event.preventDefault();
      returnToDesk();
    }
  });
}
function paintNavigation(chapter) {
  const number = chapter ? displayed(chapter.number) : (displayed(state.chapters.at(-1)?.number) ?? 0) + 1;
  $("chapter-number").textContent = "第 " + number + " 章";
  $("chapter-kicker").hidden = Boolean(chapter && !chapter.title);
  $("current-chapter").textContent = chapter ? chapter.title || String(number) : "新章节";
  $("chapter-search").value = "";
  $("chapter-count").textContent = state.chapters.length;
  paintChapterProgress(chapter);
}
function paintChapterProgress(chapter) {
  const {writer,review} = aiFeatures();
  const middle = review || writer === "write";
  $("step-2").hidden = !middle;
  $("review-step-label").textContent = review ? (writer === "write" ? "审稿·改稿" : "审稿") : "改稿";
  $("final-step-number").textContent = middle ? "4" : "3";
  let step = 0;
  if (chapter) step = 1;
  if (draft) step = draft.id === chapter?.canon ? 3 : (middle ? 2 : 1);
  for (let i=0; i<4; i++) {
    const node = $("step-" + i);
    node.className = i === step ? "current" : i < step ? "done" : "";
    node.setAttribute("aria-current", i === step ? "step" : "false");
  }
}
function navigateChapter(number) {
  if (number == null || !canNavigate()) return;
  return task("读取章节……", async () => {
    await load(number);
    switchPanel("body");
    status("已打开" + $("chapter-number").textContent + " · " + $("current-chapter").textContent);
  });
}
$("chapter-search").oninput = () => {
  const query = $("chapter-search").value.trim().toLowerCase();
  for (const row of $("chapters").children) row.hidden = Boolean(row.title) && !row.title.toLowerCase().includes(query);
};

function bindPanelResize(panel, container, handle, property, minimum, reserved, onResize = () => {}, centered = false) {
  let drag = null;
  function maximum() {
    return Math.max(minimum, container.clientWidth - reserved());
  }
  function resize(width) {
    const next = Math.round(Math.max(minimum, Math.min(width, maximum())));
    container.style.setProperty(property, next + "px");
    updateAria();
    onResize();
  }
  function updateAria() {
    if (!panel.offsetWidth || !handle.offsetWidth) return;
    handle.setAttribute("aria-valuemax", String(maximum()));
    handle.setAttribute("aria-valuenow", String(panel.offsetWidth));
  }
  handle.onpointerdown = event => {
    if (!event.isPrimary || event.button !== 0) return;
    drag = {id:event.pointerId, x:event.clientX, width:panel.offsetWidth};
    handle.setPointerCapture(event.pointerId);
  };
  handle.onpointermove = event => {
    if (event.pointerId === drag?.id) resize(drag.width + (event.clientX - drag.x) * (centered ? 2 : -1));
  };
  handle.onlostpointercapture = () => { drag = null; };
  handle.onkeydown = event => {
    const step = centered ? 20 : -20;
    const widths = {ArrowLeft:panel.offsetWidth - step, ArrowRight:panel.offsetWidth + step,
      Home:minimum, End:maximum()};
    if (!Object.hasOwn(widths,event.key)) return;
    event.preventDefault();
    resize(widths[event.key]);
  };
  if (window.ResizeObserver) {
    const observer = new ResizeObserver(updateAria);
    observer.observe(panel);
    observer.observe(container);
  }
}
bindPanelResize($("inspector"), $("workspace"), $("inspector-resize"), "--inspector-width", 250,
  () => $("chapter-library").offsetWidth + 270, syncMarks);
bindPanelResize($("commentary-discussion-pane"), $("commentary-section"), $("commentary-resize"),
  "--discussion-width", 250, () => 430);
bindPanelResize($("commentary-letter"), $("commentary-reading"), $("letter-resize"), "--letter-width", 300, () => {
  const style = getComputedStyle($("commentary-reading"));
  return Math.ceil(parseFloat(style.paddingLeft) + parseFloat(style.paddingRight));
}, undefined, true);
$("letter-resize").ondblclick = () => $("commentary-reading").style.removeProperty("--letter-width");
