# Reused open-source code

Chat2Flow embeds a focused Python subset of [surenode-ai/skill-extractor](https://github.com/surenode-ai/skill-extractor), pinned to [c53b6dd63d293fa0d44f710a6f63720541f094d0](https://github.com/surenode-ai/skill-extractor/commit/c53b6dd63d293fa0d44f710a6f63720541f094d0). Copyright 2026 Surenode. The upstream project provides [integration guidance](https://github.com/surenode-ai/skill-extractor/blob/c53b6dd63d293fa0d44f710a6f63720541f094d0/docs/INTEGRATION.md).

## What is reused

| Upstream path | Embedded in [`_extractor.py`](skills/chat2flow/scripts/chat2flow/_extractor.py) |
|---|---|
| [engine/adapters.py](https://github.com/surenode-ai/skill-extractor/blob/c53b6dd63d293fa0d44f710a6f63720541f094d0/engine/adapters.py) | Codex payload mapping, text block extraction and exit-code recognition |
| [engine/lib.py](https://github.com/surenode-ai/skill-extractor/blob/c53b6dd63d293fa0d44f710a6f63720541f094d0/engine/lib.py) | Event reconstruction, synthetic user filtering, credential redaction and risk lint |
| [LICENSE](LICENSE) and [NOTICE](NOTICE) | Preserved at the project root and in the standalone skill |

The generated module has a new header and imports, with unrelated functionality removed. The source does not include the upstream session discovery, scheduled miner, model backends, persistent review store, installer or editor extension.

Chat2Flow adds the explicit single-file intake, conservative candidate review, source checks, typed decision policies, local regression tests, reports and standalone skill export. The host agent supplies the semantic authoring step. The repository uses Apache-2.0. Its license file is also packaged with exported runner code. Authors control the licensing of their own workflow instructions and data.

## Verify or update

Given a local checkout of the pinned upstream tree, run from this project's root.

```shell
python tools/vendor.py ../skill-extractor --check
```

The tool normalizes CRLF, verifies all four Git blob IDs, reconstructs the subset without executing upstream code and compares it to the included files. Without `--check` it regenerates the module and copies the license and notice. An intentional upgrade requires reviewing the upstream diff, updating the pin and blob IDs in [tools/vendor.py](tools/vendor.py), checking the extraction boundaries and rerunning the test suite. Normal use requires neither an upstream checkout nor internet connectivity.
