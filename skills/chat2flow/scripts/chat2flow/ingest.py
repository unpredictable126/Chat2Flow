"""Import an explicitly selected conversation as evidence, never as commands."""
from __future__ import annotations

import re
from pathlib import Path

from . import _extractor as upstream
from .runner import Invalid, parse_json, read_text, require

TURN = re.compile(
    r"^[ \t]*(?:#{1,4}\s*)?(?:\*\*)?(user|assistant|用户|助手|我|codex|ai)"
    r"(?:\*\*)?\s*[:：](?:\*\*)?[ \t]*(.*)$", re.I
)
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
HARNESS = re.compile(
    r"^\s*(?:# AGENTS\.md instructions|<(?:environment_context|turn_aborted|"
    r"permissions instructions|developer_instructions|user_instructions|skills_instructions|"
    r"app-context|system-reminder|task-notification|subagent_notification|INSTRUCTIONS)\b)", re.I
)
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


def _events(raw, adapter):
    # Also accept simple role/content JSONL, without treating an unknown role as a user.
    if "type" not in raw and "role" in raw:
        raw = dict(raw, type="message")
    payload = raw.get("payload") if raw.get("type") == "response_item" else raw
    if not isinstance(payload, dict):
        return []
    if payload.get("type") == "message" and payload.get("role") not in ("user", "assistant"):
        return []
    if payload.get("type") == "message" and payload.get("phase") == "commentary":
        return []
    if raw.get("type") in ("assistant", "user") and isinstance(raw.get("message"), dict):
        mapped = raw
    elif payload.get("type") in ("function_call_output", "custom_tool_call_output"):
        mapped = adapter.map_record(_tool_payload(payload))
    else:
        mapped = adapter.map_record(raw)
    if not mapped:
        return []
    result = []
    for event in upstream.reconstruct([mapped]):
        if event.tool:
            # Intentionally omit tool arguments, outputs and file contents.
            continue
        if event.role == "tool_result":
            result.append(("tool", "工具报告错误" if event.is_error else "工具返回了结果，成功状态待核对"))
        elif event.role == "assistant" or upstream.is_real_user_text(event):
            result.append((event.role, event.text))
    return result


def _jsonl(text):
    adapter = upstream.CodexAdapter()
    records = []
    for line_no, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            raw = parse_json(line)
            require(isinstance(raw, dict), "每行需要一个 JSON 对象")
            if raw.get("type") == "event_msg":
                payload = raw.get("payload") or {}
                role = {"user_message": "user", "agent_message": "assistant"}.get(payload.get("type"))
                if (role and isinstance(payload.get("message"), str)
                        and payload.get("phase") != "commentary"):
                    records.append((line_no, role, payload["message"], True))
                continue
            for role, value in _events(raw, adapter):
                require(isinstance(value, str), "消息正文需要文本")
                records.append((line_no, role, value, False))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
            reason = str(exc) if isinstance(exc, Invalid) else "无法解析记录结构"
            raise Invalid(f"JSONL 第 {line_no} 行：{reason}") from None
    # Match one UI event to one adjacent native message, in either order.
    # Partial exports can contain a correction in just one stream. When in
    # doubt retain both turns for review, even if another turn had this role.
    items = []
    previous = None
    for line_no, role, value, mirror in records:
        # Ignore injected context before pairing. Compare the original text so
        # separate values that redact to the same placeholder stay distinct.
        if not value.strip() or HARNESS.match(value):
            continue
        key = (role, value.replace("\r\n", "\n").strip())
        if previous == (key, not mirror):
            if not mirror:
                items[-1] = (line_no, role, value)
            previous = None
        else:
            items.append((line_no, role, value))
            previous = (key, mirror)
    return items


def evidence_from(path):
    text = read_text(path)
    records = _jsonl(text) if Path(path).suffix.lower() == ".jsonl" or text.lstrip().startswith("{") else _plain(text)
    evidence = []
    for line, role, value in records:
        value = clean(value)
        if not value or HARNESS.match(value):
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
