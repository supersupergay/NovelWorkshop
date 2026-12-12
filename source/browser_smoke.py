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
        book_directory = root / "用户选的目录"
        options = {"channel":"msedge"} if os.name == "nt" else {"executable_path":shutil.which("chromium")}
        browser = pw.chromium.launch(**options)
        errors = []
        def open_page(url):
            page = browser.new_page(viewport={"width":1440,"height":1000})
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(url)
            expect(page.locator("#status")).to_contain_text(re.compile("打开章节卡|写作台已就绪"))
            return page
        def open_writer_profile(page):
            page.locator("#settings-link").click()
            page.locator("#settings-config-link").click()
            if not page.locator("#writer-provider").is_visible():
                page.locator("#writer-profile-editor > summary").click()

        with server(command, root) as url:
            page = open_page(url)
            expect(page.locator("#local-intro")).to_be_visible()
            expect(page.locator("#local-intro-message")).to_contain_text("设置 → AI 功能")
            page.get_by_role("button", name="前往设置").click()
            expect(page.locator("#local-intro")).to_be_hidden()
            expect(page.locator("#ai-settings")).to_be_visible()
            expect(page.locator("#ai-none")).to_be_checked()
            page.locator("#home-link").click()
            for control in ("tab-review", "tab-chat", "open-commentary"):
                expect(page.locator("#" + control)).to_be_hidden()
            page.locator("#project-link").first.click()
            page.locator("#project-new").click()
            page.locator("#project-name").fill("回归小说")
            page.locator("#project-directory").fill(str(book_directory))
            page.locator("#create-project").click()
            expect(page.locator("#project-tag")).to_have_text("回归小说")
            assert (book_directory / "回归小说.noveldb").is_file()
            assert not (root / "回归小说.noveldb").exists()
            page.locator("#settings-link").click()
            page.locator("#ai-write").check()
            page.locator("#ai-review").check()
            page.locator("#ai-comment").check()
            page.wait_for_function("() => !preferenceWrites.size")
            page.locator("#home-link").click()
            page.locator("#tab-ledger").click()
            expect(page.locator("#override-label")).to_have_text("明确接受审稿问题或按手工定稿导入")
            page.locator("#override").check()
            page.wait_for_function("() => !busy && state.manual_accept")
            for role, suggested in [("writer","0.7–1.0"), ("reviewer","0.1–0.3"), ("commentator","0.4–0.7")]:
                temperature = page.locator(f"#{role}-temperature")
                expect(temperature).to_have_value("")
                expect(temperature.locator("..")).to_contain_text("留空用模型默认值，建议 " + suggested)
            # The checkbox persists independently of the text editor, even when dismissed.
            page.locator("#open-review_requirements").click()
            page.locator("#review_requirements").fill("尚未提交的补充要求")
            page.locator("#review-ai-style").check()
            page.wait_for_function("() => !busy && state.review_ai_style")
            expect(page.locator("#review_requirements")).to_have_value("尚未提交的补充要求")
            assert page.evaluate("!state.review_requirements && desktopCloseState().reasons.includes('审稿要求')")
            page.locator("#review_requirements").fill("")
            page.locator("#close-review_requirements-dialog").click()
            page.reload()
            page.wait_for_function("() => !busy && displayedLocation")
            page.locator("#open-review_requirements").click()
            expect(page.locator("#override")).to_be_checked()
            expect(page.locator("#review-ai-style")).to_be_checked()
            page.locator("#review-ai-style").uncheck()
            page.wait_for_function("() => !busy && !state.review_ai_style")
            page.locator("#close-review_requirements-dialog").click()
            page.locator("#tab-ledger").click()
            page.locator("#override").uncheck()
            page.wait_for_function("() => !busy && !state.manual_accept")
            page.locator("#tab-review").click()
            paper_before = page.locator(".paper").bounding_box()
            page.locator("#open-card-editor").click()
            expect(page.locator("#card-editor")).to_be_visible()
            assert page.locator(".paper").bounding_box() == paper_before
            page.locator("#tags").fill("地点，人物")
            expect(page.locator("#card-tags .tag-chip")).to_have_count(2)
            page.locator("#title").fill("第1章 缘起")
            page.locator("#save-card").click()
            expect(page.locator("#status")).to_contain_text("章节卡已保存")
            expect(page.locator("#card-editor")).to_be_hidden()
            page.locator("#open-card-editor").click()
            expect(page.locator("#card-number-field")).to_be_hidden()
            page.locator("#close-card-editor").click()
            page.locator("#chapters .chapter-more").first.click()
            page.locator("#insert-after").click()
            expect(page.locator("#number")).to_have_value("2")
            page.locator("#title").fill("从目录插入的空章")
            page.locator("#save-card").click()
            expect(page.locator("#chapter-count")).to_have_text("2")
            page.locator("#chapters .chapter-more").last.click()
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#delete-chapter").click()
            expect(page.locator("#chapter-count")).to_have_text("1")
            page.locator("#chapters .chapter").first.click()
            page.locator("#body").fill("纸上有一行字。")
            page.locator("#body").press("Control+s")
            expect(page.locator("#status")).to_contain_text("正文已保存为新版本")
            # A failed first or second read must leave the visible book as the write target.
            current = page.evaluate("project")
            for failure in (1, 2):
                count = 0
                def interrupt(route):
                    nonlocal count
                    count += 1
                    if count == failure:
                        route.abort()
                    else:
                        route.continue_()
                page.locator("#project-link").first.click()
                page.route("**/state?*", interrupt)
                page.locator("#project-select").select_option("main")
                page.wait_for_function("() => !busy")
                page.unroute("**/state?*", interrupt)
                assert count == failure
                assert page.evaluate("project === state.project_id && project === displayedLocation.project")
                expect(page.locator("#project-select")).to_have_value(current)
                expect(page.locator("#body")).to_have_value("纸上有一行字。")
                page.locator("#close-project-settings").click()
            page.reload()
            expect(page.locator("#project-tag")).to_have_text("回归小说")
            page.wait_for_function("() => !busy && displayedLocation")
            assert not page.evaluate("needsExitConfirmation()")
            assert page.evaluate("""() => {
                pendingRefs.push({kind:'rules'});
                const active = needsExitConfirmation();
                composers.set('main', {text:'', refs:[pendingRefs.pop()]});
                const hidden = needsExitConfirmation();
                composers.delete('main');
                $('personalize-dialog').showModal();
                $('chat-style').value = '尚未提交';
                const editing = needsExitConfirmation();
                $('personalize-dialog').close();
                return active && hidden && editing && !needsExitConfirmation();
            }""")
            page.locator("#body").fill("离开写作台前的临时编辑")
            for key in ("rules", "style", "review_requirements"):
                page.locator("#open-" + key).click()
                expect(page.locator("#" + key + "-dialog")).to_be_visible()
                page.go_back()
                expect(page.locator("dialog[open]")).to_have_count(0)
                expect(page.locator("#body")).to_have_value("离开写作台前的临时编辑")
            page.locator("#open-commentary").click()
            expect(page.locator("#commentator-persona")).to_be_hidden()
            discussion = page.locator("#commentary-discussion-pane")
            initial_width = discussion.bounding_box()["width"]
            page.locator("#commentary-resize").press("ArrowLeft")
            assert discussion.bounding_box()["width"] == initial_width + 20
            page.locator("#commentary-resize").press("ArrowRight")
            expect(page.locator("#commentary-empty")).to_be_visible()
            expect(page.get_by_role("button", name="评论现有定稿")).to_have_count(1)
            # Supply a local fixture so the resize controls can be tested without a model.
            page.evaluate("""() => {
                state.commentary = {body:"读完后，最难忘的是那行字。", messages:[]};
                paintCommentary();
            }""")
            letter = page.locator("#commentary-letter")
            handle = page.locator("#letter-resize")
            assert handle.evaluate("el => getComputedStyle(el,'::before').content === 'none'")
            initial_letter = letter.bounding_box()["width"]
            handle.press("ArrowRight")
            assert letter.bounding_box()["width"] == initial_letter + 20
            assert discussion.bounding_box()["width"] == initial_width
            edge = handle.bounding_box()
            x, y = edge["x"] + edge["width"]/2, edge["y"] + 90
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x-40, y, steps=5)
            page.mouse.up()
            assert letter.bounding_box()["width"] == initial_letter - 60
            assert discussion.bounding_box()["width"] == initial_width
            page.locator("#commentary-resize").press("ArrowLeft")
            assert letter.bounding_box()["width"] == initial_letter - 60
            assert page.evaluate("desktopCloseState().letter") == initial_letter - 60
            handle.dblclick()
            assert letter.bounding_box()["width"] == initial_letter
            page.locator("#commentary-resize").press("ArrowRight")
            page.evaluate("() => { state.commentary = null; paintCommentary(); }")
            expect(page.locator("#comment")).to_be_disabled()
            expect(page.locator("#commentary-hint")).to_contain_text("第 1 章尚未定稿")
            page.get_by_role("button", name="评论模型未配置").click()
            expect(page.locator("#config")).to_be_visible()
            expect(page.locator("#commentator-provider")).to_be_focused()
            page.locator("#open-commentary").click()
            page.locator("#edit-persona").click()
            expect(page.locator("#persona-settings")).to_be_visible()
            for width in (1440, 390):
                page.set_viewport_size({"width":width, "height":1000})
                expect(page.locator("#commentator-persona")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.set_viewport_size({"width":1440, "height":1000})
            page.keyboard.press("Alt+ArrowLeft")
            expect(page.locator("#workspace")).to_be_visible()
            page.go_back()
            expect(page.locator("#body")).to_have_value("离开写作台前的临时编辑")
            page.locator("#body").fill("纸上有一行字。")
            page.locator("#settings-link").click()
            expect(page.locator("#ai-settings")).to_be_visible()
            page.locator("#settings-font-settings-link").click()
            for area, family, size, line in (("body","kai",22,2.5), ("chat","mono",16,1.75), ("comment","fang",20,1.25)):
                page.locator("#font-" + area).select_option(family)
                page.locator("#size-" + area).fill(str(size))
                page.locator("#line-" + area).fill(str(line))
            expect(page.locator("#font-preview-body")).to_have_css("line-height", "55px")
            expect(page.locator("#font-preview-body br")).to_have_count(3)
            page.wait_for_function("() => !preferenceWrites.size")
            expect(page.locator("#status")).to_have_text("字体设置已保存")
            page.locator("#settings-night-settings-link").click()
            page.locator("#night-blue").click()
            expect(page.locator("#night-preview")).to_have_attribute("data-color", "blue")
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
            expect(page.locator("#ai-settings")).to_be_visible()
            page.go_back()
            if page.locator("#tab-chat").is_visible():
                page.locator("#tab-chat").click()
            def open_ai_settings():
                page.locator("#settings-link").click()
                expect(page.locator("#ai-settings")).to_be_visible()

            def wait_ai_settings():
                page.wait_for_function("() => !preferenceWrites.size")
                expect(page.locator("#status")).to_have_text("AI 功能已保存")

            open_ai_settings()
            page.locator("#ai-none").check()
            page.locator("#ai-review").uncheck()
            page.locator("#ai-comment").uncheck()
            wait_ai_settings()
            page.locator("#settings-config-link").click()
            expect(page.locator("#writer-profile-off")).to_be_visible()
            expect(page.locator("#writer-profile-editor")).to_be_hidden()
            page.locator("#home-link").click()
            for control in ("tab-review", "tab-chat", "open-commentary", "generate", "compose-options"):
                expect(page.locator("#" + control)).to_be_hidden()
            expect(page.locator("#ledger-panel")).to_be_visible()
            expect(page.locator("#manual")).to_be_enabled()
            expect(page.locator("#body")).to_have_value("纸上有一行字。")

            open_ai_settings()
            page.locator("#ai-chat").check()
            expect(page.locator("#ai-none")).not_to_be_checked()
            wait_ai_settings()
            page.locator("#home-link").click()
            expect(page.locator("#tab-chat")).to_be_visible()
            expect(page.locator("#generate")).to_be_hidden()

            open_ai_settings()
            page.locator("#ai-write").check()
            expect(page.locator("#ai-chat")).not_to_be_checked()
            wait_ai_settings()
            page.locator("#home-link").click()
            page.locator("#tab-review").click()
            expect(page.locator("#revision-form")).to_be_visible()
            expect(page.locator("#review-results")).to_be_hidden()
            expect(page.locator("#auto-review-option")).to_be_hidden()
            expect(page.locator("#generate")).to_be_visible()

            open_ai_settings()
            page.locator("#ai-none").check()
            page.locator("#ai-review").check()
            wait_ai_settings()
            page.locator("#home-link").click()
            page.locator("#tab-review").click()
            expect(page.locator("#review-results")).to_be_visible()
            expect(page.locator("#revision-form")).to_be_hidden()
            expect(page.locator("#compose-options")).to_be_hidden()

            open_ai_settings()
            page.locator("#ai-write").check()
            page.locator("#ai-comment").check()
            wait_ai_settings()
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
            expect(other.locator("#local-intro")).to_be_hidden()
            other.locator("#project-link").first.click()
            other.locator("#project-select").select_option(project)
            expect(other.locator("#body")).to_have_value("纸上有一行字。")
            other.locator("#body").fill("另一页的未保存修改")
            page.locator("#chapters .chapter-more").first.click()
            page.locator("#open-move-chapter").click()
            page.locator("#move-target").fill("3")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#move-chapter").click()
            expect(page.locator("#move-chapter-dialog")).to_be_hidden()
            expect(page.locator("#number")).to_have_value("3")
            expect(other.locator("#number")).to_have_value("1")
            for tab in (page, other):
                tab.evaluate("async () => {autosaveDue.set(project,0);await autosaveTick()}")
            snapshots = [json.loads(p.read_text(encoding="utf-8")) for p in book_directory.glob("*自动保存.novelproj")]
            assert {s["workspace"]["body"] for s in snapshots} == {"纸上有一行字。","另一页的未保存修改"}
            assert all(s["workspace"]["number"] == "3" for s in snapshots)
            other.close()
            open_writer_profile(page)
            expect(page.locator("#writer-connection")).to_have_text("未配置")
            expect(page.locator("#writer-base")).to_be_hidden()
            page.locator("#writer-key").fill("visual-toggle-test")
            page.locator("#writer-toggle-key").click()
            expect(page.locator("#writer-key")).to_have_attribute("type", "text")
            page.locator("#settings-font-settings-link").click()
            page.locator("#settings-config-link").click()
            expect(page.locator("#writer-key")).to_have_attribute("type", "password")
            page.locator("#writer-provider").select_option("custom_endpoint")
            with paused_model() as model_url:
                page.locator("#writer-base").fill(model_url + "?token=synthetic-query")
                page.locator("#writer-model").fill("mock-writer")
                page.locator("#writer-save").click()
                expect(page.locator("#status")).to_contain_text("设置已应用")
                expect(page.locator("#writer-base")).to_have_value(model_url)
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
                open_writer_profile(page)
                page.locator("#writer-provider").select_option("deepseek")
                page.locator("#writer-model").fill("smoke-test")
                page.locator("#writer-key").fill("synthetic-ui-credential")
                if not page.locator("#writer-remember").is_visible():
                    page.locator("#writer-advanced > summary").click()
                page.locator("#writer-remember").check()
                page.locator("#writer-save").click()
                expect(page.locator("#writer-key-state")).to_contain_text("密钥已配置")
                page.locator("#project-link").click()
                page.locator("#project-save").click()
                expect(page.locator("#status")).to_contain_text(".novelproj")
                page.locator("#close-project-settings").click()
                assert all("synthetic-ui-credential" not in p.read_text(encoding="utf-8") for p in book_directory.glob("*.novelproj"))
            expect(page.locator("#stream-text")).to_contain_text("尚未提交的片段")
            page.locator("#stream-panel > summary").click()
            expect(page.locator("#stream-close")).to_be_visible()
            page.locator("#stream-close").click()
            expect(page.locator("#stream-preview")).to_be_hidden()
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
                open_writer_profile(page)
                expect(page.locator("#writer-key-state")).to_contain_text("密钥已配置")
                page.locator("#writer-advanced > summary").click()
                page.locator("#writer-clear").click()
                expect(page.locator("#writer-key-state")).to_contain_text("尚未配置密钥")
            assert not errors, errors
            page.close()
        if os.name == "nt":
            with server(command, root) as url:
                page = open_page(url)
                open_writer_profile(page)
                expect(page.locator("#writer-key-state")).to_contain_text("尚未配置密钥")
                page.close()
        browser.close()
    print("PASS: browser project creation, editing, literal @, two-tab snapshots, live stream cancellation and restart recovery")


if __name__ == "__main__":
    main()
