function revisionInstruction() {
  const picked = aiFeatures().review ? (draft?.report?.issues || []).filter((_, index) =>
    reviewChoices.cards.get(index)?.decision === "adopted") : [];
  return [$("instruction").value, ...picked.map(issue =>
    "问题：" + issue.reason + "\n草稿位置：" + issue.draft_quote + "\n建议：" + issue.suggestion)].filter(Boolean).join("\n\n");
}
async function prepareWriting(operation, data, label, viewOnly=false) {
  requireCleanDraft();
  if (!viewOnly && aiFeatures().review && $("auto-review").checked) requireSavedReviewSettings();
  requireAppliedProfiles(["writer"]);
  const generating = operation === "generate";
  const useChat = $(generating ? "use-chat" : "revision-use-chat").checked;
  Object.assign(data, {draft_fallback:$("draft-fallback").checked, use_chat:useChat, epoch:conversation().epoch, refs:useChat ? [...pendingRefs] : []});
  const preview = await action(generating ? "write-preview" : "revision-preview", {...data, operation});
  showPreview(preview, label, viewOnly ? null : () => modelTask("创作助手正在写作……", async () => {
    await writeThenReview(operation, {...data, token:preview.token});
    switchPanel("body");
  }), operation === "generate" ? "确认生成新版本" : "确认改稿并保存新版本");
}
$("write-preview").onclick = () => task(null, () =>
  prepareWriting("generate", {number:active}, "生成第 " + displayed(active) + " 章正文", true));

