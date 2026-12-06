"""Local project catalog and portable, validated JSON project files."""
import json
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import uuid
import time
from datetime import datetime
from contextlib import ExitStack, closing, contextmanager

from providers import AppError
from chapters import dependencies
import writer_chat

FORMAT = "novel-workshop-project"
MAX_PROJECT_BYTES = 128 * 1024 * 1024


@contextmanager
def connection(path):
    db = sqlite3.connect(path)
    try:
        with db:
            yield db
    finally:
        db.close()


def text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("invalid text")
    return value


def integer(value):
    if type(value) is not int or not 1 <= value <= 1_000_000_000:
        raise ValueError("invalid integer")
    return value


def basis(value):
    if not isinstance(value, dict) or set(value) - {"rules", "previous", "draft_source", "position", "index_count", "index_hash", "card", "versions", "writing_style", "review_requirements"}:
        raise ValueError("invalid basis")
    for field in ("draft_source","position"):
        if field in value:
            integer(value[field])
    if "index_count" in value or "index_hash" in value:
        if type(value.get("index_count")) is not int or not 0 <= value["index_count"] <= 100 or not re.fullmatch("[a-f0-9]{64}", value.get("index_hash", "")):
            raise ValueError("invalid chapter index")
    text(value["rules"], 16000)
    text(value.get("writing_style", ""), 12000)
    text(value.get("review_requirements", ""), 12000)
    text(value["card"].get("pacing", ""), 6000)
    if value["previous"] is not None:
        integer(value["previous"])
    for key, limit in (("title", 200), ("goal", 12000), ("tags", 1000), ("refs", 200)):
        text(value["card"][key], limit)
    if set(value["card"]) - {"title", "goal", "tags", "refs", "pacing"} or not isinstance(value["versions"], dict):
        raise ValueError("invalid basis fields")
    for key, version in value["versions"].items():
        if not re.fullmatch(r"[1-9][0-9]{0,8}", key):
            raise ValueError("invalid reference")
        integer(version)


def rebase_workspace(workspace, chapters, references, deleted):
    """Translate the validated editor snapshot's display numbers after another tab reorders the book."""
    positions = {c["number"]: c.get("position", c["number"]) for c in chapters}
    occupied = set(positions.values())

    def display_reference(match):
        ref = match[0]
        if isinstance(references, dict) and ref in references:
            chapter_id = references[ref]
            if type(chapter_id) is int and chapter_id in positions:
                return str(positions[chapter_id])
            if type(chapter_id) is int and chapter_id in deleted:
                return ""
            if chapter_id is None and int(ref) not in occupied:
                return ref
        raise AppError("参考章号已变动，无法确认编辑中的引用。请核对章号后保存。")

    updated = dict(workspace)
    if updated["active"] is not None:
        updated["number"] = str(positions[updated["active"]])
    updated["refs"] = re.sub(r"[0-9]+", display_reference, updated["refs"])
    if deleted and updated["refs"] != workspace["refs"]:
        updated["refs"] = ",".join(filter(None, re.split(r"[,，、\s]+", updated["refs"])))
    if len(updated["refs"]) > 200:
        raise AppError("重新编号后参考章节超过 200 字符，请核对后保存。")
    return updated


