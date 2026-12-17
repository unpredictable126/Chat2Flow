"""A local, script-free evidence report. All user-controlled text is escaped."""
from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path

from .ingest import SECRET_FIELD, clean, redact
from .runner import decide, matching_branches
from .workflow import SCOPES, canonical, check, reviewable


def text(item):
    return escape(clean(str(item)))


def _details(rule, original):
    label = "本地修改记录" if original.get("revision") else "用户原话"
    return f"""<details class="rule" id="{text(rule['id'])}">
<summary><code>{text(rule['id'])}</code>
<span class="pill {rule['scope']}">{SCOPES[rule['scope']]}</span>
<span>{text(rule['text'])}</span></summary>
<div class="quote"><small>{label} · 第 {original['line']} 行</small>
<blockquote>{text(original['text'])}</blockquote></div></details>"""


def _masked(value, sensitive=False):
    if isinstance(value, dict):
        return {key: _masked(item, sensitive or bool(SECRET_FIELD.search(key)))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_masked(item, sensitive) for item in value]
    if isinstance(value, str):
        return "[redacted:secret]" if sensitive else redact(value)
    return value


def _json(data):
    # Mask before serialization so placeholders cannot break JSON syntax.
    return escape(json.dumps(_masked(data), ensure_ascii=False, indent=2))


def _case(flow, case, label):
    branch, result = decide(flow["inputs"], flow["policy"], case["input"])
    rule_id = text(flow["policy"][branch]["rule"])
    matches = matching_branches(flow["policy"], case["input"])
    numbers = "、".join(str(m["branch"]) for m in matches)
    priority = (f'<p class="quote">分支 {numbers} 同时匹配，采用第 {branch+1} 个分支。</p>'
                if len(matches) > 1 else "")
    return f"""<details class="case"><summary>
<span class="tick">✓<span class="sr">通过</span></span>
<span>{text(case['name'])}</span><small>{label}</small><code>{rule_id}</code></summary>
{priority}<div class="case-grid"><div><small>输入</small><pre>{_json(case['input'])}</pre></div>
<div><small>预期输出</small><pre>{_json(case['expect'])}</pre></div>
<div><small>实际输出</small><pre>{_json(result)}</pre></div></div></details>"""


def report_page(flow, extra=None, *, verified=False, baseline=None):
    check(flow, extra, baseline=baseline)
    style = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    evidence = reviewable(flow)
    rules = flow["rules"]
    kept = sum(r["scope"] == "keep" for r in rules)
    count, branches = len(flow["cases"]) + len(extra or []), len(flow["policy"])
    summary = "决策用例通过" if branches else "结构已核对 · 待人工验收"
    source = "与源文件核对一致" if verified else "仅检查了证据引用"
    if flow.get("amendments"):
        source += " · 本地修改记录另列，未经原文件核对"
    digest = hashlib.sha256(canonical(flow).encode("utf-8")).hexdigest()[:12]
    rows = "".join(_details(r, evidence[r["source"]]) for r in rules)
    steps = "".join(f"<li>{text(s)}</li>" for s in flow["steps"])
    acceptance = "".join(f"<li>{text(s)}</li>" for s in flow["acceptance"])
    tests = "".join(_case(flow, c, "回归") for c in flow["cases"])
    tests += "".join(_case(flow, c, "外部") for c in (extra or []))
    tests += "".join(_case(flow, c, "固定") for c in (baseline or {}).get("cases", []))
    metrics = [("复用规则", f"{kept} / {len(rules)}"), ("排除项", str(len(rules) - kept))]
    if branches:
        metrics += [("命中分支", f"{branches} / {branches}"), ("通过用例", str(count))]
        test_note = f"内置回归 {len(flow['cases'])} 例，另有 {len(extra or [])} 个不同输入。展开查看预期与实际结果。"
        if baseline:
            test_note += f" 独立重跑了 {len(baseline['cases'])} 个固定预期，未重复计入通过用例数。"
    else:
        metrics += [("执行步骤", str(len(flow["steps"]))), ("人工验收项", str(len(flow["acceptance"])))]
        test_note = "这份 Skill 需要人工验收。这里没有执行原任务。"
    stats = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in metrics)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{text(flow['name'])} · Chat2Flow 工作流验收</title><style>{style}</style></head>
<body><header><div><strong><span aria-hidden="true">↳</span> Chat2Flow</strong>
<nav><a href="#rules">规则</a><a href="#steps">执行</a><a href="#cases">验收</a></nav></div></header>
<main><section class="intro">
<div class="eyebrow"><b>工作流验收</b><span>{summary}</span></div>
<h1>{text(flow['name'])}</h1><p>{text(flow['description'])}</p>
<dl>{stats}</dl></section>
<section id="rules"><h2><em>01</em>哪些要求会保留</h2>
<p>展开规则可查看原话。只有标记为「复用」的规则会进入 Skill。</p>
<div class="panel">{rows}</div></section>
<section id="steps"><h2><em>02</em>执行与验收标准</h2>
<div class="split"><article><h3>执行步骤</h3><ol>{steps}</ol></article>
<article><h3>验收条件</h3><ul>{acceptance}</ul></article></div></section>
<section id="cases"><h2><em>03</em>验证结果</h2>
<p>{test_note}</p><div class="panel">{tests}</div>
<aside>此页仅记录本地检查。没有访问实际服务，也没有触发外部操作。请妥善保管其中的对话和测试数据。</aside></section>
<footer><span>证据 · {source}</span><code>SHA-256 · {digest}…</code></footer></main>
</body></html>
"""
