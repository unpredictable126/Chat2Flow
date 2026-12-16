# Chat2Flow

[简体中文](README.md) · **English**

Turn a successful conversation with a coding agent into a reusable Skill. Trace a rule back to the message that prompted it, test it on fresh inputs, and export a small Python runner when the task has a clear decision rule.

**v0.1.0 · Local prototype · Python 3.10+ · Standard library only · Apache-2.0**

Suppose you tell your agent, “Exactly three flaky tests should trigger a review, too.” The [build review example](examples/build-review/flow.json) records that correction, checks `flaky >= 3`, and includes a test with exactly three flaky tests. Change the condition back to `> 3` and the test blocks export.

## Try the offline demo

From the project root, run one of the following commands.

| Environment | Command |
|---|---|
| Windows PowerShell | `.\c2f.cmd demo` |
| macOS or Linux | `python3 c2f.py demo` |

The Windows launcher looks for the Python runtime bundled with Codex, then `py -3`, then `python`. You can also run `python c2f.py demo` with your own Python 3.10+ interpreter.

The demo reads a synthetic repository monitoring conversation, checks its eight evidence records against a prepared workflow, and runs six regression cases and four additional inputs. Each run creates a fresh `chat2flow-demo-*` directory. It makes no GitHub requests and sends no notifications.

| File | What to look for |
|---|---|
| `review.html` | Expand a rule to see its source message. Expand a test to compare expected and actual output. |
| `draft.json` and `flow.json` | Compare the initial candidates with the reviewed rules and one-off exceptions. |
| `repo-watch/SKILL.md` | Read the instructions and acceptance criteria a new agent would receive. |
| `repo-watch/scripts/run.py` | Run a decision locally using the adjacent `policy.json`. |

The demo includes a pre-authored workflow so it works offline. You can write transcripts, rules, and steps in English. The CLI messages, sample conversations, HTML report, fixed headings and guidance in the exported `SKILL.md`, and runner errors are currently in Simplified Chinese.

## Capture your own workflow

### With Codex

Open a session that can read this project and the task you just completed. You can use [the Chat2Flow Skill](skills/chat2flow/SKILL.md) directly from the checkout without a global install. Adjust the path in this prompt if needed.

> Read `skills/chat2flow/SKILL.md` in the Chat2Flow project. Turn the task we just completed into a reusable workflow. Keep my corrections, exclude one-off exceptions, and flag any unresolved decisions. Test a fresh input, show me the review report, and export the Skill locally. Do not install it or perform any external actions.

If your host has already loaded the entire `skills/chat2flow/` directory, invoke `$chat2flow` directly. The agent can only use context it can see. Supply a selected transcript if important turns are missing.

The **host agent** interprets your goal, identifies corrections, and writes the steps, rules, and test cases. The **CLI** parses evidence, checks the workflow, runs the tests, and builds the files. It makes no model calls. Running `draft` alone leaves all candidates pending review.

### From the command line

Use a UTF-8 Codex JSONL file, simple JSONL records with `role` and `content`, or a text transcript with `User:` and `Assistant:` markers. The Chinese labels `用户：` and `助手：` work too. The file size limit is 32 MiB.

```sh
python3 c2f.py draft examples/build-review/conversation.md --name build-review -o .chat2flow/draft.json
python3 c2f.py review .chat2flow/draft.json
```

On Windows, replace `python3 c2f.py` with `.\c2f.cmd`. Edit the draft yourself or have the host agent complete it. Each user message needs at least one rule, and multiple rules may refer to the same message.

| Scope | Effect |
|---|---|
| `keep` | Include the reusable rule in the exported instructions. |
| `once` | Keep a one-time exception in the local review record. |
| `reject` | Record an approach the user ruled out. |
| `review` | Block export until the decision is resolved. |

The [worked example](examples/build-review/flow.json) and the [authoring guide below](#write-a-decision-workflow) show how to complete a draft. There is also a [field reference in Chinese](skills/chat2flow/references/workflow.md).

The commands below use the **completed example** so you can run them immediately.

```sh
python3 c2f.py check examples/build-review/flow.json --source examples/build-review/conversation.md --cases examples/build-review/holdout.json --html .chat2flow/review.html
python3 c2f.py run examples/build-review/flow.json examples/build-review/new-input.json --explain
python3 c2f.py build examples/build-review/flow.json --source examples/build-review/conversation.md --cases examples/build-review/holdout.json -o dist
python3 dist/build-review/scripts/run.py examples/build-review/new-input.json
```

The last command prints `{"verdict":"review"}`. On Windows you can use `.\dist\build-review\scripts\run.cmd .\examples\build-review\new-input.json` instead. The `--explain` option shows the matching branch, the rule, and its source line. Export writes to `<output directory>/<skill name>` and refuses to overwrite an existing Skill. Choose a new output directory for the next revision.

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

## Examples and limits

| Workflow | What it checks | Coverage |
|---|---|---|
| [Repository monitoring](examples/repo-watch/flow.json) | Incomplete data, recovery, repeat alerts, and new activity | 6 regression cases + 4 extra inputs |
| [Build review](examples/build-review/flow.json) | Incomplete test reports, failure priority, and a threshold correction | 4 regression cases + 3 extra inputs |
| [Weekly release notes](examples/release-notes/flow.json) | Select PRs by merge time and retain source links | Instructions with manual acceptance criteria |

**Decision workflows** evaluate typed JSON fields and return a JSON object. Built-in tests must exercise every branch. All inputs across the built-in and extra cases must be distinct. The runner expects a prepared snapshot. Data collection, recording past alerts, and sending messages are outside its scope.

**Instruction workflows** cover tasks such as writing a report or using external tools. Leave `policy` and `cases` empty for these. A successful structural check still requires someone to run and evaluate the actual task.

**Exit codes** are `0` for success, `1` for a failed expectation, and `2` for invalid input, evidence, rules, a risk finding, or an output path problem.

## Privacy and verification

- Select only the conversation you need. The CLI does not scan your history, execute commands from the transcript, or install Skills. It omits tool arguments and raw tool output from evidence. Some Codex record formats may omit messages during import, so compare important tasks with the original conversation.
- Redaction and risk checks use patterns. They may miss sensitive content or flag ordinary prose that resembles a credential assignment. Use descriptive field names when referring to a token's status. Drafts, workflows, and review pages can contain private excerpts. Keep them local. Inspect the description, steps, rules, and policy constants before sharing an export. Your host agent handles any text it receives according to its own settings.
- `--source` compares the parsed evidence with the selected file. It cannot authenticate the author or validate the interpretation. `--cases` checks new inputs against supplied expectations. For a stronger test, set aside user-approved cases before drafting the workflow.
- This repository ignores the top-level `.chat2flow/`, `dist/`, and default demo directories. Check what Git will track in other projects.

## Development and attribution

Run the test suite from the project root with `python3 -m unittest discover -s tests -v`. On Windows, substitute your Python executable for `python3`.

The [implementation](skills/chat2flow/scripts/chat2flow/) incorporates Codex record mapping, event reconstruction, redaction, and risk checks from a [pinned version of Surenode's skill-extractor](https://github.com/surenode-ai/skill-extractor/tree/c53b6dd63d293fa0d44f710a6f63720541f094d0). See [upstream verification](UPSTREAM.md), [LICENSE](LICENSE), and [NOTICE](NOTICE).
