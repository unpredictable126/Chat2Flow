# Chat2Flow

**简体中文** · [English](README.en.md) · [五个示例](examples/README.md) · [对话格式](docs/imports.md)

**把你纠正过 AI 的地方，变成下次可以重跑的验收用例。**

对话完成后，说一句“把刚才的过程做成工作流”。当前 AI 整理目标、步骤和例外，你在本地核对原话、试跑新输入，再导出独立的 Skill。

**v0.2.0 · Python 3.10+ · 仅标准库 · Apache-2.0**

![Chat2Flow 演示。用户纠正“刚好 3 个也要复核”，试改阈值后出现一条回归，还原再导出 Skill。](docs/assets/chat2flow-demo.gif)

## 30 秒试用

下载或克隆本仓库，在项目根目录运行下面的命令。无需配置模型密钥。

```powershell
.\c2f.cmd demo --example build-review --edit
```

macOS 和 Linux 使用 `python3 c2f.py demo --example build-review --edit`。Windows 启动器依次查找 Codex 自带的 Python、`py -3`、`python`。有 Python 3.10+ 时也可直接运行 `python c2f.py` 并追加相同参数。

1. 展开 `r5` 的**原话**。用户特意纠正过，刚好 3 个不稳定测试也要复核。本次演示的项目名和目录被标记为“仅本次”。
2. 核对 10 个样例的预期，点击**固定验收**。在输入框键入“把 flaky 的阈值改为至少 4”。
3. 打开**版本对比**。恰好 3 个时，结果从 `review` 变成 `pass`。草稿可以保存，旧预期未通过时无法导出。
4. 点击**还原**，选择“边界三”试运行，然后**保存新版本**或**导出 Skill**。保持终端运行，结束时按 `Ctrl+C`。

演示使用合成对话和预先整理的工作流。每次生成独立的 `chat2flow-demo-*` 目录，包含源对话、`draft.json`、`flow.json`、`holdout.json`、离线审核卡片 `editor.html`、只读验收报告 `review.html` 和示例 Skill。编辑器中的后续版本另存到该演示目录内的 `.chat2flow/`，不会覆盖原件。

只生成文件时可省略 `--edit`。直接运行 `.\c2f.cmd demo` 会试跑仓库巡检示例。演示不访问 GitHub，也不发消息。

## 把自己的对话变成工作流

### 在当前 AI 会话里

让能读取本项目的 AI 使用[入口 Skill](skills/chat2flow/SKILL.md)。可以直接复制这段话，无需全局安装。

> 请按 Chat2Flow 的 `skills/chat2flow/SKILL.md` 把刚才成功完成的任务做成工作流。保留我纠正过的地方，排除只适用这一次的例外。先给我一份可修改的审核卡片，列出还需确认的条件。用新的输入试跑，等我确认后再导出 Skill。不要安装或执行外部操作。

若宿主已加载完整的 `skills/chat2flow/`，可直接调用 `$chat2flow`。AI 只能利用它看得到的上下文。重要发言缺失时，请提供自行选取的记录。

**当前 AI** 负责理解任务、归纳规则、拆分例外、补充步骤和用例。**本地工具** 负责导入、核对证据、编辑、对比、试跑和导出。单独运行 `draft` 会把用户发言列为待确认。工具不调用云端模型。

### 用自己的文件

以下命令假设你已经选好了 `conversation.jsonl`。支持 Codex JSONL、带角色的文本、简单 JSONL、`messages` JSON，以及[文档列出的 Claude Code 和 Gemini CLI 风格消息](docs/imports.md)。后两者只用合成记录测试过。单个文件上限 32 MiB，编码为 UTF-8。

```powershell
.\c2f.cmd draft .\conversation.jsonl --name my-flow
.\c2f.cmd edit .\.chat2flow\my-flow\flow.json --source .\conversation.jsonl --open
```

一条消息可以拆成多条规则。每条规则都有出处和适用范围。

| 选择 | 导出时如何处理 |
|---|---|
| 复用 `keep` | 写入可复用的 Skill，自动分支只能引用这类规则 |
| 仅本次 `once` | 留在本地记录，本次项目名、路径等临时内容不应进入产物 |
| 已否决 `reject` | 留下失败做法和纠正的依据 |
| 待确认 `review` | 暂停导出，等你消除歧义 |

在**执行流程**里补全目标、依赖、步骤和验收标准。客观判断可以添加有类型的输入、按顺序匹配的分支和自动用例。手工任务保留验收清单。具体字段见[工作流编写指南](skills/chat2flow/references/workflow.md)。

### 三种审核方式

| 命令 | 用途 |
|---|---|
| `edit FLOW --open` | 在 `127.0.0.1` 启动临时编辑器。可以改规则、试运行、对比结果、固定验收、保存版本和导出 Skill。省略 `--open` 时只打印本机地址 |
| `review FLOW --html editor.html` | 生成可直接打开的离线卡片。可以核对原话、拆分规则、回放原来的样例和下载修改文件。用 `revise FLOW --patch my-flow.edit.json -o v2.json` 应用到原版本 |
| `check FLOW --html report.html` | 验收通过后生成无脚本的只读报告，展开每个用例查看输入、预期、实际结果和分支优先级 |