function cardInput() {
  return {number: Number($("number").value), title: $("title").value, goal: $("goal").value,
    pacing: $("pacing").value, tags: $("tags").value, refs: $("refs").value};
}
function cardChanged() { return JSON.stringify(cardInput()) !== cardBaseline; }
function draftChanged() { return $("body").value !== bodyBaseline; }
function reviewSettingsChanged() {
  return $("review_requirements").value !== reviewBaseline;
}
function unsavedEdits(manuscriptOnly = false) {
  const edits = [];
  if (cardBaseline && cardChanged()) {
    const old = JSON.parse(cardBaseline), now = cardInput();
    const labels = {number:"章号", title:"标题", goal:"本章内容与篇幅", pacing:"行文节奏", tags:"标签", refs:"引用章号"};
    const fields = Object.keys(labels).filter(key => old[key] !== now[key]).map(key => labels[key]);
    edits.push("章节卡（" + fields.join("、") + "）");
  }
  if (draftChanged()) edits.push("正文");
  if (notesChanged()) edits.push("定稿台账");
  if ($("rules").value !== rulesBaseline) edits.push("故事规则");
  if ($("style").value !== styleBaseline) edits.push("写作风格");
  if (reviewSettingsChanged()) edits.push("审稿要求");
  if ($("instruction").value.trim()) edits.push("改稿指令");
  if (!manuscriptOnly) {
    if ($("commentator-persona").value !== personaBaseline) edits.push("评论者人设");
    if ($("comment-reply").value.trim()) edits.push("给评论者的回复");
  }
  return edits;
}
function hasUnsavedManuscript() { return unsavedEdits(true).length > 0; }
function canNavigate() {
  const edits = unsavedEdits().filter(item => !draft || item !== "定稿台账");
  return !edits.length || confirm("当前有未保存的编辑\n\n• " + edits.join("\n• ") + "\n\n继续切换将丢弃这些编辑。仍要切换吗？");
}
function updateButtons() {
  const {writer,review,comment} = aiFeatures();
  for (const color of nightColors) $("night-" + color).disabled = busy;
  for (const id of buttonIds) $(id).disabled = busy;
  $("version").disabled = busy || !draft;
  $("save-notes").disabled = busy || !draft;
  $("open-book-ledger").disabled = busy || !project;
  $("unapprove").hidden = !draft?.approved;
  $("unapprove").disabled = busy || !draft?.approved;
  $("review_requirements").readOnly = busy;
  $("project-select").disabled = busy;
  $("project-delete").disabled = busy || !project;
  $("comment").disabled = busy || !comment || !state.can_comment || !applied.commentator?.configured;
  $("comment-range").hidden = !comment || !state.can_comment || state.chapters.length < 2 || !applied.commentator?.configured;
  $("comment-end").disabled = busy;
  $("comment-history").disabled = busy;
  paintCommentBudget();
  for (const entry of $("chapters").querySelectorAll("button")) entry.disabled = busy;
  for (const input of document.querySelectorAll("textarea,input,#profiles select,#profiles button")) input.disabled = busy;
  $("review-ai-style").disabled = $("override").disabled = busy || !project;
  $("clean-drafts").disabled = busy || !state.versions?.length;
  $("compare").disabled = busy || (state.versions?.length ?? 0) < 2;
  for (const id of ["next-title","next-goal"]) $(id).disabled = !project;
  $("use-next").disabled = busy || !project;
  $("go-card").disabled = $("open-card-editor").disabled = busy || !project;
  $("move-chapter").disabled = busy || chapterAction === null;
  $("delete-chapter").disabled = busy || chapterAction === null || Boolean(chapterAction.latest);
  $("body").disabled = false;
  $("body").readOnly = busy || !project || Boolean(editor?.closed);
  $("notes").readOnly = !project;
  paintNoteStatus();
  $("send-comment-reply").disabled = busy || !comment || !state.commentary || !state.can_comment || state.commentary_stale || !applied.commentator?.configured;
  $("delete-comment").disabled = busy || !state.commentary;
  updateChatButtons();
  if (!busy && !project) {
    for (const id of buttonIds) $(id).disabled = !["project-new", "project-open", "create-project", "cancel-project"].includes(id);
  }
  if (!busy) {
    const same = active !== null && cardInput().number === displayed(active);
    $("generate").disabled = !same || writer !== "write";
    $("manual").disabled = !project;
    $("approve").disabled = !same || !draft;
    $("review").disabled = $("approve").disabled || !review;
    $("revise").disabled = $("approve").disabled || writer !== "write";
  }
  const reason = busy ? "正在处理，请稍候。" : active === null ? "请先保存章节卡。" : !draft ? "请先保存一个正文版本。" : "";
  $("write-disabled-reason").hidden = !$("manual").disabled && (writer !== "write" || !$("generate").disabled);
  $("write-disabled-reason").textContent = busy ? "正在处理，请稍候。" : "使用 AI 生成正文前请先保存章节卡。";
  $("review-disabled-reason").textContent = $("review").disabled ? reason : "";
  $("approve-disabled-reason").textContent = $("approve").disabled ? reason : "";
  $("reply-reason").textContent = !$("send-comment-reply").disabled ? "" : busy ? "正在处理，请稍候。" :
    state.commentary_stale ? "请先重新评论。" : "请完成定稿并配置评论模型。";
  paintCardStatus();
  paintCommentChecklist();
}
const editorID = globalThis.crypto?.randomUUID?.() ?? Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
let editor = null;
async function openEditorSession(target, opening, resume) {
  const params = new URLSearchParams({project:target});
  if (opening) params.set("initial", "1");
  if (resume) params.set("resume", "1");
  const response = await fetch("action/open-editor?" + params, {
    method:"POST", headers:{"Content-Type":"application/json", "X-Editor":editorID}, body:"{}"
  });
  if (!response.ok) {
    const error = Error((await response.json()).error || "打开项目失败。");
    error.occupied = response.status === 409;
    throw error;
  }
  const id = response.headers.get("X-Project");
  if (!id) return null;
  const reader = response.body.getReader();
  const session = {id, closed:false, release() {
    this.closed = true;
    reader.cancel().catch(() => {});
  }};
  // The server owns the file lock until this connection closes. Never write
  // from a disconnected editor, even if another page has since acquired it.
  (async () => {
    try { while (!(await reader.read()).done) {} } catch {}
    if (!session.closed && editor === session) {
      $("body").readOnly = true;
      status("项目连接已断开，请复制未保存的编辑，再重新打开项目。", true);
    }
    session.closed = true;
  })();
  return session;
}
const maxActionBytes = 2 * 1024 * 1024;
async function actionBody(data) {
  // Only the wire copy is compact. Stored snapshots and preview tokens use the verified text.
  const composer = data.workspace?.chat_composer;
  const refs = composer?.refs ?? data.refs;
  if (Array.isArray(refs) && globalThis.crypto?.subtle && refs.some(r => r.kind === "selection")) {
    const compact = await Promise.all(refs.map(async ref => {
      if (ref.kind !== "selection") return ref;
      const {text, ...rest} = ref;
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
      const sha256 = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("");
      return {...rest, length:Array.from(text).length, sha256};
    }));
    data = composer ? {...data, workspace:{...data.workspace, chat_composer:{...composer, refs:compact}}}
                    : {...data, refs:compact};
  }
  const body = JSON.stringify(data);
  if (new Blob([body]).size > maxActionBytes)
    throw Error("请求超过 2 MiB，请减少待发送引用或缩短输入后重试。");
  return body;
}
async function request(path, data, params = {}) {
  const query = new URLSearchParams({project, ...params});
  const config = data === undefined ? {} :
    {method:"POST", headers:{"Content-Type":"application/json"}, body:await actionBody(data)};
  config.headers = {...config.headers, "X-Editor":editorID};
  const response = await fetch(path + "?" + query, config);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "请求失败。");
  if (path === "state" && result.build_version !== BUILD_VERSION)
    throw Error("页面与程序版本不一致。请关闭旧程序，并从新版 EXE 打开的页面进入。");
  return result;
}
let liveStream = null, streamOwner = null;
function closeStreamPreview() {
  $("stream-preview").hidden = true;
  $("stream-panel").open = false;
}
$("stream-close").onclick = closeStreamPreview;
// Show each complete edit as it arrives. Only the server validates and applies edits.
function selectionPreview(selections) {
  let object = "", quoted = false, escaped = false;
  return delta => {
    for (const char of delta) {
      if (escaped) escaped = false;
      else if (quoted && char === "\\") escaped = true;
      else if (char === '"') quoted = !quoted;
      else if (!quoted && char === "{") object = "";
      object += char;
      if (quoted || char !== "}") continue;
      let edit;
      try { edit = JSON.parse(object); } catch { continue; }
      const original = selections[Number(edit.id) - 1];
      if (!original || typeof edit.text !== "string") continue;
      const text = !edit.text || edit.text === original.text ? "保留原文" : edit.text;
      $("stream-text").append(document.createTextNode("选段 " + edit.id + "\n" + text + "\n\n"));
    }
  };
}
async function action(name, data) {
  if (!displayedLocation || displayedLocation.project !== project)
    throw Error("项目尚未加载完成，请刷新后重试。");
  const owner = {project, chapter:active};
  const payload = {...data, layout:state.layout};
  if (name !== "ai-features") {
    const pending = preferenceWrites.get("ai_features");
    if (pending) await pending.done;
  }
  const canPreview = ["generate","revise","selection","comment","comment-reply"].includes(name);
  if (!canPreview && !["chat-send","review","test-provider"].includes(name))
    return request("action/" + name, payload, {project:owner.project});
  const preview = canPreview && $("stream-enable").checked;
  const id = globalThis.crypto?.randomUUID?.() ?? (Date.now().toString(36) + "-" + Math.random().toString(36).slice(2));
  const model = {id, test:name === "test-provider", project:owner.project};
  const ticket = name === "chat-send" && pendingRequests.get(owner.project);
  if (ticket) ticket.model = model;
  else foregroundModel = model;
  renderStatus();
  if (preview) {
    liveStream = model;
    streamOwner = owner;
    $("stream-text").textContent = "";
    $("stream-preview").hidden = false;
    $("stream-panel").open = true;
    $("stream-cancel").disabled = true;
  }
  try {
    if (model.test) return await request("action/" + name, payload, {project:owner.project});
    const response = await fetch("action/" + name + "?" + new URLSearchParams({project:owner.project}), {
      method:"POST", headers:{"Content-Type":"application/json", "X-Editor":editorID, Accept:"text/event-stream"},
      body:await actionBody({...payload, stream_id:id, preview})
    });
    if (!response.ok) throw Error((await response.json()).error || "生成失败。");
    const reader = response.body.getReader(), decoder = new TextDecoder();
    const showEdits = data.selections ? selectionPreview(data.selections) : null;
    let buffer = "";
    try {
      while (true) {
        const {done,value} = await reader.read();
        if (done) throw Error(preview ? "生成连接已中断，已收到的片段可复制。" : "生成连接已中断。");
        buffer += decoder.decode(value,{stream:true});
        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) >= 0) {
          let event;
          try {
            if (!buffer.startsWith("data: ")) throw Error();
            event = JSON.parse(buffer.slice(6,boundary));
          } catch {
            throw Error("生成响应格式异常，请检查稿件状态后重试。");
          }
          buffer = buffer.slice(boundary+2);
          if (event.started) {
            model.started = true;
            if (preview) $("stream-cancel").disabled = false;
            renderStatus();
          }
          if (event.error) throw Error(event.error);
          if (event.result) return event.result;
          if (event.delta && showEdits) showEdits(event.delta);
          else if (event.delta) $("stream-text").append(document.createTextNode(event.delta));
        }
      }
    } finally { reader.releaseLock(); }
  }
  finally {
    if (preview) { liveStream = null; $("stream-cancel").disabled = true; }
    if (ticket) delete ticket.model;
    else foregroundModel = null;
    renderStatus();
  }
}
async function stopModel(model) {
  if (!model?.started || model.stopping) return;
  model.stopping = true;
  renderStatus();
  try { await request("action/cancel-stream", {stream_id:model.id}, {project:model.project}); }
  catch (error) {
    model.stopping = false;
    if (currentModel() === model) status(error.message, true);
  }
}
$("stream-cancel").onclick = () => stopModel(liveStream);
$("stop-generation").onclick = () => stopModel(currentModel());
function modelTask(working, operation) {
  return task(working, operation, {trackProgress:true});
}
async function task(working, operation, {trackProgress=false} = {}) {
  if (busy) return;
  busy = true;
  updateButtons();
  clearPreviousError();
  foregroundProgress = working;
  if (working) status(working);
  const startVersion = statusVersion;
  let requestNumber = 0;
  async function pollProgress() {
    const version = statusVersion, number = ++requestNumber, owner = project;
    try {
      const progress = await request("progress");
      if (refreshProgress === pollProgress && number === requestNumber && owner === project && version === statusVersion) {
        foregroundProgress = ["writer","reviewer","commentator"].includes(progress.stage) && progress.message
          ? statusText(progress.message) : latestStatus.message;
        renderStatus();
      }
    } catch {}
  }
  refreshProgress = trackProgress ? pollProgress : null;
  const poll = trackProgress ? setInterval(pollProgress, 700) : null;
  try {
    await operation();
    if (working && statusVersion === startVersion) status("就绪。");
  } catch (error) { status(error.message || "操作失败。", true); }
  finally {
    clearInterval(poll);
    refreshProgress = null;
    foregroundProgress = null;
    renderStatus();
    busy = false;
    updateButtons();
    void drainProjectSaves();
    void autosaveTick();
  }
}
let displayedLocation = null;
function restoreDesktop(saved) {
  if (typeof saved.stream === "boolean") $("stream-enable").checked = saved.stream;
  if (saved.inspector) $("workspace").style.setProperty("--inspector-width", saved.inspector + "px");
  if (saved.letter) $("commentary-reading").style.setProperty("--letter-width", saved.letter + "px");
  if (saved.discussion) $("commentary-section").style.setProperty("--discussion-width", saved.discussion + "px");
}
function rememberPage(value) {
  try { sessionStorage.setItem(location.pathname, JSON.stringify(value)); } catch {}
}
function previousPage() {
  try { return JSON.parse(sessionStorage.getItem(location.pathname)); } catch { return null; }
}
async function load(number = null, version = null, start = false, target = project) {
  if (draft && (start || number !== active || version !== draft.id)) await stageNotes();
  if (!start) return readEditor(number, version, target);
  const opening = !displayedLocation;
  const page = opening && previousPage();
  target = page?.project || target;
  const resume = opening && !page?.project;
  const old = editor;
  const conflict = $("project-conflict");
  conflict.hidden = true;
  let next;
  try {
    next = old && !old.closed && target === old.id ? old : await openEditorSession(target, opening, resume);
  } catch (error) {
    if (!error.occupied) throw error;
    conflict.textContent = error.message;
    conflict.hidden = false;
    if (old && !state.removed) {
      if (!$("project-settings").open) openEditor("project-settings", "project-select");
      throw error;
    }
    next = null;
  }
  try {
    const unavailable = await readEditor(number, version, next?.id || "", true, page, resume && !!next);
    editor = next;
    if (old && old !== next) old.release();
    if (!conflict.hidden) openEditor("project-settings", "project-select");
    return unavailable;
  } catch (error) {
    if (next && next !== old) next.release();
    throw error;
  }
}
async function readEditor(number, version, target, start=false, page=null, restore=false) {
  let workspace = null, saved = null, unavailable = false;
  if (start) {
    const initial = await readState({project:target, ...(restore ? {resume:1} : {})});
    if (initial.project_id !== target) throw Error("项目已不可用，请刷新后重试。");
    target = initial.project_id;
    number = initial.chapters[0]?.number ?? null;
    saved = page || initial.desktop;
    unavailable = Boolean(saved?.project && saved.project !== target);
    const resume = saved?.project === target && initial.chapters.some(item => item.number === saved.chapter);
    if (resume) {
      number = saved.chapter;
      version = saved.version ?? null;
    }
    workspace = initial.workspace;
    if (workspace && (!resume || (initial.workspace_dirty && !page))) {
      number = workspace.active;
      version = workspace.version;
    }
  }
  const params = {project:target};
  if (number !== null) params.number = number;
  if (version !== null) params.version = version;
  if (page) params.refresh = 1;
  const next = await readState(params);
  if (next.project_id !== target) throw Error("项目已不可用，请刷新后重试。");
  // Commit the project and its editor together, only after both reads succeed.
  if (target !== project || number !== active || next.draft?.id !== draft?.id || start) clearBodySelection();
  state = next;
  if (target !== project) {
    chapterAction = null;
    $("comment-history").value = "all";
  }
  project = target;
  if (start) {
    paintFonts(state.fonts);
    paintNightPalette(state.night_palette);
    if (state.night_mode !== undefined) setNight(state.night_mode);
    if (saved) restoreDesktop(saved);
  }
  active = number;
  if (!liveStream && streamOwner && (streamOwner.project !== project || streamOwner.chapter !== active)) {
    closeStreamPreview();
    $("stream-text").textContent = "";
    streamOwner = null;
  }
  paint();
  if (workspace && state.workspace) restoreWorkspace(state.workspace,
    state.workspace.active === active && state.workspace.version === (draft?.id ?? null));
  const chapter = state.chapters.find(item => item.number === active);
  // Follow new revisions on restart unless the reader explicitly chose an older draft.
  const history = draft && draft.id !== chapter?.latest ? draft.id : null;
  displayedLocation = {project, chapter:active, version:history};
  if (target) rememberPage(displayedLocation);
  if (start) {
    if ($("project-settings").open) $("project-settings").close();
    switchPanel("body");
  }
  return unavailable;
}
function notesChanged() {
  return $("notes").value !== (draft?.note_draft ?? notesBaseline);
}
function paintNoteStatus() {
  const hint = $("note-state");
  hint.hidden = !draft || (!notesChanged() && draft.note_draft == null);
  hint.textContent = notesChanged() ? "切换稿件时将暂存这份记录。" :
    "已恢复本稿的暂存记录。点击「保存记录」或「确认定稿」后才会写入正式台账。";
}
$("notes").oninput = paintNoteStatus;
async function stageNotes() {
  if (!draft || !notesChanged()) return;
  const notes = $("notes").value === notesBaseline ? null : $("notes").value;
  await action("stage-notes", {...ledgerTarget(), notes});
  draft.note_draft = notes;
  if (state.workspace?.version === draft.id) state.workspace.notes = $("notes").value;
  paintNoteStatus();
}
function ledgerNotes() {
  if (draft?.approved || draft?.notes_saved || draft?.notes) return draft.notes;
  return aiFeatures().review ? draft?.report?.notes ?? "" : "";
}
function paint() {
  paintSaveFailure();
  $("build-version").textContent = state.build_version;
  $("project-tag").textContent = state.project_name || "无项目";
  $("project-select").replaceChildren();
  if (!project) $("project-select").append(option("", "请选择未打开的项目"));
  for (const entry of state.projects) {
    const option = el("option", entry.name);
    option.value = entry.id;
    $("project-select").append(option);
  }
  $("project-select").value = project;
  if (project !== displayedLocation?.project || $("export-range").dataset.layout !== (state.layout ?? "") ||
      $("export-start").options.length !== state.chapters.length) {
    $("export-range").value = "all";
    $("export-range").dataset.layout = state.layout ?? "";
    setChapterBounds("export", state.chapters);
  }
  updateExport();
  if (!$("profiles").children.length) buildProfiles();
  paintAiFeatures();
  $("rules").value = rulesBaseline = state.rules;
  $("style").value = styleBaseline = state.style;
  $("review_requirements").value = reviewBaseline = state.review_requirements || "";
  $("review-ai-style").checked = Boolean(state.review_ai_style);
  $("save-directory").value = state.save_directory;
  $("project-path-label").hidden = state.native_project_picker;
  $("directory-state").textContent = project ? "点击「保存项目到本地」将在此目录写入项目文件。" : "";
  $("auto-review").checked = state.auto_review !== false;
  $("commentator-persona").value = personaBaseline = state.commentator_persona || "";
  $("comment-reply").value = "";
  paintCommentRange();
  paintCommentary();
  const chapter = state.chapters.find(item => item.number === active);
  showNextPlan();
  draft = state.draft ?? null;
  paintNavigation(chapter);
  paintChapterList();
  $("number").value = chapter ? displayed(active) : (displayed(state.chapters.at(-1)?.number) ?? 0) + 1;
  for (const id of ["title", "goal", "tags", "refs", "pacing"]) $(id).value = chapter?.[id] ?? "";
  if (chapter) $("refs").value = chapter.refs.replace(/\d+/g, id => displayed(Number(id)));
  insertingChapter = false;
  cardBaseline = JSON.stringify(cardInput());
  paintCardStatus();
  paintVersionPicker();
  $("body").value = draft?.body ?? "";
  bodyBaseline = $("body").value;
  paintVersionTools();
  $("instruction").value = "";
  $("override").checked = Boolean(state.manual_accept);
  notesBaseline = ledgerNotes();
  $("notes").value = draft?.note_draft ?? notesBaseline;
  paintReview();
  paintManuscript();
  paintChat();
}
function paintVersionPicker() {
  const canon = state.chapters.find(chapter => chapter.number === active)?.canon;
  const {review} = aiFeatures();
  $("version").replaceChildren();
  for (const item of state.versions ?? []) {
    const label = item.id === canon ? " · 当前定稿" : item.approved ? " · 历史定稿" :
      review ? item.reviewed ? " · 已审" : " · 未审" : "";
    const option = el("option", "稿件 #" + item.id + label);
    option.value = item.id;
    $("version").append(option);
  }
  if (draft) $("version").value = draft.id;
  else $("version").append(el("option", "暂无稿件"));
}
function paintChapterList() {
  const {review} = aiFeatures();
  $("chapters").replaceChildren();
  for (const item of state.chapters) {
    const stale = review && item.stale;
    const final = item.canon && item.canon === item.latest && !stale;
    const reviewing = review && (item.latest_reviewed || (stale && item.canon === item.latest));
    const phase = final ? "定稿" : reviewing ? "审稿中" : "草稿";
    const button = el("button", undefined, "chapter" + (item.number === active ? " selected" : ""));
    button.title = "第 " + displayed(item.number) + " 章 · " + item.title + " · " + phase + (stale ? "（待复核）" : "")
      + (item.canon && item.latest !== item.canon ? " · 当前定稿 #" + item.canon : "");
    button.setAttribute("aria-label",button.title);
    button.setAttribute("aria-current",item.number === active ? "true" : "false");
    button.append(el("i",undefined,"dot " + (final ? "final" : reviewing ? "review" : "")),
      el("span",String(displayed(item.number)).padStart(2,"0"),"chapter-no"),el("span",item.title,"chapter-name"));
    button.onclick = () => navigateChapter(item.number);
    const row = el("div", undefined, "chapter-row" + (item.number === active ? " selected" : ""));
    row.title = button.title;
    const menu = el("button", "···", "chapter-more");
    menu.setAttribute("aria-label", "第 " + displayed(item.number) + " 章的章节操作");
    menu.setAttribute("aria-haspopup", "true");
    menu.onclick = () => openChapterMenu(item, menu);
    row.append(button, menu);
    $("chapters").append(row);
  }
  if (!state.chapters.length) $("chapters").append(el("p", "还没有章节。", "hint"));
  $("chapter-search").oninput();
}
let reviewChoices = {key:"", cards:new Map()};
function paintReview() {
  const report = draft?.report;
  const key = JSON.stringify([project, draft?.id, report?.issues]);
  if (reviewChoices.key !== key) reviewChoices = {key, cards:new Map()};
  $("issues").replaceChildren();
  const changes = draft?.review_changes || {};
  const hint = $("approval-hint");
  hint.hidden = !changes.preferences && !changes.evidence;
  hint.textContent = changes.evidence ? "审稿依据已变化。请重新审稿，或勾选人工接受后定稿。" :
    changes.preferences ? changes.preferences.join("、") + "已变更，旧审稿仍可参考。" +
      (report.issues.length ? "仍有审稿问题需要处理。" : "可以直接定稿。") : "";
  $("review-state").textContent = !report ? "未审" : changes.evidence ? "审稿已过期" : changes.preferences ? "旧审稿设置" :
    report.issues.length ? report.issues.length + " 个问题" : "未报告问题";
  $("review-state").className = "badge" + (report && (!draft.current_review || report.issues.length) ? " warn" : "");
  if (!report) {
    const empty = el("div",undefined,"empty-review");
    empty.append(el("strong","尚无审稿意见"),el("p",draft ? "审查当前版本后，可在稿纸中定位问题。" : "保存正文版本后，即可开始审稿。"));
    $("issues").append(empty);
    return;
  }
  if (report.skipped_refs?.length) $("issues").append(el("p", "本次未核对第 " + report.skipped_refs.join("、") + " 章，审稿时没有可用的引用稿件。", "hint"));
  if (changes.preferences) $("issues").append(el("p", "此报告按旧设置生成，已变更的项目包括" + changes.preferences.join("、") + "。", "hint"));
  if (changes.evidence) $("issues").append(el("p", "正文或审稿依据已变化，请重新审稿或在台账中勾选人工接受。", "hint"));
  const summary = el("details", undefined, "review-summary");
  summary.open = reviewChoices.summaryOpen ?? true;
  summary.ontoggle = () => {
    if (summary.isConnected && reviewChoices.key === key) reviewChoices.summaryOpen = summary.open;
  };
  summary.append(el("summary", "审稿总评"));
  const meta = [report.model, report.draft_characters && "正文 " + report.draft_characters + " 字符"].filter(Boolean);
  if (meta.length) summary.append(el("p", meta.join(" · "), "hint"));
  for (const [field, title] of [["logic","章内逻辑"],["pacing","行文节奏"],["ai_style","疑似 AI 痕迹"]]) {
    if (report[field]) {
      const section = el("section", undefined, "issue");
      section.append(el("h3", title), el("p", report[field]));
      summary.append(section);
    }
  }
  if (summary.children.length > 1) $("issues").append(summary);
  if (!report.issues.length) $("issues").append(el("p", "本次审稿未报告问题。可继续人工复读正文。", "hint"));
  report.issues.forEach((issue, index) => {
    const box = el("article", undefined, "issue");
    box.id = "issue-" + index;
    box.tabIndex = -1;
    const heading = el("div", undefined, "issue-heading");
    const toggle = el("button", "#" + (index+1) + "　" + issue.severity + " · " + issue.kind, "issue-toggle");
    toggle.id = "issue-toggle-" + index;
    const decision = el("span", undefined, "issue-decision");
    const ignore = el("button", "忽略", "quiet");
    const adopt = el("button", "√采用", "quiet");
    const fold = el("div", undefined, "issue-fold");
    const clip = el("div");
    const details = el("div", undefined, "issue-details");
    fold.append(clip);
    clip.append(details);
    details.id = "issue-details-" + index;
    toggle.setAttribute("aria-controls", details.id);
    const card = reviewChoices.cards.get(index) ?? {expanded:true, decision:""};
    reviewChoices.cards.set(index, card);
    function syncCard() {
      toggle.setAttribute("aria-expanded", String(card.expanded));
      fold.inert = !card.expanded;
      decision.hidden = !card.decision;
      decision.textContent = card.decision === "adopted" ? "已采用" : card.decision === "ignored" ? "已忽略" : "";
      ignore.textContent = card.decision === "ignored" ? "取消忽略" : "忽略";
      ignore.setAttribute("aria-pressed", String(card.decision === "ignored"));
      adopt.title = card.decision === "adopted" ? "取消采用" : "采用这条建议";
      adopt.setAttribute("aria-pressed", String(card.decision === "adopted"));
    }
    toggle.onclick = () => { card.expanded = !card.expanded; syncCard(); };
    function decide(next) {
      card.decision = card.decision === next ? "" : next;
      card.expanded = !card.decision;
      syncCard();
      paintManuscript();
    }
    ignore.onclick = () => decide("ignored");
    adopt.onclick = () => decide("adopted");
    syncCard();
    heading.append(toggle, decision, ignore, adopt);
    details.append(el("p", issue.reason), el("p", "建议：" + issue.suggestion));
    box.append(heading, fold);
    if (issue.draft_quote) {
      const quote = el("p", (issue.draft_verified ? "草稿引文｜" : "草稿引文未找到｜") + issue.draft_quote, "quote");
      const locate = el("button", "⌖ 定位", "locate");
      locate.type = "button";
      locate.title = "跳转到正文并选中这段引文；重复引文可再次点击定位下一处";
      locate.onmousedown = event => event.preventDefault();
      locate.onclick = () => locateQuote(issue.draft_quote);
      quote.append(locate);
      details.append(quote);
    }
    if (issue.source_quote && !sameQuotedPlace(issue)) {
      const source = /^C(\d+)V(\d+)$/.exec(issue.source_id);
      const ref = source ? chapterLabel(source[1]) + " · 稿件 #" + source[2] : issue.source_id === "RULES" ? "故事规则" : issue.source_id === "DRAFT" ? "本章正文" : "未知出处";
      const unavailable = draft.unavailable_sources?.includes(issue.source_id);
      details.append(el("p", ref + (unavailable ? "（原稿已清理）｜" : issue.source_verified ? "｜" : "（引文未核实）｜") + issue.source_quote, "quote"));
      if (issue.source_id === "DRAFT") {
        const locateSource = el("button", "⌖ 定位本章依据", "locate");
        locateSource.onmousedown = event => event.preventDefault();
        locateSource.onclick = () => locateQuote(issue.source_quote);
        details.append(locateSource);
      }
      if (source && issue.source_verified && !unavailable) {
        const link = el("button", "⌖ 定位引用原文");
        link.onclick = () => {
          if (canNavigate()) task("读取引用……", async () => {
            await load(Number(source[1]), Number(source[2]));
            locateQuote(issue.source_quote);
          });
        };
        details.append(link);
      }
    }
    const discuss = el("button", "引用", "ref-button issue-chat-ref");
    discuss.title = "将第 " + (index + 1) + " 条审稿意见引用到创作助手聊天";
    discuss.onclick = () => addRef({kind:"issue", chapter:active, version:draft.id, index, issue}, "意见 " + (index + 1));
    details.append(discuss);
    $("issues").append(box);
  });
}
function personaName(value) {
  const name = (value || "").trim().split(/[，。；、,;\n]/u, 1)[0].replace(/^(一位|一名|一个|你是)/u, "").trim();
  return name.length > 24 ? name.slice(0, 24) + "…" : name || "文学评论者";
}
function paintPersonaLabel() {
  $("persona-label").textContent = "评论者：" + personaName(state.commentator_persona);
}
function chapterHeading(chapter) {
  const number = chapter.position ?? chapter.number;
  const prefix = /^第\s*(\d+)\s*章(?=$|[\s：:、·—-])/.exec(chapter.title);
  return prefix && Number(prefix[1]) === number ? chapter.title : "第" + number + "章 " + chapter.title;
}
function paintCommentRange() {
  const {chapters, commentary_end:end} = state;
  const select = $("comment-end");
  select.replaceChildren();
  if (!end) return;
  $("comment-start").textContent = chapterHeading(chapters[0]);
  for (let i = 0; i < end; i++) {
    const option = el("option", chapterHeading(chapters[i]));
    option.value = i + 1;
    select.append(option);
  }
  const next = chapters[end];
  if (next) {
    const gap = (next.position ?? next.number) !== end + 1;
    const label = gap ? "第" + (end + 1) + "章" : chapterHeading(next);
    const blocked = el("option", label + "（未定稿）");
    blocked.disabled = true;
    select.append(blocked);
    if (gap || chapters.length > end + 1) {
      const more = el("option", "......");
      more.disabled = true;
      select.append(more);
    }
  }
  select.value = end;
}
function commentHistoryRounds() {
  const selected = $("comment-history").value;
  return selected && selected !== "all" ? Number(selected) : (state.commentary?.messages?.length ?? 0) / 2;
}
function paintCommentBudget() {
  const profile = applied.commentator;
  const visible = Boolean(state.can_comment && profile?.configured && aiFeatures().comment);
  $("comment-budget").hidden = !visible;
  $("reply-budget").hidden = !visible || state.commentary_stale;
  if (!visible) return;
  const limit = profile.input_limit ?? 52000;
  // Backend sizes include JSON punctuation and empty input strings.
  const textSize = value => Array.from(JSON.stringify(value.trim())).length - 2;
  function show(id, size, extra) {
    $(id).dataset.over = String(size > limit);
    $(id).textContent = "预计输入 " + size + " / " + limit + " 字符" + (size > limit ? "，超出额度" : "") + extra;
  }
  show("comment-budget", state.comment_sizes[$("comment-end").value] + textSize($("commentator-persona").value),
    "。字符数与模型 token 数不同。");
  const comment = state.commentary;
  if (!comment || state.commentary_stale) return;
  const total = state.reply_costs.length - 1;
  const count = Math.min(total, commentHistoryRounds());
  const size = state.comment_sizes[comment.end_chapter ?? state.commentary_end] + state.reply_costs[count] +
    textSize($("comment-reply").value);
  const skipped = total - count;
  show("reply-budget", size, skipped ? "。本次略过前 " + skipped + " 轮，记录仍保留。" : "。");
}
$("comment-end").onchange = paintCommentBudget;
$("comment-history").onchange = paintCommentBudget;
$("comment-reply").oninput = paintCommentBudget;
$("commentator-persona").oninput = paintCommentBudget;

