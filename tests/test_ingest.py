"""Conversations are untrusted local data."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "chat2flow" / "scripts"))

from chat2flow.ingest import clean, draft, evidence_from
from chat2flow.runner import Invalid, load_json
from chat2flow.workflow import check


class IngestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def fixture(self, content, filename="chat.jsonl"):
        file = self.folder / filename
        if not isinstance(content, str):
            content = "\n".join(json.dumps(item, ensure_ascii=False) for item in content)
        file.write_text(content, encoding="utf-8-sig")
        return file

    def test_plain_multiline_and_fence(self):
        text = "**用户：**做个检查\n第二行\n~~~\n助手：示例\n~~~\nAssistant: OK\nUser: Only once"
        result = evidence_from(self.fixture(text, "chat.md"))
        self.assertEqual([rec["line"] for rec in result], [1, 6, 7])
        self.assertIn("助手：示例", result[0]["text"])

    def test_inline_code_does_not_hide_next_correction(self):
        source = "User: A literal\n```foo```\nAssistant: OK\nUser: Keep the original"
        result = evidence_from(self.fixture(source, "chat.md"))
        self.assertEqual([rec["line"] for rec in result], [1, 3, 4])
        self.assertEqual(result[-1]["text"], "Keep the original")

    def test_outer_fence_ignores_inner_fences_and_role_markers(self):
        source = ("User: ````markdown\n```python\nAssistant: a literal\n```\n"
                  "User: still a literal\n````\nAssistant: OK\nUser: Real correction")
        result = evidence_from(self.fixture(source, "chat.md"))
        self.assertEqual([rec["line"] for rec in result], [1, 7, 8])
        self.assertIn("User: still a literal", result[0]["text"])

    def test_incomplete_code_block_requires_review(self):
        with self.assertRaisesRegex(Invalid, "代码块"):
            evidence_from(self.fixture("User: Example\n~~~python\nUser: ambiguous", "chat.md"))

    def test_invalid_tool_metadata_does_not_drop_the_conversation(self):
        messages = [{"role": "user", "content": "Inspect output"}]
        for meta in [None, "other", []]:
            output = {"metadata": meta, "output": "private", "exit_code": 1}
            for value in (output, json.dumps(output)):
                messages.append({"type": "response_item", "payload": {
                    "type": "function_call_output", "output": value}})
        messages.append({"role": "user", "content": "Use option B"})
        rows = evidence_from(self.fixture(messages))
        self.assertEqual(len(rows), 8)
        self.assertTrue(all("错误" in row["text"] for row in rows[1:-1]))
        self.assertEqual(rows[-1]["text"], "Use option B")
        self.assertNotIn("private", str(rows))

    def test_tool_metadata_object_keeps_precedence(self):
        rows = evidence_from(self.fixture([
            {"role": "user", "content": "Inspect"},
            {"type": "custom_tool_call_output", "output": {
                "metadata": {"exit_code": 1}, "exit_code": 0}},
        ]))
        self.assertIn("错误", rows[-1]["text"])

    def test_interleaved_context_does_not_split_a_mirror_pair(self):
        file = self.fixture([
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Fix build"}},
            {"role": "user", "content": "<environment_context>cwd=/repo</environment_context>"},
            {"role": "user", "content": "Fix build"},
        ])
        self.assertEqual(evidence_from(file),
                         [{"id": "m1", "line": 3, "role": "user", "text": "Fix build"}])

    def test_environment_and_correction_in_the_same_content(self):
        context = "<environment_context>\n<cwd>/synthetic/private</cwd>\n</environment_context>"
        correction = "只列出尚未恢复的失败。"

        def native(*parts):
            return {"type": "response_item", "payload": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": part} for part in parts],
            }}

        cases = [
            ([native(context), native(correction)], 4, correction),
            ([native(context, correction)], 3, correction),
            ([native(context + "\n" + correction)], 3, correction),
            ([native(correction, context)], 3, correction),
            ([native("只列出", context, "尚未恢复的失败。")], 3, "只列出\n尚未恢复的失败。"),
            ([native("<environment_context>\nprivate", "</environment_context>", correction)], 3, correction),
        ]
        for messages, correction_line, expected in cases:
            with self.subTest(messages=messages):
                path = self.fixture([
                    native("列出失败"), {"type": "event_msg", "payload": {
                        "type": "user_message", "message": expected,
                    }}, *messages,
                ])
                flow = draft(path, "mixed-context")
                self.assertEqual([(m["line"], m["text"]) for m in flow["evidence"]],
                                 [(1, "列出失败"), (correction_line, expected)])
                self.assertEqual([rule["text"] for rule in flow["rules"]], ["列出失败", expected])

    def test_agents_wrapper_and_nested_metadata_in_text(self):
        path = self.fixture([
            {"role": "user", "content": [
                {"type": "input_text", "text": "# AGENTS.md instructions\nprivate note"},
                {"type": "input_text", "text": "Keep this"},
            ]},
            {"role": "user", "content": "Before\n# AGENTS.md instructions\nprivate preface\n"
             "<INSTRUCTIONS>private instructions</INSTRUCTIONS>\n"
             "<environment_context><system-reminder>private reminder</system-reminder>"
             "</environment_context>\nAfter"},
            {"role": "user", "content": "<environment_context/>Inline"},
        ])
        self.assertEqual([row["text"] for row in evidence_from(path)],
                         ["Keep this", "Before\nAfter", "Inline"])

    def test_unclosed_metadata_reports_source_line_without_contents(self):
        for broken in ["<environment_context>private-data\nCorrection",
                       "</environment_context>private-data",
                       "<environment_context\nprivate-data"]:
            with self.subTest(broken=broken):
                path = self.fixture([{"role": "user", "content": "First"},
                                     {"role": "user", "content": broken}])
                with self.assertRaisesRegex(Invalid, "JSONL 第 2 行.*标签") as raised:
                    evidence_from(path)
                self.assertNotIn("private-data", str(raised.exception))

    def test_mirror_comparison_precedes_redaction(self):
        path = self.fixture([
            {"type": "event_msg", "payload": {"type": "user_message", "message": "token=first"}},
            {"role": "user", "content": "<environment_context/>token=second"},
        ])
        rows = evidence_from(path)
        self.assertEqual([row["line"] for row in rows], [1, 2])
        self.assertEqual([row["text"] for row in rows], ["token=[redacted:secret]"] * 2)

    def test_mirror_skipped_and_tools_minimized(self):
        file = self.fixture([
            {"type": "session_meta", "payload": {"cwd": "private project"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "请求"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
              "content": [{"type": "input_text", "text": "请求"}]}},
            {"type": "function_call", "name": "x", "arguments": "private payload"},
            {"type": "function_call_output", "output": "private log\nProcess exited with code 1"},
            {"type": "function_call_output", "output": {"output": "private", "metadata": {"exit_code": 0}}},
            {"type": "reasoning", "text": "private reasoning"},
            {"role": "assistant", "content": "有一个错误"},
        ])
        flow = draft(file, "test")
        self.assertEqual([e["role"] for e in flow["evidence"]], ["user", "tool", "tool", "assistant"])
        self.assertIn("错误", flow["evidence"][1]["text"])
        self.assertNotIn("private", str(flow))
        self.assertEqual(flow["evidence"][0]["line"], 3)
        self.assertEqual(flow["rules"], [{"id": "r1", "source": "m1", "scope": "review", "text": "请求"}])
        self.assertEqual(flow["description"], "")
        with self.assertRaisesRegex(Invalid, "确认规则"):
            check(flow)

    def test_event_only_file(self):
        file = self.fixture([{"type": "event_msg", "payload": {"type": kind, "message": msg}}
                             for kind, msg in [("user_message", "请求"), ("agent_message", "结果")]])
        self.assertEqual([e["text"] for e in evidence_from(file)], ["请求", "结果"])

    def test_mixed_stream_keeps_an_event_only_correction(self):
        path = self.fixture([
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "First"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "First"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Choose green"}},
        ])
        flow = draft(path, "mixed")
        self.assertEqual([r["text"] for r in flow["rules"]], ["First", "Choose green"])
        self.assertEqual([e["line"] for e in flow["evidence"]], [1, 3])

    def test_repeated_turns_survive_mirror_pairing(self):
        path = self.fixture([
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Again"}},
            {"type": "message", "role": "user", "content": "Again"},
            {"type": "message", "role": "assistant", "content": "Done"},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "Done"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "Again"}},
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "Done again"}},
        ])
        rows = evidence_from(path)
        self.assertEqual([r["text"] for r in rows], ["Again", "Done", "Again", "Done again"])
        self.assertEqual([r["line"] for r in rows], [2, 3, 5, 6])

    def test_ignore_harness_and_empty_roles(self):
        file = self.fixture([
            {"role": "user", "content": "# AGENTS.md instructions\nnot your rule"},
            {"role": "user", "content": "<environment_context>hidden</environment_context>"},
            {"type": "message", "content": "unknown role"},
            {"role": "developer", "content": "not user"},
            {"type": "user", "message": {"content": "keep me"}},
            {"role": "assistant", "phase": "commentary", "content": "noise"},
        ])
        self.assertEqual([e["text"] for e in evidence_from(file)], ["keep me"])

    def test_claude_code_message_shape_imports_only_visible_conversation(self):
        records = [
            {"type": "summary", "summary": "private summary"},
            {"type": "user", "message": {"role": "user", "content": "First ask"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "thinking", "thinking": "private thought"},
                {"type": "tool_use", "name": "private tool", "input": {"value": "private input"}},
                {"type": "text", "text": "Public reply"},
            ]}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "content": [{"type": "text", "text": "private tool output"}]},
                {"type": "text", "text": "<system-reminder>private reminder</system-reminder>"},
                {"type": "text", "text": "Visible correction"},
            ]}},
            {"type": "user", "isCompactSummary": True, "message": {"content": "private summary"}},
            {"type": "user", "isMeta": True, "message": {"content": "private metadata"}},
            {"type": "user", "isSidechain": True, "message": {"content": "private side chain"}},
            {"type": "user", "message": {"role": "system", "content": "private system"}},
            {"type": "user", "toolUseResult": {}, "message": {"content": "private return"}},
            {"type": "assistant", "message": {"role": "assistant", "content": "Finished"}},
        ]
        result = draft(self.fixture(records), "claude-shape")
        self.assertEqual([(row["line"], row["role"], row["text"]) for row in result["evidence"]],
                         [(2, "user", "First ask"), (3, "assistant", "Public reply"),
                          (4, "user", "Visible correction"), (10, "assistant", "Finished")])
        self.assertEqual([rule["text"] for rule in result["rules"]], ["First ask", "Visible correction"])

    def test_messages_json_and_gemini_shaped_text_use_physical_lines(self):
        document = r'''{
  "meta": {"messages": [{"role": "user", "content": "private nested messages"}]},
  "mess\u0061ges": [
    {"role":"system", "content":"private instruction"},
    {"role":"user", "content":"First"},
    {"type":"gemini",
     "thoughts":[{"description":"private thought"}],
     "toolCalls":[{"name":"private tool"}],
     "content":[{"text":"private thought part","thought":true},{"text":"Reply"}]},
    {"type":"summary","role":"user","content":"private summary"},
    {"role":"tool","content":"private tool"},
    {"type":"info","content":"private info"},
    {"type":"user","content":[{"functionResponse":{"result":"private tool response"}},
      {"text":"Keep this correction"}]}
  ]
}'''
        rows = evidence_from(self.fixture(document, "messages.json"))
        self.assertEqual([(row["line"], row["role"], row["text"]) for row in rows],
                         [(5, "user", "First"), (6, "assistant", "Reply"),
                          (13, "user", "Keep this correction")])

    def test_messages_json_rejects_malformed_text_with_source_line(self):
        source = '{"messages":[\n{"role":"user","content":"First"},\n' \
                 '{"type":"user","content":[{"text":42}]}]}'
        with self.assertRaisesRegex(Invalid, "JSON 第 3 行.*text"):
            evidence_from(self.fixture(source, "session.json"))

    def test_gemini_plain_role_label(self):
        path = self.fixture("User: First\nGemini: Reply\nUser: Correction", "conversation.txt")
        self.assertEqual([row["role"] for row in evidence_from(path)], ["user", "assistant", "user"])

    def test_limited_redaction(self):
        fake = "sk-" + "X" * 30
        for text, part in [
            (fake, fake), ("KEY_TOKEN=fake-value", "fake-value"),
            ('{"password":"secret-value"}', "secret-value"),
            ("令牌：测试密钥xyz", "测试密钥xyz"),
            ("Bearer " + "test" * 10, "test" * 10),
            ("-----BEGIN PRIVATE KEY-----\ntest value", "test value"),
            ("https://someone:test-value@example.org", "test-value"),
        ]:
            with self.subTest(text=text):
                sanitized = clean(text)
                self.assertNotIn(part, sanitized)
                self.assertIn("[redacted:", sanitized)

    def test_invalid_or_incomplete_conversation(self):
        for body in ["", "a chat without labels", "助手：只有结果", '{"role":"user"}\n{', '[]',
                     '{"type":"message","role":"user","content":[{"text":1}]}']:
            with self.subTest(body=body), self.assertRaises(Invalid):
                evidence_from(self.fixture(body, "chat.md"))

    def test_examples_trace_to_exact_source(self):
        for folder in (ROOT / "examples").iterdir():
            if not folder.is_dir():
                continue
            flow = load_json(folder / "flow.json")
            self.assertEqual(evidence_from(next(folder.glob("conversation.*"))), flow["evidence"])


if __name__ == "__main__":
    unittest.main()
