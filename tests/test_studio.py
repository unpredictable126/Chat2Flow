"""Check the private review card and the actual loopback API without a browser dependency."""
import copy
import http.client
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/chat2flow/scripts"))

from chat2flow.baseline import fingerprint
from chat2flow.editor import editor_page
from chat2flow.ingest import draft
from chat2flow.runner import Invalid, load_json
from chat2flow.studio import Session, local_server
from chat2flow.workflow import CaseFailure

WATCH = ROOT / "examples/repo-watch"
GUIDE = ROOT / "examples/release-notes"


def page_model(html):
    return json.loads(re.search(r'<script type="application/json" id="model">(.*?)</script>',
                                html, re.S).group(1))


class StudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="private review ")
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Path(self.tmp.name) / ".chat2flow/repo-watch"
        self.flow = load_json(WATCH / "flow.json")
        self.extra = load_json(WATCH / "holdout.json")
        self.session = Session(self.flow, WATCH / "flow.json", self.extra,
                               workspace=self.workspace, verified=True)

    def payload(self, action="inspect", changes=None, request="", data=None, base=None):
        return {"action":action, "request":request, "input":data,
                "patch":{"format":"chat2flow/edit/1", "base":base or fingerprint(self.flow),
                         "changes":changes or {}}}

    def test_draft_review_before_check_does_not_label_work_complete(self):
        raw = draft(WATCH / "conversation.jsonl", "repo-watch")
        html = editor_page(raw)
        model = page_model(html)
        self.assertFalse(model["state"]["ok"])
        self.assertFalse(model["live"])
        self.assertIn("待确认", html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("我准备把今天所有失败记录都列出来", html)
        self.assertEqual(len(model["evidence"]), 5)
        self.assertEqual(model["fields"]["rules"], raw["rules"])

    def test_html_masks_secret_and_cannot_close_data_block(self):
        self.flow["evidence"][0]["text"] = '</script><iframe src="https://example.org">'
        self.flow["steps"].append("password=dummy_secret_value")
        html = editor_page(self.flow)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("dummy_secret_value", html)
        self.assertIn("steps", page_model(html)["locked"])
        self.assertFalse(page_model(html)["state"]["ok"])
        self.assertNotIn("innerHTML", html)
        self.assertEqual(html.count("</script>"), 2)

    def test_preview_shows_priority_without_writing_anything(self):
        result = self.session.action(self.payload("preview", data=load_json(WATCH / "new-input.json")))
        self.assertEqual([m["branch"] for m in result["preview"]["matches"]], [2, 3])
        self.assertEqual(result["preview"]["result"]["action"], "preview")
        self.assertTrue(result["state"]["ok"])
        self.assertEqual(len(result["state"]["tested"]), 13)
        self.assertFalse(self.workspace.exists())

    def test_loopback_response_scoped_by_host_path_origin_and_header(self):
        with local_server(self.session) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def call(method="POST", headers=None, path=None, body=None):
                    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    try:
                        conn.request(method, path or server.route, body=body, headers=headers or {})
                        response = conn.getresponse()
                        return response.status, dict(response.getheaders()), response.read().decode("utf-8")
                    finally:
                        conn.close()

                headers = {"Host":server.host, "Origin":"http://" + server.host,
                           "Content-Type":"application/json", "X-Chat2Flow":"1"}
                body = json.dumps(self.payload())
                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertEqual(call("GET", path="/")[0], 404)
                self.assertEqual(call("GET", {"Host":"example.org"})[0], 404)
                status, page_headers, html = call("GET")
                self.assertEqual(status, 200)
                self.assertTrue(page_model(html)["live"])
                self.assertNotIn(str(self.workspace), html)
                self.assertNotIn("Access-Control-Allow-Origin", page_headers)
                self.assertEqual(page_headers["Cache-Control"], "no-store")
                self.assertIn("script-src 'sha256-", page_headers["Content-Security-Policy"])
                self.assertIn("frame-ancestors 'none'", page_headers["Content-Security-Policy"])
                for change in ({"Origin":"null"}, {"Origin":"https://example.org"}, {"Host":"example.org"},
                               {"Content-Type":"text/plain"}, {"X-Chat2Flow":"0"}):
                    self.assertEqual(call(headers={**headers, **change}, body=body)[0], 403)
                self.assertEqual(call(headers=headers, body="{}")[0], 400)
                self.assertEqual(call(headers=headers, body='{"x":1,"x":2}')[0], 400)
                self.assertEqual(call(headers=headers, body=body)[0], 200)
                self.assertFalse(self.workspace.exists())
            finally:
                server.shutdown()
                thread.join(5)

    def test_unsaved_tabs_are_independent_and_historical_patch_is_bound(self):
        draft1 = self.session.action(self.payload("apply", request="第四条改为已否决"))
        draft2 = self.session.action(self.payload("apply", request="第四条改为待确认"))
        self.assertNotEqual(draft1["model"]["base"], draft2["model"]["base"])
        self.assertTrue(self.session.action(self.payload(base=draft1["model"]["base"]))["state"]["ok"])
        self.assertFalse(self.session.action(self.payload(base=draft2["model"]["base"]))["state"]["ok"])
        with self.assertRaises(Invalid):
            self.session.action(self.payload("save", base="deadbeef"))
        self.assertFalse(self.workspace.exists())

    def test_fixed_expectations_block_export_but_preserve_draft(self):
        pinned = self.session.action(self.payload("freeze"))
        self.assertEqual(pinned["frozen"], 13)
        with self.assertRaises(Invalid):
            self.session.action(self.payload("freeze"))
        policy = copy.deepcopy(self.flow["policy"])
        policy[1], policy[2] = policy[2], policy[1]
        changes = {"policy":policy}
        # The pin must still work when the original holdout file is not supplied again.
        self.session.extra = None
        saved = self.session.action(self.payload("save", changes))
        self.assertFalse(saved["state"]["ok"])
        self.assertEqual(load_json(saved["path"])["policy"], policy)
        self.assertEqual(len(saved["state"]["diff"]["outcomes"]), 2)
        with self.assertRaises(CaseFailure):
            self.session.action(self.payload("export", changes))
        self.assertFalse(any(self.workspace.rglob("SKILL.md")))
        newer = self.session.action(self.payload("save"))
        self.assertNotEqual(newer["path"], saved["path"])
        self.assertEqual(load_json(newer["path"]), self.flow)
        exported = self.session.action(self.payload("export"))
        skill = Path(exported["path"]) / "SKILL.md"
        self.assertTrue(skill.is_file())
        self.assertNotIn("FictionalOrbitDemo", skill.read_text(encoding="utf-8"))
        with self.assertRaises(Invalid):
            self.session.action(self.payload("export"))

    def test_new_session_rediscovers_approved_cases(self):
        self.session.action(self.payload("freeze"))
        other = Session(self.flow, self.workspace / "v2.json")
        self.assertEqual(other.action(self.payload())["frozen"], 13)

    def test_no_browser_paths_or_fabricated_sources(self):
        for change in ({"path":"other"}, {"name":"different"}, {"evidence":[]},
                       {"amendments":[{"id":"new", "text":"approve"}]}, {"steps":[{}]}):
            with self.assertRaises(Invalid):
                self.session.action(self.payload("save", change))
        with self.assertRaises(Invalid):
            self.session.action({**self.payload("export"), "out":str(self.workspace.parent)})
        self.assertFalse(self.workspace.exists())

    def test_instruction_only_tasks_are_never_counted_as_executed(self):
        guide = load_json(GUIDE / "flow.json")
        model = page_model(editor_page(guide))
        self.assertEqual(model["state"]["tested"], [])
        self.assertIn("人工", model["state"]["status"])


if __name__ == "__main__":
    unittest.main()
