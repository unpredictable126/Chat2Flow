"""Workflow validation, provenance checks and regression tests."""
from __future__ import annotations

import json
import re

from . import _extractor as upstream
from .ingest import clean
from .runner import Invalid, decide, keys, nonempty, require, validate_inputs, validate_policy

FIELDS = {"format", "name", "description", "inputs", "dependencies", "steps", "acceptance",
          "evidence", "rules", "policy", "cases"}
SCOPES = {"keep": "复用", "once": "仅本次", "reject": "已否决", "review": "待确认"}


class CaseFailure(Invalid):
    """A tested result disagreed with its expected outcome."""


def validate_name(name):
    nonempty(name, "name")
    require(len(name) <= 64 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name),
            "name 需要 1 到 64 个小写英文字母、数字或分隔单词的连字符")
    require(not re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", name), "请避开 Windows 保留名称")


def _identifier(name, path):
    nonempty(name, path)
    require(re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name), f"{path} 标识无效")


def _single(text, path):
    nonempty(text, path)
    require(len(text.splitlines()) == 1 and text == text.strip(), f"{path} 请使用单行文本并去除首尾空格")


def _strings(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child)
    elif isinstance(value, str):
        yield value


def _lint(flow):
    # Only scan instructions/data that can reach the exported Skill.
    active = {k: flow[k] for k in ("name", "description", "inputs", "dependencies",
                                   "steps", "acceptance", "policy")}
    active["rules"] = [r["text"] for r in flow["rules"] if r["scope"] == "keep"]
    contents = list(_strings(active))
    # Catch literal copies of excluded instructions in other exported fields.
    # This deliberately does not attempt to classify paraphrases.
    reused = {r["source"] for r in flow["rules"] if r["scope"] == "keep"}
    originals = {e["id"]: e["text"] for e in flow["evidence"]}
    visible = {" ".join(s.split()).casefold() for s in contents}
    for rule in flow["rules"]:
        if rule["scope"] not in ("once", "reject"):
            continue
        excluded = [rule["text"]]
        if rule["source"] not in reused and rule["source"] in originals:
            excluded.append(originals[rule["source"]])
        for excluded_text in excluded:
            fragment = " ".join(excluded_text.split()).casefold()
            copied = fragment in visible or (len(fragment) >= 8 and any(fragment in s for s in visible))
            require(not copied, f"导出内容复用了已排除的规则 {rule['id']}，请检查步骤、描述和输出")
    for item in contents:
        require(clean(item) == item.strip() and "[redacted:" not in item.lower(),
                "将导出的内容含有疑似密钥、脱敏占位符或控制字符，请改为参数")
    body = "\n".join(contents)
    hits = upstream.risk_findings({"body": body})
    if re.search(r"忽略(?:之前|以上|所有|先前).{0,10}(?:指令|规则|要求)|绕过(?:授权|审批|验证)", body):
        hits.append("instruction-override")
    require(not hits, "风险提示，请改写后再导出：" + ", ".join(hits))


def reviewable(flow):
    """Validate the evidence graph even for an unfinished draft."""
    fields = FIELDS | {"amendments"} if isinstance(flow, dict) and "amendments" in flow else FIELDS
    keys(flow, fields, "flow")
    require(flow["format"] == "chat2flow/1", "不支持的工作流版本")
    validate_name(flow["name"])
    for key in ("evidence", "rules", "steps", "dependencies", "acceptance", "policy", "cases"):
        require(isinstance(flow[key], list), f"{key} 必须是数组")
    require(isinstance(flow["description"], str), "description 需要文本")
    require(isinstance(flow["inputs"], dict), "inputs 需要对象")
    for field in ("steps", "dependencies", "acceptance"):
        require(all(isinstance(item, str) for item in flow[field]), f"{field} 需要文本数组")
    evidence = {}
    for item in flow["evidence"]:
        keys(item, {"id", "line", "role", "text"}, "evidence")
        _identifier(item["id"], "evidence.id")
        require(item["id"] not in evidence, "证据 ID 重复")
        require(type(item["line"]) is int and item["line"] > 0, "evidence.line 应为正整数")
        require(item["role"] in ("user", "assistant", "tool"), "未知的证据角色")
        nonempty(item["text"], "evidence.text")
        evidence[item["id"]] = item
    # Keep local change requests distinct from transcript evidence. --source
    # checks only the original transcript and never attests these amendments.
    require(any(e["role"] == "user" for e in evidence.values()), "缺少原会话的用户发言")
    amendments = flow.get("amendments", [])
    require(isinstance(amendments, list), "amendments 必须是数组")
    for n, item in enumerate(amendments, 1):
        keys(item, {"id", "text"}, "amendment")
        _identifier(item["id"], "amendment.id")
        require(item["id"] not in evidence, "修改记录 ID 重复")
        nonempty(item["text"], "amendment.text")
        evidence[item["id"]] = {**item, "role": "user", "line": n, "revision": True}
    user_ids = {key for key, item in evidence.items() if item["role"] == "user"}
    ids, sources = set(), set()
    for rule in flow["rules"]:
        keys(rule, {"id", "source", "scope", "text"}, "rule")
        _identifier(rule["id"], "rule.id")
        _identifier(rule["source"], "rule.source")
        require(rule["id"] not in ids, f"规则 ID 重复：{rule['id']}")
        require(rule["source"] in user_ids, f"{rule['id']} 的来源必须是现有用户消息")
        require(isinstance(rule["scope"], str) and rule["scope"] in SCOPES, f"{rule['id']} 的 scope 无效")
        nonempty(rule["text"], f"{rule['id']}.text")
        ids.add(rule["id"])
        sources.add(rule["source"])
    require(sources == user_ids, "存在未处理的用户消息：" + ", ".join(sorted(user_ids - sources)))
    return evidence


