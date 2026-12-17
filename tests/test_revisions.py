"""User-facing regression guarantees across versioned, local drafts."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/chat2flow/scripts"))

from chat2flow.baseline import carry_baseline, fingerprint, freeze, load_baseline
from chat2flow.export import build, review
from chat2flow.ingest import draft
from chat2flow.report import report_page
from chat2flow.revisions import apply_patch, comparison, request_edit
from chat2flow.runner import Invalid, load_json
from chat2flow.storage import as_json, prepare, write_new
from chat2flow.workflow import CaseFailure, check

BUILD = ROOT / "examples/build-review"
WATCH = ROOT / "examples/repo-watch"
GUIDE = ROOT / "examples/release-notes"


class RevisionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="c2f revisions ")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.flow = load_json(BUILD / "flow.json")
        self.extra = load_json(BUILD / "holdout.json")
        self.source = BUILD / "conversation.md"

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "c2f.py"), *map(str, args)],
                              cwd=self.tmp, text=True, encoding="utf-8", capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout + proc.stderr

    def test_private_workspace_protects_raw_transcript_before_import(self):
        self.cli("init", "ci")
        folder = self.tmp / ".chat2flow/ci"
        self.assertEqual((folder.parent / ".gitignore").read_text().strip(), "*")
        shutil.copyfile(self.source, folder / "selected.md")
        self.cli("draft", folder / "selected.md", "--name", "ci")
        self.cli("review", folder / "flow.json", "--html", folder / "cards.html")
        self.assertTrue((folder / "cards.html").is_file())
        self.assertFalse((self.tmp / ".gitignore").exists())
        self.cli("draft", self.source, "--name", "ci", code=2)

    @unittest.skipUnless(shutil.which("git"), "requires git")
    def test_unrelated_repository_cannot_accidentally_stage_private_drafts(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.tmp, text=True)
        git("init", "--quiet")
        self.cli("draft", self.source, "--name", "build-review")
        folder = self.tmp / ".chat2flow/build-review"
        shutil.copyfile(self.source, folder / "selected.md")
        self.cli("review", folder / "flow.json", "--html", folder / "review.html")
        self.assertEqual(git("add", "--dry-run", "."), "")
        self.assertIn(".chat2flow", git("check-ignore", ".chat2flow/build-review/selected.md"))

    def test_existing_ignore_not_overwritten(self):
        root = self.tmp / ".chat2flow"
        root.mkdir()
        ignore = root / ".gitignore"
        ignore.write_text("*\n!draft.json\n", encoding="utf-8")
        with self.assertRaises(Invalid):
            write_new(root / "draft.json", "sensitive")
        self.assertEqual(ignore.read_text(encoding="utf-8"), "*\n!draft.json\n")
        self.assertFalse((root / "draft.json").exists())

    def test_refuse_link_in_private_workspace(self):
        link = self.tmp / ".chat2flow"
        real = self.tmp / "real"
        real.mkdir()
        if os.name == "nt":
            # Junctions can be created without the Windows symlink privilege.
            import _winapi
            _winapi.CreateJunction(str(real), str(link))
        else:
            link.symlink_to(real, target_is_directory=True)
        with self.assertRaises(Invalid):
            prepare(link / "ci")
        self.assertEqual(list(real.iterdir()), [])

    def test_overlapping_case_names_are_still_independently_pinned(self):
        self.extra[0]["name"] = self.flow["cases"][0]["name"]
        path, frozen = freeze(self.flow, self.extra, self.tmp)
        self.assertEqual(len(frozen["cases"]), 10)
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            freeze(self.flow, None, self.tmp)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(load_baseline(self.tmp, "build-review"), frozen)
        self.assertIn("固定预期", report_page(self.flow, baseline=frozen))

    def test_mutating_both_policy_and_expectations_still_fails(self):
        _, baseline = freeze(self.flow, self.extra, self.tmp)
        self.flow["policy"][2]["when"]["flaky"] = {"gt": 3}
        self.flow["cases"][2]["input"]["flaky"] = 4
        check(self.flow, self.extra)
        with self.assertRaisesRegex(CaseFailure, "边界三"):
            build(self.flow, self.tmp / "export", baseline=baseline)
        self.assertFalse((self.tmp / "export").exists())

    def test_cli_automatically_replays_sibling_for_check_run_and_build(self):
        path = self.tmp / "flow.json"
        write_new(path, as_json(self.flow))
        self.cli("freeze", path, "--source", self.source, "--cases", BUILD / "holdout.json")
        self.cli("freeze", path, code=2)
        revised = copy.deepcopy(self.flow)
        revised["policy"][1]["when"]["failed"] = {"eq": 1}
        write_new(self.tmp / "regression.json", as_json(revised))
        for args in (["check", "regression.json"], ["run", "regression.json", BUILD / "new-input.json"],
                     ["build", "regression.json", "-o", "dist"]):
            self.assertIn("固定验收", self.cli(*args, code=1))
        self.assertFalse((self.tmp / "dist").exists())
        self.assertIn("10 个固定预期", self.cli("check", path))

    def test_baseline_tampering_mismatched_inputs_and_replacement(self):
        path, baseline = freeze(self.flow, self.extra, self.tmp)
        changed = dict(self.flow, inputs={**self.flow["inputs"], "flaky":"integer"})
        with self.assertRaisesRegex(Invalid, "不一致"):
            check(changed, baseline=baseline)
        other_path, other = freeze(self.flow, None, self.tmp / "other")
        with self.assertRaisesRegex(Invalid, "冲突"):
            load_baseline(self.tmp, self.flow["name"], other_path)
        with self.assertRaisesRegex(Invalid, "不同"):
            carry_baseline(self.tmp, other)
        path.write_text(as_json(dict(baseline, cases=[])), encoding="utf-8")
        with self.assertRaisesRegex(Invalid, "已变化"):
            load_baseline(self.tmp, self.flow["name"])

    def test_revision_scope_keeps_other_rules_and_carries_pin(self):
        original = self.tmp / "flow.json"
        shutil.copyfile(BUILD / "flow.json", original)
        self.cli("freeze", original)
        dst = self.tmp / "later" / "v2.json"
        self.cli("revise", original, "把第六条改成已否决", "-o", dst)
        self.assertEqual(load_json(dst)["rules"][5]["scope"], "reject")
        self.assertEqual(load_json(original), self.flow)
        self.assertEqual(load_baseline(dst.parent, "build-review"),
                         load_baseline(self.tmp, "build-review"))
        self.cli("revise", original, "r6 改为复用", "-o", dst, code=2)
        self.assertEqual(load_json(dst)["rules"][5]["scope"], "reject")

    def test_scope_grammar_is_explicit(self):
        for request in ("把 r6 改成仅本次", "第6条规则设为仅限本次", "set r6 to once", "第六条改为只用一次"):
            updated, _ = request_edit(self.flow, request)
            self.assertEqual(updated["rules"][5]["scope"], "once")
        for request in ("第0条改成复用", "r404 改为复用", "第九条改为复用"):
            with self.assertRaises(Invalid):
                request_edit(self.flow, request)

    def test_unrecognized_change_is_pending_with_separate_provenance(self):
        revised, _ = request_edit(self.flow, "把第三条改成持续失败超过一天，再提醒一次。")
        self.assertEqual(revised["policy"], self.flow["policy"])
        self.assertEqual(revised["evidence"], self.flow["evidence"])
        self.assertEqual(revised["rules"][-1]["scope"], "review")
        self.assertIn("尚未落实", comparison(self.flow, revised)["note"])
        self.assertIn("修改记录", review(revised))
        with self.assertRaisesRegex(Invalid, "请先确认"):
            check(revised)
        revised["rules"][-1]["scope"] = "once"
        path = self.tmp / "changed.json"
        write_new(path, as_json(revised))
        self.cli("check", path, "--source", self.source)
        self.assertIn("本地修改记录", report_page(revised, verified=True))

    def test_threshold_diff_survives_pending_state(self):
        old = self.tmp / "before.json"
        new = self.tmp / "after.json"
        write_new(old, as_json(self.flow))
        self.cli("revise", old, "把 flaky 的阈值改为至少 4", "-o", new, code=2)
        revised = load_json(new)
        self.assertEqual(revised["cases"], self.flow["cases"])
        self.assertEqual(revised["policy"][2]["when"], {"flaky":{"gte":4}})
        report = json.loads(self.cli("diff", old, new, "--json", "--cases", BUILD / "holdout.json"))
        self.assertEqual(report["compared"], 10)
        self.assertEqual([(r["before"], r["after"]) for r in report["outcomes"]],
                         [({"verdict":"review"}, {"verdict":"pass"})])
        self.assertEqual(report["outcomes"][0]["input"]["flaky"], 3)
        self.assertEqual(load_json(old), self.flow)
        self.cli("build", new, "-o", "blocked", code=2)
        self.assertFalse((self.tmp / "blocked").exists())

    def test_explicit_ambiguous_threshold_is_not_guessed(self):
        self.flow["policy"][1]["when"]["flaky"] = {"gte": 1}
        revised, _ = request_edit(self.flow, "把 flaky 改成超过 3")
        self.assertEqual(revised["policy"], self.flow["policy"])
        self.assertEqual(revised["rules"][-1]["scope"], "review")

    def test_english_threshold_edits_are_proposals_with_unmodified_tests(self):
        revised, _ = request_edit(self.flow, "Set flaky to at least 4")
        self.assertEqual(revised["policy"][2]["when"], {"flaky":{"gte":4}})
        self.assertEqual(revised["cases"], self.flow["cases"])
        with self.assertRaisesRegex(Invalid, "请先确认"):
            check(revised)

    def test_threshold_with_preview_qualifiers_but_no_silent_partial_edits(self):
        request = "把 flaky 的阈值改为至少 4，先让我看看会有哪些行为变化，别覆盖旧版。"
        proposed, _ = request_edit(self.flow, request)
        self.assertEqual(proposed["amendments"][0]["text"], request)
        self.assertEqual(len(comparison(self.flow, proposed)["outcomes"]), 1)
        ambiguous, _ = request_edit(self.flow, "把 flaky 的阈值改为至少 4，失败也放行。")
        self.assertEqual(ambiguous["policy"], self.flow["policy"])
        self.assertIn("尚未落实", comparison(self.flow, ambiguous)["note"])

    def test_pin_only_selected_cases_even_if_a_user_approves_one_built_in_boundary(self):
        write_new(self.tmp / "flow.json", as_json(self.flow))
        write_new(self.tmp / "chosen.json", as_json(self.flow["cases"][2:3]))
        self.cli("freeze", "flow.json", "--only-external", code=2)
        out = self.cli("freeze", "flow.json", "--cases", "chosen.json", "--only-external")
        self.assertIn("内置 0 个、外部 1 个", out)
        frozen = load_baseline(self.tmp, self.flow["name"])
        self.assertEqual(len(frozen["cases"]), 1)
        self.assertEqual(frozen["cases"][0]["expect"], {"verdict":"review"})
        self.assertIn("已重跑 1 个固定预期", self.cli("check", "flow.json"))

    def test_same_url_count_does_not_masquerade_as_new_logic_coverage(self):
        flow = load_json(WATCH / "flow.json")
        fresh = copy.deepcopy(flow["cases"])
        for case in fresh:
            case["input"]["url"] = "https://example.org/fresh"
            if "url" in case["expect"]:
                case["expect"]["url"] = case["input"]["url"]
        self.assertIn("新增 0 组判断字段取值", check(flow, fresh))

    def test_prevent_excluded_copy_in_other_export_fields(self):
        for scope in ("once", "reject"):
            excluded = next(r["text"] for r in self.flow["rules"] if r["scope"] == scope)
            for field in ("steps", "dependencies", "acceptance"):
                changed = copy.deepcopy(self.flow)
                changed[field].append("记住 " + excluded)
                with self.subTest(scope=scope, field=field), self.assertRaisesRegex(Invalid, "已排除"):
                    check(changed)
        guide = load_json(GUIDE / "flow.json")
        guide["description"] += guide["rules"][2]["text"]
        with self.assertRaises(Invalid):
            build(guide, self.tmp)

    def test_guide_and_partially_reviewed_draft(self):
        guide = load_json(GUIDE / "flow.json")
        with self.assertRaisesRegex(Invalid, "指引"):
            freeze(guide, None, self.tmp)
        first = draft(GUIDE / "conversation.md", guide["name"])
        self.assertIn("人工", comparison(first, guide)["note"])

    def test_browser_patch_checks_base_and_protects_evidence(self):
        patch = {"format":"chat2flow/edit/1", "base":fingerprint(self.flow), "changes":{"steps":["新步骤"]}}
        revised = apply_patch(self.flow, patch)
        self.assertEqual(revised["steps"], ["新步骤"])
        with self.assertRaisesRegex(Invalid, "原工作流"):
            apply_patch(revised, patch)
        for change in ({"rules":self.flow["rules"][1:]}, {"evidence":[]}, {"name":"elsewhere"}):
            with self.assertRaises(Invalid):
                apply_patch(self.flow, {**patch, "changes":change})
        write_new(self.tmp / "edit.json", as_json(patch))
        self.cli("revise", BUILD / "flow.json", "--patch", "edit.json", "-o", "result.json")
        self.assertEqual(load_json(self.tmp / "result.json"), revised)


if __name__ == "__main__":
    unittest.main()
