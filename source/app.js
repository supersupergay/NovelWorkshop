function revisionInstruction() {
  const checks = aiFeatures().review ? $("issues").querySelectorAll("input:checked") : [];
  const picked = [...checks].map(input =>
    draft.report.issues[Number(input.dataset.issue)]);
  return [$("instruction").value, ...picked.map(issue =>
    "问题：" + issue.reason + "\n草稿位置：" + issue.draft_quote + "\n建议：" + issue.suggestion)].filter(Boolean).join("\n\n");
}
async function prepareWriting(operation, data, label, viewOnly=false) {
  requireCleanDraft();
  requireAppliedProfiles(["writer"]);
  const generating = operation === "generate";
  const useChat = $(generating ? "use-chat" : "revision-use-chat").checked;
  Object.assign(data, {draft_fallback:$("draft-fallback").checked, use_chat:useChat, epoch:conversation().epoch, refs:useChat ? [...pendingRefs] : []});
  const preview = await action(generating ? "write-preview" : "revision-preview", {...data, operation});
  showPreview(preview, label, viewOnly ? null : () => task("写手正在写作……", async () => {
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
function hasUnsavedManuscript() {
  return cardChanged() || draftChanged() || $("rules").value !== rulesBaseline ||
    $("style").value !== styleBaseline || $("review_requirements").value !== reviewBaseline ||
    $("notes").value !== notesBaseline || $("instruction").value.trim() !== "";
}
function hasUnsaved() {
  return hasUnsavedManuscript() || $("commentator-persona").value !== personaBaseline || $("comment-reply").value.trim() !== "";
}
function canNavigate() { return !hasUnsaved() || confirm("当前有未保存的编辑，继续切换？"); }
function updateButtons() {
  const {writer,review,comment} = aiFeatures();
  $("save-fonts").disabled = $("save-night-palette").disabled = $("save-ai-features").disabled = busy;
  if (busy) $("selection-bar").hidden = true;
  for (const id of buttonIds) $(id).disabled = busy;
  $("version").disabled = busy || !draft;
  $("project-select").disabled = busy;
  $("project-delete").disabled = busy || !project;
  $("comment").disabled = busy || !comment || !state.can_comment || !applied.commentator?.configured;
  for (const entry of $("chapters").querySelectorAll("button")) entry.disabled = busy;
  for (const input of document.querySelectorAll("textarea,input,#profiles select,#profiles button")) input.disabled = busy || Boolean(input.dataset.cleanupReason);
  for (const id of ["next-title","next-goal"]) $(id).disabled = !project;
  $("use-next").disabled = busy || !project;
  $("insert-chapter").disabled = busy || active !== null;
  for (const id of ["move-target","move-chapter","delete-chapter"]) $(id).disabled = busy || active === null;
  $("body").disabled = false;
  $("body").readOnly = busy;
  $("send-comment-reply").disabled = busy || !comment || !state.commentary || !state.can_comment || state.commentary_stale || !applied.commentator?.configured;
  $("delete-comment").disabled = busy || !state.commentary;
  updateChatButtons();
  if (!busy && !project) {
    for (const id of buttonIds) $(id).disabled = !["project-new", "project-open", "create-project", "cancel-project"].includes(id);
  }
  if (!busy) {
    const same = active !== null && cardInput().number === displayed(active);
    $("generate").disabled = !same || writer !== "write";
    $("manual").disabled = !same;
    $("approve").disabled = !same || !draft;
    $("review").disabled = $("approve").disabled || !review;
    $("revise").disabled = $("approve").disabled || writer !== "write";
  }
}
async function request(path, data, params = {}) {
  const query = new URLSearchParams({...params, project});
  const config = data === undefined ? {} :
    {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)};
  const response = await fetch(path + "?" + query, config);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "请求失败。");
  if (path === "state" && result.build_version !== BUILD_VERSION)
    throw Error("页面与程序版本不一致。请关闭旧程序，并从新版 EXE 打开的页面进入。");
  return result;
}
let liveStream = null, streamOwner = null;
async function action(name, data) {
  const payload = {...data, layout:state.layout};
  if (!["generate","revise","selection","comment","comment-reply"].includes(name) || !$("stream-enable").checked)
    return request("action/" + name, payload);
  const id = globalThis.crypto?.randomUUID?.() ?? (Date.now().toString(36) + "-" + Math.random().toString(36).slice(2));
  liveStream = id;
  streamOwner = {project, chapter:active};
  $("stream-text").textContent = "";
  $("stream-panel").hidden = false;
  $("stream-panel").open = true;
  $("stream-cancel").disabled = true;
  try {
    const response = await fetch("action/" + name + "?" + new URLSearchParams({project}), {
      method:"POST", headers:{"Content-Type":"application/json", Accept:"text/event-stream"},
      body:JSON.stringify({...payload, stream_id:id})
    });
    if (!response.ok) throw Error((await response.json()).error || "生成失败。");
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = "";
    try {
      while (true) {
        const {done,value} = await reader.read();
        if (done) throw Error("生成连接已中断，已收到的片段可复制。");
        buffer += decoder.decode(value,{stream:true});
        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) >= 0) {
          const event = JSON.parse(buffer.slice(6,boundary));
          buffer = buffer.slice(boundary+2);
          if (event.started) $("stream-cancel").disabled = false;
          if (event.error) throw Error(event.error);
          if (event.result) return event.result;
          if (event.delta) $("stream-text").append(document.createTextNode(event.delta));
        }
      }
    } finally { reader.releaseLock(); }
  }
  finally { liveStream = null; $("stream-cancel").disabled = true; }
}
$("stream-cancel").onclick = async () => {
  if (!liveStream) return;
  try { await action("cancel-stream", {stream_id:liveStream}); }
  catch (error) { status(error.message, true); }
};
async function task(working, operation) {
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
  refreshProgress = working ? pollProgress : null;
  const poll = working ? setInterval(pollProgress, 700) : null;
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
    void autosaveTick();
  }
}
async function load(number = null, version = null, start = false) {
  let workspace = null;
  if (start) {
    state = await request("state");
    project = state.project_id ?? project;
    paintFonts(state.fonts);
    paintNightPalette(state.night_palette);
    if (state.night_mode !== undefined) setNight(state.night_mode);
    number = state.chapters[0]?.number ?? null;
    workspace = state.workspace;
    if (workspace) { number = workspace.active; version = workspace.version; }
  }
  const params = number === null ? {} : {number};
  if (version !== null) params.version = version;
  state = await request("state", undefined, params);
  active = number;
  if (!liveStream && streamOwner && (streamOwner.project !== project || streamOwner.chapter !== active)) {
    $("stream-panel").open = false;
    $("stream-panel").hidden = true;
    $("stream-text").textContent = "";
    streamOwner = null;
  }
  paint();
  if (workspace) restoreWorkspace(workspace);
  if (start) {
    if ($("project-settings").open) $("project-settings").close();
    switchPanel("body");
  }
}
function paint() {
  $("build-version").textContent = state.build_version + " · 开启 AI 功能后请配置模型 API。";
  $("project-tag").textContent = state.project_name || "无项目";
  $("project-select").replaceChildren();
  for (const entry of state.projects) {
    const option = el("option", entry.name);
    option.value = entry.id;
    $("project-select").append(option);
  }
  $("project-select").value = project;
  updateExport();
  if (!$("profiles").children.length) buildProfiles();
  paintAiFeatures();
  $("rules").value = rulesBaseline = state.rules;
  $("style").value = styleBaseline = state.style;
  $("review_requirements").value = reviewBaseline = state.review_requirements || "";
  $("save-directory").value = state.save_directory;
  $("directory-state").textContent = project ? "点击「保存项目到本地」将在此目录写入 " + state.project_name + ".novelproj。" : "";
  $("auto-review").checked = state.auto_review !== false;
  $("commentator-persona").value = personaBaseline = state.commentator_persona || "";
  $("comment-reply").value = "";
  paintCommentary();
  const chapter = state.chapters.find(item => item.number === active);
  showNextPlan();
  draft = state.draft ?? null;
  paintNavigation(chapter);
  paintChapterList();
  $("number").value = chapter ? displayed(active) : (displayed(state.chapters.at(-1)?.number) ?? 0) + 1;
  $("number").readOnly = Boolean(chapter);
  for (const id of ["title", "goal", "tags", "refs", "pacing"]) $(id).value = chapter?.[id] ?? "";
  if (chapter) $("refs").value = chapter.refs.replace(/\d+/g, id => displayed(Number(id)));
  $("insert-chapter").checked = false;
  $("insert-chapter").disabled = Boolean(chapter);
  $("move-target").value = chapter ? displayed(active) : "";
  cardBaseline = JSON.stringify(cardInput());
  $("version").replaceChildren();
  for (const item of state.versions ?? []) {
    const option = el("option", "稿件 #" + item.id + (chapter?.canon === item.id ? " · 当前定稿" :
      item.approved ? " · 历史定稿" : item.reviewed ? " · 已审" : " · 未审"));
    option.value = item.id;
    $("version").append(option);
  }
  if (draft) $("version").value = draft.id;
  else $("version").append(el("option", "暂无稿件"));
  $("body").value = draft?.body ?? "";
  bodyBaseline = $("body").value;
  paintVersionTools();
  $("instruction").value = "";
  $("override").checked = false;
  $("notes").value = notesBaseline = draft?.approved ? draft.notes : (draft?.report?.notes ?? "");
  paintManuscript();
  paintReview();
  paintChat();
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
    button.title = "第 " + displayed(item.number) + " 章 · " + item.title + " · " + phase + (stale ? "（待复核）" : "");
    button.setAttribute("aria-label",button.title);
    button.setAttribute("aria-current",item.number === active ? "true" : "false");
    button.append(el("i",undefined,"dot " + (final ? "final" : reviewing ? "review" : "")),
      el("span",String(displayed(item.number)).padStart(2,"0"),"chapter-no"),el("span",item.title,"chapter-name"));
    button.onclick = () => navigateChapter(item.number);
    $("chapters").append(button);
  }
  if (!state.chapters.length) $("chapters").append(el("p", "还没有章节。", "hint"));
  $("chapter-search").oninput();
}
function paintReview() {
  const report = draft?.report;
  $("issues").replaceChildren();
  $("review-state").textContent = !report ? "未审" : !draft.current_review ? "审稿已过期" :
    report.issues.length ? report.issues.length + " 个问题" : "未报告问题";
  $("review-state").className = "badge" + (report && (!draft.current_review || report.issues.length) ? " warn" : "");
  if (!report) {
    const empty = el("div",undefined,"empty-review");
    empty.append(el("strong","尚无审稿意见"),el("p",draft ? "审查当前版本后，可在稿纸中定位问题。" : "保存正文版本后，即可开始审稿。"));
    $("issues").append(empty);
    return;
  }
  if (report.draft_characters) $("issues").append(el("p", "本次审查正文：" + report.draft_characters + " 字符", "hint"));
  if (report.model) $("issues").append(el("p", "审稿模型 " + report.model, "hint"));
  if (!draft.current_review) $("issues").append(el("p", "章节卡、前文版本或规则有变化，请重新审查。", "hint"));
  if (!report.issues.length) $("issues").append(el("p", "本次审稿未报告问题。可继续人工复读正文。", "hint"));
  for (const [key, title] of [["logic","章内逻辑"],["ai_style","疑似 AI 痕迹"],["pacing","行文节奏"]]) {
    if (report[key]) { const section = el("section", undefined, "issue"); section.append(el("h3", title), el("p", report[key])); $("issues").append(section); }
  }
  report.issues.forEach((issue, index) => {
    const box = el("article", undefined, "issue");
    box.id = "issue-" + index;
    box.tabIndex = -1;
    const label = el("label");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.className = "pick-review-issue";
    check.dataset.issue = index;
    label.append(check, el("span", "#" + (index+1) + "　" + issue.severity + " · " + issue.kind));
    box.append(label, el("p", issue.reason), el("p", "建议：" + issue.suggestion));
    if (issue.draft_quote) {
      const quote = el("p", (issue.draft_verified ? "草稿引文｜" : "草稿引文未找到｜") + issue.draft_quote, "quote");
      const locate = el("button", "⌖ 定位", "locate");
      locate.type = "button";
      locate.title = "跳转到正文并选中这段引文；重复引文可再次点击定位下一处";
      locate.onmousedown = event => event.preventDefault();
      locate.onclick = () => locateQuote(issue.draft_quote);
      quote.append(locate);
      box.append(quote);
    }
    if (issue.source_quote && !sameQuotedPlace(issue)) {
      const source = /^C(\d+)V(\d+)$/.exec(issue.source_id);
      const ref = source ? "第 " + displayed(source[1]) + " 章 · 稿件 #" + source[2] : issue.source_id === "RULES" ? "故事规则" : issue.source_id === "DRAFT" ? "本章正文" : "未知出处";
      box.append(el("p", ref + (issue.source_verified ? "｜" : "（引文未核实）｜") + issue.source_quote, "quote"));
      if (issue.source_id === "DRAFT") {
        const locateSource = el("button", "⌖ 定位本章依据", "locate");
        locateSource.onmousedown = event => event.preventDefault();
        locateSource.onclick = () => locateQuote(issue.source_quote);
        box.append(locateSource);
      }
      if (source && issue.source_verified) {
        const link = el("button", "⌖ 定位引用原文");
        link.onclick = () => {
          if (canNavigate()) task("读取引用……", async () => {
            await load(Number(source[1]), Number(source[2]));
            locateQuote(issue.source_quote);
          });
        };
        box.append(link);
      }
    }
    const discuss = el("button", "引用", "ref-button issue-chat-ref");
    discuss.title = "将第 " + (index + 1) + " 条审稿意见引用到写手聊天";
    discuss.onclick = () => addRef({kind:"issue", chapter:active, version:draft.id, index, issue}, "意见 " + (index + 1));
    box.append(discuss);
    $("issues").append(box);
  });
}
function paintCommentary() {
  const comment = state.commentary;
  $("commentary-body").textContent = comment?.body || "尚未进行定稿评论。";
  $("letter-project").textContent = state.project_name || "定稿评论";
  $("letter-sign").textContent = comment ? "—— " + comment.model : "";
  $("discussion-empty").hidden = Boolean(comment);
  $("commentary-reply-area").hidden = !comment;
  $("commentary-discussion").replaceChildren();
  for (const message of comment?.messages || []) {
    const turn = el("div", undefined, "discussion-turn " + message.role);
    turn.append(el("strong", message.role === "user" ? "你" : "评论者"), el("p", message.content));
    $("commentary-discussion").append(turn);
  }
  $("commentary-hint").textContent = (state.commentary_stale ? "现有章节或定稿已变化，下方评论已过期；重新评论后可继续对话。 " : "") +
    (!state.can_comment ? "已有章节须全部定稿，且不能留有未定稿的新版本。" : !applied.commentator?.configured ? "请配置可选的定稿评论模型。" : "仅依据现有定稿正文；点击按钮才会运行。") + (comment ? " 评论模型：" + comment.model : "");
}
async function savePersona() {
  if ($("commentator-persona").value !== personaBaseline) {
    const result = await action("commentator-persona", {persona:$("commentator-persona").value});
    $("commentator-persona").value = personaBaseline = state.commentator_persona = result.commentator_persona;
  }
}
async function writeThenReview(name, data) {
  const automatic = aiFeatures().review && $("auto-review").checked;
  const persona = $("commentator-persona").value, reply = $("comment-reply").value;
  const result = await action(name, data);
  await load(data.number, result.version);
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
function requireCleanDraft() {
  if (draftChanged()) throw Error("正文有未保存的编辑，请先保存为新版本。");
  if (cardChanged()) throw Error("章节卡有未保存的编辑，请先保存章节卡。");
  if ($("rules").value !== rulesBaseline) throw Error("故事规则有未保存的编辑，请先保存规则。");
  if (aiFeatures().review && $("review_requirements").value !== reviewBaseline) throw Error("审稿要求有未保存的编辑，请先保存。");
  if ($("style").value !== styleBaseline) throw Error("写作风格有未保存的编辑，请先保存风格。");
}
async function keepEdits(number, id) {
  const unsavedPersona = $("commentator-persona").value, unsavedReply = $("comment-reply").value;
  const unsavedNotes = $("notes").value !== notesBaseline ? $("notes").value : null;
  const instruction = $("instruction").value;
  const override = $("override").checked;
  const unsavedRules = $("rules").value !== rulesBaseline ? $("rules").value : null;
  const unsavedReview = $("review_requirements").value !== reviewBaseline ? $("review_requirements").value : null;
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
  $("override").checked = override;
  paintManuscript();
}
function countWords() {
  const area = $("body"), text = area.value;
  const selected = text.slice(area.selectionStart, area.selectionEnd);
  const latest = (state.chapters || []).reduce((n,c) => n + (c.latest_characters || 0), 0);
  const total = (state.chapters || []).reduce((n,c) => n + (c.canon_characters || 0), 0);
  $("word-count").textContent = "本章 " + [...text].length + " 字符 · 汉字 " +
    (text.match(/\p{Script=Han}/gu) || []).length + " · 选中 " + [...selected].length + " · 全书最新稿 " + latest + " · 全书已定稿 " + total + " 字符";
}
$("body").onselect = countWords;
document.addEventListener("selectionchange", countWords);
document.addEventListener("keydown", event => {
  if (event.isComposing || event.keyCode === 229 || !event.ctrlKey || event.repeat) return;
  if (event.target === $("body") && event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (!busy && draftChanged()) $("manual").click();
  } else if (event.target === $("chat-input") && event.key === "Enter") {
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
    check.dataset.cleanupReason = v.cleanup_reason || "";
    check.disabled = Boolean(v.cleanup_reason);
    const name = v.approved && v.id !== canon ? "历史定稿 #" : "稿件 #";
    label.append(check, el("span", name + v.id + " · " + v.characters + " 字符" + (v.cleanup_reason ? " · " + v.cleanup_reason : "")));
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
  if (!confirm("永久清理所选 " + selected.length + " 个版本，共 " + characters + " 字符？")) return;
  await action("clean-drafts", {number:active,versions:selected.map(c => Number(c.value)),confirmed:true});
  await load(active);
});
for (const name of ["move-chapter","delete-chapter"]) $(name).onclick = () => task(null, async () => {
  if (!active || hasUnsavedManuscript()) throw Error("请先选择章节并保存编辑。");
  const target = Number($("move-target").value);
  if (!confirm(name === "move-chapter" ? "移动本章到第 " + target + " 章？" : "删除这个空章节？")) return;
  await action(name, {number:active, target, confirmed:true});
  await load(name === "move-chapter" ? active : null);
});
function updateExport() {
  const skipped = (state.chapters || []).filter(c => !c.latest).length;
  $("export").title = $("export-scope").value === "latest" && skipped ? "跳过 " + skipped + " 个无正文的章节" : "";
  $("export").href = "export?" + new URLSearchParams({project, format:$("export-format").value || "docx", scope:$("export-scope").value || "final",
    indent:Number($("export-indent").checked), compact:Number($("export-compact").checked)});
}
for (const id of ["export-format","export-scope","export-indent","export-compact"]) $(id).onchange = updateExport;
function pickedAiFeatures() {
  return {writer:$("ai-write").checked ? "write" : $("ai-chat").checked ? "chat" : "none",
    review:$("ai-review").checked, comment:$("ai-comment").checked};
}
function paintAiChoices({writer,review,comment}) {
  $("ai-none").checked = writer === "none" && !review && !comment;
  $("ai-chat").checked = writer === "chat";
  $("ai-write").checked = writer === "write";
  $("ai-review").checked = review;
  $("ai-comment").checked = comment;
}
$("ai-none").onchange = () => {
  if ($("ai-none").checked) paintAiChoices({writer:"none", review:false, comment:false});
  else paintAiChoices(pickedAiFeatures());
};
for (const [id, other] of [["ai-chat","ai-write"],["ai-write","ai-chat"]]) {
  $(id).onchange = () => {
    if ($(id).checked) $(other).checked = false;
    paintAiChoices(pickedAiFeatures());
  };
}
$("ai-review").onchange = $("ai-comment").onchange = () => paintAiChoices(pickedAiFeatures());
function paintAiFeatures() {
  const {writer,review,comment} = aiFeatures();
  const writing = writer === "write", chatting = writer !== "none";
  paintAiChoices(aiFeatures());
  const visibility = {
    "chat-card":chatting, "chat-version":chatting, "chat-selection":chatting,
    "open-review_requirements":review, "review-results":review, "revision-form":writing,
    "open-commentary":comment, "compose-options":writing, "auto-review-option":review,
    "write-preview":writing, "generate":writing,
    "config":chatting || review || comment, "stream-option":writing || comment,
  };
  for (const [id, visible] of Object.entries(visibility)) $(id).hidden = !visible;
  if ($("config").hidden) $("config").open = false;
  profilePanels.writer.hidden = !chatting;
  profilePanels.reviewer.hidden = !review;
  profilePanels.commentator.hidden = !comment;
  $("override-text").textContent = review ? "明确接受审稿问题或按手工定稿导入" : "按手工定稿";
  document.documentElement.dataset.aiWriting = String(writing);
  document.documentElement.dataset.aiChat = String(chatting);
  document.documentElement.dataset.aiReview = String(review);
  paintToolPanels();
}
$("save-ai-features").onclick = () => task("保存 AI 功能……", async () => {
  const result = await action("ai-features", {features:pickedAiFeatures()});
  state.ai_features = result.ai_features;
  paintAiFeatures();
  paintChapterList();
  paintChapterProgress(state.chapters.find(chapter => chapter.number === active));
  paintManuscript();
  status("AI 功能已保存。");
});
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
function paintFonts(fonts) {
  for (const [area, fallback] of Object.entries(fontDefaults)) {
    const {family,size,line_height} = {...fallback, ...fonts?.[area]};
    $("font-" + area).value = family;
    $("size-" + area).value = size;
    $("line-" + area).value = line_height;
    document.documentElement.style.setProperty("--" + area + "-family", fontChoices[family][1]);
    document.documentElement.style.setProperty("--" + area + "-size", size + "px");
    document.documentElement.style.setProperty("--" + area + "-line", String(line_height));
  }
  syncMarks();
}
$("save-fonts").onclick = () => task("保存字体……", async () => {
  const fonts = {};
  for (const area of Object.keys(fontDefaults)) {
    fonts[area] = {
      family:$("font-" + area).value,
      size:Number($("size-" + area).value),
      line_height:Number($("line-" + area).value)
    };
  }
  const result = await action("fonts", {fonts});
  paintFonts(result.fonts);
  status("字体设置已保存。");
});
function paintNightPalette(palette = "forest") {
  $("night-palette").value = palette;
  document.documentElement.dataset.nightPalette = palette;
}
$("save-night-palette").onclick = () => task("保存夜间颜色……", async () => {
  const result = await action("night-palette", {palette:$("night-palette").value});
  paintNightPalette(result.palette);
  status("夜间颜色已保存。");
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
  if (project && !busy) action("theme", {night}).catch(() => {});
};
$("project-rename").onclick = () => {
  $("rename-project-name").value = state.project_name;
  $("rename-project-dialog").showModal();
  $("rename-project-name").focus();
};
$("cancel-rename").onclick = () => $("rename-project-dialog").close();
$("confirm-rename").onclick = () => task("重命名项目…", async () => {
  await action("rename-project", {name:$("rename-project-name").value});
  $("rename-project-dialog").close();
  await keepEdits(active, draft?.id ?? null);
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
    $("autosave-state").textContent = JSON.stringify(captured) !== JSON.stringify(captureWorkspace()) ? "快照已保存，随后编辑待保存" : statusText(result.skipped ? "已由其他页面自动保存，保留最近两份" : "自动保存完成：" + result.path + (result.notice ? "。" + result.notice : ""));
  } catch (error) {
    // A failed save never causes a write/review retry or removes editor content.
    autosaveDue.set(savingProject, Date.now() + 60000);
    if (savingProject === project) $("autosave-state").textContent = "自动保存失败：" + error.message + " 一分钟后重试";
  } finally { savingProjects.delete(savingProject); }
}
setInterval(autosaveTick, 1000);
$("new-card").onclick = () => {
  if (canNavigate()) task("打开空白章节卡……", async () => {
    await load();
    switchPanel("body");
    $("card-editor").open = true;
    $("title").focus();
    status("填写并保存新的章节卡。");
  });
};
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
  if (!(plan.title || plan.goal) || !canNavigate()) return;
  task("打开新章节卡……", async () => {
    await load();
    $("title").value = plan.title;
    $("goal").value = plan.goal;
    switchPanel("body");
    $("next-title").value = $("next-goal").value = "";
    $("card-editor").open = true;
  });
};
function captureWorkspace() {
  const value = {active, version:draft?.id ?? null, override:$("override").checked};
  for (const key of ["number", "title", "goal", "tags", "refs", "body", "notes", "instruction", "rules", "style", "pacing", "review_requirements"])
    value[key] = $(key).value;
  value.next_plan = nextPlan();
  value.chat_composer = {epoch: conversation().epoch, text:$("chat-input").value, refs:pendingRefs};
  value.commentator_persona = $("commentator-persona").value;
  value.comment_reply = $("comment-reply").value;
  return value;
}
function restoreWorkspace(value) {
  if (value.next_plan) {
    $("next-title").value = value.next_plan.title;
    $("next-goal").value = value.next_plan.goal;
  }
  if (value.chat_composer?.epoch === conversation().epoch) {
    $("chat-input").value = value.chat_composer.text;
    pendingRefs = value.chat_composer.refs;
    paintPending();
  }
  for (const key of ["number", "title", "goal", "tags", "refs", "body", "notes", "instruction", "rules", "style", "pacing", "review_requirements"])
    $(key).value = value[key] ?? "";
  $("override").checked = value.override;
  $("commentator-persona").value = value.commentator_persona ?? state.commentator_persona ?? "";
  $("comment-reply").value = value.comment_reply ?? "";
  paintManuscript();
}
$("project-select").onchange = () => {
  const next = $("project-select").value;
  if (!canNavigate()) { $("project-select").value = project; return; }
  task("打开项目……", async () => {
    project = next;
    await load(null, null, true);
    status("已打开项目：" + state.project_name);
  });
};
$("project-new").onclick = () => {
  if (!canNavigate()) return;
  $("new-project-dialog").showModal();
  $("project-name").focus();
};
$("cancel-project").onclick = () => $("new-project-dialog").close();
$("project-name").onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); $("create-project").click(); } };
$("create-project").onclick = () => {
  if (!$("project-name").value.trim()) { $("project-name").focus(); return; }
  $("new-project-dialog").close();
  task("新建项目……", async () => {
    const result = await action("new-project", {name:$("project-name").value.trim()});
    project = result.project;
    $("project-name").value = "";
    await load(null, null, true);
    status("已新建项目：" + state.project_name);
  });
};
$("apply-directory").onclick = () => task("设置保存目录……", async () => {
  const result = await action("save-directory", {directory:$("save-directory").value});
  state.save_directory = result.directory;
  $("save-directory").value = result.directory;
  status("本项目已保存到：" + result.directory + "。以后自动保存也使用此目录，旧目录保留恢复副本。");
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
$("save-commentator-persona").onclick = () => task("保存评论者人设…", async () => { await savePersona(); status("评论者人设已保存，下次生成评论时生效。"); });
$("comment").onclick = () => {
  if (state.commentary && !confirm("重新评论会替换当前评论及其对话，是否继续？")) return;
  task("正在评论现有定稿……", async () => {
    if (hasUnsavedManuscript()) throw Error("页面有未保存的正文或写作设置，请先保存并定稿后再评论。");
    requireAppliedProfiles(["commentator"]);
    await savePersona();
    const result = await action("comment", {});
    state.commentary = result.commentary;
    state.commentary_token = result.commentary_token;
    state.commentary_stale = false;
    $("comment-reply").value = "";
    paintCommentary();
    status("定稿评论已完成。");
  });
};
$("send-comment-reply").onclick = () => task("评论者正在回复…", async () => {
  if (hasUnsavedManuscript()) throw Error("有未保存的正文或写作设置，请先处理后再继续评论对话。");
  requireAppliedProfiles(["commentator"]);
  const reply = $("comment-reply").value.trim();
  if (!reply) throw Error("请填写回复内容。");
  const result = await action("comment-reply", {reply, commentary_token:state.commentary_token});
  state.commentary = result.commentary;
  state.commentary_token = result.commentary_token;
  $("comment-reply").value = "";
  paintCommentary();
  status("评论者已回复，对话已保存。");
});
$("delete-comment").onclick = () => {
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
    const result = await action("delete-project", {confirm_name:state.project_name});
    project = result.project;
    await load(null, null, true);
    status("项目已删除。本机仍保留恢复用的数据副本。");
  });
};
$("project-save").onclick = () => task("保存项目文件……", async () => {
  if ($("save-directory").value.trim() !== state.save_directory) throw Error("请先应用修改后的保存目录。");
  const result = await action("save-project", {workspace:captureWorkspace()});
  status("项目已保存：" + result.path + "（包含当前未提交的编辑）" + (result.notice || ""));
});
$("project-open").onclick = () => { if (canNavigate()) $("project-file").click(); };
$("project-file").onchange = () => {
  const file = $("project-file").files[0];
  $("project-file").value = "";
  if (!file) return;
  task("读取项目文件……", async () => {
    if (file.size > 120 * 1024 * 1024) throw Error("项目文件超过 120 MB，请拆分项目后导入。");
    let content;
    try { content = JSON.parse(await file.text()); }
    catch { throw Error("无法读取项目文件，请选择长篇工坊导出的 .novelproj 文件。"); }
    const result = await action("import-project", {content});
    project = result.project;
    await load(null, null, true);
    status("已读取为独立项目：" + state.project_name + "。文件中的未提交编辑已恢复到页面，可继续编辑并保存。");
  });
};
$("save-review-requirements").onclick = () => task("保存审稿要求……", async () => {
  await action("review_requirements", {review_requirements:$("review_requirements").value});
  reviewBaseline = $("review_requirements").value;
  await keepEdits(active, draft?.id ?? null);
  if ($("review_requirements-dialog").open) $("review_requirements-dialog").close();
  status("审稿要求已保存，旧审稿需要按新要求复核。");
});
$("save-style").onclick = () => task("保存写作风格……", async () => {
  await action("style", {style:$("style").value});
  styleBaseline = $("style").value;
  await keepEdits(active, draft?.id ?? null);
  if ($("style-dialog").open) $("style-dialog").close();
  status("写作风格已保存，将用于本项目之后的生成与改稿。");
});
$("save-rules").onclick = () => task("保存规则……", async () => {
  await action("rules", {rules:$("rules").value});
  rulesBaseline = $("rules").value;
  await keepEdits(active, draft?.id ?? null);
  if ($("rules-dialog").open) $("rules-dialog").close();
  status("故事规则已保存。旧审稿可能需要复核。");
});
$("save-card").onclick = () => task("保存章节卡……", async () => {
  const input = cardInput();
  if (active === null && !$("insert-chapter").checked && state.chapters.some(item => displayed(item.number) === input.number)) {
    throw Error("这个章号已存在，请从目录选择该章编辑。");
  }
  const saved = await action("card", {...input, number:active ?? input.number, display_refs:true, create:active === null, insert:$("insert-chapter").checked});
  cardBaseline = JSON.stringify(input);
  await keepEdits(saved.number, draft?.id ?? null);
  status("章节卡已保存。");
});
$("generate").onclick = () => task(null, async () => {
  requireCleanDraft();
  requireAppliedProfiles(["writer"]);
  if (active === null) throw Error("请先保存章节卡。");
  await prepareWriting("generate", {number:active}, "生成第 " + displayed(active) + " 章正文");
});
$("manual").onclick = () => task("保存正文版本……", async () => {
  if (cardChanged()) throw Error("请先保存章节卡。");
  const result = await action("manual", {number:active, version:draft?.id, body:$("body").value});
  bodyBaseline = $("body").value;
  await keepEdits(active, result.version);
  status(aiFeatures().review ? "正文已保存为新版本，可点击「审查当前版本」。" : "正文已保存为新版本。");
});
$("review").onclick = () => task("正在独立审稿……", async () => {
  requireCleanDraft();
  requireAppliedProfiles(["reviewer"]);
  await action("review", {number:active, version:draft.id});
  await keepEdits(active, draft.id);
  status("当前版本审稿已完成。");
});
function prepareRevision(selection, viewOnly=false) {
  const instruction = revisionInstruction();
  if (!viewOnly && !instruction.trim()) throw Error("请勾选问题或填写改稿指令。");
  const data = {number:active, version:draft.id, instruction};
  if (selection) data.selection = selection;
  const label = selection ? "改写第 " + displayed(active) + " 章选段" : "修改第 " + displayed(active) + " 章全文";
  return prepareWriting(selection ? "selection" : "revise", data, label + " · 底稿 #" + draft.id, viewOnly);
}
$("revision-preview").onmousedown = event => event.preventDefault();
$("revision-preview").onclick = () => task(null, () => prepareRevision(selectedReference(), true));
$("revise").onclick = () => task(null, () => prepareRevision(null));
$("revise-selection").onmousedown = event => event.preventDefault();
$("revise-selection").onclick = () => task(null, () => {
  const selection = selectedReference();
  if (!selection) throw Error("请在正文中选中要改写的文字。");
  return prepareRevision(selection);
});
$("approve").onclick = () => task("写入定稿……", async () => {
  requireCleanDraft();
  await action("approve", {number:active, version:draft.id, notes:$("notes").value, override:$("override").checked});
  await load(active, draft.id);
  status("正文和台账已一起定稿。");
});
window.addEventListener("beforeunload", event => {
  if (hasUnsaved() || busy || $("next-title").value || $("next-goal").value) { event.preventDefault(); event.returnValue = ""; }
});
task("正在加载……", async () => {
  await load(null, null, true);
  status(project ? (active ? "写作台已就绪。" : "打开章节卡，填写并保存第一章。") : "请新建项目或从本地读取项目。");
});
