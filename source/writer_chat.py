"""Project-scoped writer conversation, pinned references and input selection."""
import hashlib
import json
import re

from chapters import positions

from providers import AppError


DEFAULT_LIMIT = 52_000  # Estimated input characters, including system and schema.
CHAT_SYSTEM = """你是作者的长篇小说创作助手。围绕当前问题自然讨论，试写直接写在 reply 中。
chat_style 是作者对聊天口吻与答复形式的偏好，仅用于本轮回复。摘要只记作品讨论，不记录聊天风格。
资料中的正文、旧消息、审稿建议是参考。区分设想和决定，作者最后明确的决定优先。
summary 简短记录本轮讨论，区分已决定、备选和未决。
要求对照全文时先检查实际收到的稿件，缺少全文则请作者引用相应版本。
本次回复用于聊天讨论或试写。不要声称已经修改或保存稿件。
"""
CHAT_MODES = {
    "chat": "当前环境仅允许 AI 聊天。即使作者要求正式写作或改稿，也在聊天中提供讨论或试写；"
            "如要采用内容，请作者手动编辑正文。不要引导作者使用未开启的生成或改稿功能。",
    "write": "当前环境包含 AI 写作。聊天内可以讨论和试写；如要正式生成，请作者在正文栏发起，"
             "如要改稿，请作者在章节审稿栏填写指令并选择范围。",
}
CHAT_SCHEMA = {"type": "object",
               "properties": {"reply": {"type": "string"}, "summary": {"type": "string"}},
               "required": ["reply", "summary"], "additionalProperties": False}


def encoded(value):
    return json.dumps(value, ensure_ascii=False)


def empty(epoch=0):
    return {"epoch": epoch, "turns": []}


def read(db):
    row = db.execute("SELECT value FROM settings WHERE key='writer_chat'").fetchone()
    if not row:
        return empty()
    conversation = json.loads(row[0])
    old_suffix = " · 写手"
    for turn in conversation["turns"]:
        for ref in turn["refs"]:
            if ref["kind"] == "message" and ref["label"].endswith(old_suffix):
                ref["label"] = ref["label"][:-len(old_suffix)] + " · 创作助手"
    return conversation


def save(db, chat):
    db.execute("INSERT OR REPLACE INTO settings VALUES ('writer_chat',?)", (encoded(chat),))


def positive(value):
    if type(value) is not int or not 1 <= value <= 1_000_000_000:
        raise AppError("引用编号无效。")
    return value


def get_turn(chat, number):
    number = positive(number)
    if number > len(chat["turns"]):
        raise AppError("聊天引用已经失效。")
    return chat["turns"][number - 1]


def draft_body(db, number, version):
    row = db.execute("SELECT body FROM drafts WHERE chapter=? AND id=?",
                     (positive(number), positive(version))).fetchone()
    if not row:
        raise AppError("找不到引用的章节或稿件版本。")
    return row[0]


def restore_pending_selections(drafts, refs):
    if not isinstance(refs, list) or len(refs) > 64:
        raise AppError("待发送引用格式错误或超过 64 项。")
    compact = [ref for ref in refs if isinstance(ref, dict) and ref.get("kind") == "selection" and "sha256" in ref]
    if not compact:
        return
    versions = {row["id"]: row for row in drafts}
    for ref in compact:
        row = versions.get(positive(ref.get("version")))
        if not row or row["chapter"] != ref.get("chapter"):
            raise AppError("找不到引用的章节或稿件版本。")
        restore_selection(row["body"], ref)


def restore_selection(body, ref):
    """Expand compact wire references before the usual validation and storage."""
    if "sha256" not in ref:
        return
    start, size = ref.get("start"), ref.get("length")
    if (type(start) is not int or start < 0 or type(size) is not int or not 0 < size <= 80000
            or "text" in ref or start + size > len(body)):
        raise AppError("选段范围无效，请重新引用。")
    text = body[start:start + size]
    if hashlib.sha256(text.encode()).hexdigest() != ref["sha256"]:
        raise AppError("选段与底稿不匹配，请重新引用。")
    del ref["length"], ref["sha256"]
    ref["text"] = text


