"""One HTML editor for offline review and the optional loopback session."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from .baseline import fingerprint
from .report import _masked
from .revisions import EDITABLE, comparison
from .runner import Invalid, decide, matching_branches, validate_policy
from .workflow import canonical, check, reviewable


def _asset(name):
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


def model(flow, extra=None, *, baseline=None, verified=False):
    evidence = reviewable(flow)
    data = {key: flow[key] for key in EDITABLE}
    # Omit unrelated turns and never include the underlying transcript or file paths.
    messages = {k: e for k, e in evidence.items() if e["role"] == "user"}
    visible = _masked(data)
    return {"name": flow["name"], "base": fingerprint(flow), "fields": visible,
            "evidence": _masked(messages), "verified": verified,
            "locked": [k for k in data if visible[k] != data[k]],
            "frozen": len((baseline or {}).get("cases", []))}


def inspect_flow(original, flow, extra, baseline):
    result = {"ok": False, "tested": [], "diff": None}
    try:
        result["status"] = check(flow, extra, baseline=baseline)
        result["ok"] = True
    except Invalid as exc:
        result["status"] = str(exc)
    try:
        result["diff"] = comparison(original, flow, baseline=baseline, extra=extra)
    except Invalid as exc:
        result["diffError"] = str(exc)
    if flow["policy"]:
        try:
            validate_policy(flow["inputs"], flow["policy"])
            for origin, cases in (("回归", flow["cases"]), ("外部", extra or []),
                                  ("固定", (baseline or {}).get("cases", []))):
                for case in cases:
                    if not isinstance(case, dict) or not {"input", "name", "expect"} <= case.keys():
                        continue
                    index, actual = decide(flow["inputs"], flow["policy"], case["input"])
                    result["tested"].append({"origin": origin, "name": case["name"],
                                             "rule": flow["policy"][index]["rule"],
                                             "matches": matching_branches(flow["policy"], case["input"]),
                                             "ok": canonical(actual) == canonical(case["expect"]),
                                             "input": case["input"], "expect": case["expect"], "actual": actual})
        except Invalid as exc:
            result["testError"] = str(exc)
    return _masked(result)


def content_policy(*, live):
    script = _asset("editor.js")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode("ascii")
    connect = "'self'" if live else "'none'"
    return (f"default-src 'none'; base-uri 'none'; form-action 'none'; connect-src {connect}; "
            f"script-src 'sha256-{digest}'; style-src 'unsafe-inline'; img-src data:")


def editor_page(flow, extra=None, *, baseline=None, verified=False, live=False):
    data = model(flow, extra, baseline=baseline, verified=verified)
    data["live"] = live
    data["state"] = inspect_flow(flow, flow, extra, baseline)
    serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    serialized = serialized.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    page = (_asset("editor.html").replace("{{policy}}", content_policy(live=live))
            .replace("{{css}}", _asset("editor.css")).replace("{{script}}", _asset("editor.js")))
    return page.replace("{{data}}", serialized)