def validate_workspace(value, chapters, drafts, conversation=None):
    if value is None:
        return None
    if isinstance(value, dict):
        value.setdefault("pacing", "")
        value.setdefault("review_requirements", "")
        value.setdefault("commentator_persona", "")
        value.setdefault("comment_reply", "")
    if isinstance(value, dict) and "next_plan" in value:
        plan = value["next_plan"]
        if not isinstance(plan, dict) or set(plan) != {"title","goal"}:
            raise ValueError("invalid next chapter")
        text(plan["title"], 200)
        text(plan["goal"], 12000)
    if isinstance(value, dict) and "chat_composer" in value:
        composer = value["chat_composer"]
        if not isinstance(composer, dict) or set(composer) != {"epoch", "text", "refs"}:
            raise ValueError("invalid chat composer")
        text(composer["text"], 12000)
        if (not conversation or type(composer["epoch"]) is not int or composer["epoch"] != conversation["epoch"]
                or not isinstance(composer["refs"], list) or len(composer["refs"]) > 64):
            raise ValueError("outdated chat composer")
        for ref in composer["refs"]:
            kind = ref["kind"]
            if kind not in ("draft", "card", "issue", "message", "selection", "rules", "style"):
                raise ValueError("unknown pending reference")
            if kind in ("draft", "card", "issue", "selection") and ref["chapter"] not in chapters:
                raise ValueError("unknown pending chapter")
            if kind in ("draft", "issue", "selection"):
                draft = drafts[ref["version"]]
                if ref["chapter"] != draft["chapter"]:
                    raise ValueError("unknown pending version")
                if kind == "selection":
                    writer_chat.check_selection(draft["body"], ref)
                if kind == "issue" and (type(ref["index"]) is not int or not isinstance(ref["issue"], dict)):
                    raise ValueError("invalid pending issue")
            if kind == "message":
                writer_chat.get_turn(conversation, ref["turn"])
                if ref["side"] not in ("question", "reply"):
                    raise ValueError("invalid pending message")
    if not isinstance(value, dict) or set(value) - {"chat_composer","next_plan","insert_chapter"} != {"commentator_persona", "comment_reply", "pacing", "review_requirements", "active", "version", "number", "title", "goal", "tags", "refs", "body", "notes", "instruction", "rules", "style", "override"}:
        raise ValueError("invalid workspace")
    if "insert_chapter" in value and (type(value["insert_chapter"]) is not bool or value["active"] is not None):
        raise ValueError("invalid chapter insertion")
    if value["active"] is not None and value["active"] not in chapters:
        raise ValueError("unknown workspace chapter")
    if value["version"] is not None and (value["version"] not in drafts or drafts[value["version"]]["chapter"] != value["active"]):
        raise ValueError("unknown workspace draft")
    # Keep an unfinished chapter number as typed, even if it is not yet a valid number.
    for key, limit in (("number", 20), ("title", 200), ("goal", 12000), ("tags", 1000), ("refs", 200),
                       ("body", 80000), ("notes", 16000), ("instruction", 14000), ("rules", 16000), ("style", 12000)):
        text(value[key], limit)
    text(value["commentator_persona"], 12000)
    text(value["comment_reply"], 12000)
    text(value["pacing"], 6000)
    text(value["review_requirements"], 12000)
    if type(value["override"]) is not bool:
        raise ValueError("invalid override")
    return value


