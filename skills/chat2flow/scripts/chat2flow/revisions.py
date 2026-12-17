"""Draft-only edits, recorded user amendments and input-by-input comparisons."""
from __future__ import annotations

import copy
import re

from .baseline import fingerprint
from .ingest import clean
from .runner import decide, keys, nonempty, require, validate_policy
from .workflow import SCOPES, canonical, reviewable

EDITABLE = ("description", "rules", "dependencies", "steps", "acceptance", "inputs", "policy", "cases")
LABELS = {"description": "任务说明", "steps": "执行步骤", "dependencies": "依赖",
          "acceptance": "验收标准", "inputs": "输入", "policy": "判断分支", "cases": "回归用例"}
SCOPE_WORDS = {
    "复用": "keep", "永久保留": "keep", "保留": "keep", "长期保留": "keep", "keep": "keep",
    "仅本次": "once", "仅限本次": "once", "只用一次": "once", "once": "once",
    "否决": "reject", "已否决": "reject", "排除": "reject", "reject": "reject",
    "待确认": "review", "待审核": "review", "review": "review",
}
SCOPE = re.compile(
    r"(?:请\s*)?(?:把|将|set\s+)?\s*(?:规则\s*)?"
    r"(?:(?P<id>[a-z][a-z0-9_-]*)|第\s*(?P<index>\d+|[一二三四五六七八九十])\s*条(?:规则)?)"
    r"\s*(?:修改为|改成|改为|设为|标为|标记为|设置为|to\s+|as\s+)?\s*"
    r"(?P<scope>" + "|".join(SCOPE_WORDS) + r")[。.!！]?", re.I)
LIMIT = re.compile(
    r"(?:请\s*)?(?:把|将)?\s*(?P<field>[a-z][a-z0-9_]*)\s*(?:的)?(?:阈值)?\s*"
    r"(?:改为|改成|设为|设置为)\s*(?P<op>至少|不低于|超过|大于|至多|不超过|小于|低于|>=|<=|>|<)"
    r"\s*(?P<value>-?\d{1,15})(?:\s*个)?[。.!！]?", re.I)
LIMIT_EN = re.compile(
    r"(?:set|change)\s+(?:the\s+)?(?P<field>[a-z][a-z0-9_]*)(?:\s+threshold)?\s+to\s+"
    r"(?P<op>at least|more than|at most|less than|>=|<=|>|<)\s*(?P<value>-?\d{1,15})[.!]?", re.I)
OPS = {"至少": "gte", "不低于": "gte", ">=": "gte", "超过": "gt", "大于": "gt", ">": "gt",
       "至多": "lte", "不超过": "lte", "<=": "lte", "小于": "lt", "低于": "lt", "<": "lt",
       "at least": "gte", "more than": "gt", "at most": "lte", "less than": "lt"}
PREVIEW_ONLY = re.compile(
    r"(?:请)?(?:先)?(?:让我)?(?:看看|看一下|显示|展示|预览|对比)(?:会有)?(?:哪些|一下|修改前后的|新旧)?"
    r"(?:行为变化|行为差异|影响|变化|差异|结果)|(?:别|不要|不)(?:覆盖|改动)(?:原版|旧版|原文件|旧文件)|"
    r"只(?:做|要)?预览")


def _instruction(text):
    """Only remove optional preview instructions, never a second behavioral condition."""
    parts = re.split(r"[，,；;。]\s*", text.rstrip("。！!"))
    if len(parts) > 1 and all(PREVIEW_ONLY.fullmatch(s.strip()) for s in parts[1:]):
        return parts[0].strip()
    return text


def _next_id(prefix, used):
    number = len(used) + 1
    while f"{prefix}{number}" in used:
        number += 1
    return f"{prefix}{number}"


def request_edit(flow, request):
    """Resolve a small exact grammar. Free text remains a pending, sourced request."""
    reviewable(flow)
    nonempty(request, "修改要求")
    request = clean(request)
    nonempty(request, "修改要求")
    result = copy.deepcopy(flow)
    rules = result["rules"]
    instruction = _instruction(request)
    match = SCOPE.fullmatch(instruction)
    if match:
        if match["id"]:
            target = next((r for r in rules if r["id"] == match["id"].lower()), None)
            require(target is not None, "未找到指定的规则 ID")
        else:
            index = match["index"]
            n = int(index) if index.isdecimal() else "一二三四五六七八九十".index(index) + 1
            require(1 <= n <= len(rules), "规则序号超出范围")
            target = rules[n - 1]
        target["scope"] = SCOPE_WORDS[match["scope"].lower()]
        return result, f"{target['id']} 已改为{SCOPES[target['scope']]}。请核对引用它的判断分支。"

    notes = result.setdefault("amendments", [])
    note_id = _next_id("a", {e["id"] for e in result["evidence"] + notes if e["id"].startswith("a")})
    rule_id = _next_id("r", {r["id"] for r in rules})
    notes.append({"id": note_id, "text": request})
    rules.append({"id": rule_id, "source": note_id, "scope": "review", "text": request})

    match = LIMIT.fullmatch(instruction) or LIMIT_EN.fullmatch(instruction)
    if match and result["policy"]:
        validate_policy(result["inputs"], result["policy"])
        field, value = match["field"].lower(), int(match["value"])
        candidates = [b for b in result["policy"] if field in b["when"]]
        if len(candidates) == 1 and result["inputs"][field] in ("count", "integer", "number"):
            branch = candidates[0]
            old = branch["when"][field]
            if isinstance(old, dict) and next(iter(old)) in ("lt", "lte", "gt", "gte"):
                old_id = branch["rule"]
                branch["when"][field] = {OPS[match["op"].lower()]: value}
                branch["rule"] = rule_id
                validate_policy(result["inputs"], result["policy"])
                previous = next((r for r in rules if r["id"] == old_id), None)
                require(previous is not None, "原分支引用的规则不存在")
                still_used = any(b["rule"] == old_id for b in result["policy"])
                previous["scope"] = "review" if still_used else "reject"
                return result, (f"已试改 {field} 的判断条件。请复核 {old_id}、{rule_id} 和验收标准。"
                                "原用例没有改动。")
    return result, f"已记录为 {rule_id}，待确认。请让当前 AI 补全规则、步骤和用例，判断逻辑尚未改变。"


