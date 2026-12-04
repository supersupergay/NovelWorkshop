"""Regression coverage for editable chapter sequences, budgets and cancellable writing."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
import urllib.request
from unittest.mock import patch

import novel
import providers
from exports import chapter_heading, export_document


@contextmanager
def serving(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(5)


def event(value):
    return ("data: " + json.dumps(value, ensure_ascii=False) + "\n\n").encode()


class Workflows(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = novel.Workshop(self.root)

    def act(self, action, **kwargs):
        return self.app.action("main", action, kwargs)

    def card(self, number, title="章节", **extra):
        return self.act("card", number=number, title=title, goal="", tags="", refs="", **extra)["number"]

    def test_exact_budget_and_explicit_sources(self):
        self.card(1)
        v = self.act("manual", number=1, body="字"*20000)["version"]
        self.act("approve", number=1, version=v, override=True, notes="")
        self.act("card", number=2, title="续章", goal="", tags="", refs="1")
        cfg = self.app.settings["writer"]
        cfg["input_limit"] = 16000
        for op in ("write-preview","generate"):
            with self.assertRaisesRegex(novel.AppError, "1 章"):
                self.act(op, number=2, operation="generate", use_chat=False)
        cfg["input_limit"] = 128000
        preview = self.act("write-preview", number=2, operation="generate", use_chat=False)
        self.assertEqual(preview["payload"]["context"]["sources"][0]["body"], "字"*20000)
        self.assertLess(preview["characters"], cfg["input_limit"])
        self.card(2)
        cfg["input_limit"] = 1800
        small = self.act("write-preview", number=2, operation="generate")
        self.assertLessEqual(small["characters"], 1800)

    def test_fallback_parent_and_reordered_import(self):
        first = self.card(1)
        prior = self.act("manual", number=first, body="尚未定稿")["version"]
        second = self.card(2)
        preview = self.act("write-preview", number=second, operation="generate", draft_fallback=True)
        ctx = preview["payload"]["context"]
        self.assertEqual((ctx["sources"][0]["status"], ctx["sources"][0]["version"]), ("未定稿",prior))
        with patch("novel.call_model", return_value={"body":"新章"}):
            child = self.act("generate", number=second, draft_fallback=True, token=preview["token"])["version"]
        revision = self.act("manual", number=second, version=child, body="新章。续。")["version"]
        inserted = self.card(2, "插章", create=True, insert=True)
        self.assertNotEqual(inserted,second)
        self.act("move-chapter", number=inserted, target=1, confirmed=True)
        exported = self.app.backup("main")
        reopened = self.act("import-project", content=exported)["project"]
        state = self.app.state(reopened, second, revision)
        self.assertEqual([c["number"] for c in state["chapters"]], [inserted,first,second])
        self.assertEqual(state["draft"]["parent"], child)
        diff = self.act("compare", number=second, base=child, version=revision)
        self.assertEqual("".join(t for k,t in diff["changes"] if k!="delete"), "新章。续。")
        for ch, version in ((first,prior),(second,child)):
            with self.assertRaises(novel.AppError):
                self.act("clean-drafts",number=ch,versions=[version],confirmed=True)
        self.act("delete-chapter",number=inserted,confirmed=True)
        self.act("clean-drafts",number=second,versions=[revision],confirmed=True)
        self.assertEqual(self.app.state("main",second)["draft"]["id"], child)

    def test_quote_export_and_provider_destination(self):
        self.assertTrue(novel.contains_quote("「Ａ，回家。」", '"A,回家."'))
        self.assertFalse(novel.contains_quote("「Ａ，回家。」", '"A,到家."'))
        self.assertEqual(chapter_heading(2,"第二章：渡口"),"第二章：渡口")
        self.assertIn("第 2 章 第一章手稿", chapter_heading(2,"第一章手稿"))
        body,_ = export_document("书",[{"number":1,"title":"第1章 缘起","body":"甲\n\n\n乙"}],"txt",True,True)
        self.assertIn("第1章 缘起\n\n　　甲\n\n　　乙",body.decode("utf-8-sig"))
        cfg = {"provider":"custom_endpoint","base":"https://example.com/read?token=private",
               "protocol":"responses","key":"","model":"model"}
        with patch.object(providers,"request_json",side_effect=novel.AppError("失败")) as request:
            with self.assertRaises(novel.AppError) as error:
                providers.call_model(cfg,"writer","",{},novel.WRITE_SCHEMA,test=True)
        self.assertIn("example.com/read", str(error.exception))
        self.assertNotIn("private", str(error.exception))
        self.assertNotIn("/chat/completions", str(error.exception))
        self.assertEqual(request.call_args.args[1]["max_output_tokens"],1024)

    def test_stream_finishes_for_each_protocol_and_rejects_incomplete(self):
        examples = [
            [{"choices":[{"delta":{"content":"正文"},"finish_reason":"stop"}]}],
            [{"type":"response.output_text.delta","delta":"正文"},
             {"type":"response.completed","response":{"status":"completed"}}],
            [{"type":"content_block_delta","delta":{"type":"text_delta","text":"正文"}},
             {"type":"message_delta","delta":{"stop_reason":"end_turn"}},{"type":"message_stop"}],
        ]
        for events in examples:
            with self.subTest(events=events):
                self.assertEqual(providers.read_events(BytesIO(b"".join(map(event,events))),providers.ModelStream("id")), "正文")
        with self.assertRaises(novel.AppError):
            providers.read_events(BytesIO(event({"type":"response.output_text.delta","delta":"片段"})),providers.ModelStream("id"))

    def test_http_partial_cancel_and_other_project_save(self):
        release = Event()
        class MockModel(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                self.wfile.write(event({"choices":[{"delta":{"content":"可复制片段"}}]}))
                self.wfile.flush()
                release.wait(8)

        token = "local-test-token"
        self.card(1)
        other = self.act("new-project",name="另一书")["project"]
        with serving(MockModel) as upstream, serving(novel.handler(self.app,token)) as origin:
            def post(name, project, body, stream=False):
                request = urllib.request.Request(f"{origin}/{token}/action/{name}?project={project}",
                    json.dumps(body).encode(),headers={"Content-Type":"application/json","Origin":origin,
                    "Accept":"text/event-stream" if stream else "application/json"})
                return urllib.request.urlopen(request,timeout=5)
            self.act("settings",role="writer",provider="custom_endpoint",base=upstream+"/generate",model="test",key="")
            try:
                with post("generate","main",{"number":1,"stream_id":"test-stream"},True) as response:
                    self.assertEqual(json.loads(response.readline()[6:]),{"started":True})
                    response.readline()
                    self.assertEqual(json.loads(response.readline()[6:]),{"delta":"可复制片段"})
                    response.readline()
                    with post("rules",other,{"rules":"独立保存"}) as reply:
                        self.assertEqual(reply.status,200)
                    with post("cancel-stream","main",{"stream_id":"test-stream"}) as reply:
                        self.assertEqual(reply.status,200)
                    self.assertIn("停止",json.loads(response.readline()[6:])["error"])
                self.assertFalse(self.app.state("main",1)["versions"])
                self.assertEqual(self.app.state(other)["rules"], "独立保存")
            finally:
                release.set()

    @unittest.skipUnless(os.name == "nt", "requires Windows filesystem aliases")
    def test_native_short_path_and_chinese_directory(self):
        import ctypes
        directory = self.root / "作家 用户名" / "project with spaces"
        directory.mkdir(parents=True)
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(directory), buffer, len(buffer))
        if not length or length >= len(buffer) or "~" not in buffer.value:
            self.skipTest("8.3 aliases unavailable on this volume")
        app = novel.Workshop(Path(buffer.value))
        saved = Path(app.action("main","save-project",{})["path"])
        self.assertEqual(saved.parent.resolve(), directory.resolve())
        self.assertTrue(saved.exists())

    @unittest.skipUnless(os.name == "nt", "requires Windows user DPAPI")
    def test_remember_clear_and_destination_binding(self):
        args = dict(role="writer",provider="custom_endpoint",base="https://a.example/model",
                    model="test",key="synthetic-secret",remember=True)
        self.act("settings",**args)
        self.app = novel.Workshop(self.root)
        self.assertTrue(self.app.state("main")["settings"]["writer"]["has_key"])
        self.assertNotIn("synthetic-secret", self.app.profile_path.read_bytes().decode("latin1"))
        self.assertNotIn("synthetic-secret", json.dumps(self.app.backup("main")))
        self.assertFalse(self.app.input_profile("writer",{**args,"base":"https://b.example/model","key":""})["key"])
        self.act("clear-key",role="writer")
        self.assertFalse(novel.Workshop(self.root).state("main")["settings"]["writer"]["has_key"])
