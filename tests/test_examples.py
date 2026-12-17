"""Acceptance checks for the offline examples and their published holdouts."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "chat2flow" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from chat2flow.export import build, render
from chat2flow.ingest import evidence_from
from chat2flow.runner import Invalid, load_json
from chat2flow.workflow import CaseFailure, check

EXAMPLES = ROOT / "examples"


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "c2f.py"), *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


class ExamplesTest(unittest.TestCase):
    def test_sources_and_structure(self):
        for name in ("build-review", "repo-watch", "release-notes",
                     "paper-lab-report", "change-review"):
            with self.subTest(name=name):
                folder = EXAMPLES / name
                source = folder / ("conversation.jsonl" if name == "repo-watch" else "conversation.md")
                flow = load_json(folder / "flow.json")
                self.assertEqual(flow["evidence"], evidence_from(source))
                check(flow)
                self.assertEqual(cli("check", folder / "flow.json", "--source", source).returncode, 0)

    def test_new_holdouts_detect_mutations_in_check_and_build(self):
        for name, old_count in (("build-review", 3), ("repo-watch", 4)):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                folder = EXAMPLES / name
                flow = load_json(folder / "flow.json")
                extra = load_json(folder / "holdout.json")
                source = folder / ("conversation.jsonl" if name == "repo-watch" else "conversation.md")
                self.assertEqual(len(extra), old_count + 3)
                check(flow, extra)
                self.assertEqual(cli("check", folder / "flow.json", "--source", source,
                                     "--cases", folder / "holdout.json").returncode, 0)
                mutant = copy.deepcopy(flow)
                if name == "build-review":
                    mutant["policy"][1]["when"]["failed"] = {"eq": 1}
                else:
                    mutant["policy"][1], mutant["policy"][2] = mutant["policy"][2], mutant["policy"][1]
                check(mutant, extra[:old_count])
                with self.assertRaises(CaseFailure):
                    check(mutant, extra)
                mutated = Path(tmp) / "mutant.json"
                mutated.write_text(json.dumps(mutant, ensure_ascii=False), encoding="utf-8")
                for command in ("check", "build"):
                    args = [command, mutated, "--source", source, "--cases", folder / "holdout.json"]
                    if command == "build":
                        args.extend(["-o", Path(tmp) / "export"])
                    result = cli(*args)
                    self.assertEqual(result.returncode, 1, result.stderr)
                self.assertFalse((Path(tmp) / "export").exists())

    def test_guide_manual_boundary(self):
        folder = EXAMPLES / "paper-lab-report"
        flow = load_json(folder / "flow.json")
        self.assertFalse(flow["policy"])
        self.assertFalse(flow["cases"])
        with self.assertRaisesRegex(Invalid, "指引"):
            check(flow, [{"name": "manual", "input": {}, "expect": {}}])
        manual = (folder / "manual-check.md").read_text(encoding="utf-8")
        for marker in ("第 2 节", "240 mA", "待补", "人工验收"):
            self.assertIn(marker, manual)

    def test_exports_repeat_and_exclude_one_time_names(self):
        for name, marker in (("paper-lab-report", "PaperLampDemo"), ("change-review", "MapleWidget")):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                folder = EXAMPLES / name
                flow = load_json(folder / "flow.json")
                extra = load_json(folder / "holdout.json") if flow["policy"] else None
                first, _ = build(flow, Path(tmp) / "first", extra)
                second, _ = build(flow, Path(tmp) / "second", extra)
                def contents(path):
                    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}
                self.assertEqual(contents(first), contents(second))
                self.assertNotIn(marker, render(flow))
                for value in contents(first).values():
                    self.assertNotIn(marker.encode(), value)
                    self.assertNotIn(tmp.encode(), value)
                self.assertNotIn("scope", render(flow))

    def test_change_review_boundaries_and_source_mismatch(self):
        folder = EXAMPLES / "change-review"
        flow = load_json(folder / "flow.json")
        from chat2flow.runner import decide
        data = dict(complete=True, security_risk=False, breaking=False, changed_lines=199, title="示例")
        for changes, expected in (({}, "normal"), ({"changed_lines": 200}, "review"),
                                  ({"breaking": True}, "review"),
                                  ({"breaking": True, "security_risk": True}, "block"),
                                  ({"complete": False, "security_risk": True}, "unknown")):
            self.assertEqual(decide(flow["inputs"], flow["policy"], dict(data, **changes))[1],
                             {"advice": expected, "title": "示例"})
        result = cli("check", folder / "flow.json", "--source", EXAMPLES / "paper-lab-report" / "conversation.md")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
