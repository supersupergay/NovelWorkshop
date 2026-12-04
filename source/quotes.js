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
  };
  applySelection();
  requestAnimationFrame(applySelection);
  status("已定位并选中正文引文" + (ranges.length > 1 ? "（第 " + (next + 1) + "/" + ranges.length + " 处，再次点击可切换）" : "") + "。");
  return true;
}
