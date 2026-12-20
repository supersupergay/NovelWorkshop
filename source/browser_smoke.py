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
from zipfile import ZipFile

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
            assert request.get("stream")
            ranges = json.loads(request["messages"][-1]["content"])["context"].get("replacement_ranges")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if ranges:
                assert [item["text"] for item in ranges] == ["纸上", "一行"]
                edits = [{"id":"1", "text":"信笺上"}, {"id":"2", "text":"两行"}]
                output = json.dumps({"edits": edits}, ensure_ascii=False)
                for index in range(0, len(output), 5):
                    data = {"choices":[{"delta":{"content":output[index:index + 5]}}]}
                    self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
                self.wfile.write(b"data: [DONE]\n\n")
                return
            assert "response_format" not in request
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


def check_selection_and_menus(page):
    page.locator("#settings-link").click()
    page.locator("#ai-write").check()
    page.locator("#ai-review").check()
    page.wait_for_function("() => !preferenceWrites.size")
    page.locator("#home-link").click()
    page.locator("#tab-review").click()
    for button, checkbox in (("write-preview", "use-chat"), ("revision-preview", "revision-use-chat")):
        link = page.locator("#" + button).bounding_box()
        check = page.locator("#" + checkbox).bounding_box()
        assert link["x"] > check["x"] and link["y"] <= check["y"] + check["height"]/2 <= link["y"] + link["height"]
    page.locator("#export-menu summary").click()
    page.locator("#export-indent").check()
    expect(page.locator("#export-menu .popover")).to_be_visible()
    page.locator("#current-chapter").click()
    expect(page.locator("#export-menu .popover")).to_be_hidden()
    page.locator("#tab-chat").click()
    page.locator("#chat-menu summary").click()
    page.locator("#chat-input").click()
    expect(page.locator("#chat-menu .popover")).to_be_hidden()
    page.locator("#tab-review").click()

    area = page.locator("#body")
    area.fill("第一段的文字。\n中间留白。\n第三段的文字。\n" * 35)
    page.locator("#manual").click()
    page.wait_for_function("() => !busy")
    area.evaluate("el => el.scrollTop = 0")
    rect = area.bounding_box()
    line = area.evaluate("el => parseFloat(getComputedStyle(el).lineHeight)")
    def drag(row, length, start=1):
        y = rect["y"] + line * (row + 0.5)
        page.mouse.move(rect["x"] + start, y)
        page.mouse.down()
        page.mouse.move(rect["x"] + length, y, steps=5)
        expect(button).to_be_visible()
        during_drag = button.bounding_box()
        page.mouse.up()
        assert button.bounding_box() == during_drag

    button = page.locator("#chat-selection")
    expect(button).to_be_hidden()
    original = area.input_value()
    drag(2, 65)
    expect(button).to_be_visible()
    position = button.bounding_box()
    assert abs(position["x"] + position["width"]/2 - (rect["x"] + rect["width"]/2)) < 2
    assert rect["y"] <= position["y"] + position["height"]/2 < rect["y"] + line
    page.keyboard.down("Control")
    drag(2, 92, start=30)
    assert area.input_value() == original
    assert button.bounding_box() == position
    drag(0, 52)
    page.keyboard.up("Control")
    assert button.bounding_box() == position
    copied = area.evaluate("""el => {
        const clipboardData = new DataTransfer();
        el.dispatchEvent(new ClipboardEvent("copy", {clipboardData, cancelable:true}));
        return clipboardData.getData("text/plain");
    }""")
    page.locator("#instruction").click()
    highlights = page.locator("#selection-marks mark")
    expect(highlights).to_have_count(2)
    excerpts = highlights.all_text_contents()
    assert copied == "\n".join(excerpts)
    assert excerpts[0].startswith("第一") and excerpts[1].startswith("第三")
    expect(page.locator("#word-count")).to_contain_text(f"选中 {sum(map(len, excerpts))}")
    area.evaluate("el => el.scrollTop = 300")
    page.wait_for_function("() => $('selection-marks').scrollTop === 300")
    assert button.bounding_box() == position
    button.click()
    assert page.evaluate("pendingRefs.map(ref => ref.text)") == excerpts
    expect(highlights).to_have_count(2)
    for _ in excerpts:
        page.locator("#chat-refs button").first.click()
    page.locator("#version").select_option(index=1)
    page.wait_for_function("() => !busy")
    expect(highlights).to_have_count(0)
    expect(button).to_be_hidden()
    area.press("Control+a")
    expect(button).to_be_enabled()
    page.locator("#chapters .chapter").first.click()
    expect(page.locator("#current-chapter")).to_have_text("1")
    expect(button).to_be_hidden()
    page.locator("#settings-link").click()
    page.locator("#ai-none").check()
    page.locator("#ai-review").uncheck()
    page.wait_for_function("() => !preferenceWrites.size")
    page.locator("#home-link").click()


