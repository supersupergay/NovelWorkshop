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


def choose_project_file():
    if os.name != "nt":
        raise AppError("请直接填写项目文件的完整路径。")
    import ctypes
    from ctypes import wintypes

    class OpenFileName(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE), ("lpstrFilter", wintypes.LPCWSTR),
            ("lpstrCustomFilter", wintypes.LPWSTR), ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD), ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD), ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    event_callback = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
                                       wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
    user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, event_callback,
                                      wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
    user32.SetWinEventHook.restype = wintypes.HANDLE
    user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    user32.UnhookWinEvent.restype = wintypes.BOOL
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    dialog_start, window_shown = 0x0010, 0x8002
    hwnd_topmost, keep_position_and_size = wintypes.HWND(-1), 0x0003
    window_class = ctypes.create_unicode_buffer(16)

    @event_callback
    def bring_dialog_forward(_hook, _event, window, object_id, child_id, _thread, _time):
        if window and not object_id and not child_id:
            if user32.GetClassNameW(window, window_class, len(window_class)) and window_class.value == "#32770":
                user32.SetWindowPos(window, hwnd_topmost, 0, 0, 0, 0, keep_position_and_size)
                user32.SetForegroundWindow(window)

    filename = ctypes.create_unicode_buffer(32768)
    filters = ctypes.create_unicode_buffer("长篇工坊项目\0*.novelproj;*.json\0\0")
    options = OpenFileName()
    options.lStructSize = ctypes.sizeof(options)
    options.hwndOwner = user32.GetForegroundWindow()
    options.lpstrFilter = ctypes.cast(filters, wintypes.LPCWSTR)
    options.nFilterIndex = 1
    options.lpstrFile = ctypes.cast(filename, wintypes.LPWSTR)
    options.nMaxFile = len(filename)
    options.lpstrTitle = "选择长篇工坊项目文件"
    no_change_dir, path_exists, file_exists, explorer = 0x8, 0x800, 0x1000, 0x80000
    options.Flags = no_change_dir | path_exists | file_exists | explorer
    dialog = ctypes.windll.comdlg32
    dialog.GetOpenFileNameW.argtypes = [ctypes.POINTER(OpenFileName)]
    dialog.GetOpenFileNameW.restype = wintypes.BOOL
    dialog.CommDlgExtendedError.restype = wintypes.DWORD
    # Only the picker thread uses per-monitor DPI so the browser and console keep their own scaling.
    set_dpi = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous_dpi = None
    if set_dpi:
        set_dpi.argtypes = [wintypes.HANDLE]
        set_dpi.restype = wintypes.HANDLE
        per_monitor_v2 = wintypes.HANDLE(-4)
        previous_dpi = set_dpi(per_monitor_v2)
    # Observe only this picker thread's windows without customizing the native file dialog.
    thread = kernel32.GetCurrentThreadId()
    hooks = [user32.SetWinEventHook(event, event, None, bring_dialog_forward, os.getpid(), thread, 0)
             for event in (dialog_start, window_shown)]
    try:
        if dialog.GetOpenFileNameW(ctypes.byref(options)):
            return filename.value
        if dialog.CommDlgExtendedError():
            raise AppError("无法打开 Windows 文件选择窗口，请填写项目文件的完整路径。")
        return ""
    finally:
        for hook in filter(None, hooks):
            user32.UnhookWinEvent(hook)
        if previous_dpi:
            set_dpi(previous_dpi)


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
    if not isinstance(value, dict) or set(value) - {"rules", "previous", "draft_source", "position", "index_count", "index_hash", "card", "versions", "writing_style", "review_requirements", "review_ai_style", "ledger_hash"}:
        raise ValueError("invalid basis")
    if type(value.get("review_ai_style", False)) is not bool:
        raise ValueError("invalid review option")
    if "ledger_hash" in value and not re.fullmatch("[a-f0-9]{64}", value["ledger_hash"]):
        raise ValueError("invalid ledger signature")
    for field in ("draft_source","position"):
        if field in value:
            integer(value[field])
    if "index_count" in value or "index_hash" in value:
        if type(value.get("index_count")) is not int or not 0 <= value["index_count"] <= 100 or not re.fullmatch("[a-f0-9]{64}", value.get("index_hash", "")):
            raise ValueError("invalid chapter index")
    text(value["rules"], 16000)
    text(value.get("writing_style", ""), 12000)
    text(value.get("review_requirements", ""), 12000)
    if not isinstance(value["card"], dict):
        raise ValueError("invalid basis card")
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
    if not isinstance(value, dict) or set(value) - {"chat_composer","next_plan","insert_chapter","review_ai_style"} != {"commentator_persona", "comment_reply", "pacing", "review_requirements", "active", "version", "number", "title", "goal", "tags", "refs", "body", "notes", "instruction", "rules", "style", "override"}:
        raise ValueError("invalid workspace")
    if type(value.get("review_ai_style", False)) is not bool:
        raise ValueError("invalid workspace review option")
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
        if "book_uid" in value and not re.fullmatch("[a-f0-9]{32}", value["book_uid"]):
            raise ValueError("invalid book identity")
        if set(value) - {"note_drafts", "book_uid", "format", "version", "name", "project_id", "rules", "style", "deleted_chapters", "chapters", "drafts", "workspace", "review_requirements", "review_ai_style", "commentary", "auto_review", "commentator_persona", "writer_chat", "chat_style"}:
            raise ValueError("unexpected fields")
        name = text(value["name"], 120).strip()
        if not name:
            raise ValueError("empty name")
        text(value["rules"], 16000)
        text(value["style"], 12000)
        text(value.get("review_requirements", ""), 12000)
        text(value.get("commentator_persona", ""), 12000)
        text(value.get("chat_style", ""), 4000)
        if type(value.get("review_ai_style", False)) is not bool:
            raise ValueError("invalid review option")
        if type(value.get("auto_review", True)) is not bool:
            raise ValueError("invalid auto review")
        comment = value.get("commentary")
        if comment is not None:
            if not isinstance(comment, dict) or set(comment) - {"body", "signature", "model", "persona", "messages", "created_at", "end_chapter"}:
                raise ValueError("invalid commentary")
            if "end_chapter" in comment:
                integer(comment["end_chapter"])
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
            if set(draft) - {"parent", "notes_saved"} != {"id", "chapter", "body", "notes", "report", "writing_basis", "approved", "created"}:
                raise ValueError("invalid draft")
            saved = draft.get("notes_saved", 0)
            if type(saved) is not int or saved not in (0, 1):
                raise ValueError("invalid ledger flag")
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
        staged = value.get("note_drafts", {})
        if not isinstance(staged, dict):
            raise ValueError("invalid ledger drafts")
        for version, notes in staged.items():
            if not re.fullmatch(r"[1-9][0-9]{0,9}", version) or int(version) not in drafts:
                raise ValueError("unknown ledger version")
            text(notes, 16000)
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
            db.execute("""CREATE TABLE IF NOT EXISTS opened_snapshots (
                         path TEXT PRIMARY KEY, project TEXT NOT NULL, sha256 TEXT NOT NULL, save_back INTEGER NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY)")
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM metadata WHERE key='initialized'").fetchone():
                legacy = directory / "novel.sqlite3"
                path = legacy if legacy.exists() else self.new_database("我的小说", "main")
                if path != legacy:
                    self.initialize(path)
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

    @staticmethod
    def check_name(directory, name, allowed=()):
        # Match Windows filename semantics also when testing on Linux.
        candidates = {name.casefold() + suffix for suffix in (".noveldb", ".sqlite3", ".novelproj", ".json")}
        for entry in directory.iterdir():
            if entry.name.casefold() in candidates and entry not in allowed:
                raise AppError("目标目录已有同名数据库或项目文件，请更换项目名称或保存目录。")

    def new_database(self, name, identifier):
        target = self.directory / (name + ".noveldb")
        try:
            self.check_name(self.directory, name)
            self.reserve_database(target)
        except (FileExistsError, AppError):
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

    def create(self, name, content=None, directory=None, opened_snapshot=None):
        name = self.valid_name(name)
        if content is not None:
            validate_project(content)
        identifier = uuid.uuid4().hex
        if directory is None:
            path = self.new_database(name, identifier)
        else:
            try:
                path = self.prepare_directory(directory) / (name + ".noveldb")
                self.check_name(path.parent, name, (opened_snapshot[0],) if opened_snapshot else ())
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
                    if opened_snapshot:
                        db.execute("INSERT INTO settings VALUES ('import_digest',?)", (opened_snapshot[1],))
                    db.executemany("INSERT INTO chapters(number,title,goal,tags,refs,canon,pacing,position) VALUES (:number,:title,:goal,:tags,:refs,:canon,:pacing,:position)", ({"position":None, **c} for c in content["chapters"]))
                    for original in content["drafts"]:
                        draft = {"parent": None, "notes_saved": 0, **original}
                        for key in ("report", "writing_basis"):
                            if draft[key] is not None:
                                draft[key] = json.dumps(draft[key], ensure_ascii=False)
                        db.execute("""INSERT INTO drafts(id,chapter,body,notes,notes_saved,report,writing_basis,approved,created,parent)
                                      VALUES (:id,:chapter,:body,:notes,:notes_saved,:report,:writing_basis,:approved,:created,:parent)""", draft)
                    db.executemany("INSERT INTO settings VALUES (?,?)", [("rules", content["rules"]), ("style", content["style"]), ("review_requirements", content.get("review_requirements", "")),
                        ("chat_style", content.get("chat_style", "")),
                        ("writer_chat", writer_chat.encoded(content.get("writer_chat", writer_chat.empty()))),
                        ("commentary", json.dumps(content.get("commentary"), ensure_ascii=False)),
                        ("auto_review", json.dumps(content.get("auto_review", True))),
                        ("manual_accept", json.dumps((content.get("workspace") or {}).get("override", False))),
                        ("review_ai_style", json.dumps(content.get("review_ai_style", False))),
                        ("commentator_persona", content.get("commentator_persona", "")),
                        ("workspace", json.dumps(content.get("workspace"), ensure_ascii=False))])
                    db.executemany("INSERT INTO settings VALUES (?,?)",
                                   (("note_draft:" + version, notes) for version, notes in content.get("note_drafts", {}).items()))
                    deleted = content.get("deleted_chapters", {})
                    if deleted:
                        db.executemany("INSERT INTO deleted_chapters VALUES (?,?)", deleted.items())
                        db.execute("INSERT INTO settings VALUES ('last_chapter_id',?)", (str(max(map(int, deleted))),))
                    # Keep archived report and writing references distinct from future versions.
                    _, versions = dependencies(db)
                    if versions:
                        db.execute("INSERT INTO settings VALUES ('last_draft_id',?)", (str(max(versions)),))
            filename = path if directory is not None else path.relative_to(self.directory)
            self.register_project(name, identifier, filename, opened_snapshot)
        except Exception:
            for suffix in ("", "-wal", "-shm", "-journal"):
                Path(str(path) + suffix).unlink(missing_ok=True)
            raise
        return identifier

    def register_project(self, name, identifier, filename, opened_snapshot):
        with connection(self.catalog) as db:
            db.execute("BEGIN IMMEDIATE")
            self.valid_name(name)
            if opened_snapshot:
                source, digest, save_back = opened_snapshot
                existing = db.execute("""SELECT 1 FROM opened_snapshots s JOIN projects p ON p.id=s.project
                                         WHERE s.path=? AND p.deleted=0""", (str(source),)).fetchone()
                if existing:
                    raise AppError("项目文件已在本机打开，请从项目列表切换。")
                db.execute("INSERT OR REPLACE INTO opened_snapshots VALUES (?,?,?,?)",
                           (str(source), identifier, digest, save_back))
            db.execute("INSERT INTO projects(id,name,filename) VALUES (?,?,?)", (identifier, name, str(filename)))

    @staticmethod
    def check_database(path, full=False):
        schema = {
            "chapters": {"number", "title", "goal", "tags", "refs", "canon"},
            "drafts": {"id", "chapter", "body", "notes", "report", "approved", "created"},
            "settings": {"key", "value"},
        }
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for table, fields in schema.items():
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                if not fields <= columns:
                    raise AppError("同名文件不是长篇工坊工作数据库，请移走它后再读取项目。")
            if full and db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise AppError("同名工作数据库未通过完整性检查，请核对文件后重试。")

    def use_working_database(self, name, existing, opened_snapshot):
        try:
            for identifier, path in self.paths().items():
                if path.is_file() and path.samefile(existing):
                    self.check_database(existing, full=True)
                    return identifier, True
            name = self.valid_name(name)
            identifier = uuid.uuid4().hex
            self.check_database(existing, full=True)
            self.initialize(existing, create=False)
            self.register_project(name, identifier, existing, opened_snapshot)
        except sqlite3.Error:
            raise AppError("无法读取或使用同名工作数据库，请检查文件是否完好且目录可写。") from None
        except OSError:
            raise AppError("无法使用同名工作数据库，请检查源文件所在目录的权限。") from None
        return identifier, False

    @staticmethod
    def read_snapshot(source):
        try:
            source = source.resolve(strict=True)
            if not source.is_file() or source.suffix.lower() not in {".novelproj", ".json"}:
                raise OSError()
            with source.open("rb") as stream:
                raw = stream.read(MAX_PROJECT_BYTES + 1)
            if len(raw) > MAX_PROJECT_BYTES:
                raise AppError("项目文件超过 128 MiB，无法读取。")
        except (OSError, RuntimeError, ValueError):
            raise AppError("无法读取项目文件，请检查路径和读取权限。") from None
        try:
            content = validate_project(json.loads(raw.decode("utf-8-sig")))
        except (ValueError, RecursionError):
            raise AppError("无法读取项目文件，请选择长篇工坊保存的项目文件。") from None
        digest = hashlib.sha256(raw).hexdigest()
        return source, content, digest

    @staticmethod
    def matches_book(path, content, digest):
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            ids = dict(db.execute("SELECT key,value FROM settings WHERE key IN ('book_uid','import_digest')"))
        return (bool(ids.get("book_uid")) and ids["book_uid"] == content.get("book_uid")
                or bool(digest) and ids.get("import_digest") == digest)

    def manual_snapshot(self, identifier):
        with connection(self.catalog) as db:
            saved = db.execute("""SELECT path FROM saved_files WHERE project=? AND kind='manual'
                                  ORDER BY created DESC LIMIT 1""", (identifier,)).fetchone()
            opened = db.execute("SELECT path,sha256 FROM opened_snapshots WHERE project=? AND save_back=1",
                                (identifier,)).fetchone()
        if not saved and not opened:
            return None
        _, content, digest = self.read_snapshot(Path((saved or opened)[0]))
        if (saved and content.get("project_id") == identifier) or (not saved and opened[1] == digest):
            return content

    def open_snapshot(self, filename):
        source = Path(filename)
        if not source.is_absolute() or source.suffix.lower() not in {".novelproj", ".json"}:
            raise AppError("请选择 .novelproj 或 .json 项目文件，或填写文件的完整路径。")
        source, content, digest = self.read_snapshot(source)
        with connection(self.catalog) as db:
            opened = db.execute("""SELECT p.id,s.sha256,s.save_back FROM opened_snapshots s JOIN projects p ON p.id=s.project
                                   WHERE s.path=? AND p.deleted=0""", (str(source),)).fetchone()
            saved = db.execute("""SELECT p.id FROM saved_files s JOIN projects p ON p.id=s.project
                                  WHERE s.path=? AND s.kind='manual' AND p.deleted=0""", (str(source),)).fetchone()
        if opened or saved:
            identifier = (opened or saved)[0]
            if (opened and opened[1] != digest) or (saved and content.get("project_id") != identifier):
                raise AppError("源项目文件已被外部修改。请先备份当前工作项目，再将此文件另存到其他位置后读取。")
            if not self.paths()[identifier].is_file():
                raise AppError("找不到此项目的工作数据库，请检查原保存目录是否可用。")
            self.check_database(self.paths()[identifier])
            if (saved or opened[2]) and "book_uid" in content and not self.matches_book(self.paths()[identifier], content, digest):
                raise AppError("项目文件与本机工作库不匹配，请将快照复制到空目录后读取。")
            return identifier, True, False

        # Automatically named recovery files and legacy JSON stay available as recovery points.
        automatic_name = re.search(r"_\d{8}_\d{6}_\d{6}_自动保存$", source.stem)
        save_back = source.suffix.lower() == ".novelproj" and not automatic_name
        opened_snapshot = (source, digest, save_back)
        project_name = source.stem
        if not automatic_name:
            candidates = [source.with_suffix(".noveldb")]
            if project_name.casefold() not in {"profiles", "projects"}:
                candidates.append(source.with_suffix(".sqlite3"))
            candidate = next((path for path in candidates if os.path.lexists(path)), None)
            if candidate:
                if candidate.is_symlink() or not candidate.is_file():
                    raise AppError("同名工作数据库不是普通文件，请先检查源目录。")
                try:
                    self.check_database(candidate, full=True)
                    matches = self.matches_book(candidate, content, digest)
                except sqlite3.Error:
                    raise AppError("无法读取同名工作数据库，请核对文件是否完好。") from None
                if not matches:
                    # Neither the source snapshot nor its namesake is a safe write target.
                    copy_name = project_name[:112] + "_快照副本"
                    identifier = self.create(copy_name, content, source.parent, opened_snapshot=(source, digest, False))
                    return identifier, False, None
                identifier, already_opened = self.use_working_database(project_name, candidate, opened_snapshot)
                return identifier, already_opened, True
        identifier = self.create(project_name, content, source.parent, opened_snapshot=opened_snapshot)
        return identifier, False, False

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
            allowed = ()
            if source.parent.resolve() == destination:
                allowed = (source, destination / (name + ".novelproj"))
            self.check_name(destination, name, allowed)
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
        if source.name == target.name and self.name(identifier) == name:
            return
        moves = []
        completed = []
        try:
            with ExitStack() as stack:
                db = stack.enter_context(connection(self.catalog))
                db.execute("BEGIN IMMEDIATE")
                self.valid_name(name, identifier)
                opened = db.execute("SELECT path,sha256 FROM opened_snapshots WHERE project=? AND save_back=1",
                                    (identifier,)).fetchone()
                if opened:
                    old = Path(opened[0])
                    new = old.with_name(name + ".novelproj")
                    if old.name != new.name and old.parent == source.parent:
                        if os.path.lexists(new) and new != old:
                            raise AppError("新名称对应的项目文件已存在，请换一个名称，避免覆盖。")
                        if os.path.lexists(old):
                            self.check_opened_file(old, opened[1], source)
                            moves.append((old, new))
                            db.execute("UPDATE opened_snapshots SET path=? WHERE project=?", (str(new), identifier))
                        else:
                            db.execute("DELETE FROM opened_snapshots WHERE project=?", (identifier,))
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

                self.check_name(target.parent, name, (source, *(old for old, new in moves)))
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

    def check_opened_file(self, path, digest, working):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_PROJECT_BYTES:
            raise AppError("源项目文件已被替换，请改用其他保存目录。")
        with path.open("rb") as stream:
            raw = stream.read(MAX_PROJECT_BYTES + 1)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise AppError("源项目文件已被外部修改，请改用其他保存目录。")
        content = json.loads(raw.decode("utf-8-sig"))
        if "book_uid" in content and not self.matches_book(working, content, digest):
            raise AppError("源项目文件与工作库不匹配，未覆盖原文件。")

    def owned(self, path, identifier):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_PROJECT_BYTES:
                return False
            content = json.loads(path.read_text(encoding="utf-8"))
            return (content.get("format") == FORMAT and content.get("project_id") == identifier
                    and ("book_uid" not in content or self.matches_book(self.paths()[identifier], content, None)))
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
                opened = None if automatic else db.execute(
                    "SELECT path,sha256,save_back FROM opened_snapshots WHERE project=?",
                    (identifier,)).fetchone()
                if opened and opened[2] and Path(opened[0]) == target:
                    target = Path(opened[0])
                else:
                    if opened and target == Path(opened[0]):
                        target = target.with_stem(name + "_项目")
                    opened = None
                registered = db.execute("SELECT project FROM saved_files WHERE path=?", (str(target),)).fetchone()
                if not opened and target.exists() and (not registered or registered[0] != identifier or not self.owned(target, identifier)):
                    raise AppError("保存目录里已有同名文件且不属于本项目，请更换目录或项目名称。")
                snapshot_hash = None
                with temporary.open("xb") as stream:
                    encoder = json.JSONEncoder(ensure_ascii=False, indent=None if automatic else 2,
                                               separators=(",", ":") if automatic else None)
                    digest = hashlib.sha256() if automatic or opened else None
                    size = 0
                    for chunk in encoder.iterencode(content):
                        encoded = chunk.encode("utf-8")
                        size += len(encoded)
                        if size > MAX_PROJECT_BYTES:
                            raise AppError("项目文件超过 128 MiB，保存已取消。请先备份工作数据库，再整理历史稿件。")
                        stream.write(encoded)
                        if digest:
                            digest.update(encoded)
                    if digest:
                        snapshot_hash = digest.hexdigest()
                        if automatic and snapshot_hash == previous_hash:
                            latest = db.execute("""SELECT path FROM saved_files WHERE project=? AND kind='auto'
                                                   ORDER BY created DESC, stamp DESC LIMIT 1""", (identifier,)).fetchone()
                            if latest and self.owned(Path(latest[0]), identifier):
                                return None, snapshot_hash
                    stream.flush()
                    os.fsync(stream.fileno())
                if opened and os.path.lexists(target):
                    self.check_opened_file(target, opened[1], self.paths()[identifier])
                os.replace(temporary, target)
                if opened:
                    db.execute("UPDATE opened_snapshots SET sha256=? WHERE path=?", (snapshot_hash, str(target)))
                else:
                    db.execute("INSERT OR REPLACE INTO saved_files VALUES (?,?,?,?,?)", (str(target), identifier, "auto" if automatic else "manual", time.time(), stamp))
        except OSError:
            raise AppError("项目保存或自动保存清理失败，请检查目录权限和剩余空间。") from None
        finally:
            temporary.unlink(missing_ok=True)
        if automatic:
            self.prune_snapshots(identifier)
        return target, snapshot_hash

    def prune_snapshots(self, identifier):
        # Install and commit the replacement before touching either recovery point.
        try:
            with connection(self.catalog) as db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute("""SELECT path FROM saved_files WHERE project=? AND kind='auto'
                                    ORDER BY created DESC, stamp DESC LIMIT -1 OFFSET 2""", (identifier,))
                for (filename,) in old.fetchall():
                    path = Path(filename)
                    if self.owned(path, identifier):
                        path.unlink(missing_ok=True)
                    db.execute("DELETE FROM saved_files WHERE path=?", (filename,))
        except (OSError, sqlite3.Error):
            # Keep the registration for a later retry if another program holds the file.
            return