function paintCommentChecklist() {
  const list = $("commentary-hint");
  const chapters = state.chapters || [];
  const unfinished = chapters.filter(chapter => !chapter.canon);
  list.replaceChildren();
  function add(message, visit, done = false) {
    const node = el(visit ? "button" : "span", message, "checklist-item" + (done ? " done" : ""));
    if (visit) node.onclick = visit;
    list.append(node);
  }
  if (!chapters.length) add("先新建章节并定稿", () => $("new-card").click());
  else {
    add("定稿进度 " + (chapters.length - unfinished.length) + "/" + chapters.length + " 章",
      unfinished.length ? () => navigateChapter(unfinished[0].number) : null, state.can_comment);
    if (displayed(chapters[0].number) !== 1) add("请先新建第 1 章并定稿", () => $("new-card").click());
    else if (!state.can_comment) add("第 1 章尚未定稿", () => navigateChapter(chapters[0].number));
  }
  if (!applied.commentator?.configured) add("评论模型未配置", () => {
    // Expand before revealing the settings page so focus lands on a visible field.
    $("commentator-profile-editor").open = true;
    openSettings("config");
    $("commentator-provider").focus();
  });
  if (busy) add("正在处理，请稍候");
}
function paintCommentary() {
  const comment = state.commentary;
  paintPersonaLabel();
  $("commentary-body").textContent = comment?.body || "";
  $("commentary-letter").hidden = !comment;
  $("commentary-empty").hidden = Boolean(comment);
  $("commentary-stale-banner").hidden = !state.commentary_stale;
  $("letter-project").textContent = state.project_name || "定稿评论";
  $("letter-model").textContent = (comment?.model || "") + (comment?.end_chapter ? " · 本信读至第" + comment.end_chapter + "章" : "");
  $("letter-greeting").hidden = /^(?:亲爱的|尊敬的|作者你好|你好[，,！!])/u.test(comment?.body?.trim() || "");
  $("letter-sign").textContent = comment ? "—— " + personaName(comment.persona) : "";
  const date = $("letter-date");
  date.hidden = !Number.isInteger(comment?.created_at);
  if (!date.hidden) {
    const created = new Date(comment.created_at * 1000);
    date.dateTime = created.toISOString();
    date.textContent = created.toLocaleDateString("zh-CN", {year:"numeric", month:"long", day:"numeric"});
  }
  $("discussion-empty").hidden = Boolean(comment?.messages?.length);
  $("discussion-empty").textContent = comment ? "可就这封评论来信继续讨论。" : "收到来信后，可以在这里追问或回复。";
  $("commentary-reply-area").hidden = !comment;
  $("comment-history-label").hidden = !comment?.messages?.length;
  if (!comment?.messages?.length) $("comment-history").value = "all";
  $("commentary-discussion").replaceChildren();
  for (const message of comment?.messages || []) {
    const turn = el("div", undefined, "discussion-turn " + message.role);
    turn.append(el("strong", message.role === "user" ? "你" : "评论者"), el("p", message.content));
    $("commentary-discussion").append(turn);
  }
  $("discussion-log").scrollTop = $("discussion-log").scrollHeight;
}
$("edit-persona").onclick = () => openEditor("persona-settings", "commentator-persona");
$("close-persona").onclick = () => $("persona-settings").close();
async function savePersona() {
  if ($("commentator-persona").value !== personaBaseline) {
    const result = await action("commentator-persona", {persona:$("commentator-persona").value});
    $("commentator-persona").value = personaBaseline = state.commentator_persona = result.commentator_persona;
  }
}
async function writeThenReview(name, data) {
  const automatic = aiFeatures().review && $("auto-review").checked;
  const persona = $("commentator-persona").value, reply = $("comment-reply").value;
  const reviewEdits = reviewSettingsChanged() ? $("review_requirements").value : null;
  await stageNotes();
  const result = await action(name, data);
  if (result.unchanged) {
    status("创作助手保留了全部选段原文，未创建新版本。整段删除请手动操作。");
    return;
  }
  await load(data.number, result.version);
  if (reviewEdits !== null) $("review_requirements").value = reviewEdits;
  $("commentator-persona").value = persona;
  $("comment-reply").value = reply;
  updateButtons();
  status(automatic ? "正文已保存并显示，正在准备自动审查…" : "正文已保存并显示。");
  // Let the browser paint before issuing a separate review request. The timer
  // fallback also allows background tabs to continue without waiting for RAF.
  await new Promise(resolve => { const timer = setTimeout(resolve, 100); requestAnimationFrame(() => { clearTimeout(timer); setTimeout(resolve, 0); }); });
  if (!automatic) return;
  try {
    requireAppliedProfiles(["reviewer"]);
    status("正文已显示，正在自动审查当前版本…");
    await action("review", {number:data.number, version:result.version});
    await keepEdits(data.number, result.version);
    status("正文已保存，自动审查已完成。");
  } catch (error) {
    status("正文已保存并显示。自动审查未完成：" + error.message + " 可点击「审查当前版本」重试。", true);
  }
}
function requireSavedReviewSettings() {
  if (reviewSettingsChanged()) throw Error("审稿要求有未保存的编辑，请在审稿前保存。");
}
function requireCleanDraft() {
  if (draftChanged()) throw Error("正文有未保存的编辑，请先保存为新版本。");
  if (cardChanged()) throw Error("章节卡有未保存的编辑，请先保存章节卡。");
  if ($("rules").value !== rulesBaseline) throw Error("故事规则有未保存的编辑，请先保存规则。");
  if ($("style").value !== styleBaseline) throw Error("写作风格有未保存的编辑，请先保存风格。");
}
async function keepEdits(number, id) {
  const unsavedPersona = $("commentator-persona").value, unsavedReply = $("comment-reply").value;
  const unsavedNotes = (!draft || id === draft.id) && notesChanged() ? $("notes").value : null;
  const instruction = $("instruction").value;
  const unsavedRules = $("rules").value !== rulesBaseline ? $("rules").value : null;
  const unsavedReview = reviewSettingsChanged() ? $("review_requirements").value : null;
  const unsavedStyle = $("style").value !== styleBaseline ? $("style").value : null;
  const unsavedBody = draftChanged() ? $("body").value : null;
  const unsavedCard = cardChanged() ? cardInput() : null;
  await load(number, id);
  $("commentator-persona").value = unsavedPersona;
  $("comment-reply").value = unsavedReply;
  if (unsavedNotes !== null) $("notes").value = unsavedNotes;
  if (unsavedRules !== null) $("rules").value = unsavedRules;
  if (unsavedReview !== null) $("review_requirements").value = unsavedReview;
  if (unsavedStyle !== null) $("style").value = unsavedStyle;
  if (unsavedBody !== null) $("body").value = unsavedBody;
  if (unsavedCard) for (const [key, value] of Object.entries(unsavedCard)) $(key).value = value;
  $("instruction").value = instruction;
  paintManuscript();
}
function countWords() {
  const area = $("body"), text = area.value;
  const selected = selectedRanges.reduce((count, [start,end]) => count + [...text.slice(start,end)].length, 0);
  const latest = (state.chapters || []).reduce((n,c) => n + (c.latest_characters || 0), 0);
  const total = (state.chapters || []).reduce((n,c) => n + (c.canon_characters || 0), 0);
  const count = $("word-count");
  count.textContent = (text.match(/\p{Script=Han}/gu) || []).length + " 汉字" + (selected ? " · 选中 " + selected : "");
  count.title = "本章 " + [...text].length + " 字符 · 全书最新稿 " + latest + " 字符 · 全书已定稿 " + total + " 字符";
  count.setAttribute("aria-label", count.textContent + " · " + count.title);
  $("manual").className = draftChanged() ? "primary" : "";
}
document.addEventListener("keydown", event => {
  if (!event.ctrlKey) return;
  if (event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (!event.repeat) void queueProjectSave(true);
  } else if (!event.isComposing && event.keyCode !== 229 && !event.repeat && event.target === $("chat-input") && event.key === "Enter") {
    event.preventDefault();
    if (!busy && !chatRequest) $("chat-send").click();
  }
});
function paintVersionTools() {
  countWords();
  const versions = state.versions || [];
  const others = versions.filter(v => v.id !== draft?.id);
  $("diff-base").replaceChildren(...others.map(v => option(v.id, "稿件 #" + v.id)));
  if (draft?.parent) $("diff-base").value = draft.parent;
  $("compare").disabled = !others.length;
  hideDiff();
  $("diff-result").replaceChildren();
  $("clean-list").replaceChildren();
  const canon = state.chapters.find(c => c.number === active)?.canon;
  for (const v of versions) {
    const label = el("label"), check = el("input");
    check.type = "checkbox";
    check.value = v.id;
    check.dataset.characters = v.characters;
    check.dataset.approved = String(Boolean(v.approved));
    const name = v.id === canon ? "当前定稿 #" : v.approved ? "历史定稿 #" : "稿件 #";
    label.append(check, el("span", name + v.id + " · " + v.characters + " 字符"));
    $("clean-list").append(label);
  }
}
$("compare").onclick = () => task(null, async () => {
  if (draftChanged()) throw Error("请先将编辑后的正文保存为新版本，再进行对比。");
  const result = await action("compare", {number:active,version:draft.id,base:Number($("diff-base").value)});
  $("diff-result").replaceChildren(...result.changes.map(([kind, text]) =>
    el(kind === "delete" ? "del" : kind === "insert" ? "ins" : "span", text)));
  $("diff-result").hidden = false;
  $("hide-diff").disabled = false;
});
function hideDiff() {
  $("diff-result").hidden = true;
  $("hide-diff").disabled = true;
}
$("hide-diff").onclick = hideDiff;
$("clean-drafts").onclick = () => task(null, async () => {
  if (hasUnsavedManuscript()) throw Error("请先保存当前编辑。");
  const selected = [...$("clean-list").querySelectorAll("input:checked")];
  if (!selected.length) throw Error("请勾选要清理的版本。");
  const characters = selected.reduce((sum, c) => sum + Number(c.dataset.characters), 0);
  const finals = selected.filter(c => c.dataset.approved === "true").length;
  const removed = new Set(selected.map(c => Number(c.value)));
  const {canon} = state.chapters.find(chapter => chapter.number === active);
  let warning = finals ? "\n\n所选稿件包含 " + finals + " 个已定稿版本。对应的定稿正文和台账也将删除。" : "";
  warning += "\n这些版本的暂存台账也会删除。";
  if (removed.has(canon)) warning += "\n删除当前定稿后，本章将变为未定稿。需要手动确认定稿才能重新指定版本。";
  if (!confirm("永久删除所选 " + selected.length + " 个稿件版本，共 " + characters + " 字符？删除后无法在当前项目恢复。" + warning)) return;
  await action("clean-drafts", {number:active,versions:[...removed],confirmed:true,confirmed_final:Boolean(finals),expected_canon:canon});
  pendingRefs = pendingRefs.filter(ref => !removed.has(ref.version));
  await keepEdits(active, removed.has(draft?.id) ? null : draft?.id ?? null);
  status("所选 " + removed.size + " 个稿件版本已删除。");
});
let chapterAction = null;
let insertingChapter = false;
function openChapterMenu(chapter, anchor) {
  chapterAction = chapter;
  $("move-chapter").disabled = busy;
  const menu = $("chapter-menu"), rect = anchor.getBoundingClientRect();
  menu.style.left = Math.max(8, Math.min(rect.right + 5, window.innerWidth - 184)) + "px";
  menu.style.top = Math.max(8, Math.min(rect.top, window.innerHeight - 172)) + "px";
  $("delete-chapter").disabled = Boolean(chapter.latest);
  $("delete-chapter").textContent = chapter.latest ? "已有稿件，无法删除" : "删除空章";
  $("insert-after").disabled = displayed(chapter.number) >= 999999999;
  menu.showPopover();
}
function insertNear(offset) {
  const position = displayed(chapterAction.number) + offset;
  $("chapter-menu").hidePopover();
  return startChapterCard(position);
}
$("insert-before").onclick = () => insertNear(0);
$("insert-after").onclick = () => insertNear(1);
$("open-move-chapter").onclick = () => {
  $("chapter-menu").hidePopover();
  $("move-target").value = displayed(chapterAction.number);
  openEditor("move-chapter-dialog", "move-target");
};
$("close-move-chapter").onclick = () => $("move-chapter-dialog").close();
function changeChapterOrder(name) {
  return task(null, async () => {
    if (!chapterAction || hasUnsavedManuscript()) throw Error("请先保存当前编辑。");
    const moving = name === "move-chapter";
    const target = Number($("move-target").value), number = chapterAction.number;
    if (moving && !$("move-target").checkValidity()) throw Error("请输入有效章号。");
    const question = moving ? "移动到第 " + target + " 章？" : "删除第 " + displayed(number) + " 章空章？其他章节卡将移除此引用。历史聊天和审稿摘录仍可查看。";
    if (!confirm(question)) return;
    await action(name, {number, target, confirmed:true});
    if (moving) $("move-chapter-dialog").close();
    if (!moving && number === active) await load();
    else await keepEdits(active, draft?.id ?? null);
    status(moving ? "章节顺序已更新。" : "空章已删除。");
  });
}
$("move-chapter").onclick = () => changeChapterOrder("move-chapter");
$("delete-chapter").onclick = () => {
  $("chapter-menu").hidePopover();
  return changeChapterOrder("delete-chapter");
};
function setChapterBounds(prefix, chapters) {
  const numbers = chapters.map(c => c.position ?? c.number);
  for (const bound of ["start", "end"]) {
    const field = $(prefix + "-" + bound);
    field.replaceChildren();
    for (const number of numbers) field.append(option(number, "第 " + number + " 章"));
    field.value = (bound === "start" ? numbers[0] : numbers.at(-1)) ?? "";
    field.disabled = !numbers.length;
  }
}