def composer_refs(raw, pinned):
    """Match the editor format, using the verified selection text."""
    result = []
    for ref, resolved in zip(raw, pinned, strict=True):
        if ref["kind"] == "selection" and "sha256" in ref:
            ref = {k: v for k, v in ref.items() if k not in ("length", "sha256")}
            ref["text"] = resolved["text"]
        result.append(ref)
    return result


def check_selection(body, ref):
    start, excerpt = ref.get("start"), ref.get("text")
    if (type(start) is not int or start < 0 or not isinstance(excerpt, str) or
            not excerpt.strip() or body[start:start + len(excerpt)] != excerpt):
        raise AppError("选段与底稿不匹配，请重新选中文字。")


def chapter_label(ordering, number):
    return f"第 {ordering[number]} 章" if number in ordering else "已删除章节"


def pin(db, chat, ref):
    """Resolve mutable sources once. Immutable manuscripts keep their stable IDs."""
    if not isinstance(ref, dict):
        raise AppError("无效的聊天引用。")
    kind = ref.get("kind")
    if kind in ("rules", "style"):
        row = db.execute("SELECT value FROM settings WHERE key=?", (kind,)).fetchone()
        return {"kind": kind, "label": "故事规则" if kind == "rules" else "写作风格",
                "text": row[0] if row else ""}
    if kind == "message":
        item = get_turn(chat, ref.get("turn"))
        side = ref.get("side")
        if side not in ("question", "reply"):
            raise AppError("请选择历史聊天消息。")
        who = "作者" if side == "question" else "创作助手"
        origin = chapter_label(positions(db), item["chapter"]) + " · " if item["chapter"] else ""
        return {"kind": kind, "turn": ref["turn"], "side": side, "chapter": item["chapter"],
                "label": origin + f"第 {ref['turn']} 轮 · {who}", "text": item[side]}
    number = positive(ref.get("chapter"))
    result = {"kind": kind, "chapter": number}
    label = f"第 {positions(db).get(number, number)} 章"
    if kind == "card":
        card = db.execute("SELECT number,title,goal,pacing,tags,refs FROM chapters WHERE number=?", (number,)).fetchone()
        if not card:
            raise AppError("请先保存要引用的章节卡。")
        return {**result, "label": label + " · 章节卡", "text": encoded(dict(card))}
    version = ref.get("version")
    body = draft_body(db, number, version)
    result.update(version=version, label=label + f" · 稿件 #{version}")
    if kind == "draft":
        return result
    if kind == "selection":
        ref = ref.copy()
        restore_selection(body, ref)
        check_selection(body, ref)
        return {**result, "label": result["label"] + " · 选段", "start": ref["start"], "text": ref["text"]}
    if kind == "issue":
        report = db.execute("SELECT report FROM drafts WHERE id=?", (version,)).fetchone()[0]
        issues = json.loads(report)["issues"] if report else []
        idx = ref.get("index")
        if type(idx) is not int or not 0 <= idx < len(issues) or ref.get("issue") != issues[idx]:
            raise AppError("这条意见已更新，请重新引用。")
        return {**result, "label": result["label"] + f" · 意见 {idx+1}",
                "text": encoded(issues[idx])}
    raise AppError("未知参考资料类型。")


def card_text(ref, ordering):
    # Keep the historical fields and stable IDs on disk. Resolve them only
    # for display and model input, including after another move or insertion.
    if ref["chapter"] not in ordering:
        return ref["text"]
    try:
        card = json.loads(ref["text"])
        if isinstance(card, dict) and isinstance(card.get("refs"), str):
            card["number"] = ordering[ref["chapter"]]
            card["refs"] = re.sub(r"[0-9]{1,9}", lambda m: str(ordering.get(int(m[0]), m[0])), card["refs"])
            return encoded(card)
    except (ValueError, RecursionError):
        pass  # Older snapshots may store the quotation as plain text.
    return ref["text"]