def validate_project(value):
    try:
        if not isinstance(value, dict) or value.get("format") != FORMAT or type(value.get("version")) is not int or value["version"] != 1:
            raise ValueError("unsupported format")
        if set(value) - {"format", "version", "name", "project_id", "rules", "style", "deleted_chapters", "chapters", "drafts", "workspace", "review_requirements", "commentary", "auto_review", "commentator_persona", "writer_chat", "chat_style"}:
            raise ValueError("unexpected fields")
        name = text(value["name"], 120).strip()
        if not name:
            raise ValueError("empty name")
        text(value["rules"], 16000)
        text(value["style"], 12000)
        text(value.get("review_requirements", ""), 12000)
        text(value.get("commentator_persona", ""), 12000)
        text(value.get("chat_style", ""), 4000)
        if type(value.get("auto_review", True)) is not bool:
            raise ValueError("invalid auto review")
        comment = value.get("commentary")
        if comment is not None:
            if not isinstance(comment, dict) or set(comment) - {"body", "signature", "model", "persona", "messages", "created_at"}:
                raise ValueError("invalid commentary")
            text(comment["body"], 80000)
            text(comment["signature"], 64)
            text(comment["model"], 240)
            text(comment.get("persona", ""), 12000)
            if "created_at" in comment and (type(comment["created_at"]) is not int or not 0 <= comment["created_at"] <= 253402300799):
                raise ValueError("invalid commentary timestamp")
            messages = comment.get("messages", [])
            if not isinstance(messages, list) or len(messages) > 200 or len(messages) % 2:
                raise ValueError("invalid discussion")
            for index, message in enumerate(messages):
                if not isinstance(message, dict) or set(message) != {"role", "content"} or message["role"] != ("user" if index % 2 == 0 else "assistant"):
                    raise ValueError("invalid discussion role")
                text(message["content"], 12000 if message["role"] == "user" else 80000)
        if not isinstance(value["chapters"], list) or len(value["chapters"]) > 10000:
            raise ValueError("too many chapters")
        if not isinstance(value["drafts"], list) or len(value["drafts"]) > 200000:
            raise ValueError("too many drafts")
        chapters, drafts, positions = {}, {}, set()
        for card in value["chapters"]:
            if not isinstance(card, dict):
                raise ValueError("invalid chapter")
            card.setdefault("pacing", "")
            text(card["pacing"], 6000)
            if set(card) - {"position"} != {"number", "title", "goal", "tags", "refs", "canon", "pacing"}:
                raise ValueError("invalid chapter")
            number = integer(card["number"])
            position = integer(card["position"]) if card.get("position") is not None else number
            if position in positions:
                raise ValueError("duplicate chapter position")
            positions.add(position)
            if number in chapters:
                raise ValueError("duplicate chapter")
            for key, limit in (("title", 200), ("goal", 12000), ("tags", 1000), ("refs", 200)):
                text(card[key], limit)
            refs = [part for part in re.split(r"[,，、\s]+", card["refs"].strip()) if part]
            if len(refs) > 12 or any(not re.fullmatch(r"[1-9][0-9]{0,8}", r) or int(r) == number for r in refs):
                raise ValueError("invalid references")
            chapters[number] = card
        deleted = value.get("deleted_chapters", {})
        if not isinstance(deleted, dict):
            raise ValueError("invalid deleted chapters")
        for key, position in deleted.items():
            if not re.fullmatch(r"[1-9][0-9]{0,8}", key) or int(key) in chapters:
                raise ValueError("invalid deleted chapter")
            integer(position)
        for draft in value["drafts"]:
            if set(draft) - {"parent"} != {"id", "chapter", "body", "notes", "report", "writing_basis", "approved", "created"}:
                raise ValueError("invalid draft")
            identifier = integer(draft["id"])
            if identifier in drafts or integer(draft["chapter"]) not in chapters:
                raise ValueError("invalid draft reference")
            text(draft["body"], 80000)
            text(draft["notes"], 16000)
            text(draft["created"], 80)
            if type(draft["approved"]) is not int or draft["approved"] not in (0, 1):
                raise ValueError("invalid approval")
            if draft["writing_basis"] is not None:
                basis(draft["writing_basis"])
            report = draft["report"]
            if report is not None:
                if not isinstance(report, dict) or set(report) - {"issues", "notes", "basis", "mode", "provider", "model", "logic", "ai_style", "pacing", "draft_characters", "draft_sha256", "skipped_refs"}:
                    raise ValueError("invalid report")
                for key in ("logic", "ai_style", "pacing"):
                    text(report.get(key, ""), 16000)
                text(report.get("draft_characters", ""), 20)
                text(report.get("draft_sha256", ""), 64)
                skipped = report.get("skipped_refs", [])
                if not isinstance(skipped, list) or len(skipped) > 12:
                    raise ValueError("invalid skipped chapter references")
                for number in skipped:
                    integer(number)
                basis(report["basis"])
                text(report["notes"], 16000)
                if report["mode"] not in ("demo", "api"):
                    raise ValueError("invalid report mode")
                for key in ("provider", "model"):
                    text(report.get(key, ""), 240)
                if not isinstance(report["issues"], list) or len(report["issues"]) > 10000:
                    raise ValueError("invalid issues")
                fields = {"kind", "severity", "draft_quote", "source_id", "source_quote", "reason", "suggestion", "draft_verified", "source_verified"}
                for issue in report["issues"]:
                    if set(issue) != fields:
                        raise ValueError("invalid issue fields")
                    for key in fields - {"draft_verified", "source_verified"}:
                        text(issue[key], 80000)
                    if any(type(issue[key]) is not bool for key in ("draft_verified", "source_verified")):
                        raise ValueError("invalid verification")
            drafts[identifier] = draft
        for draft in drafts.values():
            if draft.get("parent") is not None:
                parent = drafts[integer(draft["parent"])]
                if parent["id"] >= draft["id"] or parent["chapter"] != draft["chapter"]:
                    raise ValueError("invalid base version")
        for card in chapters.values():
            canon = card["canon"]
            if canon is not None:
                integer(canon)
                if canon not in drafts or drafts[canon]["chapter"] != card["number"] or not drafts[canon]["approved"]:
                    raise ValueError("invalid canon")
        writer_chat.validate(value.get("writer_chat", writer_chat.empty()), chapters.keys() | set(map(int, deleted)), drafts)
        validate_workspace(value.get("workspace"), chapters, drafts, value.get("writer_chat", writer_chat.empty()))
        return value
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise AppError("项目文件格式无效、版本不支持或内容损坏；现有项目没有被修改。") from None