function chapterRange(prefix) {
  const start = Number($(prefix + "-start").value), end = Number($(prefix + "-end").value);
  return {start, end, contains: chapter => {
    const number = chapter.position ?? chapter.number;
    return start <= number && number <= end;
  }};
}

function ledgerSearchPattern(query) {
  const terms = [...new Set(query.split(/[\s,，、]+/u).filter(Boolean))];
  if (!terms.length) return null;
  // Look ahead at each position so overlapping keywords both get highlighted.
  const literals = terms.sort((a, b) => b.length - a.length).map(term => term.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&"));
  return new RegExp("(?=(" + literals.join("|") + "))", "giu");
}

function ledgerText(text, pattern) {
  if (!pattern) return [text];
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    const start = Math.max(end, match.index), stop = match.index + match[1].length;
    if (stop <= start) continue;
    if (start > end) parts.push(text.slice(end, start));
    parts.push(el("mark", text.slice(start, stop)));
    end = stop;
  }
  if (!end) return null;
  if (end < text.length) parts.push(text.slice(end));
  return parts;
}

$("open-book-ledger").onclick = () => task("读取全书台账……", async () => {
  const {entries} = await action("book-ledger", {});
  const dialog = $("book-ledger"), query = $("ledger-query"), list = $("ledger-list");
  query.value = "";
  setChapterBounds("ledger", entries);
  function filter() {
    const range = chapterRange("ledger");
    const pattern = ledgerSearchPattern(query.value);
    list.replaceChildren();
    let count = 0;
    for (const chapter of entries) {
      if (!range.contains(chapter)) continue;
      const heading = chapterHeading(chapter);
      const titleParts = ledgerText(heading, pattern), noteParts = ledgerText(chapter.notes, pattern);
      if (!titleParts && !noteParts) continue;
      const row = el("article"), link = el("button"), notes = el("p");
      link.append(...(titleParts || [heading]));
      if (chapter.notes) notes.append(...(noteParts || [chapter.notes]));
      else {
        notes.className = "hint";
        notes.textContent = "尚无台账记录";
      }
      link.onclick = () => {
        if (busy) return;
        if (active === chapter.number && draft?.id === chapter.canon) {
          dialog.close();
          switchPanel("ledger");
          return;
        }
        if (!canNavigate()) return;
        dialog.close();
        return task("读取定稿……", async () => {
          await load(chapter.number, chapter.canon);
          switchPanel("ledger");
          status("已打开" + heading + "的定稿。");
        });
      };
      row.append(link, notes);
      list.append(row);
      count++;
    }
    list.scrollTop = 0;
    $("ledger-count").textContent = !entries.length ? "还没有定稿章节。" :
      range.start > range.end ? "起始章不能晚于结束章。" : count ? "共 " + count + " 章" : "没有匹配的台账。";
  }
  query.oninput = $("ledger-start").onchange = $("ledger-end").onchange = filter;
  dialog.onclose = () => {
    query.oninput = $("ledger-start").onchange = $("ledger-end").onchange = null;
    list.replaceChildren();
  };
  filter();
  openEditor("book-ledger", "ledger-query");
});
$("close-book-ledger").onclick = () => $("book-ledger").close();

