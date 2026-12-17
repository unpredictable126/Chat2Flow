"""A separate, write-once copy of expectations the user chose to keep."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path

from .runner import keys, load_json, require
from .storage import as_json, write_new
from .workflow import canonical, check, validate_name


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def baseline_path(directory, name):
    validate_name(name)
    return Path(directory) / f"{name}.baseline.json"


def load_baseline(directory, name, explicit=None):
    local = baseline_path(directory, name)
    paths = [local] if local.exists() or local.is_symlink() else []
    if explicit is not None and Path(explicit) not in paths:
        paths.append(Path(explicit))
    result = None
    for path in paths:
        require(not path.is_symlink(), "固定验收文件不能是符号链接")
        data = load_json(path)
        keys(data, {"format", "name", "inputs", "cases", "sha256"}, "baseline")
        require(data["format"] == "chat2flow/baseline/1" and data["name"] == name,
                "固定验收文件版本或工作流名称不匹配")
        digest = fingerprint({k: v for k, v in data.items() if k != "sha256"})
        require(data["sha256"] == digest, "固定验收文件内容已变化，请核对保留的版本")
        require(result is None or result["sha256"] == digest, "指定的验收文件与同目录的固定预期冲突")
        result = data
    return result


def freeze(flow, extra, directory, *, only_external=False):
    """Only explicit user action should create a new set of reference answers."""
    check(flow, None if only_external else extra)
    require(flow["policy"], "指引型工作流请使用人工验收清单，无法固定自动用例")
    require(not only_external or extra, "仅固定外部用例时，请用 --cases 指定已核对的预期")
    cases = []
    # A selected subset can overlap built-in examples. It is a separate
    # reference set, never counted as additional scenario coverage.
    groups = [("外部", extra or [])] if only_external else [("回归", flow["cases"]), ("外部", extra or [])]
    for label, group in groups:
        for case in group:
            keys(case, {"name", "input", "expect"}, "待固定用例")
            require(isinstance(case["name"], str) and case["name"].strip() == case["name"]
                    and case["name"], "待固定用例需要名称")
            cases.append({**case, "name": f"{label} · {case['name']}"})
    frozen = copy.deepcopy({"format": "chat2flow/baseline/1", "name": flow["name"],
                            "inputs": flow["inputs"], "cases": cases})
    frozen["sha256"] = fingerprint(frozen)
    check(flow, baseline=frozen)
    path = baseline_path(directory, flow["name"])
    write_new(path, as_json(frozen))
    return path, frozen


def carry_baseline(directory, baseline):
    """A newly saved revision inherits the pin, including across directories."""
    if baseline is None:
        return
    old = load_baseline(directory, baseline["name"])
    if old is not None:
        require(old["sha256"] == baseline["sha256"], "目标目录中已有不同的固定预期")
        return
    write_new(baseline_path(directory, baseline["name"]), as_json(baseline))