class ProjectStore:
    def __init__(self, directory, initialize):
        self.directory = directory
        self.initialize = initialize
        self.catalog = directory / "projects.sqlite3"
        with connection(self.catalog) as db:
            db.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, filename TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS saved_files (path TEXT PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL, created REAL NOT NULL, stamp TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY)")
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM metadata WHERE key='initialized'").fetchone():
                legacy = directory / "novel.sqlite3"
                path = legacy if legacy.exists() else self.new_database("我的小说", "main")
                db.execute("INSERT INTO projects(id,name,filename) VALUES ('main','我的小说',?)",
                           (str(path.relative_to(directory)),))
                db.execute("INSERT INTO metadata VALUES ('initialized')")
            db.execute("UPDATE projects SET deleted=1 WHERE id='demo'")

    @staticmethod
    def reserve_database(path):
        # SQLite can replay a journal when opening a freshly created main file.
        if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
            raise FileExistsError(path)
        with path.open("xb"):
            pass

    def new_database(self, name, identifier):
        target = self.directory / (name + ".noveldb")
        try:
            self.reserve_database(target)
        except FileExistsError:
            # A deleted book or a recovery copy may still own this filename.
            # Keep the new working file named after the book in a separate folder.
            target = self.directory / "项目副本" / identifier / target.name
            target.parent.mkdir(parents=True, exist_ok=True)
            self.reserve_database(target)
        return target

    @contextmanager
    def copy_database(self, source, target):
        try:
            self.reserve_database(target)
        except FileExistsError:
            raise AppError("目标目录已经有同名数据库，请更换项目名称或保存目录。") from None
        try:
            # Use SQLite backup so committed pages in the WAL travel with the book.
            with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old, connection(target) as new:
                old.backup(new)
            yield
        except Exception:
            target.unlink(missing_ok=True)
            raise

    def entries(self):
        with connection(self.catalog) as db:
            return [{"id": row[0], "name": row[1], "demo": False}
                    for row in db.execute("SELECT id,name FROM projects WHERE deleted=0 ORDER BY rowid")]

    def paths(self):
        with connection(self.catalog) as db:
            return {row[0]: self.directory / row[1] for row in db.execute("SELECT id,filename FROM projects WHERE deleted=0")}

    def create(self, name, content=None, directory=None):
        name = self.valid_name(name)
        if content is not None:
            validate_project(content)
        identifier = uuid.uuid4().hex
        if directory is None:
            path = self.new_database(name, identifier)
        else:
            try:
                path = self.prepare_directory(directory) / (name + ".noveldb")
                self.reserve_database(path)
            except FileExistsError:
                raise AppError("目标目录已经有同名数据库，请更换项目名称或保存目录。") from None
            except OSError:
                raise AppError("保存目录不可用，请检查路径和写入权限。") from None
        try:
            self.initialize(path)
            if content is not None:
                with connection(path) as db:
                    db.execute("PRAGMA foreign_keys=ON")
                    db.executemany("INSERT INTO chapters(number,title,goal,tags,refs,canon,pacing,position) VALUES (:number,:title,:goal,:tags,:refs,:canon,:pacing,:position)", ({"position":None, **c} for c in content["chapters"]))
                    for original in content["drafts"]:
                        draft = {"parent": None, **original}
                        for key in ("report", "writing_basis"):
                            if draft[key] is not None:
                                draft[key] = json.dumps(draft[key], ensure_ascii=False)
                        db.execute("INSERT INTO drafts(id,chapter,body,notes,report,writing_basis,approved,created,parent) VALUES (:id,:chapter,:body,:notes,:report,:writing_basis,:approved,:created,:parent)", draft)
                    db.executemany("INSERT INTO settings VALUES (?,?)", [("rules", content["rules"]), ("style", content["style"]), ("review_requirements", content.get("review_requirements", "")),
                        ("chat_style", content.get("chat_style", "")),
                        ("writer_chat", writer_chat.encoded(content.get("writer_chat", writer_chat.empty()))),
                        ("commentary", json.dumps(content.get("commentary"), ensure_ascii=False)),
                        ("auto_review", json.dumps(content.get("auto_review", True))),
                        ("commentator_persona", content.get("commentator_persona", "")),
                        ("workspace", json.dumps(content.get("workspace"), ensure_ascii=False))])
                    deleted = content.get("deleted_chapters", {})
                    if deleted:
                        db.executemany("INSERT INTO deleted_chapters VALUES (?,?)", deleted.items())
                        db.execute("INSERT INTO settings VALUES ('last_chapter_id',?)", (str(max(map(int, deleted))),))
                    # Keep archived report and writing references distinct from future versions.
                    _, versions = dependencies(db)
                    if versions:
                        db.execute("INSERT INTO settings VALUES ('last_draft_id',?)", (str(max(versions)),))
            with connection(self.catalog) as db:
                db.execute("BEGIN IMMEDIATE")
                self.valid_name(name)
                filename = path if directory is not None else path.relative_to(self.directory)
                db.execute("INSERT INTO projects(id,name,filename) VALUES (?,?,?)", (identifier, name, str(filename)))
        except Exception:
            for suffix in ("", "-wal", "-shm", "-journal"):
                Path(str(path) + suffix).unlink(missing_ok=True)
            raise
        return identifier

    @staticmethod
    def prepare_directory(directory):
        try:
            destination = Path(directory).expanduser()
            if not destination.is_absolute():
                raise AppError("请输入绝对路径，例如 D:\\小说项目。")
            destination.mkdir(parents=True, exist_ok=True)
            return destination.resolve()
        except (RuntimeError, ValueError):
            raise AppError("保存目录不可用，请检查路径和写入权限。") from None

    def relocate(self, identifier, directory):
        source = self.paths()[identifier]
        try:
            destination = self.prepare_directory(directory)
            name = self.valid_name(self.name(identifier), identifier)
            target = destination / (name + ".noveldb")
            if target == source.parent.resolve() / source.name:
                return
            with self.copy_database(source, target), connection(self.catalog) as catalog:
                catalog.execute("UPDATE projects SET filename=? WHERE id=?", (str(target), identifier))
        except OSError:
            raise AppError("保存目录不可用，请检查路径和写入权限。") from None
        # The former database remains a recovery copy; future writes use target.

    def delete(self, identifier):
        # Retain the local database as a recovery copy; it is no longer an active project.
        with connection(self.catalog) as db:
            if db.execute("UPDATE projects SET deleted=1 WHERE id=? AND deleted=0", (identifier,)).rowcount != 1:
                raise AppError("项目不存在或已经删除。")

    def name(self, identifier):
        return next(item["name"] for item in self.entries() if item["id"] == identifier)

    def valid_name(self, name, identifier=None):
        try:
            name = text(name, 120).strip()
            if (not name or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                    or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", name)):
                raise ValueError()
        except (TypeError, ValueError):
            raise AppError("项目名需为 1—120 个字符，不能包含 Windows 文件名禁用字符或保留名称。") from None
        if any(e["id"] != identifier and e["name"].casefold() == name.casefold() for e in self.entries()):
            raise AppError("已有同名项目，请使用其他名称。")
        return name

    def rename(self, identifier, name):
        name = self.valid_name(name, identifier)
        # Registered portable snapshots move with the project name. Check every
        # destination first; never overwrite files not owned by this project.
        source = self.paths()[identifier].absolute()
        target = source.with_name(name + ".noveldb")
        moves = []
        completed = []
        try:
            with ExitStack() as stack:
                db = stack.enter_context(connection(self.catalog))
                db.execute("BEGIN IMMEDIATE")
                self.valid_name(name, identifier)
                rows = db.execute("SELECT path,kind,stamp FROM saved_files WHERE project=?", (identifier,)).fetchall()
                for old, kind, stamp in rows:
                    old = Path(old)
                    if not old.exists():
                        continue
                    suffix = "_" + stamp + "_自动保存" if kind == "auto" else ""
                    new = old.with_name(name + suffix + ".novelproj")
                    if old.name == new.name:
                        continue
                    if os.path.lexists(new) and new != old:
                        raise AppError("新名称对应的项目文件已存在，请换一个名称，避免覆盖。")
                    if not self.owned(old, identifier):
                        raise AppError("已有保存文件被替换，请先移走该文件再重命名。")
                    moves.append((old, new))

                if source != target:
                    stack.enter_context(self.copy_database(source, target))
                elif source.name != target.name:
                    # A case-only rename on Windows refers to the same file.
                    moves.append((source, target))
                for old, new in moves:
                    os.rename(old, new)
                    completed.append((old, new))
                    if old != source:
                        db.execute("UPDATE saved_files SET path=? WHERE path=?", (str(new), str(old)))
                db.execute("UPDATE projects SET name=?, filename=? WHERE id=?", (name, str(target), identifier))
                db.commit()
        except Exception:
            for old, new in reversed(completed):
                os.rename(new, old)
            raise
        if source != target and source.suffix == ".noveldb":
            # Only retire the old working file after the new path is committed.
            try:
                source.unlink()
            except OSError:
                pass  # An open file on Windows can remain as a recovery copy.
        # Stored content keeps the original historical name until the next save;
        # import uses the snapshot's recorded name, never changes its text.

    @staticmethod
    def owned(path, identifier):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_PROJECT_BYTES:
                return False
            content = json.loads(path.read_text(encoding="utf-8"))
            return content.get("format") == FORMAT and content.get("project_id") == identifier
        except (OSError, ValueError, AttributeError):
            return False

    def save(self, identifier, content, automatic=False, previous_hash=None):
        name = self.valid_name(self.name(identifier), identifier)
        directory = self.paths()[identifier].parent.resolve()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f") if automatic else ""
        suffix = "_" + stamp + "_自动保存" if automatic else ""
        target = directory / (name + suffix + ".novelproj")
        temporary = directory / (".save-" + uuid.uuid4().hex + ".tmp")
        try:
            with connection(self.catalog) as db:
                registered = db.execute("SELECT project FROM saved_files WHERE path=?", (str(target),)).fetchone()
                if target.exists() and (not registered or registered[0] != identifier or not self.owned(target, identifier)):
                    raise AppError("保存目录里已有同名文件且不属于本项目，请更换目录或项目名称。")
                snapshot_hash = None
                with temporary.open("xb") as stream:
                    encoder = json.JSONEncoder(ensure_ascii=False, indent=None if automatic else 2,
                                               separators=(",", ":") if automatic else None)
                    digest = hashlib.sha256() if automatic else None
                    for chunk in encoder.iterencode(content):
                        encoded = chunk.encode("utf-8")
                        stream.write(encoded)
                        if digest:
                            digest.update(encoded)
                    if digest:
                        snapshot_hash = digest.hexdigest()
                        if snapshot_hash == previous_hash:
                            latest = db.execute("""SELECT path FROM saved_files WHERE project=? AND kind='auto'
                                                   ORDER BY created DESC, stamp DESC LIMIT 1""", (identifier,)).fetchone()
                            if latest and self.owned(Path(latest[0]), identifier):
                                return None, snapshot_hash
                    stream.flush()
                    os.fsync(stream.fileno())
                if automatic:
                    # Prune only registered, still-owned snapshots, after the
                    # new snapshot has been fully written and fsynced. Keep the
                    # newest old snapshot until the atomic install succeeds.
                    old = db.execute("SELECT path FROM saved_files WHERE project=? AND kind='auto' ORDER BY created DESC, stamp DESC", (identifier,)).fetchall()[1:]
                    for (filename,) in old:
                        path = Path(filename)
                        if self.owned(path, identifier):
                            path.unlink()
                        db.execute("DELETE FROM saved_files WHERE path=?", (filename,))
                os.replace(temporary, target)
                db.execute("INSERT OR REPLACE INTO saved_files VALUES (?,?,?,?,?)", (str(target), identifier, "auto" if automatic else "manual", time.time(), stamp))
        except OSError:
            raise AppError("项目保存或自动保存清理失败，请检查目录权限和剩余空间。") from None
        finally:
            temporary.unlink(missing_ok=True)
        return target, snapshot_hash
