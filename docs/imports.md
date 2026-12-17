# 离线导入对话

将自行选取的 UTF-8 文件交给 `draft`，再用 `review` 审核提取的证据和用户发言。单个文件最多 32 MiB，允许 UTF-8 BOM。导入只读取所选文件，草稿中的用户发言需要人工确认。

```powershell
.\c2f.cmd draft conversation.json --name example
.\c2f.cmd review .\.chat2flow\example\flow.json
```

| 形式 | 读取的消息 |
| --- | --- |
| Codex JSONL | `response_item.payload` 内的 `type: "message"`，以及 `event_msg` 的 `user_message` 或 `agent_message`。相邻的镜像按同角色、同正文一对一去重，保留原生消息的原文件行号。两次独立重复的发言仍分别保留。 |
| 简单 JSONL | 每行一个含 `role` 和 `content` 的对象，`role` 为 `user` 或 `assistant`，可带 `type: "message"`。 |
| Claude Code 风格 JSONL | 每行一个 `type: "user"` 或 `type: "assistant"` 的对象，正文在 `message.content`。存在 `message.role` 时须与外层角色一致。忽略工具结果封装、私有摘要、元消息和旁支记录。 |
| `messages` JSON | 根对象含 `messages` 数组。可使用 `role: "user"` 和 `role: "assistant"`，也支持合成测试中的 Gemini CLI 风格条目 `type: "user"` 和 `type: "gemini"`。证据行号指源文件中该条目的起始行，压缩为一行的 JSON 会共享行号。 |
| 带发言人标记的文本 | 使用 `用户：`、`助手：`、`User:`、`Assistant:`、`Claude:` 或 `Gemini:` 等标记。Markdown 代码围栏内的发言人标记视为正文。 |

JSON 消息的正文可为字符串或内容块数组。数组按原序读取字符串、`{"text":"..."}`、以及 `type` 为 `text`、`input_text` 或 `output_text` 且带字符串 `text` 的公开内容块。系统消息、思考内容、工具参数、工具原始结果和附件均被略过。Codex 的已识别工具结果仅保留状态提示。

已知的注入标签（例如 `<environment_context>…</environment_context>` 和 `<system-reminder>…</system-reminder>`）会连同包裹的内容移除。正文位于同一字符串或同一个内容块数组时仍会保留。已知标签残缺时会报告消息所在行，以便核查原始记录。无包裹标签的 `# AGENTS.md instructions` 是保留给注入内容的标题，紧随其后的同一文本块会被视为指令。若同一块有完整的 `<INSTRUCTIONS>…</INSTRUCTIONS>` 包裹，则保留其后的正文。

Claude Code 和 Gemini CLI 相关格式使用合成记录验证。不同客户端版本可能使用其他格式。若文件无法可靠识别，可将确认为对话的公开发言整理成简单 JSONL 或带角色标记的文本。附带的脱敏规则只识别部分凭证形态，请在分享草稿前审核提取结果。

## 运行合成测试

```powershell
python -m unittest discover -s tests -p "test_ingest.py" -v
```

[测试文件](../tests/test_ingest.py) 包含 Codex 同条消息混合注入与纠正、镜像去重、Claude Code 风格记录、Gemini CLI 风格正文和物理行号的合成样例。