function updateExport() {
  const scope = $("export-scope").value || "final";
  const latest = scope === "latest";
  const range = $("export-range").value === "range" ? chapterRange("export") : null;
  $("export-bounds").hidden = !range;
  const chapters = range ? state.chapters.filter(range.contains) : state.chapters;
  const skipped = chapters.filter(chapter => latest ? !chapter.latest : !chapter.canon);
  const empty = skipped.length === chapters.length;
  const notice = $("export-notice");
  notice.hidden = !empty && !skipped.length;
  notice.textContent = range && range.start > range.end ? "起始章不能晚于结束章。" : empty ? (latest ? "暂无正文可导出。" : "暂无定稿可导出。") :
    "将跳过 " + skipped.length + " 个" + (latest ? "无正文" : "未定稿") + "的章节。";
  const link = $("export");
  link.setAttribute("aria-disabled", String(empty));
  const params = new URLSearchParams({project, format:$("export-format").value || "docx", scope,
    indent:Number($("export-indent").checked), compact:Number($("export-compact").checked)});
  if (range) {
    params.set("start", range.start);
    params.set("end", range.end);
  }
  if (state.layout) params.set("layout", state.layout);
  if ($("export-split").checked) params.set("split", "1");
  link.textContent = $("export-split").checked ? "导出 ZIP" : "导出";
  link.href = "export?" + params;
  if (empty) link.removeAttribute("href");
  link.onclick = event => {
    if (empty) return event.preventDefault();
    if (!skipped.length) return;
    const titles = skipped.slice(0, 8).map(chapterHeading).join("\n");
    const more = skipped.length > 8 ? "\n另有 " + (skipped.length - 8) + " 章" : "";
    if (!confirm(notice.textContent + "\n" + titles + more + "\n\n继续导出其余章节？")) return event.preventDefault();
    params.set("omissions", state.export_omissions[scope]);
    link.href = "export?" + params;
  };
}
for (const id of ["export-format","export-scope","export-indent","export-compact",
                  "export-range","export-start","export-end","export-split"]) $(id).onchange = updateExport;