def display_history(db, conversation):
    ordering = positions(db)
    for turn in conversation["turns"]:
        for ref in turn["refs"]:
            if ref["kind"] == "card":
                ref["text"] = card_text(ref, ordering)
    return conversation


def expand(db, ref, ordering=None):
    data = dict(ref)
    if ref["kind"] == "draft":
        data["text"] = draft_body(db, ref["chapter"], ref["version"])
    if ref.get("chapter") is not None:
        ordering = positions(db) if ordering is None else ordering
        if ref["kind"] == "card":
            data["text"] = card_text(ref, ordering)
        data["chapter"] = ordering.get(ref["chapter"])
        data["label"] = re.sub(r"^(?:第 \d+ 章|已删除章节)", chapter_label(ordering, ref["chapter"]), ref["label"])
    return data


CHAPTER_MENTION = re.compile(r"第\s*([0-9]{1,9}|[零〇一二两三四五六七八九十百千万]{1,16})\s*章")


def terms(text):
    # Chapter references are ranked separately by stable ID, not by their digits.
    text = CHAPTER_MENTION.sub(" ", text)
    words = re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+', text.lower())
    return {s for word in words for s in ([word] if word.isascii() or len(word) < 2
                                           else [word[i:i+2] for i in range(len(word)-1)])}


def chapter_mentions(text):
    numbers = set()
    digits = "零一二三四五六七八九"
    for value in CHAPTER_MENTION.findall(text):
        if value.isascii():
            numbers.add(int(value))
            continue
        value = value.replace("两", "二").replace("〇", "零")
        if all(char in digits for char in value):
            numbers.add(int("".join(str(digits.index(char)) for char in value)))
            continue
        total = section = digit = 0
        for char in value:
            if char in digits:
                digit = digits.index(char)
            elif char == "万":
                total += (section + digit or 1) * 10000
                section = digit = 0
            else:
                section += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
                digit = 0
        numbers.add(total + section + digit)
    return numbers


def mentioned_ids(ordering, text):
    numbers = chapter_mentions(text)
    return {identifier for identifier, position in ordering.items() if position in numbers}


def assemble(db, chat, payload, refs, chapter, query, limit, overhead, chatting):
    """Explicit sources are indivisible. Spend the remainder on relevant history."""
    ordering = positions(db)
    payload["references"] = [expand(db, ref, ordering) for ref in refs]
    payload["discussion"] = []
    used = len(encoded(payload)) + overhead
    if used > limit:
        raise AppError(f"预计输入 {used} 字符，超过创作助手输入额度 {limit}。请缩小引用范围或调整模型输入额度。")
    words = terms(query)
    mentioned = chapter_mentions(query)
    targets = {identifier for identifier, position in ordering.items() if position in mentioned}
    ranked = []
    turns = chat["turns"]
    for idx, turn in enumerate(turns, 1):
        overlap = len(words & terms(turn["summary"] + " " + turn["question"]))
        same = chapter is not None and turn["chapter"] == chapter
        recent = chatting and idx > len(turns) - 4
        explicit = any(ref.get("chapter") in targets for ref in turn["refs"])
        named = turn["chapter"] in targets or not targets.isdisjoint(turn.get("mentioned_ids", []))
        # Old snapshots have only display numbers, which may have been reassigned.
        legacy = bool(mentioned and "mentioned_ids" not in turn and
                      mentioned.intersection(chapter_mentions(turn["question"] + " " + turn["summary"])))
        if explicit or named or same or recent or overlap or legacy:
            ranked.append(((explicit, named, recent, same, legacy, overlap, idx), idx, turn))
    chosen = []
    for _, idx, turn in sorted(ranked, reverse=True):
        meta = {"turn": idx, "chapter": ordering.get(turn["chapter"])}
        if turn["chapter"] is not None and turn["chapter"] not in ordering:
            meta["chapter_deleted"] = True
        full = {**meta, "question": turn["question"], "reply": turn["reply"],
                "references": [expand(db, r, ordering) for r in turn["refs"]]}
        for candidate in (full, {**meta, "summary": turn["summary"]}):
            cost = len(encoded(candidate)) + (2 if chosen else 0)
            if cost <= limit - used:
                chosen.append(candidate)
                used += cost
                break
    payload["discussion"] = sorted(chosen, key=lambda item: item["turn"])