def check_writing_desk(page, root):
    area = page.locator("#body")
    expect(page.locator("#card-trigger-dirty")).to_be_visible()
    page.locator("#go-card").click()
    expect(page.locator("#card-editor")).to_be_visible()
    expect(page.locator("#card-editor input[type=number]")).to_have_count(0)
    fields = page.locator("#card-editor textarea, #card-editor input:not([type=hidden])")
    expect(fields).to_have_count(5)
    assert fields.evaluate_all("fields => fields.every(field => field.placeholder.endsWith('（选填）'))")
    page.locator("#goal").fill("留白")
    page.locator("#close-card-editor").click()
    body = "　　纸上的一行字。\n" * 80
    area.fill(body)
    page.locator("#settings-link").click()
    page.keyboard.press("Control+s")
    notice = page.locator("#save-status")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("项目已保存")
    expect(notice).not_to_contain_text("正文已保存")
    expect(page.locator("#status")).to_contain_text("正文已保存为新版本")
    snapshot = json.loads(next(root.glob("*.novelproj")).read_text(encoding="utf-8"))
    assert snapshot["chapters"][0]["goal"] == "留白" and snapshot["drafts"][0]["body"] == body
    page.locator("#home-link").click()
    expect(page.locator("#current-chapter")).to_have_text("1")
    expect(page.locator(".chapter-name")).to_have_text("")
    expect(page.locator("#card-trigger-dirty")).to_be_hidden()
    paper = page.locator(".paper")
    for side in ("library", "inspector"):
        before = paper.bounding_box()["width"]
        page.locator("#toggle-" + side).click()
        page.wait_for_function("() => !$('workspace').dataset.animating")
        assert paper.bounding_box()["width"] > before
    expect(page.locator("#chapter-search")).to_be_hidden()
    expect(page.locator(".chapter-no")).to_be_visible()
    expect(page.locator(".library-links button:visible")).to_have_count(3)
    assert page.locator("#inspector").bounding_box()["width"] == 0
    page.locator("#go-ledger").click()
    expect(page.locator("#ledger-panel")).to_be_visible()
    page.locator("#toggle-library").click()
    page.wait_for_function("() => !$('workspace').dataset.animating")
    rect = area.bounding_box()
    assert abs(rect["x"] + rect["width"] - sum(paper.bounding_box()[k] for k in ("x", "width"))) < 3
    area.evaluate("el => el.scrollTop = 80")
    expect(area).to_have_attribute("data-scrolling", "true")
    page.mouse.move(rect["x"] + rect["width"] - 2, rect["y"] + 20)
    page.wait_for_function("() => overScrollbar")
    page.mouse.move(rect["x"] + 30, rect["y"] + 20)
    page.wait_for_function("() => !$('body').dataset.scrolling", timeout=5000)
    expect(notice).to_be_hidden()
    expect(page.locator("#status")).to_contain_text("正文已保存为新版本")
    page.locator("#new-card").click()
    page.locator("#close-card-editor").click()
    area.fill("无标题的第二章。")
    expect(page.locator("#manual")).to_have_class("primary")
    expect(page.locator("#word-count")).to_have_text("7 汉字")
    page.locator("#manual").click()
    expect(page.locator("#current-chapter")).to_have_text("2")
    expect(area).to_have_value("无标题的第二章。")
    expect(page.locator("#manual")).not_to_have_class("primary")
    page.locator("#go-ledger").click()
    page.locator("#notes").fill("纸条藏在柜台下。")
    page.locator("#approve").click()
    page.wait_for_function("() => !busy && draft.approved")
    page.locator("#chapters .chapter").first.click()
    expect(page.locator("#current-chapter")).to_have_text("1")
    page.locator("#open-book-ledger").click()
    page.locator("#ledger-query").fill("窗台")
    expect(page.locator("#ledger-list article")).to_have_count(0)
    page.locator("#ledger-query").fill("第2章 纸条，柜台、窗台")
    expect(page.locator("#ledger-list button mark")).to_have_text("第2章")
    expect(page.locator("#ledger-list p mark")).to_have_text(["纸条", "柜台"])
    page.locator("#ledger-query").fill(" ，、")
    expect(page.locator("#ledger-list mark")).to_have_count(0)
    page.locator("#ledger-query").fill("柜台")
    expect(page.locator("#ledger-list p mark")).to_have_text("柜台")
    page.locator("#ledger-list button").click()
    expect(page.locator("#current-chapter")).to_have_text("2")
    expect(page.locator("#notes")).to_have_value("纸条藏在柜台下。")
    page.locator("#notes").fill("尚未保存的修改")
    page.locator("#open-book-ledger").click()
    expect(page.locator("#ledger-list")).to_contain_text("纸条藏在柜台下。")
    page.locator("#ledger-list button").click()
    expect(page.locator("#notes")).to_have_value("尚未保存的修改")
    page.locator("#notes").fill("纸条藏在柜台下。")
    page.locator("#export-menu summary").click()
    page.locator("#export-format").select_option("txt")
    page.locator("#export-range").select_option("range")
    page.locator("#export-start").select_option("2")
    page.locator("#export-split").check()
    expect(page.locator("#export-notice")).to_be_hidden()
    with page.expect_download() as exported:
        page.locator("#export").click()
    assert exported.value.suggested_filename.endswith(".zip")
    with ZipFile(exported.value.path()) as archive:
        assert archive.namelist() == ["002.txt"]
        assert "无标题的第二章。" in archive.read("002.txt").decode("utf-8-sig")
    page.locator("#current-chapter").click()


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
            # The default book is occupied. A new window must not read it,
            # but must still offer the project picker and project creation.
            second = browser.new_page()
            second.goto(url)
            expect(second.locator("#project-conflict")).to_contain_text("其他页面")
            expect(second.locator("#project-settings")).to_be_visible()
            assert second.evaluate("project === '' && !draft && !state.chapters.length")
            second.close()
            check_writing_desk(page, root)
            check_selection_and_menus(page)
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
            page.locator("#toggle-inspector").click()
            page.locator("#go-review").click()
            expect(page.locator("#review-panel")).to_be_visible()
            page.wait_for_function("() => !$('workspace').dataset.animating")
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
            expect(page.locator("#number")).to_be_hidden()
            page.locator("#close-card-editor").click()
            page.locator("#chapters .chapter-more").first.click()
            page.locator("#insert-after").click()
            expect(page.locator("#number")).to_have_value("2")
            expect(page.locator("#title")).to_have_value("")
            page.locator("#save-card").click()
            expect(page.locator("#chapter-count")).to_have_text("2")
            expect(page.locator("#current-chapter")).to_have_text("2")
            expect(page.locator("#card-trigger-dirty")).to_be_hidden()
            page.locator("#chapters .chapter-more").last.click()
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#delete-chapter").click()
            expect(page.locator("#chapter-count")).to_have_text("1")
            page.locator("#chapters .chapter").first.click()
            page.locator("#body").fill("纸上有一行字。")
            page.locator("#body").press("Control+s")
            expect(page.locator("#status")).to_contain_text("正文已保存为新版本")
            expect(page.locator("#save-status")).to_contain_text("项目已保存")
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
            menu = page.locator("#comment-menu summary")
            expect(menu).to_have_css("border-top-width", "0px")
            menu.click()
            expect(page.locator("#delete-comment")).to_be_visible()
            page.locator("#commentary-body").click()
            expect(page.locator("#delete-comment")).to_be_hidden()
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
            expect(other.locator("#project-conflict")).to_contain_text("已在其他页面")
            expect(other.locator("#project-select")).to_have_value("main")
            assert other.evaluate("project === 'main' && state.project_id === 'main'")
            expect(other.locator("#body")).not_to_have_value("纸上有一行字。")
            page.locator("#chapters .chapter-more").first.click()
            page.locator("#open-move-chapter").click()
            page.locator("#move-target").fill("3")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#move-chapter").click()
            expect(page.locator("#move-chapter-dialog")).to_be_hidden()
            expect(page.locator("#number")).to_have_value("3")
            page.wait_for_function("() => !busy && !savingProjects.size")
            page.evaluate("async () => {autosaveDue.set(project,0);await autosaveTick()}")
            expect(page.locator("#autosave-state")).to_contain_text("自动保存完成")
            snapshots = [json.loads(p.read_text(encoding="utf-8")) for p in book_directory.glob("*自动保存.novelproj")]
            assert snapshots and all(s["workspace"]["number"] == "3" and
                                     s["workspace"]["body"] == "纸上有一行字。" for s in snapshots)
            other.close()
            # Closing a tab releases its book even without an explicit switch.
            replacement = open_page(url)
            assert replacement.evaluate("project === 'main'")
            replacement.close()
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
                page.locator("#tab-review").click()
                for button in ("write-preview", "revision-preview"):
                    page.locator("#" + button).click()
                    expect(page.locator("#preview-title")).to_have_text("当前参考")
                    page.locator("#preview-close").click()
                page.locator("#auto-review").uncheck()
                page.wait_for_function("() => !busy")
                page.locator("#tab-ledger").click()
                page.locator("#notes").fill("原稿的暂存记录")
                page.locator("#tab-review").click()
                page.evaluate("""() => {
                    const area = $("body");
                    area.focus();
                    heldRanges = [[0, 2]];
                    area.setSelectionRange(3, 5);
                    readBodySelection();
                }""")
                page.locator("#revision-preview").click()
                expect(page.locator("#preview-meta")).to_contain_text("2 处选段")
                expect(page.locator("#preview-content summary")).to_contain_text(["选段 1", "选段 2"])
                page.locator("#preview-close").click()
                page.locator("#revise-selection").click()
                expect(page.locator("#preview-meta")).to_contain_text("2 处选段")
                page.locator("#preview-confirm").click()
                expect(page.locator("#body")).to_have_value("信笺上有两行字。")
                expect(page.locator("#chat-selection")).to_be_hidden()
                expect(page.locator("#stream-text")).to_have_text("选段 1 信笺上 选段 2 两行")
                expect(page.locator("#version option")).to_have_count(2)
                expect(page.locator("#notes")).to_have_value("")
                page.locator("#tab-ledger").click()
                page.locator("#notes").fill("新稿的暂存记录")
                page.locator("#version").select_option(index=1)
                expect(page.locator("#notes")).to_have_value("原稿的暂存记录")
                assert page.evaluate("draft.notes === '' && !draft.notes_saved")
                page.locator("#save-notes").click()
                page.wait_for_function("() => !busy && draft.notes_saved")
                page.locator("#version").select_option(index=0)
                expect(page.locator("#notes")).to_have_value("新稿的暂存记录")
                expect(page.locator("#note-state")).to_be_visible()
                # A newer edit in an automatic snapshot takes precedence over
                # the version's previously staged text on recovery.
                page.locator("#notes").fill("自动保存时的新编辑")
                page.evaluate("async () => {autosaveDue.set(project,0);await autosaveTick()}")
                expect(page.locator("#autosave-state")).to_contain_text("自动保存完成")
                recovery = sorted(book_directory.glob("*自动保存.novelproj"))[-1]
                restored = open_page(url)
                restored.locator("#project-link").first.click()
                restored.locator("#import-project-path").evaluate("(input, path) => input.value = path", str(recovery))
                restored.locator("#project-open").click()
                expect(restored.locator("#project-tag")).to_have_text(recovery.stem)
                expect(restored.locator("#notes")).to_have_value("自动保存时的新编辑")
                restored.close()
                page.locator("#notes").fill("新稿的暂存记录")
                page.locator("#tab-chat").click()
                page.locator("#generate").click()
                page.locator("#preview-confirm").click()
                expect(page.locator("#stream-text")).to_contain_text("尚未提交的片段")
                composer.fill("等待生成时的想法")
                page.locator("#next-plan summary").click()
                page.locator("#next-title").fill("下一章构想")
                expect(page.locator("#model-dots")).to_be_visible()
                expect(page.locator("#stream-cancel")).to_be_enabled()
                page.keyboard.press("Control+s")
                assert page.evaluate("projectSaves.length") == 1
                page.locator("#stop-generation").click()
                expect(page.locator("#save-status")).to_contain_text("项目已保存")
                expect(page.locator("#stop-generation")).to_be_hidden()
                expect(page.locator("#model-dots")).to_be_hidden()
                expect(page.locator("#status")).to_contain_text("停止")
                expect(page.locator("#version option")).to_have_count(2)
                expect(page.locator("#body")).to_have_value("信笺上有两行字。")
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
                expect(page.locator("#save-status")).to_contain_text(".novelproj")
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
            expect(page.locator("#body")).to_have_value("信笺上有两行字。")
            expect(page.locator("#notes")).to_have_value("新稿的暂存记录")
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
    print("PASS: browser project creation, editing, literal @, exclusive project access, versioned ledger drafts, live stream cancellation and restart recovery")


if __name__ == "__main__":
    main()