编辑器可直接理解“第三条改为仅本次”“把 r2 改成待确认”等范围修改，以及“把 flaky 的阈值改为至少 4”这类唯一可定位的整数阈值修改。它会把复杂要求记为待确认的本地修改记录。让当前 AI 根据原话补全输入、判断分支和验收条件，再核对版本差异。它不会自动重写已确认的答案。

## 把规则改动和验收预期分开保存

以下命令可在项目根目录直接复现一次回归。每次试跑请使用新的输出目录。

```powershell
.\c2f.cmd demo --example build-review -o .\.chat2flow\trial
$d = ".\.chat2flow\trial"
.\c2f.cmd freeze "$d\flow.json" --source "$d\conversation.md" --cases "$d\holdout.json"
.\c2f.cmd revise "$d\flow.json" "把 flaky 的阈值改为至少 4" -o "$d\v2.json"
.\c2f.cmd diff "$d\flow.json" "$d\v2.json"
```

这里的 `revise` 会保存草稿并返回 `2`，表示新条件仍待确认。`diff` 展示一组变化。`freeze` 将内置与外部预期另存为同目录的 `build-review.baseline.json`。同目录同名工作流在检查、运行、导出时会自动重跑固定用例。分开存放时用 `--baseline 文件路径`。如需求确实改变，请保留旧版，在新目录复核预期后再固定。

只确认了部分用例时，另存这些用例的数组，用 `freeze FLOW --cases approved.json --only-external` 只固定选中的预期。它们可以来自原有回归集。其他 AI 自测不计入这份固定文件。

下面验证并导出仍符合原要求的版本。

```powershell
.\c2f.cmd check "$d\flow.json" --source "$d\conversation.md" --html "$d\verified.html"
.\c2f.cmd run "$d\flow.json" "$d\input.json" --explain
.\c2f.cmd build "$d\flow.json" --source "$d\conversation.md" -o .\dist
.\dist\build-review\scripts\run.cmd "$d\input.json"
```

最后一条返回 `{"verdict":"review"}`。`--explain` 会给出命中分支、规则、来源行号以及同时满足的其他分支。导出位置为 `<输出父目录>/<Skill 名>`，已有同名目录时不会覆盖。退出码 `0` 表示命令完成，`1` 表示结果与预期不同，`2` 表示资料、规则、风险检查或路径尚待处理。

## 五个可改造的例子

| 场景 | 需要避免的错误 | 验收方式 |
|---|---|---|
| [仓库巡检](examples/repo-watch/flow.json) | 旧故障已经提醒过，却把新 PR 也一起忽略 | 6 个回归用例 + 7 个外部输入 |
| [构建评审](examples/build-review/flow.json) | 把至少 3 个写成超过 3 个，或只拦截恰好 1 项失败 | 4 + 6 |
| [代码审查](examples/change-review/flow.json) | 让变更规模盖过完整性和风险信号 | 5 + 2 |
| [合并周报](examples/release-notes/flow.json) | 错按创建时间筛选 PR | 人工核对时间段和来源链接 |
| [论文与实验报告](examples/paper-lab-report/manual-check.md) | 混淆作者结论和本次实测 | 独立练习与参考片段 |

自动判断只对提供的 JSON 做本地计算。采集数据、记录上次告警、安装 Skill、定时运行和发送消息均不在本版范围。指引型 Skill 通过结构检查后仍需执行实际任务并人工验收。

## 隐私与验证边界

- 保存对话摘录前可运行 `.\c2f.cmd init my-flow`。工具会在 `.chat2flow/` 内创建忽略文件，不改项目根目录的 `.gitignore`。它不能取消已有 Git 跟踪，也不保护其他自定义目录。提交前请检查待提交文件。
- 草稿、固定用例、修改文件和审核页可能包含对话摘录或输入数据。只选取需要的记录。工具不会遍历会话历史或运行聊天中的命令。导出前请核对规则、步骤、描述和策略常量。凭证脱敏和原文重复检查无法识别所有敏感信息或同义改写。
- 本机编辑地址限当前会话使用，请勿分享。浏览器扩展、安全软件以及 AI 宿主可能按各自设置处理内容。敏感材料可只用 CLI。`--source` 核对导入后的原始证据，本地修改记录单独显示。仍应对照原会话检查遗漏和理解偏差。
- 自动分支采用首次匹配。回归用例必须覆盖所有分支。额外输入不能与内置输入重复，检查还会单列判断字段的新取值组合。通过只表示给定用例结果相符。固定文件的摘要可发现意外改动，无法证明谁批准了这些预期。

## 开发与上游

在项目根目录运行 `python -m unittest discover -s tests -v`。测试使用临时目录，包含本机回环接口测试。Windows 也可直接使用 Codex 自带的 Python。

```powershell
& "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m unittest discover -s tests -v
```

[核心实现](skills/chat2flow/scripts/chat2flow/) 复用了 [Surenode 的 skill-extractor](https://github.com/surenode-ai/skill-extractor/tree/c53b6dd63d293fa0d44f710a6f63720541f094d0) 中的部分 Codex 事件映射、重建、脱敏和风险检查代码。详见[来源与复现说明](UPSTREAM.md)、[许可证](LICENSE)和[上游署名](NOTICE)。
