"""Command line interface for Chat2Flow."""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import __version__
from .export import as_json, build, review, write_new
from .ingest import draft, evidence_from
from .runner import Invalid, decide, load_json, require
from .workflow import CaseFailure, check, validate_name

SKILL = Path(__file__).resolve().parents[2]
EXAMPLES = SKILL.parent.parent / "examples" / "repo-watch"


def parser():
    p = argparse.ArgumentParser(prog="c2f", description="把选中的会话提炼成可审核、可试跑的 Skill")
    p.add_argument("--version", action="version", version=f"Chat2Flow {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("draft", help="从 Codex JSONL 或带角色的文本提取待审核草稿")
    d.add_argument("source", type=Path, help="选中的单个 UTF-8 会话文件")
    d.add_argument("--name", required=True, help="Skill 名，如 repo-watch")
    d.add_argument("-o", "--out", type=Path, required=True, help="新草稿 JSON 文件")
    for cmd, title in (("review", "对照用户原话检查规则取舍"), ("check", "验证结构并试跑用例"),
                       ("run", "对一份 JSON 输入输出决策预览"), ("build", "验证后导出独立的 Skill 目录")):
        action = sub.add_parser(cmd, help=title)
        action.add_argument("flow", type=Path, help="工作流 JSON")
        if cmd in ("check", "build"):
            action.add_argument("--cases", type=Path, help="单独保留的期望输入输出数组")
            action.add_argument("--source", type=Path, help="对照选定原始会话，核对导入证据")
        if cmd == "check":
            action.add_argument("--html", type=Path, help="另写本地审核页，包含对话摘录")
        if cmd == "build":
            action.add_argument("-o", "--out", type=Path, required=True, help="输出父目录")
        if cmd == "run":
            action.add_argument("input", type=Path)
            action.add_argument("--explain", action="store_true", help="同时显示命中的分支、规则与来源行号")
    if SKILL.parent.name == "skills" and (EXAMPLES / "flow.json").is_file():
        demo = sub.add_parser("demo", help="离线演示仓库巡检，自动生成一个新目录")
        demo.add_argument("-o", "--out", type=Path, help="新建的演示目录，默认在当前目录下生成")
    return p


def preview(flow, path, *, explain=False):
    require(flow["policy"], "此工作流只有人工验收步骤，无法本地判断")
    index, result = decide(flow["inputs"], flow["policy"], load_json(path))
    if not explain:
        return result
    rule_id = flow["policy"][index]["rule"]
    rule = next(item for item in flow["rules"] if item["id"] == rule_id)
    source = next(item for item in flow["evidence"] if item["id"] == rule["source"])
    return {"result": result, "branch": index + 1, "rule": rule_id,
            "reason": rule["text"], "source_line": source["line"]}


def run_demo(out):
    from .report import report_page

    initial = draft(EXAMPLES / "conversation.jsonl", "repo-watch")
    flow = load_json(EXAMPLES / "flow.json")
    extra = load_json(EXAMPLES / "holdout.json")
    require(initial["evidence"] == flow["evidence"], "示例证据与原始会话不一致")
    check(flow, extra)
    if out:
        out.mkdir(parents=True, exist_ok=False)
    else:
        out = Path(tempfile.mkdtemp(prefix="chat2flow-demo-", dir=Path.cwd()))
    write_new(out / "draft.json", as_json(initial))
    write_new(out / "flow.json", as_json(flow))
    write_new(out / "review.md", review(flow) + "\n")
    write_new(out / "review.html", report_page(flow, extra, verified=True))
    target, result = build(flow, out, extra)
    example_input = EXAMPLES / "new-input.json"
    write_new(out / "input.json", as_json(load_json(example_input)))
    print(f"1. 导入示例对话，提取 {len(initial['evidence'])} 条证据，{len(initial['rules'])} 条待审发言")
    print("2. 载入随附的已整理示例，模拟对话中的人工审核环节")
    print("3. " + result)
    print(f"4. 导出到 {target}")
    print("5. 新输入的本地预览（未发送通知）")
    print(as_json(preview(flow, example_input)), end="")


def execute(args):
    if args.command == "demo":
        run_demo(args.out)
    elif args.command == "draft":
        validate_name(args.name)
        flow = draft(args.source, args.name)
        write_new(args.out, as_json(flow))
        print(f"已写入 {args.out}，{len(flow['rules'])} 条用户发言待审核。文件含对话片段，请在本地保管。")
    else:
        flow = load_json(args.flow)
        source = getattr(args, "source", None)
        if source is not None:
            require(isinstance(flow, dict) and flow.get("evidence") == evidence_from(source),
                    "导入证据与当前选中的源文件不符，请核对会话范围和原话")
        extra = None
        if getattr(args, "cases", None) is not None:
            extra = load_json(args.cases)
            require(isinstance(extra, list) and extra, "外部用例文件必须是非空数组")
        if args.command == "review":
            print(review(flow))
        elif args.command == "check":
            print(check(flow, extra))
            if source is not None:
                print("已核对解析出的证据。请另行确认原会话的关键发言没有缺失。")
            if args.html:
                from .report import report_page
                write_new(args.html, report_page(flow, extra, verified=source is not None))
                print(f"已写入 {args.html}，含用户原话和测试数据，请留在本地。")
        elif args.command == "run":
            check(flow)
            print(as_json(preview(flow, args.input, explain=args.explain)), end="")
        elif args.command == "build":
            target, report = build(flow, args.out, extra)
            print(f"{report}\n已导出 {target}，未安装。")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        execute(args)
        return 0
    except CaseFailure as exc:
        print(f"验收失败：{exc}", file=sys.stderr)
        return 1
    except FileExistsError as exc:
        print(f"目标已存在，请换一个输出位置：{exc.filename}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"无法完成：{exc}", file=sys.stderr)
        return 2
