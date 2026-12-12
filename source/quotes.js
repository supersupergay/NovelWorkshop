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
function syncMarks() {
  const area = $("body"), marks = $("body-marks");
  if (area.clientWidth) marks.style.width = area.clientWidth + "px";
  marks.scrollTop = area.scrollTop;
}
function paintManuscript() {
  const area = $("body"), marks = $("body-marks"), text = area.value;
  countWords();
  $("selection-bar").hidden = true;
  marks.replaceChildren();
  issueRanges = [];
  if (!aiFeatures().review || draftChanged() || !draft?.report?.issues.length) return;
  for (const [index, issue] of draft.report.issues.entries()) {
    if (reviewChoices.cards.get(index)?.decision === "ignored") continue;
    for (const [start,end] of quoteRanges(text, issue.draft_quote, true)) issueRanges.push({start,end,index});
  }
  if (!issueRanges.length) return;
  issueRanges.sort((a,b) => a.start - b.start || b.end - a.end);
  let offset = 0;
  for (const {start,end} of issueRanges) {
    if (end <= offset) continue;
    if (start > offset) marks.append(el("span", text.slice(offset,start)));
    marks.append(el("mark",text.slice(Math.max(start,offset),end)));
    offset = end;
  }
  marks.append(el("span",text.slice(offset) + "\u200b"));
  syncMarks();
}
function showSelectionTools(event) {
  const area = $("body"), bar = $("selection-bar");
  bar.hidden = true;
  if (event?.key === "Escape" || busy || document.activeElement !== area || area.selectionStart === area.selectionEnd) return;
  const hasVersion = Boolean(draft) && !draftChanged();
  $("chat-selection").disabled = !hasVersion;
  const chatting = aiFeatures().writer !== "none";
  $("selection-hint").hidden = !chatting || hasVersion;
  const links = $("matching-issues");
  links.replaceChildren();
  const matching = issueRanges.filter(({start,end}) => end > area.selectionStart && start < area.selectionEnd);
  if (!chatting && !matching.length) return;
  for (const index of new Set(matching.map(range => range.index))) {
    const link = el("button","对应审稿 #" + (index+1));
    link.onclick = () => {
      switchPanel("review");
      if (!reviewChoices.cards.get(index)?.expanded) $("issue-toggle-" + index)?.click();
      $("issue-" + index).focus();
    };
    links.append(link);
  }
  const rect = area.getBoundingClientRect();
  bar.hidden = false;
  const x = event?.clientX ?? rect.left + rect.width/2;
  const y = event?.clientY ?? rect.top + 36;
  bar.style.left = Math.max(8,Math.min(x - bar.offsetWidth/2,window.innerWidth - bar.offsetWidth - 8)) + "px";
  bar.style.top = Math.max(8,Math.min(y - bar.offsetHeight - 9,window.innerHeight - bar.offsetHeight - 8)) + "px";
}
$("body").oninput = paintManuscript;
$("body").onpointerup = $("body").onkeyup = showSelectionTools;
$("body").onselectionchange = () => {
  if (document.activeElement === $("body")) showSelectionTools();
};
$("body").onkeydown = event => {
  if (event.key !== "Tab" || event.shiftKey || $("selection-bar").hidden) return;
  const target = $("chat-selection").hidden || $("chat-selection").disabled ?
    $("matching-issues").firstElementChild : $("chat-selection");
  if (target) {
    event.preventDefault();
    target.focus();
  }
};
$("body").onscroll = () => { syncMarks(); $("selection-bar").hidden = true; };
$("selection-bar").onmousedown = event => event.preventDefault();
document.addEventListener("pointerdown", event => {
  if (event.target !== $("body") && !$("selection-bar").contains(event.target)) $("selection-bar").hidden = true;
});
document.addEventListener("focusin", event => {
  if (event.target !== $("body") && !$("selection-bar").contains(event.target)) $("selection-bar").hidden = true;
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") $("selection-bar").hidden = true;
});
window.addEventListener("resize", () => { syncMarks(); $("selection-bar").hidden = true; });
if (window.ResizeObserver) new ResizeObserver(syncMarks).observe($("body"));
function locateQuote(quote) {
  switchPanel("body");
  const area = $("body"), text = area.value, ranges = quoteRanges(text, quote);
  if (!ranges.length) { status("当前正文找不到这段引文。正文可能已修改，或模型引文不准确；请重新审查。", true); return false; }
  const next = lastLocation?.text === text && lastLocation?.quote === quote ? (lastLocation.index + 1) % ranges.length : 0;
  const [start, end] = ranges[next];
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
    area.scrollTop = targetTop;
    syncMarks();
  };
  applySelection();
  requestAnimationFrame(applySelection);
  status("已定位并选中正文引文" + (ranges.length > 1 ? "（第 " + (next + 1) + "/" + ranges.length + " 处，再次点击可切换）" : "") + "。");
  return true;
}
