"""Windowed Windows entry point. The WebView2 message loop runs on the main thread."""
import ctypes
import json
from pathlib import Path
import sqlite3
from threading import Thread


class Placement(ctypes.Structure):
    coordinates = ("left", "top", "right", "bottom", "maximized")
    _fields_ = [(key, ctypes.c_int32) for key in coordinates] + [("close_message", ctypes.c_wchar * 512)]

    @classmethod
    def restore(cls, values):
        if (isinstance(values, list) and len(values) == 5
                and all(type(n) is int and abs(n) <= 1_000_000 for n in values)
                and values[4] in (0, 1) and 120 <= values[2] - values[0] <= 65536
                and 40 <= values[3] - values[1] <= 65536):
            return cls(*values)
        return cls()


def preferences(data):
    # Only navigation and display settings belong here, never manuscript or model input.
    if not isinstance(data, dict):
        return {}
    saved = {}
    if isinstance(data.get("project"), str) and len(data["project"]) <= 128:
        saved["project"] = data["project"]
    for key in ("chapter", "version"):
        if type(data.get(key)) is int and 0 < data[key] <= 2**53 - 1:
            saved[key] = data[key]
    for key in ("inspector", "discussion", "letter"):
        if type(data.get(key)) is int and 250 <= data[key] <= 65536:
            saved[key] = data[key]
    if type(data.get("stream")) is bool:
        saved["stream"] = data["stream"]
    return saved


def read_session(path):
    from novel import database, get_setting
    try:
        with database(path) as db:
            data = json.loads(get_setting(db, "desktop_session", "{}"))
        if isinstance(data, dict):
            return preferences(data), Placement.restore(data.get("window"))
    except (ValueError, RecursionError, sqlite3.Error):
        pass
    return {}, Placement()


def save_session(path, session, bounds):
    from novel import database
    values = [getattr(bounds, key) for key in Placement.coordinates]
    with database(path) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('desktop_session', ?)",
                   (json.dumps({**session, "window": values}),))


def report_error(message):
    ctypes.windll.user32.MessageBoxW(None, message, "长篇工坊 v1.3", 0x10)


def run_window(server, url, directory, icon):
    path = directory / "profiles.sqlite3"
    server.desktop_session, bounds = read_session(path)
    pending = None

    @ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_wchar_p)
    def check_session(raw):
        nonlocal pending
        pending = None
        bounds.close_message = ""
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return True
        if not isinstance(data, dict) or type(data.get("confirm")) is not bool:
            return True
        pending = preferences(data)
        reasons = data.get("reasons")
        if (data["confirm"] and isinstance(reasons, list) and reasons
                and all(isinstance(item, str) and item.isprintable() for item in reasons)):
            message = "以下内容尚未保存或处理完毕\n\n• " + "\n• ".join(reasons) + "\n\n仍要退出长篇工坊吗？"
            if len(message.encode("utf-16-le")) < 1024:
                bounds.close_message = message
        return data["confirm"]

    library = ctypes.WinDLL(str(Path(__file__).resolve().with_name("WorkshopWindow.dll")))
    run = library.RunWorkshop
    run.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                    ctypes.POINTER(Placement), type(check_session))
    run.restype = ctypes.c_long
    worker = Thread(target=server.serve_forever, args=(0.1,), name="WorkshopHTTP")
    worker.start()
    try:
        result = run(url, str(directory.resolve() / "WebView2"), str(icon),
                     ctypes.byref(bounds), check_session)
    finally:
        server.shutdown()
        worker.join()
    if result >= 0 and pending is not None:
        try:
            save_session(path, pending, bounds)
        except sqlite3.Error:
            report_error("无法记住本次窗口和项目位置，请检查数据目录的写入权限。")
    if result < 0:
        code = result & 0xffffffff
        if code == 0x80070002:
            report_error("未找到 Microsoft Edge WebView2 运行时。请从微软官网下载并安装 "
                         "WebView2 Evergreen Runtime (x64)，然后重新打开长篇工坊。")
        else:
            report_error(f"无法打开写作窗口（0x{code:08X}）。请检查 WebView2 运行时及数据目录的写入权限。")


if __name__ == "__main__":
    try:
        import novel
        novel.main(window=run_window)
    except Exception as error:
        report_error(f"长篇工坊启动失败（{type(error).__name__}）。请检查数据目录和程序文件，"
                     "确认电脑已安装 Microsoft Edge WebView2 运行时。")
