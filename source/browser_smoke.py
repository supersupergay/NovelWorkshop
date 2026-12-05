"""Exercise the built application with Edge; --source uses local Chromium for development."""
import argparse
from contextlib import contextmanager
import os
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright


@contextmanager
def server(command, directory):
    proc = subprocess.Popen([*command, "--no-browser", "--data-dir", str(directory)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ready = queue.Queue()
    def read_output():
        for line in proc.stdout:
            match = re.search(rb"http://127\.0\.0\.1:\d+/[\w-]+/", line)
            if match:
                ready.put(match[0].decode())
        ready.put(None)
    thread = threading.Thread(target=read_output, daemon=True)
    thread.start()
    try:
        url = ready.get(timeout=45)
        if not url:
            raise RuntimeError("Application exited before printing the local URL")
        yield url
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], check=True, stdout=subprocess.DEVNULL)
            else:
                proc.terminate()
        proc.wait(timeout=20)
        thread.join(timeout=10)
        proc.stdout.close()


@contextmanager
def paused_model():
    release = threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert request.get("stream") and "response_format" not in request
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            data = {"choices":[{"delta":{"content":"尚未提交的片段"}}]}
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
            self.wfile.flush()
            release.wait(15)
    model = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread = threading.Thread(target=model.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{model.server_port}/local"
    finally:
        release.set()
        model.shutdown()
        model.server_close()
        thread.join()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--source", action="store_true", help="Use the Python source entry point")
    args = parser.parse_args()
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, str(Path(__file__).with_name("novel.py"))]
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp).resolve() / "中文用户 with spaces"
        options = {"channel":"msedge"} if os.name == "nt" else {"executable_path":shutil.which("chromium")}
        browser = pw.chromium.launch(**options)
        errors = []
        def open_page(url):
            page = browser.new_page(viewport={"width":1440,"height":1000})
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            expect(page.locator("#status")).to_contain_text(re.compile("打开章节卡|写作台已就绪"))
            return page
        with server(command, root) as url:
            page = open_page(url)
            page.locator("#project-link").first.click()
            page.locator("#project-new").click()
            page.locator("#project-name").fill("回归小说")
            page.locator("#create-project").click()
            expect(page.locator("#project-tag")).to_have_text("回归小说")
            page.locator("#card-editor summary").first.click()
            page.locator("#title").fill("第1章 缘起")
            page.locator("#save-card").click()
            expect(page.locator("#status")).to_contain_text("章节卡已保存")
            page.locator("#body").fill("纸上有一行字。")
            page.locator("#body").press("Control+s")
            expect(page.locator("#status")).to_contain_text("正文已保存为新版本")
            page.locator("#body").fill("离开写作台前的临时编辑")
            for key in ("rules", "style", "review_requirements"):
                page.locator("#open-" + key).click()
                expect(page.locator("#" + key + "-dialog")).to_be_visible()
                page.go_back()
                expect(page.locator("dialog[open]")).to_have_count(0)
                expect(page.locator("#body")).to_have_value("离开写作台前的临时编辑")
            page.locator("#open-commentary").click()
            expect(page.locator("#commentator-persona")).to_be_hidden()
            page.locator("#persona-settings summary").click()
            expect(page.locator("#commentator-persona")).to_be_visible()
            persona = page.locator(".persona")
            letter = page.locator(".letter")
            assert persona.bounding_box()["y"] == page.locator(".discussion").bounding_box()["y"]
            for width in (1440, 390):
                page.set_viewport_size({"width":width, "height":1000})
                assert persona.bounding_box()["width"] == letter.bounding_box()["width"]
                expect(page.locator("#commentator-persona")).to_have_css("height", "58px")
            page.set_viewport_size({"width":1440, "height":1000})
            page.keyboard.press("Alt+ArrowLeft")
            expect(page.locator("#workspace")).to_be_visible()
            page.go_back()
            expect(page.locator("#body")).to_have_value("离开写作台前的临时编辑")
            page.locator("#body").fill("纸上有一行字。")
            page.locator("#settings-link").click()
            expect(page.locator("#settings-page details[open]")).to_have_count(0)
            page.locator("#font-settings summary").click()
            for area, family, size, line in (("body","kai",22,2.5), ("chat","mono",16,1.75), ("comment","fang",20,1.25)):
                page.locator("#font-" + area).select_option(family)
                page.locator("#size-" + area).fill(str(size))
                page.locator("#line-" + area).fill(str(line))
            page.locator("#save-fonts").click()
            expect(page.locator("#status")).to_have_text("字体设置已保存")
            page.locator("#night-settings summary").click()
            page.locator("#night-palette").select_option("blue")
            page.locator("#save-night-palette").click()
            expect(page.locator("#status")).to_have_text("夜间颜色已保存")
            page.locator("#theme-toggle").click()
            expect(page.locator("body")).to_have_css("background-color", "rgb(22, 30, 44)")
            page.locator("#theme-toggle").click()
            page.go_back()
            for target, size, line in (("body",22,55), ("body-marks",22,55), ("chat-input",16,28), ("commentary-body",20,25)):
                expect(page.locator("#" + target)).to_have_css("font-size", str(size) + "px")
                expect(page.locator("#" + target)).to_have_css("line-height", str(line) + "px")
            handle = page.locator("#inspector-resize")
            width = page.locator("#inspector").bounding_box()["width"]
            position = handle.bounding_box()
            x, y = position["x"] + position["width"]/2, position["y"] + 80
            page.mouse.move(x,y)
            page.mouse.down()
            page.mouse.move(x-90,y,steps=5)
            page.mouse.up()
            assert page.locator("#inspector").bounding_box()["width"] == width+90
            handle.press("ArrowRight")
            assert page.locator("#inspector").bounding_box()["width"] == width+70
            page.locator("#settings-link").click()
            expect(page.locator("#settings-page details[open]")).to_have_count(0)
            page.go_back()
            if page.locator("#tab-chat").is_visible():
                page.locator("#tab-chat").click()
            def open_ai_settings():
                page.locator("#settings-link").click()
                page.locator("#ai-settings summary").click()

            def save_ai_settings():
                page.locator("#save-ai-features").click()
                expect(page.locator("#status")).to_have_text("AI 功能已保存")

            open_ai_settings()
            page.locator("#ai-none").check()
            save_ai_settings()
            expect(page.locator("#config")).to_be_hidden()
            page.locator("#home-link").click()
            for control in ("tab-review", "tab-chat", "open-commentary", "generate", "compose-options"):
                expect(page.locator("#" + control)).to_be_hidden()
            expect(page.locator("#ledger-panel")).to_be_visible()
            expect(page.locator("#manual")).to_be_enabled()
            expect(page.locator("#body")).to_have_value("纸上有一行字。")

            open_ai_settings()
            page.locator("#ai-chat").check()
            expect(page.locator("#ai-none")).not_to_be_checked()
            save_ai_settings()
            page.locator("#home-link").click()
            expect(page.locator("#tab-chat")).to_be_visible()
            expect(page.locator("#generate")).to_be_hidden()

            open_ai_settings()
            page.locator("#ai-write").check()
            expect(page.locator("#ai-chat")).not_to_be_checked()
            save_ai_settings()
            page.locator("#home-link").click()
            page.locator("#tab-review").click()
            expect(page.locator("#revision-form")).to_be_visible()
            expect(page.locator("#review-results")).to_be_hidden()
            expect(page.locator("#auto-review-option")).to_be_hidden()
            expect(page.locator("#generate")).to_be_visible()

            open_ai_settings()
            page.locator("#ai-write").uncheck()
            page.locator("#ai-review").check()
            save_ai_settings()
            page.locator("#home-link").click()
            page.locator("#tab-review").click()
            expect(page.locator("#review-results")).to_be_visible()
            expect(page.locator("#revision-form")).to_be_hidden()
            expect(page.locator("#compose-options")).to_be_hidden()

            open_ai_settings()
            page.locator("#ai-write").check()
            page.locator("#ai-comment").check()
            save_ai_settings()
            page.locator("#open-commentary").click()
            expect(page.locator("#commentator-persona")).to_be_hidden()
            page.locator("#home-link").click()
            page.locator("#tab-chat").click()
            composer = page.locator("#chat-input")
            composer.press_sequentially("a@b.example")
            expect(composer).to_have_value("a@b.example")
            composer.press_sequentially(" @")
            expect(page.locator("#ref-dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(composer).to_have_value("a@b.example @")
            project = page.locator("#project-select").input_value()
            other = open_page(url)
            other.locator("#project-link").first.click()
            other.locator("#project-select").select_option(project)
            expect(other.locator("#body")).to_have_value("纸上有一行字。")
            other.locator("#body").fill("另一页的未保存修改")
            await_move = """async () => {await action("move-chapter", {number:active, target:3, confirmed:true}); await load(active);}"""
            page.evaluate(await_move)
            expect(page.locator("#number")).to_have_value("3")
            expect(other.locator("#number")).to_have_value("1")
            for tab in (page, other):
                tab.evaluate("async () => {autosaveDue.set(project,0);await autosaveTick()}")
            snapshots = [json.loads(p.read_text(encoding="utf-8")) for p in root.glob("*自动保存.novelproj")]
            assert {s["workspace"]["body"] for s in snapshots} == {"纸上有一行字。","另一页的未保存修改"}
            assert all(s["workspace"]["number"] == "3" for s in snapshots)
            other.close()
            page.locator("#settings-link").click()
            page.locator("#config > summary").click()
            page.locator("#writer-provider").select_option("custom_endpoint")
            with paused_model() as model_url:
                page.locator("#writer-base").fill(model_url)
                page.locator("#writer-model").fill("mock-writer")
                page.locator("#writer-save").click()
                expect(page.locator("#status")).to_contain_text("设置已应用")
                page.locator("#home-link").click()
                page.locator("#generate").click()
                page.locator("#preview-confirm").click()
                expect(page.locator("#stream-text")).to_contain_text("尚未提交的片段")
                composer.fill("等待生成时的想法")
                page.locator("#next-plan summary").click()
                page.locator("#next-title").fill("下一章构想")
                page.locator("#stream-cancel").click()
                expect(page.locator("#status")).to_contain_text("停止")
                expect(page.locator("#version option")).to_have_count(1)
                expect(page.locator("#body")).to_have_value("纸上有一行字。")
                expect(composer).to_have_value("等待生成时的想法")
                expect(page.locator("#next-title")).to_have_value("下一章构想")
            if os.name == "nt":
                page.locator("#settings-link").click()
                page.locator("#config > summary").click()
                page.locator("#writer-provider").select_option("deepseek")
                page.locator("#writer-model").fill("smoke-test")
                page.locator("#writer-key").fill("synthetic-ui-credential")
                page.locator("#writer-remember").check()
                page.locator("#writer-save").click()
                expect(page.locator("#writer-key-state")).to_contain_text("密钥已配置")
                page.locator("#project-link").click()
                page.locator("#project-save").click()
                expect(page.locator("#status")).to_contain_text(".novelproj")
                page.locator("#close-project-settings").click()
                assert all("synthetic-ui-credential" not in p.read_text(encoding="utf-8") for p in root.glob("*.novelproj"))
            expect(page.locator("#stream-text")).to_contain_text("尚未提交的片段")
            if page.locator("#tab-body").is_visible():
                page.locator("#tab-body").click()
            page.locator("#home-link").click()
            page.locator("#new-card").click()
            expect(page.locator("#stream-panel")).to_be_hidden()
            expect(page.locator("#stream-text")).to_have_text("")
            page.close()
        with server(command, root) as url:
            page = open_page(url)
            expect(page.locator("#body")).to_have_css("font-size", "22px")
            expect(page.locator("#body")).to_have_css("line-height", "55px")
            expect(page.locator("html")).to_have_attribute("data-night-palette","blue")
            page.locator("#project-link").first.click()
            page.locator("#project-select").select_option(project)
            expect(page.locator("#body")).to_have_value("纸上有一行字。")
            if os.name == "nt":
                page.locator("#settings-link").click()
                page.locator("#config > summary").click()
                expect(page.locator("#writer-key-state")).to_contain_text("密钥已配置")
                page.locator("#writer-clear").click()
                expect(page.locator("#writer-key-state")).to_contain_text("尚未配置密钥")
            assert not errors, errors
            page.close()
        if os.name == "nt":
            with server(command, root) as url:
                page = open_page(url)
                expect(page.locator("#writer-key-state")).to_contain_text("尚未配置密钥")
                page.close()
        browser.close()
    print("PASS: browser project creation, editing, literal @, two-tab snapshots, live stream cancellation and restart recovery")


if __name__ == "__main__":
    main()