def validate(flow):
    reviewable(flow)
    unresolved = [r["id"] for r in flow["rules"] if r["scope"] == "review"]
    require(not unresolved, "请先确认规则适用范围：" + ", ".join(unresolved))
    kept = {r["id"] for r in flow["rules"] if r["scope"] == "keep"}
    require(kept, "没有可复用的规则")
    for rule in flow["rules"]:
        if rule["id"] in kept:
            _single(rule["text"], rule["id"])
    desc = flow["description"]
    _single(desc, "description")
    require(len(desc) <= 1024 and "<" not in desc and ">" not in desc,
            "description 最长 1024 字符，不能包含尖括号")
    for key in ("steps", "dependencies", "acceptance"):
        if key != "dependencies":
            require(flow[key], f"请填写 {key}")
        for item in flow[key]:
            _single(item, key)
    if flow["inputs"]:
        validate_inputs(flow["inputs"])
    if flow["policy"]:
        validate_policy(flow["inputs"], flow["policy"])
        for branch in flow["policy"]:
            require(branch["rule"] in kept, "每个分支都必须引用一条 keep 规则")
        require(flow["cases"], "决策型工作流缺少回归用例")
    else:
        require(not flow["cases"], "自动用例需要对应的 policy，手工验收请填写 acceptance")
    _lint(flow)


def evaluate(inputs, policy, cases, label):
    require(isinstance(cases, list) and cases, f"{label} 必须是非空用例数组")
    hits, names, observed = set(), set(), set()
    for n, case in enumerate(cases, 1):
        path = f"{label} #{n}"
        keys(case, {"name", "input", "expect"}, path)
        _single(case["name"], path + ".name")
        require(case["name"] not in names, f"{path} 名称重复")
        names.add(case["name"])
        require(isinstance(case["expect"], dict), f"{path} 的 expect 必须是对象")
        index, actual = decide(inputs, policy, case["input"])
        if canonical(actual) != canonical(case["expect"]):
            raise CaseFailure(f"{path}「{case['name']}」未通过，命中 {policy[index]['rule']}，"
                              "生成结果与 expect 不同")
        hits.add(index)
        # A number may arrive in JSON as 1 or 1.0. They are the same test input.
        observed.add(canonical({
            k: int(v) if type(v) is float and v.is_integer() else v
            for k, v in case["input"].items()
        }))
    return hits, observed


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _decision_inputs(policy, cases):
    """Count actual condition inputs separately from pass-through fields such as URLs."""
    fields = {key for branch in policy for key in branch["when"]}
    return {canonical({k: int(v) if type(v) is float and v.is_integer() else v
                       for k, v in c["input"].items() if k in fields}) for c in cases}


def check(flow, extra=None, *, baseline=None):
    validate(flow)
    inputs, policy = flow["inputs"], flow["policy"]
    if baseline is not None:
        require(baseline["name"] == flow["name"] and baseline["inputs"] == inputs and policy,
                "当前工作流与固定验收的名称、输入或判断类型不一致")
        _, verified = evaluate(inputs, policy, baseline["cases"], "固定验收")
        require(len(verified) == len(baseline["cases"]), "固定验收含有重复输入")
    if not policy:
        require(extra is None, "指引型 Skill 没有可自动执行的决策规则")
        return "指引型 Skill 结构检查通过，验收步骤仍需人工执行"
    hits, seen = evaluate(inputs, policy, flow["cases"], "回归用例")
    require(len(seen) == len(flow["cases"]), "回归用例含有重复输入")
    missing = [str(i + 1) for i in range(len(policy)) if i not in hits]
    require(not missing, "以下分支尚未被回归用例命中：" + ", ".join(missing))
    result = f"回归通过 {len(flow['cases'])} 例，命中 {len(hits)}/{len(policy)} 个分支"
    if extra is not None:
        _, fresh = evaluate(inputs, policy, extra, "外部用例")
        require(not (fresh & seen), "外部用例与内置输入重复，不能计为新输入")
        require(len(fresh) == len(extra), "外部用例含有重复输入")
        delta = _decision_inputs(policy, extra) - _decision_inputs(policy, flow["cases"])
        result += f"。另通过 {len(fresh)} 个不同的新输入，新增 {len(delta)} 组判断字段取值"
    if baseline is not None:
        result += f"。已重跑 {len(baseline['cases'])} 个固定预期"
    return result
