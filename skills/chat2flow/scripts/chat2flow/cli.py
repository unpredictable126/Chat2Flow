"""Command line interface for Chat2Flow."""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import __version__
from .baseline import carry_baseline, freeze, load_baseline
from .export import build, review
from .ingest import draft, evidence_from
from .revisions import apply_patch, comparison, describe, request_edit
from .runner import Invalid, decide, load_json, matching_branches, read_text, require
from .storage import as_json, prepare, private_root, write_new
from .workflow import CaseFailure, check, reviewable, validate_name

SKILL = Path(__file__).resolve().parents[2]
EXAMPLES = SKILL.parent.parent / "examples"


def parser():
    p = argparse.ArgumentParser(prog="c2f", description="把选中的会话提炼成可审核、可试跑的 Skill")
    p.add_argument("--version", action="version", version=f"Chat2Flow {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="保存对话前创建 Git 忽略的私有目录")
    init.add_argument("name", help="工作流英文短名")
    d = sub.add_parser("draft", help="从选定的 JSONL、消息 JSON 或带角色文本提取待审核草稿")
    d.add_argument("source", type=Path, help="选中的单个 UTF-8 会话文件")
    d.add_argument("--name", required=True, help="Skill 名，如 repo-watch")
    d.add_argument("-o", "--out", type=Path, help="新草稿路径，默认 .chat2flow/<name>/flow.json")
    for cmd, title in (("review", "对照用户原话检查规则取舍"), ("check", "验证结构并试跑用例"),
                       ("edit", "打开仅限本机的交互式编辑器"),
                       ("revise", "用文字要求或修改文件生成新版本"),
                       ("diff", "对比新旧规则及相同输入上的行为变化"),
                       ("freeze", "将已确认的自动验收用例独立保存到同目录"),
                       ("run", "对一份 JSON 输入输出决策预览"), ("build", "验证后导出独立的 Skill 目录")):
        action = sub.add_parser(cmd, help=title)
        action.add_argument("flow", type=Path, help="工作流 JSON")
        if cmd != "run":
            action.add_argument("--cases", type=Path, help="单独保留的期望输入输出数组")
            action.add_argument("--source", type=Path, help="对照选定原始会话，核对导入证据")
        if cmd != "freeze":
            action.add_argument("--baseline", type=Path, help="指定固定预期。默认自动查找同目录 <name>.baseline.json")
        if cmd in ("check", "review"):
            action.add_argument("--html", type=Path, help="另写本地页面，包含对话摘录")
        if cmd == "edit":
            action.add_argument("--open", action="store_true", help="启动后打开默认浏览器")
        if cmd == "freeze":
            action.add_argument("--only-external", action="store_true",
                                help="只固定 --cases 中的预期，不纳入其他自测")
        if cmd == "revise":
            group = action.add_mutually_exclusive_group(required=True)
            group.add_argument("request", nargs="?", help="例如「第三条改为仅本次」")
            group.add_argument("--patch", type=Path, help="review --html 页面下载的修改文件")
            action.add_argument("-o", "--out", required=True, type=Path, help="新版本 JSON，保留原文件")
        if cmd == "diff":
            action.add_argument("updated", type=Path, help="新版本 JSON")
            action.add_argument("--json", action="store_true", help="输出结构化对比结果")
        if cmd == "build":
            action.add_argument("-o", "--out", type=Path, required=True, help="输出父目录")
        if cmd == "run":
            action.add_argument("input", type=Path)
            action.add_argument("--explain", action="store_true", help="同时显示命中的分支、规则与来源行号")
    if SKILL.parent.name == "skills" and (EXAMPLES / "repo-watch" / "flow.json").is_file():
        demo = sub.add_parser("demo", help="离线试跑示例，自动生成一个新目录")
        demo.add_argument("--example", choices=("repo-watch", "build-review", "change-review"),
                          default="repo-watch", help="选择决策型工作流")
        demo.add_argument("-o", "--out", type=Path, help="新建的演示目录，默认在当前目录下生成")
        demo.add_argument("--edit", action="store_true", help="启动本地编辑器并打开演示")
    return p


def preview(flow, path, *, explain=False):
    require(flow["policy"], "此工作流只有人工验收步骤，无法本地判断")
    data = load_json(path)
    index, result = decide(flow["inputs"], flow["policy"], data)
    if not explain:
        return result
    rule_id = flow["policy"][index]["rule"]
    rule = next(item for item in flow["rules"] if item["id"] == rule_id)
    source = reviewable(flow)[rule["source"]]
    return {"result": result, "branch": index + 1, "rule": rule_id,
            "reason": rule["text"], "source_line": source["line"],
            "also_matches": matching_branches(flow["policy"], data)[1:],
            "source_kind": "amendment" if source.get("revision") else "transcript"}


def run_demo(out, edit=False, example="repo-watch"):
    from .editor import editor_page
    from .report import report_page

    folder = EXAMPLES / example
    source = folder / ("conversation.jsonl" if example == "repo-watch" else "conversation.md")
    initial = draft(source, example)
    flow = load_json(folder / "flow.json")
    extra = load_json(folder / "holdout.json")
    require(initial["evidence"] == flow["evidence"], "示例证据与原始会话不一致")
    check(flow, extra)
    if out:
        out.mkdir(parents=True, exist_ok=False)
    else:
        out = Path(tempfile.mkdtemp(prefix="chat2flow-demo-", dir=Path.cwd()))
    write_new(out / "draft.json", as_json(initial))
    write_new(out / source.name, read_text(source))
    write_new(out / "flow.json", as_json(flow))
    write_new(out / "review.md", review(flow) + "\n")
    write_new(out / "review.html", report_page(flow, extra, verified=True))
    write_new(out / "editor.html", editor_page(flow, extra, verified=True))
    write_new(out / "holdout.json", as_json(extra))
    target, result = build(flow, out, extra)
    example_input = folder / "new-input.json"
    write_new(out / "input.json", as_json(load_json(example_input)))
    print(f"1. 导入示例对话，提取 {len(initial['evidence'])} 条证据，{len(initial['rules'])} 条待审发言")
    print("2. 载入随附的已整理示例，模拟对话中的人工审核环节")
    print("3. " + result)
    print(f"4. 导出到 {target}")
    print("5. 新输入的本地预览（未发送通知）")
    print(as_json(preview(flow, example_input)), end="")
    print(f"可编辑的审核卡片：{out / 'editor.html'}")
    if edit:
        from .studio import serve
        serve(flow, out / "flow.json", extra, None, verified=True, launch=True,
              workspace=out / ".chat2flow" / flow["name"])


def execute(args):
    if args.command == "demo":
        run_demo(args.out, args.edit, args.example)
    elif args.command == "init":
        validate_name(args.name)
        directory = Path(".chat2flow") / args.name
        prepare(directory)
        print(f"已准备 {directory}，.chat2flow/.gitignore 将忽略新文件。已有 Git 跟踪记录不受影响。")
    elif args.command == "draft":
        validate_name(args.name)
        flow = draft(args.source, args.name)
        out = args.out or Path(".chat2flow") / args.name / "flow.json"
        write_new(out, as_json(flow))
        print(f"已写入 {out}，{len(flow['rules'])} 条用户发言待审核。文件含对话片段，请在本地保管。")
        if private_root(out.parent) is None:
            print("自定位置未自动设置 Git 忽略，请检查即将提交的文件。")
    else:
        flow = load_json(args.flow)
        reviewable(flow)
        baseline = load_baseline(args.flow.parent, flow["name"], getattr(args, "baseline", None))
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
            if args.html:
                from .editor import editor_page
                write_new(args.html, editor_page(flow, extra, verified=source is not None, baseline=baseline))
                print(f"已写入 {args.html}，可调整规则并下载修改文件。")
        elif args.command == "edit":
            from .studio import serve
            serve(flow, args.flow, extra, baseline, verified=source is not None, launch=args.open)
        elif args.command == "freeze":
            require(baseline is None, "同目录已有固定验收文件，不会覆盖")
            path, frozen = freeze(flow, extra, args.flow.parent, only_external=args.only_external)
            n = 0 if args.only_external else len(flow["cases"])
            print(f"已固定 {len(frozen['cases'])} 个预期（内置 {n} 个、外部 {len(extra or [])} 个）到 {path}。"
                  "同目录的同名工作流会自动重跑。")
        elif args.command == "diff":
            result = comparison(flow, load_json(args.updated), baseline=baseline, extra=extra)
            print(as_json(result) if args.json else describe(result))
        elif args.command == "revise":
            if args.patch is not None:
                updated = apply_patch(flow, load_json(args.patch))
                message = "已应用本地审核修改"
            else:
                updated, message = request_edit(flow, args.request)
            require(not args.out.exists() and not args.out.is_symlink(), "目标已存在，请换一个输出位置")
            carry_baseline(args.out.parent, baseline)
            baseline = baseline or load_baseline(args.out.parent, flow["name"])
            write_new(args.out, as_json(updated))
            print(f"{message}\n已保存新草稿 {args.out}")
            try:
                print(describe(comparison(flow, updated, baseline=baseline, extra=extra)))
                print(check(updated, extra, baseline=baseline))
            except Invalid as exc:
                print(f"草稿已保留，暂不可导出：{exc}", file=sys.stderr)
                return 1 if isinstance(exc, CaseFailure) else 2
        elif args.command == "check":
            print(check(flow, extra, baseline=baseline))
            if source is not None:
                print("已核对解析出的证据。请另行确认原会话的关键发言没有缺失。")
            if args.html:
                from .report import report_page
                write_new(args.html, report_page(flow, extra, verified=source is not None, baseline=baseline))
                print(f"已写入 {args.html}，含用户原话和测试数据，请留在本地。")
        elif args.command == "run":
            check(flow, baseline=baseline)
            print(as_json(preview(flow, args.input, explain=args.explain)), end="")
        elif args.command == "build":
            target, report = build(flow, args.out, extra, baseline=baseline)
            print(f"{report}\n已导出 {target}，未安装。")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        return execute(args) or 0
    except CaseFailure as exc:
        print(f"验收失败：{exc}", file=sys.stderr)
        return 1
    except FileExistsError as exc:
        print(f"目标已存在，请换一个输出位置：{exc.filename}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"无法完成：{exc}", file=sys.stderr)
        return 2
