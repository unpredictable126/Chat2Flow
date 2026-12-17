"""End-to-end checks in a fresh process and a separate working directory."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WATCH = ROOT / "examples" / "repo-watch"
GUIDE = ROOT / "examples" / "release-notes"
BUILD = ROOT / "examples" / "build-review"


class CommandTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="c2f test ")
        self.addCleanup(workspace.cleanup)
        self.cwd = Path(workspace.name)

    def call(self, *args, program=None, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", program or ROOT / "c2f.py", *args],
            text=True, encoding="utf-8", capture_output=True, cwd=self.cwd, timeout=15,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_demo_then_standalone_replay(self):
        dest = self.cwd / "本地演示"
        self.call("demo", "-o", dest)
        self.assertTrue((dest / "review.html").is_file())
        self.assertIn("待确认", self.call("review", dest / "draft.json").stdout)
        self.call("check", dest / "draft.json", expected=2)
        self.call("demo", "-o", dest, expected=2)
        self.assertIn("preview", self.call("run", dest / "flow.json", dest / "input.json").stdout)
        moved = self.cwd / "独立副本" / "repo-watch"
        shutil.copytree(dest / "repo-watch", moved)
        result = self.call(dest / "input.json", program=moved / "scripts" / "run.py")
        self.assertEqual(json.loads(result.stdout), {"action": "preview", "url": "https://example.org/repo/pull/42"})
        for path in moved.rglob("*"):
            if path.is_file():
                body = path.read_text(encoding="utf-8")
                for token in ["FictionalOrbitDemo", "248 号", "按历史失败次数提醒", "examples/repo-watch"]:
                    self.assertNotIn(token, body)

    def test_raw_draft_cannot_build_or_clobber(self):
        source = GUIDE / "conversation.md"
        self.call("draft", source, "--name", "release-notes", "-o", "draft.json")
        draft = self.cwd / "draft.json"
        original = draft.read_bytes()
        self.call("draft", source, "--name", "other-name", "-o", draft, expected=2)
        self.assertEqual(draft.read_bytes(), original)
        self.call("build", draft, "-o", "failed", expected=2)
        self.assertFalse((self.cwd / "failed").exists())

    def test_demo_examples_keep_the_source_and_reproduce_their_own_report(self):
        for name in ("build-review", "change-review"):
            out = self.cwd / name
            self.call("demo", "--example", name, "-o", out)
            self.assertTrue((out / "editor.html").is_file())
            self.call("check", out / "flow.json", "--source", out / "conversation.md",
                      "--cases", out / "holdout.json")
            result = self.call("run", out / "flow.json", out / "input.json")
            standalone = self.call(out / "input.json", program=out / name / "scripts/run.py")
            self.assertEqual(json.loads(result.stdout), json.loads(standalone.stdout))

    def test_export_guide_and_reject_overwrite(self):
        args = ["build", GUIDE / "flow.json", "-o", "out"]
        self.call(*args)
        skill = self.cwd / "out" / "release-notes"
        self.assertEqual([f.name for f in skill.iterdir()], ["SKILL.md"])
        self.assertNotIn("内部演示", (skill / "SKILL.md").read_text(encoding="utf-8"))
        self.call(*args, expected=2)
        self.call("run", GUIDE / "flow.json", WATCH / "new-input.json", expected=2)

    def test_decision_can_be_traced_back_to_correction(self):
        out = self.call("run", BUILD / "flow.json", BUILD / "new-input.json", "--explain")
        detail = json.loads(out.stdout)
        self.assertEqual(detail["result"], {"verdict": "review"})
        self.assertEqual((detail["branch"], detail["rule"], detail["source_line"]), (3, "r5", 5))
        self.assertNotIn("RedCedar", out.stdout)

    def test_empty_holdout_is_not_silently_ignored(self):
        for content in ["null", "[]", "{}"]:
            (self.cwd / "extra.json").write_text(content, encoding="utf-8")
            self.call("check", BUILD / "flow.json", "--cases", "extra.json", expected=2)

    def test_tampered_source_is_rejected(self):
        changed = self.cwd / "changed.md"
        changed.write_text("用户：随便捏造的要求", encoding="utf-8")
        self.call("build", BUILD / "flow.json", "--source", changed, "-o", "out", expected=2)
        self.assertFalse((self.cwd / "out").exists())
        self.call("check", BUILD / "flow.json", "--source", BUILD / "conversation.md", "--html", "report.html")
        self.assertIn("与源文件核对一致", (self.cwd / "report.html").read_text(encoding="utf-8"))

    def test_invalid_and_failed_outcomes_are_distinct(self):
        flow = json.loads((BUILD / "flow.json").read_text(encoding="utf-8"))
        flow["policy"][2]["when"]["flaky"] = {"gt": 3}
        (self.cwd / "change.json").write_text(json.dumps(flow), encoding="utf-8")
        self.call("build", "change.json", "-o", "failed", expected=1)
        self.assertFalse((self.cwd / "failed").exists())
        self.call("check", "absent.json", expected=2)

    def test_skill_works_outside_checkout(self):
        skill = self.cwd / "copied" / "chat2flow"
        shutil.copytree(ROOT / "skills" / "chat2flow", skill)
        tool = skill / "scripts" / "c2f.py"
        self.call("build", BUILD / "flow.json", "--cases", BUILD / "holdout.json",
                  "-o", "results", program=tool)
        script = self.cwd / "results" / "build-review" / "scripts" / "run.py"
        self.assertEqual(json.loads(self.call(BUILD / "new-input.json", program=script).stdout),
                         {"verdict": "review"})
        bad = self.cwd / "bad.json"
        bad.write_text('{"complete":true, "flaky":0, "failed":-1}', encoding="utf-8")
        self.call(bad, program=script, expected=2)
        self.assertNotIn("demo", self.call("--help", program=tool).stdout)

    def test_isolated_python_can_import_skill_local_modules(self):
        skill = self.cwd / "isolated skill" / "chat2flow"
        shutil.copytree(ROOT / "skills" / "chat2flow", skill)
        result = subprocess.run([sys.executable, "-I", skill / "scripts" / "c2f.py", "--version"],
                                text=True, encoding="utf-8", capture_output=True, cwd=self.cwd, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Chat2Flow", result.stdout)

    def test_cli_rejects_malformed_files_without_stack_trace(self):
        for raw in ["null", "true", "{}", "[]", "not json", '{"format":1}', '{"name":"path"}']:
            with self.subTest(raw=raw):
                bad = self.cwd / "bad.json"
                bad.write_text(raw, encoding="utf-8")
                self.call("check", bad, expected=2)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_windows_entry_points(self):
        env = os.environ.copy()
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        def launch(*args):
            result = subprocess.run(args, cwd=self.cwd, capture_output=True, encoding="utf-8",
                                    timeout=20, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        launch(ROOT / "c2f.cmd", "build", BUILD / "flow.json", "-o", "results with spaces")
        cmd = self.cwd / "results with spaces" / "build-review" / "scripts" / "run.cmd"
        self.assertEqual(json.loads(launch(cmd, BUILD / "new-input.json")), {"verdict": "review"})


if __name__ == "__main__":
    unittest.main()