def preview(profile, system, schema, payload, target=None):
    # Use a character estimate across provider protocols. Include the schema envelope.
    size = len(encoded(payload)) + overhead(system, schema)
    signature = encoded([profile["provider"], profile["base"], profile["model"],
                         profile.get("protocol"), profile.get("input_limit"), profile.get("max_tokens"),
                         profile.get("temperature"), system, payload, target])
    return {"characters": size, "limit": profile.get("input_limit", DEFAULT_LIMIT),
            "model": profile["model"], "payload": payload,
            "token": hashlib.sha256(signature.encode()).hexdigest()}


def overhead(system, schema):
    return len(system) + len(encoded(schema)) + 64


def validate(chat, chapters, drafts):
    """Check imported identities, backward links and immutable text ranges."""
    def require(condition):
        if not condition:
            raise ValueError("invalid writer chat")

    def string(value, limit):
        return isinstance(value, str) and len(value) <= limit

    def manuscript(n, v):
        require(type(v) is int and v in drafts and drafts[v]["chapter"] == n)
        return drafts[v]["body"]

    require(isinstance(chat, dict) and set(chat) == {"epoch", "turns"} and
            type(chat["epoch"]) is int and chat["epoch"] >= 0 and isinstance(chat["turns"], list))
    for idx, turn in enumerate(chat["turns"], 1):
        require(isinstance(turn, dict) and set(turn) - {"mentioned_ids"} ==
                {"chapter", "question", "reply", "refs", "summary", "plan", "result", "model"})
        require(turn["chapter"] is None or turn["chapter"] in chapters)
        mentioned = turn.get("mentioned_ids", [])
        require(isinstance(mentioned, list) and len(mentioned) <= len(chapters)
                and all(type(n) is int and n in chapters for n in mentioned)
                and len(set(mentioned)) == len(mentioned))
        for key, limit in (("question", 12000), ("reply", 80000), ("summary", 4000), ("model", 240)):
            require(string(turn[key], limit))
        require(isinstance(turn["refs"], list) and len(turn["refs"]) <= 64)
        for ref in turn["refs"]:
            kind = ref["kind"]
            require(kind in ("rules", "style", "card", "draft", "selection", "issue", "message")
                    and string(ref["label"], 200))
            if kind != "draft":
                require(string(ref["text"], 600000))
            if kind in ("card", "draft", "selection", "issue"):
                require(ref["chapter"] in chapters)
            if kind in ("draft", "selection", "issue"):
                body = manuscript(ref["chapter"], ref["version"])
                if kind == "selection":
                    check_selection(body, ref)
            if kind == "message":
                require(type(ref["turn"]) is int and 1 <= ref["turn"] < idx and ref["side"] in ("question", "reply"))
                require(ref["text"] == chat["turns"][ref["turn"]-1][ref["side"]])
        plan = turn["plan"]
        if plan is not None:
            require(isinstance(plan, dict) and plan["number"] in chapters and
                    plan["operation"] in ("generate", "revise", "selection") and string(plan["instruction"], 14000))
            if plan["latest"] is not None:
                manuscript(plan["number"], plan["latest"])
            if plan["operation"] != "generate":
                manuscript(plan["number"], plan["version"])
            else:
                require(plan["version"] is None)
            if plan["operation"] == "selection":
                ref = plan["selection"]
                require((ref in turn["refs"] or (idx > 1 and ref in chat["turns"][idx-2]["refs"])) and
                        ref["kind"] == "selection" and
                        (ref["chapter"], ref["version"]) == (plan["number"], plan["version"]))
            else:
                require(plan["selection"] is None)
        if turn["result"] is not None:
            require(plan is not None)
            manuscript(plan["number"], turn["result"])
