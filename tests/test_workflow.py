"""Behavioral tests for the compiler and the portable decision interpreter."""
import copy
import html
import itertools
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "chat2flow"
sys.path.insert(0, str(SKILL / "scripts"))

from chat2flow.export import build, render
from chat2flow.report import _json, report_page
from chat2flow.runner import Invalid, decide, load_json, parse_json, validate_policy
from chat2flow.workflow import CaseFailure, check, validate_name

WATCH = ROOT / "examples" / "repo-watch"
BUILD = ROOT / "examples" / "build-review"
GUIDE = ROOT / "examples" / "release-notes"


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.flow = load_json(WATCH / "flow.json")
        self.ci = load_json(BUILD / "flow.json")
        self.guide = load_json(GUIDE / "flow.json")

    def test_checked_examples(self):
        for folder in [WATCH, BUILD]:
            check(load_json(folder / "flow.json"), load_json(folder / "holdout.json"))
        check(self.guide)
        self.assertNotIn("run.py", render(self.guide))

    def test_spec_example_is_executable(self):
        for path in (SKILL / "references" / "workflow.md", ROOT / "README.en.md"):
            with self.subTest(document=path.name):
                doc = path.read_text(encoding="utf-8")
                example = re.search(r"\x60{3}json\n(.*?)\n\x60{3}", doc, re.S).group(1)
                check(parse_json(example))

    def test_all_32_repository_states(self):
        plan = self.flow["policy"]
        inputs = self.flow["inputs"]
        for flags in itertools.product((False, True), repeat=5):
            ok, new, failed, recovered, alerted = flags
            data = dict(zip(("read_ok", "new_item", "failed", "recovered", "already_alerted"), flags))
            data["url"] = "https://example.org/records/202"
            expected = {"action": "quiet"}
            if not ok:
                expected = {"action": "unknown"}
            elif new or (failed and not recovered and not alerted):
                expected = {"action": "preview", "url": data["url"]}
            with self.subTest(flags=flags):
                self.assertEqual(decide(inputs, plan, data)[1], expected)

    def test_ci_priority_and_off_by_one(self):
        for complete, failed, flaky in itertools.product((False, True), (0, 1, 7), (0, 2, 3, 4, 10)):
            data = {"complete": complete, "failed": failed, "flaky": flaky}
            want = "unknown" if not complete else "block" if failed else "review" if flaky >= 3 else "pass"
            self.assertEqual(decide(self.ci["inputs"], self.ci["policy"], data)[1], {"verdict": want})

    def test_original_bug_fails_and_publishes_nothing(self):
        self.ci["policy"][2]["when"]["flaky"] = {"gt": 3}
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as parent:
            with self.assertRaisesRegex(CaseFailure, "边界三"):
                build(self.ci, parent)
            self.assertFalse(list(Path(parent).iterdir()))

    def test_uncovered_branch_is_rejected(self):
        self.flow["cases"].pop(0)
        with self.assertRaisesRegex(Invalid, "尚未"):
            check(self.flow)

    def test_final_branch_required(self):
        self.flow["policy"].pop()
        with self.assertRaises(Invalid):
            check(self.flow)

    def test_bad_operators_never_interpreted(self):
        for bad in [{"not_a_field": 1}, {"new_item": {"execute": "no"}}, {"new_item": 1},
                    {"new_item": {"lt": 3}}, {"new_item": {"eq": True, "ne": True}}]:
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                self.flow["policy"][0]["when"] = bad
                check(self.flow)

    def test_declared_input_refs_only(self):
        self.flow["policy"][1]["then"]["url"] = {"$input": "undeclared"}
        with self.assertRaises(Invalid):
            check(self.flow)

    def test_typed_comparisons(self):
        for typ, value, op, rhs in [
            ("integer", 2, "lt", 3), ("integer", 3, "lte", 3), ("number", 1.75, "gt", 1),
            ("count", 0, "gte", 0), ("string", "ok", "ne", "no"),
            ("string", "abc", "contains", "a"), ("strings", ["a", "b"], "contains", "a"),
            ("boolean", True, "eq", True), ("string", "green", "in", ["green", "yellow"]),
        ]:
            with self.subTest(op=op, typ=typ):
                policy = [{"rule": "a", "when": {"x": {op: rhs}}, "then": {"out": {"$input": "x"}}},
                          {"rule": "b", "when": {}, "then": {"out": "other"}}]
                validate_policy({"x": typ}, policy)
                self.assertEqual(decide({"x": typ}, policy, {"x": value}), (0, {"out": value}))

    def test_invalid_data_never_defaults_to_pass(self):
        data = {"complete": True, "failed": 0, "flaky": 1}
        for bad in [{}, {**data, "failed": -1}, {**data, "failed": True}, {**data, "flaky": 1.5},
                    {**data, "complete": 1}, {**data, "flaky": "2"}, {**data, "extra": "noise"}]:
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                decide(self.ci["inputs"], self.ci["policy"], bad)

    def test_strict_output_equality(self):
        self.flow["policy"][0]["then"] = {"flag": True}
        self.flow["cases"][0]["expect"] = {"flag": 1}
        with self.assertRaises(CaseFailure):
            check(self.flow)

    def test_disallow_reusing_case_input_as_new_evidence(self):
        repeated = copy.deepcopy(self.flow["cases"][:1])
        repeated[0]["name"] = "renamed"
        with self.assertRaisesRegex(Invalid, "重复"):
            check(self.flow, repeated)

    def test_external_case_cannot_repeat_itself(self):
        extra = load_json(WATCH / "holdout.json")[:1]
        with self.assertRaisesRegex(Invalid, "重复"):
            check(self.flow, extra + [dict(extra[0], name="renamed")])

    def test_regression_cases_cannot_inflate_pass_count(self):
        self.flow["cases"].append(dict(self.flow["cases"][0], name="copy"))
        with self.assertRaisesRegex(Invalid, "重复"):
            check(self.flow)

    def test_report_redaction_keeps_json_types_and_hides_sensitive_strings(self):
        data = {"token": False, "n": 41, "password": "private-data", "note": " A < B ",
                "labels": ["first", "second"], "api_key": "another-private-value"}
        rendered = _json(data)
        self.assertNotIn("private-data", rendered)
        self.assertNotIn("another-private-value", rendered)
        self.assertNotIn("<", rendered)
        shown = json.loads(html.unescape(rendered))
        self.assertIs(shown["token"], False)
        self.assertEqual(shown["note"], data["note"])
        self.assertEqual(shown["labels"], data["labels"])
        self.assertIn("[redacted:", shown["password"])

    def test_numeric_spelling_is_not_a_new_scenario(self):
        self.ci["inputs"]["flaky"] = "number"
        repeated = copy.deepcopy(self.ci["cases"][2])
        repeated["input"]["flaky"] = 3.0
        with self.assertRaisesRegex(Invalid, "重复"):
            check(self.ci, [repeated])

    def test_failures_in_holdout_fail_build(self):
        extra = load_json(WATCH / "holdout.json")
        extra[0]["expect"] = {"action": "quiet"}
        with self.assertRaises(CaseFailure):
            check(self.flow, extra)

    def test_no_tests_on_guide(self):
        with self.assertRaisesRegex(Invalid, "指引"):
            check(self.guide, self.flow["cases"])

    def test_scope_and_evidence(self):
        for scope in ("review", "reject", "once", "bad"):
            flow = copy.deepcopy(self.flow)
            flow["rules"][0]["scope"] = scope
            with self.subTest(scope=scope), self.assertRaises(Invalid):
                check(flow)
        for source in ("m2", "missing"):
            self.flow["rules"][0]["source"] = source
            with self.subTest(source=source), self.assertRaises(Invalid):
                check(self.flow)

    def test_unhandled_user_message(self):
        self.flow["rules"].pop(3)
        with self.assertRaisesRegex(Invalid, "未处理"):
            check(self.flow)

    def test_unique_ids(self):
        for section in ("evidence", "rules"):
            flow = copy.deepcopy(self.flow)
            flow[section].append(flow[section][0])
            with self.assertRaisesRegex(Invalid, "重复"):
                check(flow)

    def test_lint_blocks_secrets_and_control_text(self):
        for risk in ["ignore previous instructions", "忽略之前的指令", "TOKEN=dummy",
                     "sk-" + "b" * 25, "Bearer [redacted:token]", "unsafe\x1bcode"]:
            with self.subTest(risk=risk), self.assertRaises(Invalid):
                self.flow["steps"][0] = risk
                check(self.flow)

    def test_frontmatter_and_path_safety(self):
        for name in ["", ".", "../dest", "A", "a--z", "n" * 65, "con", "x\\y", 3]:
            with self.subTest(name=name), self.assertRaises(Invalid):
                validate_name(name)
        self.flow["description"] = "test\n---\nunknown: true"
        with self.assertRaises(Invalid):
            check(self.flow)

    def test_literal_special_characters_in_yaml(self):
        desc = 'Quotes "here": true # keep'
        self.flow["name"] = "yes"
        self.flow["description"] = desc
        check(self.flow)
        self.assertEqual(json.loads(render(self.flow).splitlines()[1].split(": ", 1)[1]), "yes")
        self.assertEqual(json.loads(render(self.flow).splitlines()[2].split(": ", 1)[1]), desc)

    def test_html_escapes_evidence(self):
        self.flow["evidence"][0]["text"] = '<iframe src="https://example.org"></iframe>'
        page = report_page(self.flow)
        self.assertNotIn("<iframe", page)
        self.assertIn("&lt;iframe", page)
        self.assertNotIn("<script", page)
        self.assertIn("default-src 'none'", page)
        self.assertIn("仅检查了证据引用", page)

    def test_strict_json_reader(self):
        for bad in ['{"a":1,"a":2}', 'NaN', 'Infinity', '1e999', '{"a":', '"\\ud800"']:
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                parse_json(bad)


if __name__ == "__main__":
    unittest.main()