def apply_patch(flow, patch):
    """Apply only edits to the selected version. The browser cannot supply evidence or paths."""
    keys(patch, {"format", "base", "changes"}, "修改文件")
    require(patch["format"] == "chat2flow/edit/1" and patch["base"] == fingerprint(flow),
            "修改文件与原工作流版本不一致，请重新打开原版本")
    edits = patch["changes"]
    require(isinstance(edits, dict) and set(edits) <= set(EDITABLE), "有不可编辑的字段")
    result = {**flow, **edits}
    reviewable(result)
    originals = {r["id"]: r["source"] for r in flow["rules"]}
    after = {r["id"]: r["source"] for r in result["rules"]}
    require(all(after.get(k) == v for k, v in originals.items()), "原始规则不可删除或更换出处，请标记为否决")
    return result


def comparison(before, after, *, baseline=None, extra=None):
    """Include observed behavior even when regression checks would block export."""
    reviewable(before)
    reviewable(after)
    require(before["name"] == after["name"], "只能比较同名工作流")
    rules = {r["id"]: r for r in before["rules"]}
    latest = {r["id"]: r for r in after["rules"]}
    changes = []
    for key in dict.fromkeys([*rules, *latest]):
        old, new = rules.get(key), latest.get(key)
        if old != new:
            changes.append({"id": key, "before": old, "after": new})
    fields = [LABELS[key] for key in LABELS if canonical(before[key]) != canonical(after[key])]
    if before["evidence"] != after["evidence"]:
        fields.append("源证据")
    if before.get("amendments") != after.get("amendments"):
        fields.append("本地修改记录")
    report = {"rules": changes, "fields": fields, "compared": 0, "outcomes": [], "note": ""}
    pending_notes = {e["id"] for e in after.get("amendments", [])}
    if (canonical(before["policy"]) == canonical(after["policy"]) and
            any(r["source"] in pending_notes and r["scope"] == "review" for r in after["rules"])):
        report["note"] = "新要求尚未落实到判断条件，暂不能预览修改后的行为。请先完善待确认项。"
        return report
    if not before["policy"] or not after["policy"]:
        report["note"] = "有版本未设置自动判断，请人工核对步骤和验收标准。"
        return report
    if before["inputs"] != after["inputs"]:
        report["note"] = "输入定义已改变，需先迁移用例，未比较行为。"
        return report
    for version in (before, after):
        validate_policy(version["inputs"], version["policy"])
    tested = set()
    groups = ((baseline or {}).get("cases", []), before["cases"], after["cases"], extra or [])
    for group in groups:
        for case in group:
            keys(case, {"name", "input", "expect"}, "对比用例")
            nonempty(case["name"], "用例名称")
            data = case["input"]
            key = canonical(data)
            if key in tested:
                continue
            tested.add(key)
            results = [decide(v["inputs"], v["policy"], data)[1] for v in (before, after)]
            if canonical(results[0]) != canonical(results[1]):
                report["outcomes"].append({"name": case["name"], "input": data,
                                           "before": results[0], "after": results[1]})
    report["compared"] = len(tested)
    return report


def describe(report):
    def rule_text(item):
        return f"{SCOPES[item['scope']]} · {item['text']}" if item else "无"
    rows = [f"规则变化 {len(report['rules'])} 条，其他变化：" + ("、".join(report["fields"]) or "无")]
    rows += [f"{r['id']}  {rule_text(r['before'])} → {rule_text(r['after'])}" for r in report["rules"]]
    rows.append(report["note"] or f"比较 {report['compared']} 组输入，{len(report['outcomes'])} 组结果改变")
    for outcome in report["outcomes"]:
        rows.append(f"{outcome['name']}  {canonical(outcome['before'])} → {canonical(outcome['after'])}")
    return "\n".join(rows)