function pickedAiFeatures() {
  return {writer:$("ai-write").checked ? "write" : $("ai-chat").checked ? "chat" : "none",
    review:$("ai-review").checked, comment:$("ai-comment").checked};
}
const preferenceWrites = new Map(), preferenceRevisions = new Map();
let preferenceRevision = 0;
async function readState(params) {
  const revision = preferenceRevision;
  const result = await request("state", undefined, params);
  for (const [key, changed] of preferenceRevisions) {
    if (changed > revision || preferenceWrites.has(key)) result[key] = state[key];
  }
  return result;
}
function savePreference(key, operation, field, value, rollback, message) {
  const persisted = state[key];
  state[key] = value;
  preferenceRevisions.set(key, ++preferenceRevision);
  let pending = preferenceWrites.get(key);
  if (pending) {
    pending.value = value;
    return pending.done;
  }
  pending = {value, persisted};
  preferenceWrites.set(key, pending);
  pending.done = (async () => {
    for (;;) {
      const sent = pending.value;
      try {
        const result = await action(operation, {[field]:sent});
        pending.persisted = result[key];
        if (sent !== pending.value) continue;
        if (!busy) status(message);
      } catch (error) {
        if (sent !== pending.value) continue;
        state[key] = pending.persisted;
        rollback(pending.persisted);
        status(error.message || "设置未保存。", true);
      }
      state[key] = pending.persisted;
      preferenceRevisions.set(key, ++preferenceRevision);
      preferenceWrites.delete(key);
      void drainProjectSaves();
      return;
    }
  })();
  return pending.done;
}
function paintAiChoices({writer,review,comment}) {
  $("ai-none").checked = writer === "none";
  $("ai-chat").checked = writer === "chat";
  $("ai-write").checked = writer === "write";
  $("ai-review").checked = review;
  $("ai-comment").checked = comment;
}
function paintAiFeatures() {
  const {writer,review,comment} = aiFeatures();
  const writing = writer === "write", chatting = writer !== "none";
  paintAiChoices(aiFeatures());
  const visibility = {
    "chat-card":chatting, "chat-version":chatting, "chat-selection":chatting,
    "open-review_requirements":review, "review-results":review, "revision-form":writing,
    "open-commentary":comment, "compose-options":writing, "auto-review-option":review,
    "write-preview":writing, "generate":writing,
    "card-refs-field":writing, "stream-option":writing || comment,
    "ledger-review-hint":review, "override-option":review,
  };
  for (const [id, visible] of Object.entries(visibility)) $(id).hidden = !visible;
  for (const [role, enabled] of Object.entries({writer:chatting, reviewer:review, commentator:comment})) {
    $(role + "-profile-editor").hidden = !enabled;
    $(role + "-profile-off").hidden = enabled;
    if (!enabled) $(role + "-profile-editor").open = false;
  }
  document.documentElement.dataset.aiWriting = String(writing);
  document.documentElement.dataset.aiChat = String(chatting);
  document.documentElement.dataset.aiReview = String(review);
  paintToolPanels();
}
function paintFeatureChanges() {
  paintAiFeatures();
  paintChapterList();
  paintChapterProgress(state.chapters.find(chapter => chapter.number === active));
  paintVersionPicker();
  const followLedger = !notesChanged() && draft?.note_draft == null;
  notesBaseline = ledgerNotes();
  if (followLedger) $("notes").value = notesBaseline;
  paintManuscript();
  updateButtons();
}
for (const id of ["ai-none","ai-chat","ai-write","ai-review","ai-comment"]) $(id).onchange = () => {
  const saved = savePreference("ai_features", "ai-features", "features", pickedAiFeatures(), paintFeatureChanges, "AI 功能已保存。");
  paintFeatureChanges();
  return saved;
};
const fontChoices = {
  song:["宋体", "var(--serif)"],
  sans:["无衬线（微软雅黑）", '"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif'],
  kai:["楷体", 'KaiTi,"Kaiti SC","STKaiti",var(--serif)'],
  fang:["仿宋", 'FangSong,"STFangsong",var(--serif)'],
  mono:["等宽", 'Consolas,"Noto Sans Mono CJK SC",monospace']
};
const fontDefaults = {
  body:{family:"song",size:17,line_height:2.05},
  chat:{family:"sans",size:14,line_height:1.6},
  comment:{family:"song",size:17,line_height:2}
};
for (const area of Object.keys(fontDefaults)) {
  $("font-" + area).replaceChildren(...Object.entries(fontChoices).map(([key,[label]]) => option(key,label)));
}
function pickedFonts() {
  return Object.fromEntries(Object.keys(fontDefaults).map(area => [area, {
    family:$("font-" + area).value,
    size:Number($("size-" + area).value),
    line_height:Number($("line-" + area).value)
  }]));
}
function previewFonts() {
  for (const [area, value] of Object.entries(pickedFonts())) {
    const style = $("font-preview-" + area).style, fallback = fontDefaults[area];
    style.fontFamily = fontChoices[value.family][1];
    style.fontSize = (value.size >= 10 && value.size <= 48 ? value.size : fallback.size) + "px";
    style.lineHeight = value.line_height >= 1 && value.line_height <= 4 ? value.line_height : fallback.line_height;
  }
}
function applyFontStyles(fonts) {
  for (const [area, fallback] of Object.entries(fontDefaults)) {
    const {family,size,line_height} = {...fallback, ...fonts?.[area]};
    document.documentElement.style.setProperty("--" + area + "-family", fontChoices[family][1]);
    document.documentElement.style.setProperty("--" + area + "-size", size + "px");
    document.documentElement.style.setProperty("--" + area + "-line", String(line_height));
  }
  syncMarks();
}
function paintFonts(fonts) {
  for (const [area, fallback] of Object.entries(fontDefaults)) {
    const {family,size,line_height} = {...fallback, ...fonts?.[area]};
    $("font-" + area).value = family;
    $("size-" + area).value = size;
    $("line-" + area).value = line_height;
  }
  previewFonts();
  applyFontStyles(fonts);
}
for (const area of Object.keys(fontDefaults)) {
  for (const field of ["font", "size", "line"]) $(field + "-" + area).oninput = () => {
    const fonts = pickedFonts();
    previewFonts();
    if (Object.values(fonts).some(({size,line_height}) =>
      !Number.isInteger(size) || size < 10 || size > 48 || !(line_height >= 1 && line_height <= 4))) return;
    applyFontStyles(fonts);
    return savePreference("fonts", "fonts", "fonts", fonts, paintFonts, "字体设置已保存。");
  };
}
const nightColors = ["forest","charcoal","blue","coffee"];
function paintNightPalette(palette = "forest") {
  document.documentElement.dataset.nightPalette = palette;
  $("night-preview").dataset.color = palette;
  for (const color of nightColors) $("night-" + color).setAttribute("aria-pressed", String(color === palette));
}
for (const palette of nightColors) $("night-" + palette).onclick = () => task("保存夜间颜色……", async () => {
  paintNightPalette(palette);
  try {
    const result = await action("night-palette", {palette});
    state.night_palette = result.palette;
    status("夜间颜色已保存。");
  } catch (error) {
    paintNightPalette(state.night_palette);
    throw error;
  }
});
function setNight(night) {
  document.documentElement.dataset.theme = night ? "night" : "day";
  $("theme-label").textContent = $("theme-toggle").title = night ? "常规模式" : "夜晚模式";
  $("theme-toggle").setAttribute("aria-pressed", String(night));
}
try { setNight(localStorage.getItem("novel-workshop-theme") === "night"); } catch { setNight(false); }
$("theme-toggle").onclick = () => {
  const night = document.documentElement.dataset.theme !== "night";
  setNight(night);
  try { localStorage.setItem("novel-workshop-theme", night ? "night" : "day"); } catch {}
  // Backend preference survives the random localhost port changing on restart.
  return savePreference("night_mode", "theme", "night", night, setNight, "显示模式已保存。");
};
$("project-rename").onclick = () => {
  $("rename-project-name").value = state.project_name;
  $("rename-project-dialog").showModal();
  $("rename-project-name").focus();
};
$("cancel-rename").onclick = () => $("rename-project-dialog").close();
$("confirm-rename").onclick = () => task("重命名项目…", async () => {
  const {name} = await action("rename-project", {name:$("rename-project-name").value});
  state.project_name = name;
  state.projects.find(entry => entry.id === project).name = name;
  $("project-tag").textContent = $("letter-project").textContent = name;
  for (const option of $("project-select").options) {
    if (option.value === project) option.textContent = name;
  }
  $("rename-project-dialog").close();
  status("项目已重命名；保存文件使用新名称。");
});
const AUTOSAVE_MS = 30 * 60 * 1000;
const autosaveDue = new Map(), savingProjects = new Set(), savedWorkspaces = new Map();
document.addEventListener("input", () => {
  if (savedWorkspaces.has(project)) $("autosave-state").textContent = "当前有编辑待自动保存";
});
async function autosaveTick() {
  if (!project || !state.projects || savingProjects.has(project)) return;
  if (!autosaveDue.has(project)) autosaveDue.set(project, Date.now() + AUTOSAVE_MS);
  if (Date.now() < autosaveDue.get(project)) return;
  if (busy) { $("autosave-state").textContent = "自动保存已到时间，等待当前操作完成…"; return; }
  if ($("new-project-dialog").open || $("rename-project-dialog").open) return;
  const savingProject = project;
  savingProjects.add(project);
  const captured = captureWorkspace();
  $("autosave-state").textContent = "正在自动保存…";
  try {
    const idsByPosition = new Map(state.chapters.map(c => [c.position ?? c.number, c.number]));
    const refChapters = Object.fromEntries((captured.refs.match(/[0-9]+/g) || [])
      .map(ref => [ref, idsByPosition.get(Number(ref)) ?? null]));
    const result = await action("autosave", {workspace:captured, ref_chapters:refChapters});
    autosaveDue.set(savingProject, Date.now() + AUTOSAVE_MS);
    savedWorkspaces.set(savingProject, true);
    if (savingProject !== project) return;
    $("autosave-state").textContent = JSON.stringify(captured) !== JSON.stringify(captureWorkspace()) ? "快照已保存，随后编辑待保存" : statusText(result.skipped ? "内容无变化，保留最近两份自动保存" : "自动保存完成：" + result.path + (result.notice ? "。" + result.notice : ""));
  } catch (error) {
    // A failed save never causes a write/review retry or removes editor content.
    autosaveDue.set(savingProject, Date.now() + 60000);
    if (savingProject === project) $("autosave-state").textContent = "自动保存失败：" + error.message + " 一分钟后重试";
  } finally {
    savingProjects.delete(savingProject);
    void drainProjectSaves();
  }
}
setInterval(autosaveTick, 1000);
function paintCardStatus() {
  const changed = cardChanged();
  const unsaved = active === null || changed;
  $("card-trigger-dirty").hidden = !project || !unsaved;
  $("card-dialog-chapter").textContent = (active !== null ? "" : insertingChapter ? "插入新章 · " : "新建章节 · ") +
    "第 " + $("number").value + " 章";
  const hint = $("card-save-hint");
  hint.textContent = !project ? "请先选择项目。" : busy ? "正在处理…" : unsaved ? "尚未保存" : "已保存";
  hint.dataset.dirty = String(unsaved && !busy);
  $("save-card").disabled = busy || !project;
}
function paintCardTags() {
  const tags = $("tags").value.trim().split(/[,，、\s]+/u).filter(Boolean);
  $("card-tags").replaceChildren(...[...new Set(tags)].map(tag => el("span", tag, "tag-chip")));
}
for (const field of ["title","goal","pacing","tags","refs"]) $(field).oninput = () => {
  paintCardStatus();
  if (field === "tags") paintCardTags();
};
function openChapterCard() {
  paintCardStatus();
  paintCardTags();
  openEditor("card-editor", active === null ? "title" : "goal");
}
$("open-card-editor").onclick = openChapterCard;
$("close-card-editor").onclick = () => $("card-editor").close();
function startChapterCard(position = null, plan = null) {
  if (!canNavigate()) return;
  return task("打开新章节卡……", async () => {
    await load();
    if (position !== null) {
      $("number").value = position;
      insertingChapter = true;
      $("chapter-number").textContent = "第 " + position + " 章";
      cardBaseline = JSON.stringify(cardInput());
    }
    if (plan) {
      $("title").value = plan.title;
      $("goal").value = plan.goal;
      $("next-title").value = $("next-goal").value = "";
    }
    switchPanel("body");
    openChapterCard();
    status("填写并保存新的章节卡。");
  });
}
$("new-card").onclick = () => startChapterCard();
$("version").onchange = () => {
  const target = Number($("version").value);
  if (!canNavigate()) { $("version").value = draft.id; return; }
  task("读取稿件版本……", async () => { await load(active, target); status("已打开稿件 #" + target + "。"); });
};
const nextPlans = new Map();
let planProject = null;
function nextPlan() { return {title:$("next-title").value, goal:$("next-goal").value}; }
function showNextPlan() {
  if (planProject === project) return;
  if (planProject) nextPlans.set(planProject, nextPlan());
  planProject = project;
  const plan = nextPlans.get(project);
  $("next-title").value = plan?.title || "";
  $("next-goal").value = plan?.goal || "";
}
$("use-next").onclick = () => {
  const plan = nextPlan();
  if (plan.title || plan.goal) return startChapterCard(null, plan);
};
function captureWorkspace() {
  const value = {active, version:draft?.id ?? null, override:$("override").checked};
  for (const key of ["number", "title", "goal", "tags", "refs", "body", "notes", "instruction", "rules", "style", "pacing", "review_requirements"])
    value[key] = $(key).value;
  value.next_plan = nextPlan();
  if (active === null && insertingChapter) value.insert_chapter = true;
  if ($("chat-input").value || pendingRefs.length) value.chat_composer = {epoch: conversation().epoch, text:$("chat-input").value, refs:[...pendingRefs]};
  value.commentator_persona = $("commentator-persona").value;
  value.comment_reply = $("comment-reply").value;
  return value;
}
function restoreWorkspace(value, sameDraft) {
  if (value.next_plan && !nextPlans.has(project)) {
    $("next-title").value = value.next_plan.title;
    $("next-goal").value = value.next_plan.goal;
  }
  if (value.chat_composer?.epoch === conversation().epoch && !composers.has(project)) {
    $("chat-input").value = value.chat_composer.text;
    pendingRefs = value.chat_composer.refs;
    paintPending();
  }
  for (const key of ["rules", "style", "review_requirements"]) $(key).value = value[key] ?? "";
  if (sameDraft) {
    for (const key of ["title", "goal", "tags", "refs", "body", "notes", "instruction"])
      $(key).value = value[key] ?? "";
    if (value.pacing !== undefined) $("pacing").value = value.pacing;
    insertingChapter = active === null && value.insert_chapter === true;
    if (insertingChapter && /^[1-9][0-9]{0,8}$/.test(value.number)) {
      $("number").value = value.number;
      $("chapter-number").textContent = "第 " + value.number + " 章";
      cardBaseline = JSON.stringify({...JSON.parse(cardBaseline), number:Number(value.number)});
    }
    paintCardStatus();
  }
  $("commentator-persona").value = value.commentator_persona ?? state.commentator_persona ?? "";
  $("comment-reply").value = value.comment_reply ?? "";
  paintManuscript();
}
$("project-select").onchange = () => {
  const next = $("project-select").value;
  if (!canNavigate()) { $("project-select").value = project; return; }
  task("打开项目……", async () => {
    try { await load(null, null, true, next); }
    finally { $("project-select").value = project; }
    status("已打开项目：" + state.project_name);
  });
};
$("project-new").onclick = () => {
  if (!canNavigate()) return;
  $("new-project-hint").textContent = "";
  $("new-project-dialog").showModal();
  $("project-name").focus();
};
$("cancel-project").onclick = () => $("new-project-dialog").close();
for (const id of ["project-name","project-directory"]) $(id).onkeydown = event => {
  if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); $("create-project").click(); }
};
$("create-project").onclick = () => {
  const name = $("project-name").value.trim(), directory = $("project-directory").value.trim();
  if (!name || !directory) {
    $(name ? "project-directory" : "project-name").focus();
    $("new-project-hint").textContent = name ? "请填写本地保存目录。" : "请填写项目名称。";
    return;
  }
  return task("新建项目……", async () => {
    $("new-project-hint").textContent = "";
    await stageNotes();
    let result;
    try { result = await action("new-project", {name,directory}); }
    catch (error) { $("new-project-hint").textContent = error.message; throw error; }
    $("new-project-dialog").close();
    $("project-name").value = $("project-directory").value = "";
    await load(null, null, true, result.project);
    status("已新建项目：" + state.project_name);
  });
};
$("apply-directory").onclick = () => task("设置保存目录……", async () => {
  const result = await action("save-directory", {directory:$("save-directory").value});
  state.save_directory = result.directory;
  $("save-directory").value = result.directory;
  status("本项目已保存到：" + result.directory + "。以后自动保存也使用此目录，旧目录保留恢复副本。");
});
$("override").onchange = () => task(null, async () => {
  const enabled = $("override").checked;
  try {
    const result = await action("manual-accept", {enabled});
    state.manual_accept = result.manual_accept;
  } finally {
    $("override").checked = Boolean(state.manual_accept);
  }
});
$("auto-review").onchange = () => {
  const enabled = $("auto-review").checked;
  task("保存自动审查设置…", async () => {
    try {
      const result = await action("auto-review", {enabled});
      state.auto_review = result.auto_review;
      status(enabled ? "已开启自动审查：正文先显示，再审查。" : "已关闭自动审查：生成或改稿后只显示正文。");
    } catch (error) { $("auto-review").checked = state.auto_review !== false; throw error; }
  });
};
$("save-commentator-persona").onclick = () => task("保存评论者人设…", async () => {
  await savePersona();
  paintPersonaLabel();
  if ($("persona-settings").open) $("persona-settings").close();
  status("评论者人设已保存，下次生成评论时生效。");
});
$("comment").onclick = () => {
  if (state.commentary && !confirm("重新评论会替换当前评论及其对话，是否继续？")) return;
  modelTask("正在评论现有定稿……", async () => {
    requireAppliedProfiles(["commentator"]);
    await savePersona();
    const result = await action("comment", {end_chapter:Number($("comment-end").value)});
    state.commentary = result.commentary;
    state.commentary_token = result.commentary_token;
    state.reply_costs = result.reply_costs;
    state.commentary_stale = false;
    $("comment-reply").value = "";
    paintCommentary();
    status("定稿评论已完成。");
  });
};
$("send-comment-reply").onclick = () => modelTask("评论者正在回复…", async () => {
  requireAppliedProfiles(["commentator"]);
  const reply = $("comment-reply").value.trim();
  if (!reply) throw Error("请填写回复内容。");
  const result = await action("comment-reply", {reply, history_rounds:commentHistoryRounds(), commentary_token:state.commentary_token});
  state.commentary = result.commentary;
  state.commentary_token = result.commentary_token;
  state.reply_costs = result.reply_costs;
  $("comment-reply").value = "";
  paintCommentary();
  status("评论者已回复，对话已保存。");
});
$("delete-comment").onclick = () => {
  $("comment-menu").open = false;
  if (!state.commentary || !confirm("确定删除当前评论及其全部对话吗？删除后无法在本项目中恢复，小说正文和评论者人设不受影响。")) return;
  task("删除评论…", async () => {
    await action("delete-comment", {confirmed:true, commentary_token:state.commentary_token});
    state.commentary = null;
    state.commentary_token = "";
    state.commentary_stale = false;
    $("comment-reply").value = "";
    paintCommentary();
    status("当前评论及对话已删除。");
  });
};
$("project-delete").onclick = () => {
  if (!project || !confirm("删除项目「" + state.project_name + "」？它会从项目列表移除；建议先保存项目文件。")) return;
  task("删除项目……", async () => {
    await stageNotes();
    const result = await action("delete-project", {confirm_name:state.project_name});
    state.removed = true;
    await load(null, null, true, result.project);
    status("项目已删除。本机仍保留恢复用的数据副本。");
  });
};
const projectSaveFailures = new Map();
function paintSaveFailure() {
  const notice = $("project-save-error");
  notice.textContent = projectSaveFailures.get(project) || "";
  notice.hidden = !notice.textContent;
}
let saveMessageTimer;
const projectSaves = [];
function saveMessage(message, error = false) {
  const notice = $("save-status");
  clearTimeout(saveMessageTimer);
  notice.textContent = message;
  notice.dataset.tone = error ? "error" : "normal";
  notice.hidden = false;
  if (notice.showPopover) {
    const rect = $("status").getBoundingClientRect();
    notice.style.top = rect.bottom + 4 + "px";
    notice.style.right = Math.max(8, window.innerWidth - rect.right) + "px";
    if (!notice.matches(":popover-open")) notice.showPopover();
  }
  saveMessageTimer = setTimeout(() => {
    notice.hidePopover?.();
    notice.hidden = true;
  }, 2000);
}
function queueProjectSave(shortcut) {
  projectSaves.push({shortcut, owner:displayedLocation?.project});
  return drainProjectSaves();
}
// Capture the editor after earlier operations finish, including any newly created version.
async function drainProjectSaves() {
  if (!projectSaves.length || busy || savingProjects.has(project) || pendingRequests.has(project) || preferenceWrites.size) return;
  busy = true;
  const focus = document.activeElement, area = $("body");
  const {selectionStart, selectionEnd, selectionDirection, scrollTop} = area;
  const initialVersion = draft?.id;
  updateButtons();
  try {
    while (projectSaves.length) {
      const {shortcut, owner} = projectSaves.shift();
      let versionFailure = "";
      try {
        if (!project) throw Error("请先选择项目。");
        if (owner && owner !== project) throw Error("项目已切换，请在原项目中重新保存。");
        if (!shortcut && $("save-directory").value.trim() !== state.save_directory)
          throw Error("请先应用修改后的保存目录。");
        await stageNotes();
        if (shortcut && area.value.trim() && (active === null || (draftChanged() && !cardChanged()))) {
          try {
            await saveManuscript();
            status("正文已保存为新版本 #" + draft.id + "。");
          } catch (error) {
            // Incomplete card fields can still be recovered from a project snapshot.
            versionFailure = "正文版本保存失败。" + error.message + " ";
          }
        }
        const workspace = captureWorkspace();
        const result = await action("save-project", {workspace});
        state.workspace = workspace;
        projectSaveFailures.delete(project);
        paintSaveFailure();
        saveMessage(versionFailure + "项目已保存：" + result.path + (result.notice || ""), Boolean(versionFailure));
      } catch (error) {
        const message = versionFailure + "项目文件保存失败。" + error.message;
        if (project && (!owner || owner === project)) {
          projectSaveFailures.set(project, message);
          paintSaveFailure();
        }
        saveMessage(message, true);
      }
    }
  } finally {
    busy = false;
    updateButtons();
    if (focus === area) {
      if (initialVersion === draft?.id) area.setSelectionRange(selectionStart, selectionEnd, selectionDirection);
      else area.setSelectionRange(selectionEnd, selectionEnd);
      area.scrollTop = scrollTop;
    }
    if (document.activeElement === document.body) focus?.focus({preventScroll:true});
    void autosaveTick();
  }
}
$("project-save").onclick = () => queueProjectSave(false);
$("project-open").onclick = () => {
  if (!canNavigate()) return;
  const pathField = $("import-project-path");
  const path = pathField.value.trim();
  const nativePicker = state.native_project_picker && !path;
  if (!nativePicker && !path) {
    pathField.focus();
    return;
  }
  if ($("project-settings").open) $("project-settings").close();
  return task(null, async () => {
    let pathToOpen = path;
    if (nativePicker) {
      try { pathToOpen = (await action("pick-project-file", {})).path; }
      catch (error) {
        $("project-path-label").hidden = false;
        openEditor("project-settings", "import-project-path");
        throw error;
      }
    }
    if (!pathToOpen) return;
    status("读取项目文件……");
    await stageNotes();
    const result = await action("import-project", {path:pathToOpen});
    pathField.value = "";
    await load(null, null, true, result.project);
    const message = result.isolated_copy ? "同名工作库与快照无法确认属于同一项目，已单独打开快照副本，原文件保留：" :
      result.used_database ? "已使用同名工作数据库：" : result.already_opened ? "已打开本机项目：" : "已读取项目：";
    status(message + state.project_name + " · " + state.save_directory);
  });
};
$("import-project-path").onkeydown = event => {
  if (event.key === "Enter" && !event.isComposing) {
    event.preventDefault();
    $("project-open").click();
  }
};
function updateReviewStatus(changes) {
  let changed = false;
  for (const chapter of state.chapters) {
    const next = Boolean(changes[chapter.canon]?.evidence);
    if (next !== chapter.stale) changed = true;
    chapter.stale = next;
  }
  if (changed) paintChapterList();
  if (draft?.report) {
    draft.review_changes = changes[draft.id] || {};
    draft.current_review = !changes[draft.id];
    paintReview();
  }
}
async function saveSetting(name, field, value) {
  const result = await action(name, {[field]:value, version:draft?.id ?? null});
  state[field] = result[field];
  if (state.workspace && field in state.workspace) state.workspace[field] = result[field];
  updateReviewStatus(result.review_changes);
  return result;
}
$("review-ai-style").onchange = () => task(null, async () => {
  try {
    const {review_ai_style: enabled} = await saveSetting("review-ai-style", "review_ai_style", $("review-ai-style").checked);
    status(enabled ? "已开启疑似 AI 痕迹审查。" : "已关闭疑似 AI 痕迹审查。");
  } finally {
    $("review-ai-style").checked = Boolean(state.review_ai_style);
  }
});
$("save-review-requirements").onclick = () => task(null, async () => {
  const field = $("review_requirements");
  field.value = reviewBaseline = (await saveSetting("review_requirements", field.id, field.value)).review_requirements;
  if ($("review_requirements-dialog").open) $("review_requirements-dialog").close();
  status("审稿要求已保存，下次审稿时生效。");
});
$("save-style").onclick = () => task(null, async () => {
  $("style").value = styleBaseline = (await saveSetting("style", "style", $("style").value)).style;
  if ($("style-dialog").open) $("style-dialog").close();
  status("写作风格已保存，将用于本项目之后的生成与改稿。");
});
$("save-rules").onclick = () => task(null, async () => {
  const {rules, affected} = await saveSetting("rules", "rules", $("rules").value);
  $("rules").value = rulesBaseline = rules;
  if ($("rules-dialog").open) $("rules-dialog").close();
  status("故事规则已保存。" + (affected ? affected + " 份审稿报告仍引用原规则。" : ""));
});
$("save-card").onclick = () => task("保存章节卡……", async () => {
  const input = cardInput();
  const saved = await action("card", cardPayload(input));
  cardBaseline = JSON.stringify(input);
  await keepEdits(saved.number, draft?.id ?? null);
  if ($("card-editor").open) $("card-editor").close();
  status("章节卡已保存。");
});
$("generate").onclick = () => task(null, async () => {
  requireCleanDraft();
  requireAppliedProfiles(["writer"]);
  if (active === null) throw Error("请先保存章节卡。");
  await prepareWriting("generate", {number:active}, "生成第 " + displayed(active) + " 章正文");
});
function cardPayload(input) {
  const card = state.chapters.find(item => item.number === active);
  const expected_card = card && Object.fromEntries(["title", "goal", "tags", "refs", "pacing"].map(key => [key, card[key]]));
  return {...input, number:active ?? input.number, display_refs:true, create:active === null, insert:insertingChapter, expected_card};
}
async function saveManuscript() {
  const body = $("body").value;
  const creating = active === null;
  if (!creating && cardChanged()) throw Error("请先保存章节卡。");
  await stageNotes();
  const result = creating ? await action("card", {...cardPayload(cardInput()), body}) :
    await action("manual", {number:active, version:draft?.id, body});
  if (creating) cardBaseline = JSON.stringify(cardInput());
  bodyBaseline = body;
  await keepEdits(result.number ?? active, result.version);
}
$("manual").onclick = () => task("保存正文版本……", async () => {
  await saveManuscript();
  status(aiFeatures().review ? "正文已保存为新版本，可点击「审查当前版本」。" : "正文已保存为新版本。");
});
$("review").onclick = () => modelTask("正在独立审稿……", async () => {
  requireCleanDraft();
  requireSavedReviewSettings();
  requireAppliedProfiles(["reviewer"]);
  await stageNotes();
  await action("review", {number:active, version:draft.id});
  await keepEdits(active, draft.id);
  status("当前版本审稿已完成。");
});
function prepareRevision(selections = [], viewOnly = false) {
  const instruction = revisionInstruction();
  const count = selections.length;
  if (!viewOnly && !count && !instruction.trim()) throw Error("请采用审稿意见或填写改稿指令。");
  const data = {number:active, version:draft.id, instruction};
  if (count === 1) data.selection = selections[0];
  if (count > 1) data.selections = selections;
  const chapter = "第 " + displayed(active) + " 章";
  const label = count ? "改写" + chapter + " · " + count + " 处选段，逐段判断是否修改" : "修改" + chapter + "全文";
  return prepareWriting(count ? "selection" : "revise", data, label + " · 底稿 #" + draft.id, viewOnly);
}
$("revision-preview").onmousedown = event => event.preventDefault();
$("revision-preview").onclick = () => task(null, () => prepareRevision(selectionReferences(), true));
$("revise").onclick = () => task(null, () => prepareRevision());
$("revise-selection").onmousedown = event => event.preventDefault();
$("revise-selection").onclick = () => task(null, () => {
  requireCleanDraft();
  const selections = selectionReferences();
  if (!selections.length) throw Error("请在正文中选中要改写的文字。按住 Ctrl 可追加选段。");
  return prepareRevision(selections);
});
function ledgerTarget() {
  const {canon, latest} = state.chapters.find(chapter => chapter.number === active);
  return {number:active, version:draft.id, approval_token:draft.approval_token,
    expected_canon:canon, expected_latest:latest, expected_review:aiFeatures().review,
    expected_notes:draft.notes, expected_approved:draft.approved, expected_notes_saved:draft.notes_saved};
}
$("save-notes").onclick = () => task(null, async () => {
  const workspace_notes = state.workspace?.version === draft.id ? state.workspace.notes : undefined;
  const result = await action("save-notes", {...ledgerTarget(), notes:$("notes").value, workspace_notes});
  $("notes").value = notesBaseline = draft.notes = result.notes;
  draft.note_draft = null;
  draft.notes_saved = 1;
  if (state.workspace?.version === draft.id) state.workspace.notes = result.notes;
  updateReviewStatus(result.review_changes);
  status("已保存稿件 #" + draft.id + " 的台账记录。");
});
$("unapprove").onclick = () => task(null, async () => {
  await action("unapprove", ledgerTarget());
  await keepEdits(active, draft.id);
  status("已取消定稿，正文和台账记录已保留。");
});
$("approve").onclick = () => task("写入定稿……", async () => {
  requireCleanDraft();
  const target = ledgerTarget();
  const notesOnly = target.expected_canon === draft.id && $("notes").value.trim() !== draft.notes;
  const override = aiFeatures().review && $("override").checked;
  const notes = $("notes").value;
  const workspace_notes = state.workspace?.version === draft.id ? state.workspace.notes : undefined;
  await action("approve", {...target, notes, override, workspace_notes});
  draft.note_draft = null;
  notesBaseline = notes;
  await keepEdits(active, draft.id);
  status(notesOnly ? "台账已更新，正文版本不变。" : "正文和台账已一起定稿。");
});
$("close-local-intro").onclick = () => $("local-intro").close();
$("local-intro-settings").onclick = () => {
  $("local-intro").close();
  openSettings();
  $("settings-ai-settings-link").focus();
};
function exitReasons() {
  const edits = unsavedEdits();
  if ($("personalize-dialog").open && $("chat-style").value !== (state.chat_style || "")) edits.push("聊天风格");
  if ($("chat-input").value.trim()) edits.push("未发送的聊天消息");
  if (pendingRefs.length) edits.push("未发送的引用");
  if ($("next-title").value || $("next-goal").value) edits.push("下一章计划");
  if ([...nextPlans].some(([id, plan]) => id !== project && (plan.title || plan.goal))) edits.push("其他项目的下一章计划");
  if ([...composers].some(([id, c]) => id !== project && (c.text.trim() || c.refs?.length))) edits.push("其他项目的待发消息或引用");
  for (const role of Object.keys(applied)) {
    if (profileChanged(role)) edits.push(roles[role] + "模型设置");
  }
  if (preferenceWrites.size || savingProjects.size || projectSaves.length) edits.push("正在保存的设置或项目");
  if (busy || pendingRequests.size) edits.push("尚未完成的任务");
  return edits;
}
function needsExitConfirmation() { return exitReasons().length > 0; }
function desktopCloseState() {
  if (!displayedLocation) return null;
  const reasons = exitReasons();
  return {...displayedLocation, reasons, confirm:reasons.length > 0, stream:$("stream-enable").checked,
    inspector:parseInt($("workspace").style.getPropertyValue("--inspector-width"), 10),
    letter:parseInt($("commentary-reading").style.getPropertyValue("--letter-width"), 10),
    discussion:parseInt($("commentary-section").style.getPropertyValue("--discussion-width"), 10)};
}
window.addEventListener("pagehide", () => {
  if (displayedLocation?.project) rememberPage(desktopCloseState());
  editor?.release();
});
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
window.addEventListener("beforeunload", event => {
  if (needsExitConfirmation()) { event.preventDefault(); event.returnValue = ""; }
});
task("正在加载……", async () => {
  const unavailable = await load(null, null, true);
  if (!$("project-conflict").hidden) {
    status($("project-conflict").textContent, true);
    return;
  }
  if (unavailable) {
    status("上次的项目暂不可用。" + (project ? "已打开「" + state.project_name + "」。" : "请检查原保存目录。"), true);
  } else {
    status(project ? (active ? "写作台已就绪。" : "可直接写正文，也可先打开章节卡。") : "请新建项目或从本地读取项目。");
  }
  if ((await action("startup-intro", {})).show) $("local-intro").showModal();
});
