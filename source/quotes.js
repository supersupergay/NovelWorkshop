function sameQuotedPlace(issue) {
  const source = /^C(\d+)V(\d+)$/.exec(issue.source_id);
  const sameText = issue.source_id === "DRAFT" || source && Number(source[1]) === active && Number(source[2]) === draft?.id;
  if (!sameText || !issue.draft_quote || !issue.source_quote) return false;
  const a = quoteRanges($("body").value, issue.draft_quote), b = quoteRanges($("body").value, issue.source_quote);
  // Ambiguous repeated text may be two separate places; only deduplicate when
  // both quotations resolve uniquely to the same passage.
  return a.length === 1 && b.length === 1 && a[0][0] === b[0][0] && a[0][1] === b[0][1];
}
let lastLocation = null;
function quoteRanges(text, quote, includeVariants = false) {
  if (!quote || !quote.trim()) return [];
  const exact = [];
  for (let start = text.indexOf(quote); start !== -1; start = text.indexOf(quote, start + Math.max(1, quote.length))) exact.push([start, start + quote.length]);
  if (exact.length && !includeVariants) return exact;
  const canonical = c => ({'“':'"','”':'"','「':'"','」':'"','『':'"','』':'"','‘':"'",'’':"'",'，':',','。':'.','：':':','；':';','！':'!','？':'?','（':'(', '）':')'})[c] || c.normalize("NFKC");
  let normalized = "";
  const positions = [];
  let offset = 0;
  const ends = [];
  for (const character of text) {
    if (!/\s/u.test(character)) {
      const part = canonical(character);
      normalized += part;
      for (let j = 0; j < part.length; j++) { positions.push(offset); ends.push(offset + character.length); }
    }
    offset += character.length;
  }
  const needle = [...quote].filter(c => !/\s/u.test(c)).map(canonical).join("");
  const ranges = [];
  for (let start = normalized.indexOf(needle); start !== -1; start = normalized.indexOf(needle, start + needle.length)) ranges.push([positions[start], ends[start + needle.length - 1]]);
  return ranges;
}
let issueRanges = [];
// These ranges belong only to the current editor. The textarea still owns
// the active drag, caret, IME and normal editing behavior.
let selectedRanges = [], heldRanges = [];
function syncMarks() {
  const area = $("body");
  for (const marks of [$("body-marks"), $("selection-marks")]) {
    if (area.clientWidth) marks.style.width = area.clientWidth + "px";
    marks.scrollTop = area.scrollTop;
  }
}
function paintRanges(marks, ranges) {
  const text = $("body").value;
  marks.replaceChildren();
  if (!ranges.length) return;
  let offset = 0;
  for (const [start,end] of ranges) {
    if (end <= offset) continue;
    if (start > offset) marks.append(el("span", text.slice(offset,start)));
    marks.append(el("mark", text.slice(Math.max(start,offset),end)));
    offset = end;
  }
  marks.append(el("span", text.slice(offset) + "\u200b"));
  syncMarks();
}
function paintSelectionMarks(ranges) {
  paintRanges($("selection-marks"), ranges);
}
function clearBodySelection() {
  heldRanges = selectedRanges = [];
  lastLocation = null;
  const area = $("body");
  area.setSelectionRange(area.selectionEnd, area.selectionEnd);
  paintSelectionMarks([]);
  showSelectionTools();
  countWords();
}
function readBodySelection() {
  const area = $("body");
  if (document.activeElement !== area) return;
  const start = area.selectionStart, end = area.selectionEnd;
  const ranges = heldRanges.slice();
  if (start < end) ranges.push([start,end]);
  ranges.sort((a,b) => a[0] - b[0]);
  selectedRanges = [];
  for (const [left,right] of ranges) {
    const previous = selectedRanges.at(-1);
    if (previous && left < previous[1]) previous[1] = Math.max(previous[1],right);
    else selectedRanges.push([left,right]);
  }
  countWords();
  showSelectionTools();
}
function paintManuscript() {
  const text = $("body").value;
  countWords();
  issueRanges = [];
  if (aiFeatures().review && !draftChanged() && draft?.report?.issues) {
    for (const [index, issue] of draft.report.issues.entries()) {
      if (reviewChoices.cards.get(index)?.decision === "ignored") continue;
      for (const [start,end] of quoteRanges(text, issue.draft_quote, true)) issueRanges.push({start,end,index});
    }
  }
  showSelectionTools();
  issueRanges.sort((a,b) => a.start - b.start || b.end - a.end);
  paintRanges($("body-marks"), issueRanges.map(({start,end}) => [start,end]));
}
function showSelectionTools() {
  const hasVersion = Boolean(draft) && !draftChanged();
  const chatting = aiFeatures().writer !== "none";
  $("chat-selection").disabled = busy || Boolean(chatRequest) || !hasVersion || !selectedRanges.length;
  const hint = chatting && !hasVersion && selectedRanges.length > 0;
  $("selection-hint").hidden = !hint;
  const links = $("matching-issues");
  links.replaceChildren();
  const matching = issueRanges.filter(({start,end}) => selectedRanges.some(([left,right]) => end > left && start < right));
  const bar = $("selection-bar");
  bar.hidden = !selectedRanges.length || (!chatting && !matching.length);
  if (bar.hidden) return;
  for (const index of new Set(matching.map(range => range.index))) {
    const link = el("button","对应审稿 #" + (index+1));
    link.onclick = () => {
      switchPanel("review");
      if (!reviewChoices.cards.get(index)?.expanded) $("issue-toggle-" + index)?.click();
      $("issue-" + index).focus();
    };
    links.append(link);
  }
}
$("body").oninput = () => {
  heldRanges = selectedRanges = [];
  paintSelectionMarks([]);
  paintManuscript();
};
$("body").onpointerdown = event => {
  const area = $("body");
  if (event.button !== 0 || event.clientX >= area.getBoundingClientRect().left + area.clientWidth) return;
  heldRanges = event.ctrlKey ? selectedRanges : [];
  if (!heldRanges.length) $("selection-bar").hidden = true;
  // A Ctrl-drag starting inside the native selection would otherwise copy
  // the text into the manuscript instead of adding an overlapping range.
  if (event.ctrlKey && heldRanges.length) area.setSelectionRange(area.selectionEnd, area.selectionEnd);
  paintSelectionMarks(heldRanges);
};
$("body").onfocus = () => paintSelectionMarks(heldRanges);
$("body").onblur = () => paintSelectionMarks(selectedRanges);
$("body").onkeyup = $("body").onselectionchange = $("body").onpointerup = readBodySelection;
$("selection-bar").onmousedown = event => event.preventDefault();
$("body").oncopy = event => {
  if (selectedRanges.length < 2) return;
  const text = $("body").value;
  event.clipboardData.setData("text/plain", selectedRanges.map(([a,b]) => text.slice(a,b)).join("\n"));
  event.preventDefault();
};
$("body").onkeydown = event => {
  if (event.key === "Escape") return clearBodySelection();
  if (/^(Arrow\w+|Home|End|PageUp|PageDown)$/.test(event.key) || (event.ctrlKey && event.key.toLowerCase() === "a")) {
    heldRanges = [];
    paintSelectionMarks([]);
  }
  if (event.key !== "Tab" || event.shiftKey || !selectedRanges.length) return;
  const target = $("chat-selection").hidden || $("chat-selection").disabled ?
    $("matching-issues").firstElementChild : $("chat-selection");
  if (target) {
    event.preventDefault();
    target.focus();
  }
};
let scrollbarTimer, overScrollbar = false;
function revealScrollbar() {
  const area = $("body");
  area.dataset.scrolling = "true";
  clearTimeout(scrollbarTimer);
  if (!overScrollbar) scrollbarTimer = setTimeout(() => { delete area.dataset.scrolling; }, 3000);
}
function hoverScrollbar(hovering) {
  if (hovering === overScrollbar) return;
  overScrollbar = hovering;
  revealScrollbar();
}
$("body").onpointermove = event => {
  hoverScrollbar(event.clientX >= $("body").getBoundingClientRect().right - 14);
};
$("body").onpointerleave = () => hoverScrollbar(false);
$("body").onscroll = () => { revealScrollbar(); syncMarks(); };
window.addEventListener("resize", syncMarks);
if (window.ResizeObserver) new ResizeObserver(syncMarks).observe($("body"));
function locateQuote(quote) {
  switchPanel("body");
  const area = $("body"), text = area.value, ranges = quoteRanges(text, quote);
  if (!ranges.length) { status("当前正文找不到这段引文。正文可能已修改，或模型引文不准确；请重新审查。", true); return false; }
  const next = lastLocation?.text === text && lastLocation?.quote === quote ? (lastLocation.index + 1) % ranges.length : 0;
  const [start, end] = ranges[next];
  clearBodySelection();
  lastLocation = {text, quote, index:next};
  area.focus({preventScroll:true});
  area.setSelectionRange(start, end);
  area.scrollIntoView({block:"center", behavior:"auto"});
  // Measure actual soft wrapping with a hidden mirror, rather than estimating
  // line number from newlines. Preserve the textarea's selection and contents.
  const mirror = document.createElement("div"), marker = document.createElement("span");
  const style = getComputedStyle(area);
  for (const name of ["fontFamily", "fontSize", "fontWeight", "fontStyle", "lineHeight", "letterSpacing", "wordSpacing", "paddingTop", "paddingBottom", "paddingLeft", "paddingRight", "textIndent", "tabSize"]) mirror.style[name] = style[name];
  Object.assign(mirror.style, {position:"absolute", left:"-100000px", top:"0", visibility:"hidden", whiteSpace:"pre-wrap", overflowWrap:"break-word", boxSizing:"border-box", width:area.clientWidth + "px"});
  mirror.textContent = text.slice(0, start);
  marker.textContent = text.slice(start, end) || "\u200b";
  mirror.append(marker);
  document.body.append(mirror);
  const targetTop = Math.max(0, marker.offsetTop - mirror.offsetTop - area.clientHeight / 3);
  mirror.remove();
  const applySelection = () => {
    if (area.value !== text || lastLocation?.index !== next || lastLocation?.quote !== quote) return;
    area.focus({preventScroll:true});
    area.setSelectionRange(start, end);
    readBodySelection();
    area.scrollTop = targetTop;
    syncMarks();
  };
  applySelection();
  requestAnimationFrame(applySelection);
  status("已定位并选中正文引文" + (ranges.length > 1 ? "（第 " + (next + 1) + "/" + ranges.length + " 处，再次点击可切换）" : "") + "。");
  return true;
}
