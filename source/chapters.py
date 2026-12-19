"""Keep chapter and draft references stable while editing the displayed sequence."""
import json
import re

from providers import AppError


def positions(db):
    return dict(db.execute("SELECT number,COALESCE(position,number) FROM chapters"))


def allocate(db, preferred):
    last = db.execute("SELECT MAX(number) FROM chapters").fetchone()[0] or 0
    saved = db.execute("SELECT value FROM settings WHERE key='last_chapter_id'").fetchone()
    high = max(last, int(saved[0]) if saved else 0)
    existing = positions(db)
    reserved = {int(ref) for (refs,) in db.execute("SELECT refs FROM chapters")
                for ref in re.findall(r"\d+", refs) if int(ref) not in existing}
    identifier = max(preferred, high + 1)
    retired = db.execute("SELECT 1 FROM deleted_chapters WHERE number=?", (preferred,)).fetchone()
    if preferred in reserved and preferred not in existing.values() and not retired:
        identifier = preferred
    else:
        while identifier in reserved:
            identifier += 1
    if identifier > 999999999:
        raise AppError("章节编号超出范围。")
    db.execute("INSERT OR REPLACE INTO settings VALUES ('last_chapter_id',?)", (str(max(identifier, high)),))
    return identifier


def move(db, number, target, insert):
    if not 1 <= target <= 999999999:
        raise AppError("目标章号超出范围。")
    mapping = positions(db)
    origin = mapping[number]
    for identifier, position in mapping.items():
        if identifier == number:
            continue
        delta = 0
        if (insert and position >= target) or (not insert and target <= position < origin):
            delta = 1
        elif not insert and origin < position <= target:
            delta = -1
        if delta:
            if position + delta > 999999999:
                raise AppError("移动后章号超出范围。")
            db.execute("UPDATE chapters SET position=? WHERE number=?", (position + delta, identifier))
    db.execute("UPDATE chapters SET position=? WHERE number=?", (target, number))


def dependencies(db):
    chapters, versions = set(), set()

    def visit(obj):
        if isinstance(obj, list):
            for item in obj:
                visit(item)
        if not isinstance(obj, dict):
            return
        if obj.get("kind") == "issue" and isinstance(obj.get("text"), str):
            try:
                visit(json.loads(obj["text"]))
            except ValueError:
                pass  # Imported legacy references may contain a plain-text excerpt.
        for key, value in obj.items():
            if key in {"chapter","number","active","previous","draft_source"} and type(value) is int:
                chapters.add(value)
            if key in {"version","latest","result","parent"} and type(value) is int:
                versions.add(value)
            if key == "versions" and isinstance(value, dict):
                for chapter, version in value.items():
                    if re.fullmatch(r"[1-9][0-9]{0,8}", chapter) and type(version) is int:
                        chapters.add(int(chapter))
                        versions.add(version)
            if key == "source_id" and isinstance(value, str):
                match = re.fullmatch(r"C([0-9]{1,10})V([0-9]{1,10})", value)
                if match and obj.get("source_verified"):
                    chapters.add(int(match[1]))
                    versions.add(int(match[2]))
            visit(value)
    for report, basis in db.execute("SELECT report,writing_basis FROM drafts WHERE report IS NOT NULL OR writing_basis IS NOT NULL"):
        if report:
            visit(json.loads(report))
        if basis:
            visit(json.loads(basis))
    for (data,) in db.execute("SELECT value FROM settings WHERE key IN ('writer_chat','workspace')"):
        visit(json.loads(data))
    for (refs,) in db.execute("SELECT refs FROM chapters"):
        chapters.update(map(int, re.findall(r"\d+", refs)))
    return chapters, versions


def detach_workspace_chapters(workspace, deleted):
    if type(workspace.get("active")) is int and workspace["active"] in deleted:
        # Recover unsubmitted editor text as a new, unsaved card.
        workspace.update(active=None, version=None)
    composer = workspace.get("chat_composer")
    if isinstance(composer, dict) and isinstance(composer.get("refs"), list):
        composer["refs"] = [ref for ref in composer["refs"] if not isinstance(ref, dict)
                            or type(ref.get("chapter")) is not int or ref["chapter"] not in deleted or ref.get("kind") == "message"]


def without_ref(refs, number):
    terms = re.split(r"[,，、\s]+", refs.strip())
    return ",".join(ref for ref in terms if ref != str(number)) if str(number) in terms else refs


