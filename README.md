# Chat2Flow

**简体中文** · [English](README.en.md)

把一次成功的人机协作变成能核对原话、试跑新输入的开发者工具。

**v0.1.0 · 本地原型 · Python 3.10+ · 仅标准库 · Apache-2.0**

例如你纠正过 AI，“刚好 3 个不稳定测试也要复核”。Chat2Flow 保留这句话的出处，把比较条件写成 `>= 3`，再用恰好 3 个的输入检查它。若以后有人改回 `> 3`，导出会被拦下。

## 先用 30 秒看结果

在项目根目录打开 PowerShell，执行以下命令。

```powershell
.\c2f.cmd demo
```

macOS 或 Linux 使用 `python3 c2f.py demo`。Windows 启动器会依次查找 Codex 自带的 Python、`py -3`、`python`。有可用 Python 时也能直接运行 `python c2f.py`。

本地演示使用合成的仓库巡检对话，导入 8 条证据并载入随附的已整理工作流。它检查 6 个回归用例和 4 个额外输入，然后生成一个新的 `chat2flow-demo-*` 目录。重复运行不会覆盖之前的结果。

| 打开这个文件 | 可以看到什么 |
|---|---|
| `review.html` | 展开规则查看用户原话，展开用例比较预期与实际输出 |
| `draft.json` → `flow.json` | 对照原始候选和整理后的规则，查看哪些要求只适用于当时 |
| `repo-watch/SKILL.md` | 可带到新会话的指令与验收条件 |
| `repo-watch/scripts/run.py` | 可独立运行的判断脚本，读取同目录的 `policy.json` |

演示没有连接 GitHub，也不会发送消息。演示中的语义整理已事先完成，方便你离线复现结果。

## 用自己的对话

### 在 Codex 中直接使用

无需全局安装。让 Codex 在能读取本项目的会话里按 [入口 Skill](skills/chat2flow/SKILL.md) 工作。可以直接复制下面的请求，目录按实际位置调整。

> 请读取 Chat2Flow 项目里的 `skills/chat2flow/SKILL.md`，把刚才成功完成的任务做成可复用工作流。保留我纠正过的地方，排除本次例外。用新输入试跑，给我看审核报告，最后导出 Skill。不要安装或执行外部操作。

如果由自己管理的宿主加载了完整的 `skills/chat2flow/` 文件夹，也可以明确调用 `$chat2flow`。当前对话只能提炼模型可见的部分。需要更完整的记录时，提供一份自己选定的会话文件。

**谁在做什么**

当前 AI 负责理解目标、纠正和临时要求，补全执行步骤及测试。CLI 负责解析证据、核对来源、判断条件、执行测试和生成文件。它不会自行联系其他模型。单独运行 `draft` 会得到待审核候选，需要交给上述 Skill 或由你编辑。

### 只用命令行

支持 UTF-8 的 Codex JSONL、简单的 role/content JSONL，以及以 `用户：`、`助手：` 或 `User:`、`Assistant:` 标记发言的文本。单个文件上限 32 MiB。

```powershell
.\c2f.cmd draft .\examples\build-review\conversation.md --name build-review -o .\.chat2flow\draft.json
.\c2f.cmd review .\.chat2flow\draft.json
```

参照 [字段与完整示例](skills/chat2flow/references/workflow.md) 补全草稿。每条用户发言都要有去向。`keep` 表示保留，`once` 限本次，`reject` 标记被否决的做法，`review` 会阻止导出。下列命令使用已整理的构建评审示例，可直接执行。

```powershell
$case = ".\examples\build-review"
.\c2f.cmd check "$case\flow.json" --source "$case\conversation.md" --cases "$case\holdout.json" --html .\.chat2flow\review.html
.\c2f.cmd run "$case\flow.json" "$case\new-input.json" --explain
.\c2f.cmd build "$case\flow.json" --source "$case\conversation.md" --cases "$case\holdout.json" -o .\dist
.\dist\build-review\scripts\run.cmd "$case\new-input.json"
```

最后一条输出 `{"verdict":"review"}`。`--explain` 还会指出命中的分支、规则与原话行号。`build` 的目标为 `<输出父目录>/<Skill 名>`，已有同名目录时请换一个版本目录。

## 三个可改造的例子

| 场景 | 关键判断 | 验证范围 |
|---|---|---|
| [仓库巡检](examples/repo-watch/flow.json) | 读取失败、故障恢复、重复提醒与新动态 | 6 个回归用例，4 个额外输入 |
| [构建评审](examples/build-review/flow.json) | 报告完整性、失败优先级、临界值 | 4 个回归用例，3 个额外输入 |
| [合并周报](examples/release-notes/flow.json) | 按合并时间筛选，保留来源链接 | 指引型 Skill，实际周报需人工验收 |

**自动判断的范围**

决策型工作流按顺序匹配有限的 JSON 条件，返回结果对象。所有分支都要被回归用例命中，内置和外部用例之间及各自内部的输入均不能重复。采集状态、记录上次提醒和外部写入不在脚本内。写作、调研和复杂工具操作可以先做成指引型 Skill，结构检查通过不代表已完成实际任务。

**退出码**

`0` 表示该命令完成，`1` 表示实际结果不符合预期，`2` 表示输入、证据、规则、风险检查或输出路径有问题。

## 隐私和验证边界

- 只选择需要的文件。命令行不遍历会话历史，不运行聊天里的命令，不安装 Skill。工具参数和返回正文默认不写入证据，工具只保留简化结果。部分 Codex 格式可能省略消息，重要任务请对照原会话。
- 凭证脱敏与风险检查依赖文本模式，可能漏检，也可能将类似密钥赋值的说明文字误判为凭证。描述令牌状态时，建议使用含义明确的字段名。草稿、工作流、审核页含对话片段，请留在本地。导出前复核描述、步骤、规则、策略常量等所有会公开的内容。使用云端宿主时，宿主看见的内容仍按该宿主的设置处理。
- `--source` 核对解析后的证据是否与选定文件一致。它不验证用户身份或判断语义是否理解正确。`--cases` 验证不同的输入，可信度取决于预期结果由谁制定。建议在提炼前另留一批用户确认的用例。
- 本仓库忽略根目录的 `.chat2flow/`、`dist/` 和默认演示目录。其他项目请自行检查即将跟踪的文件。

## 开发与上游

在项目根目录运行 `python -m unittest discover -s tests -v`。Windows 也可用 Codex Python 直接跑测试。

```powershell
& "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m unittest discover -s tests -v
```

核心实现位于 [skills/chat2flow/scripts/chat2flow/](skills/chat2flow/scripts/chat2flow/)。源码直接复用了 [Surenode 的 skill-extractor](https://github.com/surenode-ai/skill-extractor/tree/c53b6dd63d293fa0d44f710a6f63720541f094d0) 中的 Codex 映射、事件重建、脱敏和风险检查。详见[来源与复现说明](UPSTREAM.md)、[许可证](LICENSE)和[上游署名](NOTICE)。
