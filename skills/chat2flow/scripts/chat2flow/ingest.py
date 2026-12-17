"""Import an explicitly selected conversation as evidence, never as commands."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import _extractor as upstream
from .runner import Invalid, parse_json, read_text, require

TURN = re.compile(
    r"^[ \t]*(?:#{1,4}\s*)?(?:\*\*)?(user|assistant|用户|助手|我|codex|claude|gemini|ai)"
    r"(?:\*\*)?\s*[:：](?:\*\*)?[ \t]*(.*)$", re.I
)
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
AGENTS_HEADING = re.compile(r"^[ \t]*# AGENTS\.md instructions[ \t]*$", re.I | re.M)
INSTRUCTIONS_START = re.compile(r"<INSTRUCTIONS(?=[\s/>])", re.I)
HARNESS = re.compile(
    r"<(?P<closing>/)?(?P<tag>environment_context|turn_aborted|permissions instructions|"
    r"developer_instructions|user_instructions|skills_instructions|app-context|system-reminder|"
    r"task-notification|subagent_notification|instructions|command-name|command-args|"
    r"local-command(?:-caveat|-stdout|-stderr)?|ide_selection|ide_opened_file|task-id)(?=[\s/>]|$)",
    re.I,
)
TAG_END = re.compile(r"[^<>]*>")
JSON_SPACE = re.compile(r"[ \t\r\n]*")
CHAT_ROLES = ("user", "assistant")
TEXT_TYPES = ("text", "input_text", "output_text")
PRIVATE_FLAGS = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly", "isSidechain", "thought")
NON_TEXT_FIELDS = {"functionCall", "functionResponse", "tool_use", "tool_result"}
SECRET_FIELD = re.compile(
    r"(?:\b(?:api[_-]?key|access[_-]?token|password|passwd|secret|token)\b|密码|密钥|令牌)", re.I
)
INLINE_SECRET = re.compile(
    "(" + SECRET_FIELD.pattern + r"""["']?\s*[:=：]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^\s,，;；]+)""", re.I
)
BROKEN_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*")
CLEAN_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def redact(text):
    redacted, _ = upstream.redact_text(text)
    redacted = BROKEN_KEY.sub("[redacted:private-key]", redacted)
    return INLINE_SECRET.sub(r"\1[redacted:secret]", redacted)


def clean(text):
    return CLEAN_CONTROLS.sub("", redact(text)).strip()


def _without_harness(parts):
    """Keep visible text around structured runtime metadata, even across blocks."""
    visible = []
    for part in parts:
        part = CLEAN_CONTROLS.sub("", part.replace("\r\n", "\n"))
        heading = AGENTS_HEADING.search(part)
        if heading:
            # A standalone AGENTS.md block has no closing marker. Any adjacent
            # content block remains separate, while a wrapped body can end inline.
            body = INSTRUCTIONS_START.search(part, heading.end())
            part = part[:heading.start()] + (part[body.start():] if body else "")
        if part:
            visible.append(part)
    text = "\n".join(visible)
    stack, segments = [], []
    cursor, start = 0, 0
    for marker in HARNESS.finditer(text):
        end = TAG_END.match(text, marker.end())
        require(end is not None, "环境或注入标签格式不完整，请检查该消息")
        tag = marker["tag"].lower()
        if not stack:
            start = marker.start()
        if marker["closing"]:
            require(stack and stack[-1] == tag, "环境或注入标签配对不完整，请检查该消息")
            stack.pop()
        elif not end[0][:-1].rstrip().endswith("/"):
            stack.append(tag)
        if not stack:
            end_pos = end.end()
            line_start = text.rfind("\n", cursor, start) + 1
            line_start = max(cursor, line_start)
            line_end = text.find("\n", end_pos)
            if line_end == -1:
                line_end = len(text)
            if not text[line_start:start].strip() and not text[end_pos:line_end].strip():
                start, end_pos = line_start, min(line_end + 1, len(text))
            segments.append(text[cursor:start])
            cursor = end_pos
    require(not stack, "环境或注入标签未闭合，请检查该消息")
    return ("".join(segments) + text[cursor:]).strip()


