# 编写工作流

`draft` 会生成完整结构，包含按顺序编号的证据和未决候选。只编辑这份工作流副本。`review` 显示每个取舍对应的原话。所有 JSON 文件均为 UTF-8。

## 必填内容

- `format` 固定为 `chat2flow/1`。`name` 是最长 64 字符的小写英文、数字与单连字符组合。`description` 用一句话说明任务及触发条件，避免原样复制用户长消息。
- `inputs` 为输入名到类型的映射。类型有 `string`、`integer`、`count`（非负整数）、`number`、`boolean`、`strings`（字符串数组）。参数名使用小写英文字母开头的蛇形命名。脚本要求输入字段精确匹配，不自动补值或转换类型。
- `dependencies`、`steps`、`acceptance` 均为单行字符串的数组。列出外部依赖、可复现步骤和可核对结果。无额外依赖时用空数组。指引型允许 `inputs` 为空对象。
- `evidence` 是私有证据。每条 `rules` 通过 `source` 引用一条用户发言的 `id`。工具输出或助手推断不能充当用户认可。每条用户发言至少要有一条对应规则，允许同一来源拆成多个规则，规则 id 需唯一。
- `keep` 表示可复用，`once` 表示本次特例，`reject` 标记被用户否决的策略，`review` 表示不确定、阻止导出。一次性例外或被否决的动作不要放在 description、steps、policy 等其他导出字段中。纠错可写成一条肯定的 keep 规则和一条 reject 记录。
- `amendments` 是可选的本地修改记录数组。用 `revise` 追加后，每条 `{"id":"a1","text":"用户提出的修改"}` 都要有对应的规则。其 ID 不得与其他证据或修改记录重复。保留原始 evidence，`--source` 仅核对导入的原始证据。
- 只有人工验收时，把 `policy` 和 `cases` 都保留为空数组。`check` 在此模式只核对结构和风险，不能验证实际任务成败。

## 自动判断示例

下面是一个完整的小例子。真实使用时保留各自的证据，并根据任务改写。

```json
{
  "format": "chat2flow/1",
  "name": "triage-review",
  "description": "根据变更规模判断代码评审是否需要额外复核。",
  "inputs": {"changed_lines":"integer","title":"string"},
  "dependencies": [],
  "steps": ["读取改动行数及标题。", "返回复核建议，不修改 PR。"],
  "acceptance": ["刚好 100 行时也要建议复核。"],
  "evidence": [
    {"id":"m1","line":1,"role":"user","text":"超过 100 行再复核。"},
    {"id":"m2","line":2,"role":"user","text":"修正一下，100 行也要复核。只返回建议，附上标题。"}
  ],
  "rules": [
    {"id":"r1","source":"m1","scope":"reject","text":"恰好 100 行无需复核。"},
    {"id":"r2","source":"m2","scope":"keep","text":"至少 100 行时建议复核，否则为常规评审。"},
    {"id":"r3","source":"m2","scope":"keep","text":"只返回带标题的建议。"}
  ],
  "policy": [
    {"rule":"r2","when":{"changed_lines":{"gte":100}},"then":{"extra":true,"title":{"$input":"title"}}},
    {"rule":"r2","when":{},"then":{"extra":false,"title":{"$input":"title"}}}
  ],
  "cases": [
    {"name":"边界","input":{"changed_lines":100,"title":"A"},"expect":{"extra":true,"title":"A"}},
    {"name":"低于阈值","input":{"changed_lines":99,"title":"B"},"expect":{"extra":false,"title":"B"}}
  ]
}
```

## 执行规则

`policy` 从上到下检查，每条的 `when` 内各条件必须同时满足。首个命中分支决定结果，多条分支可引用同一个 keep 规则。最后必须有且只有一条 `when: {}` 兜底。决定优先级有歧义时需要确认，不要靠排列顺序暗中做决定。

| 条件 | 含义 |
|---|---|
| `"read_ok": false` | 与布尔值 false 相等 |
| `"state": {"ne":"closed"}` | 不等于指定值 |
| `"size": {"gte":100}` | 数值可用 lt、lte、gt、gte |
| `"state": {"in":["red","yellow"]}` | 属于指定列表 |
| `"labels": {"contains":"bug"}` | 字符串数组中有对应项，或字符串包含对应子串 |

`then` 是非空结果对象，每个值为 JSON 标量（字符串、布尔值、数值）或 `{"$input":"字段名"}`。没有 shell、表达式、网络访问或动态脚本。脚本不会采集实际数据或发送通知。

为每个分支提供命中的 `cases`，检查完整输出。把能复现原来错误的情形加入回归集。外部用例是与 `cases` 同形状的独立数组。所有用例的输入必须互不重复，包括内置用例之间。通过测试仅说明给定样本结果相符。需要复杂变换时使用指引型流程并列明实际依赖。

## 版本和固定预期

保存前评估一次会同时命中两条规则的输入。例如“出现新 PR”与“旧故障已提醒”并存时，选择哪个分支会改变是否生成提醒。`run --explain` 的 `also_matches` 会列出排在命中分支之后的匹配项，兜底分支不计入。对于指引型流程，直接写出冲突情境并让用户裁定。

`freeze` 会在工作流旁生成 `<name>.baseline.json`，保留当时的输入定义、内置用例和外部用例。固定用例可与当前测试重合，重跑时独立计数。`check`、`run`、`build` 和编辑器自动读取同目录同名文件。显式指定 `--baseline` 不会替换已有的不同预期。文件摘要用于发现意外修改，不能验证批准人的身份。

只固定一部分预期时，用 `freeze flow.json --cases approved.json --only-external`。文件是由 `name`、`input` 和 `expect` 组成的用例对象数组。该模式允许选取内置用例，固定文件仅保留选中的案例。工具不会替用户判断哪些自测已获确认。

`revise` 会写入新文件并保留旧版。`diff` 在相同输入上比较前后两个版本，也可用 `--cases` 指定额外样例。输入定义变化时应先迁移用例，再作对比。确认需求已经变化后，在新的私有目录中保留修订版及重新确认的用例，再执行 `freeze`。不要覆盖原文件。

`review --html` 生成的离线卡片可下载 `<name>.edit.json`，其中只有原始版本的摘要和改动字段。修改规则不允许更换原 ID 或原出处，新增规则可以引用已有用户发言。用 `revise flow.json --patch <name>.edit.json -o v2.json` 应用。修改文件仍可能含有用户原话。
