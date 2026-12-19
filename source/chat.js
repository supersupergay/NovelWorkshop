function refLabel(ref) {
  return [ref.chapter ? chapterLabel(ref.chapter) : "", ref.version ? "稿件 #" + ref.version : "",
    ref.label || {draft:"全文", selection:"选段", card:"章节卡", rules:"故事规则", style:"写作风格",
      issue:"审稿意见", message:"历史聊天"}[ref.kind]].filter(Boolean).join(" · ");
}
function messageReference(turn, side) {
  return {kind:"message", turn, side, chapter:conversation().turns[turn-1].chapter,
    label:"第 " + turn + " 轮 · " + (side === "reply" ? "创作助手" : "作者")};
}
function paintPending() {
  pendingRefs = pendingRefs.filter(ref => ref.kind === "message" || !state.deleted_chapters?.[ref.chapter]);
  $("chat-refs").replaceChildren();
  for (const [idx, ref] of pendingRefs.entries()) {
    const chip = el("button", refLabel(ref) + " ×");
    chip.title = (ref.text || ref.issue?.draft_quote || refLabel(ref)) + "（点击移除）";
    chip.onclick = () => { pendingRefs.splice(idx, 1); paintPending(); };
    chip.disabled = Boolean(chatRequest);
    $("chat-refs").append(chip);
  }
}
function addRef(ref, label) {
  if (label) ref.label = label;
  addReferences([ref]);
}
function addReferences(refs) {
  if (chatRequest || aiFeatures().writer === "none") return;
  const additions = refs.filter(ref => !pendingRefs.some(old => JSON.stringify(old) === JSON.stringify(ref)));
  if (pendingRefs.length + additions.length > 64) {
    status("每轮最多引用 64 项资料，请减少选段或移除部分引用。", true);
    return;
  }
  const inline = [...pendingRefs, ...additions].filter(ref => ref.kind !== "selection");
  if (new Blob([JSON.stringify(inline)]).size > 1024 * 1024) {
    status("待发送的引用资料超过 1 MiB，请先移除部分引用。", true);
    return;
  }
  pendingRefs.push(...additions);
  paintPending();
  switchPanel("chat");
  $("chat-input").focus();
}
function selectionReferences() {
  if (!draft || draftChanged() || !selectedRanges.length) return [];
  // Textarea offsets count UTF-16 units after newline normalization. Map all
  // ranges in one pass to Unicode code points in the immutable manuscript.
  const refs = [];
  let visible = 0, position = 0, index = 0, start = null, pieces = [];
  for (const [piece] of draft.body.matchAll(/\r\n|[\s\S]/gu)) {
    const [left, right] = selectedRanges[index];
    if (visible >= left) {
      start ??= position;
      pieces.push(piece);
    }
    visible += piece === "\r\n" ? 1 : piece.length;
    position += piece === "\r\n" ? 2 : 1;
    if (visible >= right) {
      const text = pieces.join("");
      if (text.trim()) refs.push({kind:"selection", chapter:active, version:draft.id, start, text});
      if (++index === selectedRanges.length) break;
      start = null;
      pieces = [];
    }
  }
  return refs;
}
$("chat-version").onclick = () => {
  if (!draft || draftChanged()) { status("请先保存正文为新版本，再引用。", true); return; }
  addRef({kind:"draft", chapter:active, version:draft.id});
};
$("chat-selection").onclick = () => {
  const refs = selectionReferences();
  if (!refs.length) { status("请先在正文中选中要引用的文字。", true); return; }
  addReferences(refs);
};
$("chat-card").onclick = () => {
  if (cardChanged()) { status("请先保存章节卡再引用。", true); return; }
  if ($("card-editor").open) $("card-editor").close();
  addRef({kind:"card", chapter:active});
};
function option(value, title) {
  const item = el("option", title);
  item.value = value;
  return item;
}
async function refFields() {
  const kind = $("ref-kind").value, number = Number($("ref-chapter").value);
  const sequence = ++refRequest;
  $("ref-chapter-label").hidden = !["card","draft"].includes(kind);
  $("ref-version-label").hidden = kind !== "draft";
  $("ref-message-label").hidden = kind !== "message";
  $("ref-confirm").disabled = kind === "message" ? !conversation().turns.length : ["draft","card"].includes(kind) && !number;
  if (kind !== "draft") return;
  $("ref-confirm").disabled = true;
  $("ref-version").replaceChildren();
  if (!number) return;
  try {
    const result = await action("chat-versions", {number});
    if (sequence !== refRequest) return;
    for (const v of result.versions) $("ref-version").append(option(v, "稿件 #" + v));
    $("ref-version").value = number === active && draft ? draft.id : result.versions[0] || "";
    $("ref-confirm").disabled = !result.versions.length;
  } catch (error) { status(error.message, true); }
}
function openRefs() {
  $("ref-chapter").replaceChildren(...state.chapters.map(c => option(c.number, "第 " + displayed(c.number) + " 章 · " + c.title)));
  $("ref-chapter").value = active ?? state.chapters[0]?.number ?? "";
  $("ref-message").replaceChildren();
  conversation().turns.forEach((t, i) => {
    for (const side of ["question","reply"]) $("ref-message").append(option((i+1) + "/" + side,
      (t.chapter ? chapterLabel(t.chapter) + " · " : "") + "第 " + (i+1) + " 轮 · " + (side === "question" ? "作者" : "创作助手") + " · " + t[side].slice(0,64)));
  });
  $("ref-kind").value = state.chapters.length ? "draft" : "rules";
  $("ref-dialog").showModal();
  return refFields();
}
let triggerOffset = null;
$("chat-add").onclick = () => { triggerOffset = null; return openRefs(); };
$("ref-kind").onchange = $("ref-chapter").onchange = refFields;
$("chat-input").oninput = event => {
  if (!busy && !event.isComposing && event.inputType === "insertText" && event.data === "@") {
    const area = $("chat-input"), end = area.selectionStart;
    if (area.value[end-1] !== "@" || (end > 1 && !/\s/u.test(area.value[end-2]))) return;
    triggerOffset = end - 1;
    openRefs();
  }
};
$("ref-dialog").onclose = () => {
  if (triggerOffset !== null) {
    const end = triggerOffset + 1;
    $("chat-input").focus();
    $("chat-input").setSelectionRange(end, end);
    triggerOffset = null;
  }
};
$("ref-close").onclick = () => $("ref-dialog").close();
$("ref-confirm").onclick = () => {
  const kind = $("ref-kind").value, ref = {kind};
  if (["card","draft"].includes(kind)) ref.chapter = Number($("ref-chapter").value);
  if (kind === "draft") ref.version = Number($("ref-version").value);
  if (kind === "message") {
    const [turn, side] = $("ref-message").value.split("/");
    Object.assign(ref, messageReference(Number(turn), side));
  }
  if (triggerOffset !== null) {
    $("chat-input").setRangeText("", triggerOffset, triggerOffset + 1, "end");
    triggerOffset = null;
  }
  $("ref-dialog").close();
  addRef(ref);
};
function details(title, content) {
  const box = el("details"), body = el("div", typeof content === "string" ? content : JSON.stringify(content, null, 2), "reference-text");
  box.append(el("summary", title), body);
  return box;
}
function paintChat() {
  const data = conversation(), log = $("chat-log");
  const switched = displayedProject !== project;
  if (switched || displayedEpoch !== data.epoch) {
    if (switched && displayedProject) composers.set(displayedProject, {epoch:displayedEpoch, text:$("chat-input").value, refs:pendingRefs});
    const old = switched && composers.get(project);
    pendingRefs = old?.epoch === data.epoch ? old.refs : [];
    $("chat-input").value = old?.epoch === data.epoch ? old.text : "";
    $("chat-status").textContent = "";
    displayedProject = project;
    displayedEpoch = data.epoch;
    chatRequest = pendingRequests.get(project);
    if (chatRequest?.epoch !== data.epoch) {
      pendingRequests.delete(project);
      chatRequest = null;
    }
    if (chatRequest?.replying) $("chat-status").textContent = replyPendingText;
    renderStatus();
    renderedChat = null;
  }
  const revision = data.turns.length + "/" + (state.layout || "");
  if (renderedChat === revision) { paintPending(); return; }
  renderedChat = revision;
  const top = log.scrollTop, atEnd = log.scrollHeight - log.clientHeight - top < 12;
  log.replaceChildren();
  if (!data.turns.length) log.append(el("p", "可以在这里和创作助手讨论或试写。", "hint"));
  for (const [index, t] of data.turns.entries()) {
    if (!index || data.turns[index-1].chapter !== t.chapter) {
      log.append(el("h3", t.chapter ? chapterLabel(t.chapter) : "全书讨论", "turn-chapter"));
    }
    for (const side of ["question","reply"]) {
      const author = side === "question";
      const bubble = el("article", undefined, "chat-turn" + (author ? " user" : ""));
      bubble.append(el("strong", author ? "作者" : "创作助手 · " + t.model), el("p", t[side]));
      if (author) for (const ref of t.refs) {
        const label = ref.chapter ? ref.label.replace(/^(?:第 \d+ 章|已删除章节)/, chapterLabel(ref.chapter)) : ref.label;
        bubble.append(ref.text ? details(label, ref.text) : el("span", label, "badge"));
      }
      if (!author && t.result) bubble.append(el("span", "已保存为稿件 #" + t.result, "badge"));
      const cite = el("button", "引用", "ref-button");
      const ref = messageReference(index + 1, side);
      cite.title = "引用" + ref.label + "的消息";
      cite.disabled = busy || Boolean(chatRequest);
      cite.onclick = () => addRef(ref);
      bubble.append(cite);
      log.append(bubble);
    }
  }
  log.scrollTop = switched || atEnd ? log.scrollHeight : top;
  paintPending();
}
function showPreview(preview, title, callback, confirmLabel=title) {
  previewAction = callback;
  $("preview-title").textContent = preview.payload.context && !callback ? "当前参考" : "本次参考";
  $("preview-meta").textContent = title + " · " + preview.model + " · 预计输入 " + preview.characters + " 字符（额度 " + preview.limit + "）";
  const skipped = $("preview-skipped-refs");
  skipped.hidden = !preview.skipped_refs?.length;
  skipped.textContent = skipped.hidden ? "" : "缺少必引定稿（第 " + preview.skipped_refs.join("、") + " 章）。继续写作将跳过这些定稿。";
  const p = preview.payload, c = p.context || p, box = $("preview-content");
  box.replaceChildren();
  if (p.chat_style) box.append(details("创作助手聊天风格", p.chat_style));
  if (p.question) box.append(details("本轮问题", p.question));
  if (p.current_chapter) box.append(details("当前章节", p.current_chapter));
  if (p.context) {
    box.append(details("章节卡、现行规则与写作风格", {章节卡:c.card, 故事规则:c.rules, 写作风格:c.writing_style}));
    if (c.sources.length) box.append(el("p", "正文参考章节 · " + c.sources.map(s => "第 " + s.chapter + " 章").join("、"), "hint"));
    if (c.chapter_index?.length) {
      const index = c.chapter_index;
      const range = index.length === 1 ? index[0].number : index[0].number + "–" + index.at(-1).number;
      box.append(details("前章索引 · 第 " + range + " 章的目标与定稿台账", index));
    }
    for (const source of c.sources) box.append(details((source.status || "定稿") + "参考 · 第 " + source.chapter + " 章 · 稿件 #" + source.version, source));
    if (p.previous_draft) box.append(details("本次改稿底稿", p.previous_draft));
    if (c.replacement_range) box.append(details("替换选段", c.replacement_range.text));
    for (const range of c.replacement_ranges || []) box.append(details("选段 " + range.id, range.text));
    if (p.revision_instruction) box.append(details("本次写作要求", p.revision_instruction));
  }
  for (const ref of c.references || []) box.append(details("明确引用 · " + ref.label, ref.text));
  for (const entry of c.discussion || []) box.append(details("相关聊天 · 第 " + entry.turn + " 轮" + (entry.chapter_deleted ? " · 已删除章节" : entry.chapter ? " · 第 " + entry.chapter + " 章" : ""), entry));
  $("preview-confirm").hidden = !callback;
  $("preview-confirm").textContent = confirmLabel;
  $("input-preview").showModal();
}
$("preview-close").onclick = () => $("input-preview").close();
$("preview-confirm").onclick = () => {
  $("input-preview").close();
  const fn = previewAction;
  previewAction = null;
  return fn?.();
};
function updateChatButtons() {
  const locked = busy || !project;
  const chatLocked = locked || aiFeatures().writer === "none";
  for (const id of ["chat-add","chat-send","chat-preview"]) $(id).disabled = chatLocked || Boolean(chatRequest);
  $("chat-input").disabled = !project || aiFeatures().writer === "none" || Boolean(chatRequest);
  for (const cite of $("chat-log").querySelectorAll("button")) cite.disabled = locked || Boolean(chatRequest);
  $("personalize").disabled = $("chat-clear").disabled = locked;
  $("chat-card").disabled = locked || !active;
  $("chat-version").disabled = locked || !draft;
  showSelectionTools();
  $("revision-preview").disabled = $("revise-selection").disabled = locked || !draft || aiFeatures().writer !== "write";
  $("write-preview").disabled = locked || !active || aiFeatures().writer !== "write";
}
async function sendChat(show) {
  if (busy || chatRequest || aiFeatures().writer === "none") return;
  const data = {epoch:conversation().epoch, count:conversation().turns.length, number:active, version:draft?.id ?? null,
    question:$("chat-input").value, refs:[...pendingRefs]};
  const requestedProject = project, ticket = {epoch:data.epoch};
  const current = () => project === requestedProject && displayedProject === project && ticket === chatRequest;
  function track() {
    pendingRequests.set(requestedProject, ticket);
    chatRequest = ticket;
    updateChatButtons();
    paintPending();
  }
  function finish() {
    if (pendingRequests.get(requestedProject) === ticket) pendingRequests.delete(requestedProject);
    if (ticket === chatRequest) { chatRequest = null; renderStatus(); updateChatButtons(); paintPending(); }
    void drainProjectSaves();
  }
  function chatFailed(error) {
    if (!current()) return;
    $("chat-status").textContent = "";
    status(error.message || "创作助手聊天请求失败。", true);
  }
  clearPreviousError();
  track();
  async function send(preview) {
    if (project !== requestedProject || conversation().epoch !== data.epoch) return;
    track();
    ticket.replying = true;
    $("chat-status").textContent = replyPendingText;
    renderStatus();
    try {
      const result = await action("chat-send", {...data, token:preview.token});
      if (pendingRequests.get(requestedProject) !== ticket) return;
      if (!current()) {
        composers.delete(requestedProject);
        if (displayedProject === requestedProject) { pendingRefs = []; $("chat-input").value = ""; }
        return;
      }
      state.writer_chat = result;
      pendingRefs = [];
      $("chat-input").value = "";
      $("chat-status").textContent = "对话已保存";
      if (!busy && !latestStatus.error) status("对话已保存");
      paintChat();
      $("chat-log").scrollTop = $("chat-log").scrollHeight;
    } catch (error) { chatFailed(error); }
    finally { finish(); }
  }
  try {
    requireAppliedProfiles(["writer"]);
    const preview = await action("chat-preview", data);
    if (!current()) return;
    if (show || /全文|整章|全篇/.test(data.question) || data.refs.some(r => r.kind === "draft")) showPreview(preview, "发送给创作助手", () => send(preview));
    else await send(preview);
  } catch (error) { chatFailed(error); }
  finally { finish(); }
}
$("chat-send").onclick = () => sendChat(false);
$("chat-preview").onclick = () => sendChat(true);
$("personalize").onclick = () => {
  $("chat-menu").open = false;
  $("chat-style").value = state.chat_style || "";
  $("personalize-dialog").showModal();
  $("chat-style").focus();
};
$("cancel-chat-style").onclick = () => $("personalize-dialog").close();
$("save-chat-style").onclick = () => task("保存创作助手聊天风格……", async () => {
  const result = await action("chat-style", {style:$("chat-style").value});
  state.chat_style = result.chat_style;
  $("personalize-dialog").close();
  status("创作助手聊天风格已保存。");
});
$("chat-clear").onclick = () => {
  if (!confirm("确定清空本书整段创作助手聊天？对话、摘要、待发引用和等待中的回复都将清除。已保存的稿件版本仍可查看。")) return;
  return task("清空本书聊天……", async () => {
    state.writer_chat = await action("chat-clear", {confirmed:true, epoch:conversation().epoch});
    $("chat-menu").open = false;
    paintChat();
    status("本书创作助手聊天已清空。");
  });
};
