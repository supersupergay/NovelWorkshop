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
    if preferred in reserved and preferred not in existing.values():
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
                chapters.update(map(int, value))
                versions.update(value.values())
            if key == "source_id" and isinstance(value, str):
                match = re.fullmatch(r"C(\d+)V(\d+)", value)
                if match:
                    chapters.add(int(match[1]))
                    versions.add(int(match[2]))
            visit(value)
    for row in db.execute("SELECT report,writing_basis,parent FROM drafts"):
        if row[2]:
            versions.add(row[2])
        for data in row[:2]:
            if data:
                visit(json.loads(data))
    for (data,) in db.execute("SELECT value FROM settings WHERE key IN ('writer_chat','workspace')"):
        visit(json.loads(data))
    for (refs,) in db.execute("SELECT refs FROM chapters"):
        chapters.update(map(int, re.findall(r"\d+", refs)))
    return chapters, versions


def remove(db, chapter, selected=None):
    referenced_chapters, referenced_versions = dependencies(db)
    if selected is None:
        if chapter in referenced_chapters or db.execute("SELECT 1 FROM drafts WHERE chapter=?", (chapter,)).fetchone():
            raise AppError("此章有稿件或仍被引用，无法删除。")
        last = db.execute("SELECT MAX(number) FROM chapters").fetchone()[0]
        db.execute("""INSERT INTO settings VALUES ('last_chapter_id',?)
                      ON CONFLICT(key) DO UPDATE SET value=MAX(CAST(settings.value AS INTEGER),?)""", (str(last), last))
        db.execute("DELETE FROM chapters WHERE number=?", (chapter,))
        return
    if not isinstance(selected, list) or not selected or any(type(v) is not int for v in selected):
        raise AppError("请勾选要清理的稿件。")
    for identifier in set(selected):
        row = db.execute("SELECT approved FROM drafts WHERE chapter=? AND id=?", (chapter, identifier)).fetchone()
        if not row or row[0] or identifier in referenced_versions:
            raise AppError(f"稿件 #{identifier} 已定稿、仍被引用或已不存在。")
    last = db.execute("SELECT MAX(id) FROM drafts").fetchone()[0]
    db.execute("""INSERT INTO settings VALUES (\x27last_draft_id\x27,?)
                  ON CONFLICT(key) DO UPDATE SET value=MAX(CAST(settings.value AS INTEGER),?)""", (str(last), last))
    db.executemany("DELETE FROM drafts WHERE chapter=? AND id=?", ((chapter, v) for v in set(selected)))
