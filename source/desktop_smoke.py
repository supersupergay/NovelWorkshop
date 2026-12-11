"""Launch the actual Windows GUI twice using only a disposable local profile."""
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import novel
from desktop import read_session


def run(exe, directory, resize):
    user = ctypes.windll.user32
    user.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user.FindWindowW.restype = wintypes.HWND
    user.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user.MoveWindow.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.BOOL)
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    title = "长篇工坊 " + novel.BUILD_VERSION
    if user.FindWindowW("NovelWorkshopDesktop", title):
        raise RuntimeError("Close other workshop windows before this test.")
    profile = directory / "profiles.sqlite3"
    with novel.database(profile) as db:
        db.execute("DELETE FROM settings WHERE key='local_intro_seen'")
    process = subprocess.Popen([str(exe), "--data-dir", str(directory)])
    try:
        deadline = time.monotonic() + 65
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Window exited during startup ({process.returncode})")
            hwnd = user.FindWindowW("NovelWorkshopDesktop", title)
            if hwnd:
                # This flag is written only after the page has loaded the project.
                with novel.database(profile) as db:
                    if novel.get_setting(db, "local_intro_seen") == "1":
                        break
            time.sleep(0.25)
        else:
            raise TimeoutError(f"WebView2 did not finish loading (window found: {bool(hwnd)})")
        if resize:
            assert user.MoveWindow(hwnd, 36, 42, 840, 540, True)
        time.sleep(1)
        rect = wintypes.RECT()
        assert user.GetWindowRect(hwnd, ctypes.byref(rect))
        bounds = (rect.left, rect.top, rect.right, rect.bottom)
        assert user.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        assert process.wait(timeout=25) == 0
        return bounds
    finally:
        if process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False)
            process.wait(timeout=15)


def main():
    exe = Path(sys.argv[1]).resolve(strict=True)
    print("Desktop SHA256:", hashlib.sha256(exe.read_bytes()).hexdigest(), flush=True)
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        directory = Path(temp) / "写作台 test"
        app = novel.Workshop(directory)
        book = app.action("main", "new-project", {"name":"恢复测试", "directory":str(directory)})["project"]
        app.action(book, "card", {"number":1, "title":"第一章", "goal":"", "tags":"", "refs":""})
        with novel.database(app.profile_path) as db:
            db.execute("INSERT INTO settings VALUES ('desktop_session',?)", (json.dumps({"project":book}),))
        first = run(exe, directory, True)
        saved, placement = read_session(app.profile_path)
        assert saved["project"] == book and saved["chapter"] == 1 and "stream" in saved, saved
        assert placement.right > placement.left and placement.bottom > placement.top
        second = run(exe, directory, False)
        assert first == second, (first, second)
        assert read_session(app.profile_path)[0] == saved
        print("PASS: two WebView2 launches, project, chapter, window bounds and clean exit", second)


if __name__ == "__main__":
    main()
