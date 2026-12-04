"use strict";
const $ = id => document.getElementById(id);
const BUILD_VERSION = "2026.11.14.1";
let project = "main", state = {}, active = null, busy = false, draft = null;
let cardBaseline = "", bodyBaseline = "", rulesBaseline = "", notesBaseline = "";
let styleBaseline = "", reviewBaseline = "", personaBaseline = "";
const roles = {writer:"写手", reviewer:"审稿", commentator:"定稿评论"};
const applied = {};
const buttonIds = ["project-rename", "confirm-rename", "cancel-rename", "save-rules", "new-card", "save-card",
  "generate", "manual", "review", "revise", "approve", "save-style", "project-new", "project-delete", "project-save", "project-open", "save-review-requirements", "apply-directory", "comment", "create-project", "cancel-project", "save-commentator-persona", "send-comment-reply", "delete-comment"];
let statusVersion = 0, refreshProgress = null;
let foregroundProgress = null;
const replyPendingText = "写手正在回复...";
let latestStatus = {message:"正在加载……", error:false};
function statusText(message) {
  return message.trimEnd().replace(/。+$|(?<!\.)\.$/u, "");
}
function renderStatus() {
  const waiting = pendingRequests.get(project)?.replying;
  const message = waiting && !latestStatus.error ? replyPendingText : latestStatus.message;
  $("status").textContent = message;
  $("work-status").textContent = latestStatus.error ? message : foregroundProgress || message;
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
const panelScroll = {};
const conversation = () => state.writer_chat || {epoch:0, turns:[]};
function switchPanel(panel) {
  const workspace = $("workspace"), old = workspace.dataset.panel;
  if (panel === old) return;
  panelScroll[old] = window.scrollY || 0;
  workspace.dataset.panel = panel;
  if (window.matchMedia?.("(max-width:960px)").matches)
    window.scrollTo(0, panelScroll[panel] ?? Math.min(window.scrollY, workspace.offsetTop));
}
for (const panel of ["chat","body","review"]) $("tab-" + panel).onclick = () => switchPanel(panel);
function displayed(number) { return state.chapters?.find(c => c.number === Number(number))?.position ?? number; }
function paintNavigation(chapter) {
  $("current-chapter").textContent = chapter ? "第 " + displayed(chapter.number) + " 章 · " + chapter.title : "新章节";
  $("card-editor").open = !chapter;
  $("chapter-search").value = "";
}
function navigateChapter(number) {
  if (number == null || !canNavigate()) return;
  return task("读取章节……", async () => {
    await load(number);
    $("chapter-picker").open = false;
    status("已打开" + $("current-chapter").textContent);
  });
}
function adjacent(delta) {
  if (!state.chapters) return null;
  const index = state.chapters.findIndex(c => c.number === active);
  return state.chapters[index + delta]?.number;
}
$("prev-chapter").onclick = () => navigateChapter(adjacent(-1));
$("next-chapter").onclick = () => navigateChapter(adjacent(1));
$("chapter-search").oninput = () => {
  const query = $("chapter-search").value.trim().toLowerCase();
  for (const button of $("chapters").children) button.hidden = !button.textContent.toLowerCase().includes(query);
};
