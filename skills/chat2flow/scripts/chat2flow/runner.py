"""Chat2Flow's standalone JSON decision runner. Python 3.10+, stdlib only.

The exported copy reads just the adjacent policy and the selected JSON input.
No expression evaluator, command execution, network access or plugins.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

MAX_BYTES = 32 * 1024 * 1024
TYPES = ("string", "integer", "count", "number", "boolean", "strings")


class Invalid(ValueError):
    """Invalid workflow or data."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def keys(obj, required, path):
    require(isinstance(obj, dict), f"{path} 必须是对象")
    missing, extra = set(required) - obj.keys(), obj.keys() - set(required)
    require(not missing, f"{path} 缺少字段 {', '.join(sorted(missing))}")
    require(not extra, f"{path} 有未知字段 {', '.join(sorted(extra))}")


def nonempty(value, path):
    require(isinstance(value, str) and value.strip(), f"{path} 需要非空文本")


def read_text(path):
    path = Path(path)
    require(path.is_file(), f"请选择一个文件：{path}")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "文件超过 32 MiB，请先截取相关的会话或输入")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid(f"{path.name} 需要使用 UTF-8 编码") from None


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "JSON 包含重复字段")
        result[key] = value
    return result


def _number(raw):
    value = float(raw)
    require(math.isfinite(value), "JSON 包含非有限数值")
    return value


def parse_json(text):
    try:
        obj = json.loads(text, object_pairs_hook=_pairs, parse_constant=_number, parse_float=_number)
        json.dumps(obj, ensure_ascii=False).encode("utf-8")
        return obj
    except json.JSONDecodeError as exc:
        raise Invalid(f"JSON 语法错误，第 {exc.lineno} 行第 {exc.colno} 列") from None
    except (RecursionError, UnicodeError):
        raise Invalid("JSON 嵌套过深或含有无效字符") from None


def load_json(path):
    return parse_json(read_text(path))


def typed(value, kind):
    if kind == "count":
        return type(value) is int and value >= 0
    if kind == "strings":
        return isinstance(value, list) and all(isinstance(s, str) for s in value)
    return type(value) in {
        "string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,)
    }[kind]


def validate_inputs(inputs):
    require(isinstance(inputs, dict) and inputs, "inputs 需要至少一个参数")
    for name, kind in inputs.items():
        require(re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name), f"输入字段名无效：{name}")
        require(kind in TYPES, f"{name} 的类型应取自 {', '.join(TYPES)}")


def _operator(spec):
    if not isinstance(spec, dict):
        return "eq", spec
    require(len(spec) == 1, "每个条件只允许一个操作符")
    return next(iter(spec.items()))


def validate_policy(inputs, policy):
    validate_inputs(inputs)
    require(isinstance(policy, list) and len(policy) >= 2, "自动判断至少需要一个分支和一个兜底分支")
    for index, branch in enumerate(policy):
        where = f"policy[{index}]"
        keys(branch, {"rule", "when", "then"}, where)
        nonempty(branch["rule"], where + ".rule")
        when, then = branch["when"], branch["then"]
        require(isinstance(when, dict), where + ".when 需要对象")
        require((not when) == (index == len(policy) - 1), "仅最后一条分支的 when 必须为空对象")
        for name, spec in when.items():
            require(name in inputs, f"{where} 未声明输入 {name}")
            kind = inputs[name]
            op, rhs = _operator(spec)
            if op in ("eq", "ne"):
                good = typed(rhs, kind)
            elif op in ("lt", "lte", "gt", "gte"):
                good = kind in ("integer", "count", "number") and typed(rhs, kind)
            elif op == "in":
                good = isinstance(rhs, list) and rhs and all(typed(v, kind) for v in rhs)
            elif op == "contains":
                good = kind in ("strings", "string") and isinstance(rhs, str)
            else:
                raise Invalid(f"{where} 不支持操作符 {op}")
            require(good, f"{where} 中 {name} 的比较值与 {kind} 不匹配")
        require(isinstance(then, dict) and then, where + ".then 需要非空对象")
        for name, value in then.items():
            nonempty(name, "输出字段名")
            if isinstance(value, dict):
                keys(value, {"$input"}, where + ".then")
                ref = value["$input"]
                require(isinstance(ref, str) and ref in inputs, f"{where} 输出引用了未知输入")
            else:
                require(type(value) in (str, bool, float, int), f"{where} 输出应为标量或输入引用")


def _matches(left, spec):
    op, right = _operator(spec)
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "lt":
        return left < right
    if op == "lte":
        return left <= right
    if op == "gt":
        return left > right
    if op == "gte":
        return left >= right
    if op == "in":
        return left in right
    if op == "contains":
        return right in left
    raise Invalid("未知条件")


def decide(inputs, policy, data):
    """Evaluate a validated policy. Return the matched branch index and JSON result."""
    keys(data, inputs, "input")
    for name, kind in inputs.items():
        require(typed(data[name], kind), f"input.{name} 需要 {kind}")
    for index, branch in enumerate(policy):
        if all(_matches(data[key], spec) for key, spec in branch["when"].items()):
            return index, {
                k: data[v["$input"]] if isinstance(v, dict) else v
                for k, v in branch["then"].items()
            }
    raise Invalid("缺少兜底分支")


def matching_branches(policy, data):
    """Explain precedence after decide has validated the input. Exclude the fallback."""
    return [{"branch": i + 1, "rule": branch["rule"]}
            for i, branch in enumerate(policy) if branch["when"]
            and all(_matches(data[key], spec) for key, spec in branch["when"].items())]


def main():
    parser = argparse.ArgumentParser(description="根据本地 JSON 输入生成决策预览，不执行外部操作")
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        plan = load_json(Path(__file__).with_name("policy.json"))
        keys(plan, {"inputs", "policy"}, "policy.json")
        validate_policy(plan["inputs"], plan["policy"])
        _, result = decide(plan["inputs"], plan["policy"], load_json(args.input))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        print(f"输入或规则错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