def remove(db, chapter, selected=None, confirmed_final=False):
    row = db.execute("SELECT COALESCE(position,number),canon FROM chapters WHERE number=?", (chapter,)).fetchone()
    if not row:
        raise AppError("章节已不存在，请刷新后重试。")
    position, canon = row
    if selected is None:
        if db.execute("SELECT 1 FROM drafts WHERE chapter=?", (chapter,)).fetchone():
            raise AppError("此章仍有稿件，无法删除。")
        db.execute("INSERT INTO deleted_chapters VALUES (?,?)", (chapter, position))
        for number, refs in db.execute("SELECT number,refs FROM chapters WHERE refs != ''").fetchall():
            remaining = without_ref(refs, chapter)
            if remaining != refs:
                db.execute("UPDATE chapters SET refs=? WHERE number=?", (remaining, number))
        row = db.execute("SELECT value FROM settings WHERE key='workspace'").fetchone()
        workspace = json.loads(row[0]) if row else None
        if workspace:
            detach_workspace_chapters(workspace, {chapter})
            workspace["refs"] = without_ref(workspace["refs"], position)
            db.execute("UPDATE settings SET value=? WHERE key='workspace'", (json.dumps(workspace, ensure_ascii=False),))
        last = db.execute("SELECT MAX(number) FROM chapters").fetchone()[0]
        db.execute("""INSERT INTO settings VALUES ('last_chapter_id',?)
                      ON CONFLICT(key) DO UPDATE SET value=MAX(CAST(settings.value AS INTEGER),?)""", (str(last), last))
        db.execute("DELETE FROM chapters WHERE number=?", (chapter,))
        return
    if not isinstance(selected, list) or not selected or any(type(v) is not int for v in selected):
        raise AppError("请勾选要清理的稿件。")
    selected = sorted(set(selected))
    includes_final = False
    for identifier in selected:
        row = db.execute("SELECT approved FROM drafts WHERE chapter=? AND id=?", (chapter, identifier)).fetchone()
        if not row:
            raise AppError(f"稿件 #{identifier} 已不存在。")
        includes_final |= bool(row[0])
    if includes_final and confirmed_final is not True:
        raise AppError("所选稿件包含已定稿版本。清理不可恢复，请明确确认后再继续。")
    last = db.execute("SELECT MAX(id) FROM drafts").fetchone()[0]
    db.execute("""INSERT INTO settings VALUES (\x27last_draft_id\x27,?)
                  ON CONFLICT(key) DO UPDATE SET value=MAX(CAST(settings.value AS INTEGER),?)""", (str(last), last))
    # Parent IDs precede their children. Reconnect in order, including adjacent selections.
    for identifier in selected:
        db.execute("""UPDATE drafts SET parent=(SELECT parent FROM drafts WHERE id=?)
                      WHERE chapter=? AND parent=?""", (identifier, chapter, identifier))
    db.executemany("DELETE FROM settings WHERE key=?", ((f"note_draft:{v}",) for v in selected))
    db.executemany("DELETE FROM drafts WHERE chapter=? AND id=?", ((chapter, v) for v in selected))
    if canon in selected:
        db.execute("UPDATE chapters SET canon=NULL WHERE number=?", (chapter,))
    detach_versions(db, chapter, set(selected))


def has_record(draft):
    return bool(draft["approved"] or draft["notes_saved"] or draft["notes"])


def detach_versions(db, chapter, removed):
    for key, raw in db.execute("SELECT key,value FROM settings WHERE key IN ('writer_chat','workspace')").fetchall():
        stored = json.loads(raw)
        if stored is None:
            continue
        if key == "writer_chat":
            for turn in stored["turns"]:
                turn["refs"] = [ref for ref in turn["refs"] if ref.get("version") not in removed]
                plan = turn["plan"]
                if plan and (plan["version"] in removed or plan["latest"] in removed):
                    turn["plan"] = turn["result"] = None
                if turn["result"] in removed:
                    turn["result"] = None
        else:
            composer = stored.get("chat_composer")
            if composer:
                composer["refs"] = [ref for ref in composer["refs"] if ref.get("version") not in removed]
            if stored["version"] in removed:
                latest = db.execute("SELECT id,body,notes,notes_saved,approved,report FROM drafts WHERE chapter=? ORDER BY id DESC LIMIT 1", (chapter,)).fetchone()
                notes = latest["notes"] if latest else ""
                if latest and not has_record(latest):
                    notes = json.loads(latest["report"] or "{}").get("notes", "")
                if latest:
                    staged = db.execute("SELECT value FROM settings WHERE key=?", (f"note_draft:{latest['id']}",)).fetchone()
                    if staged:
                        notes = staged[0]
                stored.update(version=latest["id"] if latest else None, body=latest["body"] if latest else "",
                              notes=notes, instruction="")
        db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(stored, ensure_ascii=False), key))
