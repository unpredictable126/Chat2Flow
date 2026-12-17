# Chat2Flow

[简体中文](README.md) · **English** · [Examples](#examples) · [Writing a workflow](#write-a-decision-workflow)

**Correct AI once. Turn that correction into a test you can run again.**

When a task goes well, ask your coding agent to turn the conversation into a reusable workflow. Trace each rule to the message that prompted it, mark one-off exceptions, and test changes before exporting a standalone Skill.

**v0.2.0 · Python 3.10+ · Standard library only · Apache-2.0**

![A user clarifies that exactly three flaky tests require review. A proposed threshold change fails one saved case. The original workflow is restored and exported.](docs/assets/chat2flow-demo.gif)

## Try it in 30 seconds

Run from the root of a downloaded or cloned checkout. No model credentials are required.

| Environment | Command |
|---|---|
| Windows PowerShell | `.\c2f.cmd demo --example build-review --edit` |
| macOS or Linux | `python3 c2f.py demo --example build-review --edit` |

The Windows launcher looks for the Python bundled with Codex, then `py -3`, then `python`. You can also invoke `python c2f.py` with a Python 3.10+ installation.

1. Expand the source message (**原话**) for `r5`. The user corrected an off-by-one error. Exactly three flaky tests should trigger review.
2. Review the ten expected results and click **固定验收** to pin them. Type `Set flaky to at least 4` and click **应用**.
3. In **版本对比**, see the one input whose outcome changed from `review` to `pass`. You can save a draft. Export stays blocked while decisions are pending or pinned cases fail.
4. Click **还原** to restore the starting version. Select **边界三**, try **试运行**, then save a new version (**保存新版本**) or export the Skill (**导出 Skill**). Keep the terminal open during the session. Press `Ctrl+C` to stop.

The demo uses a synthetic transcript and a pre-authored workflow. It creates a new `chat2flow-demo-*` directory with the source, `draft.json`, `flow.json`, `holdout.json`, offline review cards in `editor.html`, a read-only `review.html` report and a sample Skill. Revisions and exports from the interactive demo go under its own `.chat2flow/`. Omit `--edit` to generate files only. The default `demo` example previews repository alerts without contacting GitHub.

The interface, CLI messages, sample transcripts and fixed headings in exported instructions currently use Simplified Chinese. You can supply English transcripts, rules, change requests, steps and tests.

## Capture your own workflow

### With a coding agent

Open a session that can read the task you just completed and [the Chat2Flow Skill](skills/chat2flow/SKILL.md). Adjust the path in this prompt as needed.

> Read `skills/chat2flow/SKILL.md` in Chat2Flow. Turn the task we just completed into a reusable workflow. Keep my corrections and exclude one-off exceptions. Show me editable review cards with open decisions. Test a fresh input and wait for my confirmation before exporting a local Skill. Do not install it or perform external actions.

If your host already loads the complete `skills/chat2flow/` directory, you can invoke `$chat2flow` directly. Supply a selected transcript if the agent lacks important turns.

The host agent interprets the conversation and writes the steps, rules and tests. The local CLI imports evidence, checks the workflow, compares outcomes and exports files. It makes no model calls. Running `draft` alone leaves the imported requests pending review.

### From a selected file

Choose a UTF-8 file up to 32 MiB. Supported inputs include Codex JSONL, simple `role`/`content` JSONL, an object with a `messages` array, and text with `User:` and `Assistant:` prefixes. The importer also accepts selected Claude Code-style JSONL records and Gemini CLI-style message objects. These two formats were tested with synthetic fixtures only. See [supported shapes and limitations](docs/imports.md) and [parser tests](tests/test_ingest.py).

```sh
python3 c2f.py draft conversation.jsonl --name my-flow
python3 c2f.py edit .chat2flow/my-flow/flow.json --source conversation.jsonl --open
```

On Windows, replace `python3 c2f.py` with `.\c2f.cmd`. A single message may contain several requirements. Split those rules and choose a scope for each.

| Scope | Effect |
|---|---|
| `keep` | Include a reusable instruction. Every automated branch must cite a kept rule. |
| `once` | Leave the exception in the local record for this run only. |
| `reject` | Keep a record of an approach the user ruled out. |
| `review` | Block export until the decision is resolved. |

The interactive editor accepts requests such as `set r3 to once` or `Set flaky to at least 4`. A threshold proposal requires an unambiguous numeric comparison and an integer value. Changes to conditions require review. Free-form requests become pending amendments for the host agent or author to resolve. Original transcript evidence and existing test expectations stay separate.

### Pick a review mode

| Command | What it does |
|---|---|
| `edit FLOW --open` | Run a temporary editor on `127.0.0.1`. Try JSON inputs, inspect rule priority, compare behavior, pin accepted cases, save versions and export. Omit `--open` to print the address without launching a browser. |
| `review FLOW --html editor.html` | Create a self-contained local review file. Read evidence, edit or split rules and replay original results. Download changes and apply them with `revise FLOW --patch my-flow.edit.json -o v2.json`. |
| `check FLOW --html report.html` | After validation, write a script-free report of expected and actual outcomes, matching branches and source excerpts. |

## Pin expectations and test a revision

Run these commands in a fresh output directory to reproduce a regression.

```sh
python3 c2f.py demo --example build-review -o .chat2flow/trial
d=.chat2flow/trial
python3 c2f.py freeze "$d/flow.json" --source "$d/conversation.md" --cases "$d/holdout.json"
python3 c2f.py revise "$d/flow.json" "Set flaky to at least 4" -o "$d/v2.json"
python3 c2f.py diff "$d/flow.json" "$d/v2.json"
```

Here `revise` saves the draft and intentionally returns `2` for unresolved rules. Run `diff` to see the one changed outcome. `freeze` writes the internal and extra expectations to a separate `build-review.baseline.json` file. Check, run and build automatically replay that file for workflows with the same name in the same directory. Use `--baseline FILE` to select it from elsewhere. If requirements genuinely change, keep the original version and review a new baseline in a separate directory.

If the user approved only a subset, save it as a JSON array and use `freeze FLOW --cases approved.json --only-external`. Selected cases may overlap built-in tests. Other self-tests stay out of that baseline.

The original version still meets its requirements. Run the following commands in the same shell.

```sh
python3 c2f.py check "$d/flow.json" --source "$d/conversation.md" --html "$d/verified.html"
python3 c2f.py run "$d/flow.json" "$d/input.json" --explain
python3 c2f.py build "$d/flow.json" --source "$d/conversation.md" -o dist
python3 dist/build-review/scripts/run.py "$d/input.json"
```

The last command prints `{"verdict":"review"}`. The `--explain` option shows the winning branch, its source and other matching rules. Export writes to `<output directory>/<skill name>` and refuses to replace an existing Skill.

## Write a decision workflow

Here is a complete workflow you can save as `triage.json` and check with `python3 c2f.py check triage.json`. For a real task, retain the evidence imported by `draft` and use the corresponding message IDs.

```json
{
  "format": "chat2flow/1",
  "name": "triage",
  "description": "Flag a build for review based on its flaky test count.",
  "inputs": {"flaky": "count", "build": "string"},
  "dependencies": [],
  "steps": ["Read the test summary.", "Return the decision and build ID."],
  "acceptance": ["Exactly three flaky tests must trigger review."],
  "evidence": [
    {"id":"m1","line":1,"role":"user","text":"Review builds with more than three flaky tests."},
    {"id":"m2","line":2,"role":"user","text":"Exactly three counts too. Include the build ID."}
  ],
  "rules": [
    {"id":"r1","source":"m1","scope":"reject","text":"Exclude builds with exactly three flaky tests."},
    {"id":"r2","source":"m2","scope":"keep","text":"Flag three or more and return the build ID."}
  ],
  "policy": [
    {"rule":"r2","when":{"flaky":{"gte":3}},"then":{"review":true,"id":{"$input":"build"}}},
    {"rule":"r2","when":{},"then":{"review":false,"id":{"$input":"build"}}}
  ],
  "cases": [
    {"name":"At threshold","input":{"flaky":3,"build":"A"},"expect":{"review":true,"id":"A"}},
    {"name":"Below threshold","input":{"flaky":2,"build":"B"},"expect":{"review":false,"id":"B"}}
  ]
}
```

- **Identity.** Use 1–64 lowercase ASCII letters, digits, and single hyphens between words for `name`. Avoid Windows device names. Write a single-line `description` of up to 1,024 characters without angle brackets.
- **Instructions.** Give `steps` and `acceptance` at least one single-line string each. List dependencies the same way or use `[]`. Keep each reusable rule on one line and give every rule a unique ID and a user message as its source.
- **Inputs.** Start each field name with a lowercase ASCII letter and use up to 64 lowercase letters, digits, or underscores. Types are `string`, `integer`, `count` (nonnegative integer), `number`, `boolean`, and `strings` (an array of strings). Input keys and types must match exactly.
- **Conditions.** Reference a `keep` rule in every branch. All conditions within one `when` must match. Use a literal for equality or one operator per field. Use `eq` or `ne` for equality or inequality, `lt`, `lte`, `gt`, or `gte` for numerical comparisons, `in` for membership in a list, and `contains` for a substring or string array element. The first match wins. Only the last branch has an empty `when`.
- **Results.** Each `then` is a nonempty object. Return strings, numbers, booleans, or copy an input with `{"$input":"field_name"}`. Give each case a distinct name, input, and complete expected output. Put additional cases in a separate JSON array to use with `--cases`.

## Examples

| Workflow | What to check | Built-in + extra cases |
|---|---|---|
| [Repository monitoring](examples/repo-watch/flow.json) | A previously reported failure must not hide a new pull request | 6 + 7 |
| [Build review](examples/build-review/flow.json) | Multiple failures and the exact flaky-test threshold | 4 + 6 |
| [Change review](examples/change-review/flow.json) | Incomplete evidence and risk flags take priority over change size | 5 + 2 |
| [Weekly release notes](examples/release-notes/flow.json) | Select by merge time and retain links | Manual |
| [Paper and lab report](examples/paper-lab-report/manual-check.md) | Separate published conclusions from observed results | Manual exercise |

Decision workflows evaluate prepared JSON snapshots. Data collection, scheduled runs, sending messages and installing Skills are outside this version. Instruction workflows leave `policy` and `cases` empty. After structural validation, someone still needs to execute and assess the actual task.

Exit code `0` means the command succeeded, `1` means an expected outcome failed, and `2` indicates invalid input, pending decisions, evidence, risk or output-path issues.

## Privacy and verification

- Before recording excerpts, run `python3 c2f.py init my-flow`. The tool writes a local ignore file inside `.chat2flow/` and leaves the project's root ignore file alone. Previously tracked files and custom output directories require separate attention. Check staged files before committing.
- Drafts, review pages, patches and pinned cases can contain private excerpts. The CLI reads the selected transcript without scanning your history or executing chat commands. Check the public instructions and policy constants before sharing. Pattern-based redaction and literal-copy checks can miss sensitive material and paraphrases.
- Keep the temporary editor URL private. Browser extensions, local security software and your host AI can process what they see according to their own settings. Use the CLI alone for sensitive reviews. `--source` compares parsed evidence with the selected file. Local amendments are labeled separately. Check the original conversation for omissions.
- The first matching condition wins. Built-in tests must hit all branches. Inputs must be distinct across built-in and additional cases. The CLI also reports how many new combinations of decision fields were exercised. Passing tests only establish the supplied examples. The baseline digest helps detect accidental changes and cannot authenticate who approved the results.

## Development and attribution

Run the test suite from the project root with `python3 -m unittest discover -s tests -v`. On Windows, substitute your Python executable for `python3`.

The [implementation](skills/chat2flow/scripts/chat2flow/) incorporates Codex record mapping, event reconstruction, redaction, and risk checks from a [pinned version of Surenode's skill-extractor](https://github.com/surenode-ai/skill-extractor/tree/c53b6dd63d293fa0d44f710a6f63720541f094d0). See [upstream verification](UPSTREAM.md), [LICENSE](LICENSE), and [NOTICE](NOTICE).