def _message_text(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return _without_harness([content])
    require(isinstance(content, list), "消息正文需要文本或内容块数组")
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            if _private_message(block) or NON_TEXT_FIELDS.intersection(block):
                continue
            if block.get("type") not in TEXT_TYPES and block.keys() != {"text"}:
                continue
            value = block.get("text")
            require(isinstance(value, str), "文本内容块的 text 字段需要字符串")
            parts.append(value)
        else:
            raise Invalid("消息内容块需要对象或文本")
    return _without_harness(parts)


def _private_message(record):
    return any(record.get(flag) for flag in PRIVATE_FLAGS) or record.get("phase") == "commentary"


def _plain(text):
    role, buffer, start = "", [], 0
    fence, opened_at = None, 0
    for line_no, line in enumerate(text.splitlines(), 1):
        match = None if fence else TURN.match(line)
        marker = FENCE.match(match[2] if match else line)
        if marker:
            token, suffix = marker.groups()
            if fence is None and token[0] not in suffix:
                fence, opened_at = token, line_no
            elif fence and token.startswith(fence) and not suffix.strip():
                fence = None
        if match:
            if role:
                yield start, role, "\n".join(buffer)
            role = "user" if match[1].lower() in {"我", "用户", "user"} else "assistant"
            buffer, start = [match[2]], line_no
        elif role:
            buffer.append(line)
        elif line.strip():
            raise Invalid(f"第 {line_no} 行缺少角色标记，请使用「用户：」「助手：」或 Codex JSONL")
    require(fence is None, f"第 {opened_at} 行的代码块未闭合，请检查后续角色标记")
    if role:
        yield start, role, "\n".join(buffer)


def _tool_payload(payload):
    """Normalize optional metadata before passing a tool result to the pinned adapter."""
    output = payload.get("output")
    if isinstance(output, str) and output.lstrip().startswith("{"):
        try:
            output = parse_json(output)
        except ValueError:
            return payload  # Ordinary console output can begin with a brace.
    if isinstance(output, dict):
        if not isinstance(output.get("metadata"), dict):
            output = dict(output, metadata={})
        return dict(payload, output=output)
    return payload


def _jsonl_message(raw, adapter):
    kind = raw.get("type")
    if _private_message(raw):
        return None
    payload = raw.get("payload") if kind in ("response_item", "event_msg") else raw
    if not isinstance(payload, dict) or _private_message(payload):
        return None
    if kind == "event_msg":
        event_kind = payload.get("type")
        if event_kind in ("user_message", "agent_message"):
            role = "user" if event_kind == "user_message" else "assistant"
            value = payload.get("message")
            require(isinstance(value, str), "消息正文需要文本")
            return role, _message_text(value), True
    elif kind in CHAT_ROLES:
        # Claude Code uses the outer type and usually repeats it as message.role.
        message = raw.get("message")
        if not isinstance(message, dict) or _private_message(message):
            return None
        if message.get("role", kind) != kind or raw.get("toolUseResult") is not None:
            return None
        return kind, _message_text(message.get("content")), False
    elif payload.get("type") == "message" or (kind is None and "type" not in raw):
        role = payload.get("role")
        if role in CHAT_ROLES:
            return role, _message_text(payload.get("content")), False
    elif payload.get("type") in ("function_call_output", "custom_tool_call_output"):
        mapped = adapter.map_record(_tool_payload(payload))
        event, = upstream.reconstruct([mapped])
        label = "工具报告错误" if event.is_error else "工具返回了结果，成功状态待核对"
        return "tool", label, False
    return None


def _jsonl(text):
    adapter = upstream.CodexAdapter()
    records = []
    for line_no, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            raw = parse_json(line)
            require(isinstance(raw, dict), "每行需要一个 JSON 对象")
            record = _jsonl_message(raw, adapter)
            if record and record[1]:
                records.append((line_no, *record))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
            reason = str(exc) if isinstance(exc, Invalid) else "无法解析记录结构"
            raise Invalid(f"JSONL 第 {line_no} 行：{reason}") from None
    # Match one UI event to one adjacent native message, in either order.
    # Partial exports can contain a correction in just one stream. When in
    # doubt retain both turns for review, even if another turn had this role.
    items = []
    previous = None
    for line_no, role, value, mirror in records:
        # Match visible text before credential redaction. Distinct values can
        # redact to the same placeholder.
        key = (role, value)
        if previous == (key, not mirror):
            if not mirror:
                items[-1] = (line_no, role, value)
            previous = None
        else:
            items.append((line_no, role, value))
            previous = (key, mirror)
    return items


def _message_array_lines(text, count):
    """Locate array items in an already validated JSON document."""
    decode = json.JSONDecoder().raw_decode
    cursor = JSON_SPACE.match(text).end() + 1
    while True:
        key, cursor = decode(text, JSON_SPACE.match(text, cursor).end())
        cursor = JSON_SPACE.match(text, JSON_SPACE.match(text, cursor).end() + 1).end()
        if key == "messages":
            break
        _, cursor = decode(text, cursor)
        cursor = JSON_SPACE.match(text, cursor).end() + 1
    line = text.count("\n", 0, cursor) + 1
    for _ in range(count):
        start = JSON_SPACE.match(text, cursor + 1).end()
        line += text.count("\n", cursor, start)
        yield line
        _, end = decode(text, start)
        cursor = JSON_SPACE.match(text, end).end()
        line += text.count("\n", start, cursor)


def _messages_json(text, messages):
    require(isinstance(messages, list), "JSON 的 messages 需要数组")
    for message, line in zip(messages, _message_array_lines(text, len(messages))):
        try:
            require(isinstance(message, dict), "messages 中的每条记录需要对象")
            if _private_message(message):
                continue
            kind = message.get("type")
            role = message.get("role")
            if "type" in message and kind != "message":
                # Gemini-shaped snapshots use a type instead of a role.
                if kind not in ("user", "gemini", "assistant"):
                    continue
                implied_role = "assistant" if kind == "gemini" else kind
                if "role" in message and role != implied_role:
                    continue
                role = implied_role
            if role in CHAT_ROLES:
                yield line, role, _message_text(message.get("content"))
        except Invalid as exc:
            raise Invalid(f"JSON 第 {line} 行：{exc}") from None


def _records(path, text):
    if Path(path).suffix.lower() == ".jsonl":
        return _jsonl(text)
    if text.lstrip().startswith("{"):
        try:
            document = parse_json(text)
        except Invalid:
            return _jsonl(text)
        if "messages" in document:
            return _messages_json(text, document["messages"])
        return _jsonl(text)
    return _plain_records(text)


def _plain_records(text):
    for line, role, value in _plain(text):
        try:
            yield line, role, _message_text(value)
        except Invalid as exc:
            raise Invalid(f"第 {line} 行：{exc}") from None


def evidence_from(path):
    text = read_text(path)
    evidence = []
    for line, role, value in _records(path, text):
        value = clean(value)
        if not value:
            continue
        evidence.append({"id": f"m{len(evidence) + 1}", "line": line, "role": role, "text": value})
    require(any(e["role"] == "user" for e in evidence), "找不到可用的用户消息，请选取包含用户发言的对话")
    return evidence


def draft(path, name):
    evidence = evidence_from(path)
    rules = []
    for msg in evidence:
        if msg["role"] != "user":
            continue
        rules.append({
            "id": f"r{len(rules) + 1}", "source": msg["id"],
            "scope": "review", "text": msg["text"],
        })
    return {
        "format": "chat2flow/1", "name": name, "description": "",
        "inputs": {}, "dependencies": [], "steps": [], "acceptance": [],
        "evidence": evidence, "rules": rules, "policy": [], "cases": [],
    }
