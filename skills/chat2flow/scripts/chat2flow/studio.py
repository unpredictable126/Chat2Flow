"""An optional, short-lived editor for one selected local workflow."""
from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .baseline import carry_baseline, fingerprint, freeze, load_baseline
from .editor import content_policy, editor_page, inspect_flow, model
from .export import build
from .report import _masked
from .revisions import apply_patch, request_edit
from .runner import Invalid, decide, keys, matching_branches, parse_json, require, validate_policy
from .storage import as_json, prepare, private_root, write_new
from .workflow import reviewable


class Session:
    """Only the CLI can supply a path. Browser requests carry edits, never filenames."""

    def __init__(self, flow, path, extra=None, baseline=None, *, verified=False, workspace=None):
        reviewable(flow)
        self.original = flow
        self.revisions = {}
        self.extra, self.verified = extra, verified
        parent = Path(path).absolute().parent
        default = parent if private_root(parent) else Path.cwd() / ".chat2flow" / flow["name"]
        self.workspace = Path(workspace).absolute() if workspace else default
        self.baseline = baseline
        self.lock = threading.Lock()
        self._refresh()

    def _refresh(self):
        if self.workspace.exists():
            prepare(self.workspace)
            pinned = load_baseline(self.workspace, self.original["name"])
            if pinned:
                require(not self.baseline or self.baseline["sha256"] == pinned["sha256"],
                        "当前目录与所选版本的固定预期冲突，请核对工作流名称或另选目录")
                self.baseline = pinned

    def page(self):
        return editor_page(self.original, self.extra, baseline=self.baseline,
                           verified=self.verified, live=True)

    def _save(self, flow):
        prepare(self.workspace)
        carry_baseline(self.workspace, self.baseline)
        for n in range(1, 100000):
            target = self.workspace / f"v{n:03d}.json"
            try:
                write_new(target, as_json(flow))
                return target
            except FileExistsError:
                continue
        raise Invalid("版本目录已满，请选择新目录")

    def action(self, body):
        keys(body, {"action", "patch", "request", "input"}, "操作")
        action = body["action"]
        require(action in ("inspect", "apply", "preview", "save", "freeze", "export", "reset"), "未知操作")
        self._refresh()
        patch = body["patch"]
        require(isinstance(patch, dict) and isinstance(patch.get("base"), str), "无效的修改文件")
        base = self.revisions.get(patch["base"], self.original)
        flow = apply_patch(base, patch)
        response = {}
        if action == "apply":
            flow, message = request_edit(flow, body["request"])
            response["message"] = message
            # Each tab keeps its own base. A new page must not reset another
            # tab's in-progress work. Bound the amount of temporary history.
            self.revisions[fingerprint(flow)] = flow
            if len(self.revisions) > 12:
                del self.revisions[next(iter(self.revisions))]
        elif action == "reset":
            flow = self.original
        elif action == "preview":
            require(flow["policy"], "此工作流需要人工验收")
            validate_policy(flow["inputs"], flow["policy"])
            index, result = decide(flow["inputs"], flow["policy"], body["input"])
            branch = flow["policy"][index]
            matches = matching_branches(flow["policy"], body["input"])
            response["preview"] = _masked({"branch": index + 1, "rule": branch["rule"],
                                           "matches": matches, "result": result})
        elif action == "freeze":
            require(self.baseline is None, "已固定验收预期，不能覆盖")
            path, self.baseline = freeze(flow, self.extra, self.workspace)
            response["message"] = f"已固定 {len(self.baseline['cases'])} 个预期"
            response["path"] = str(path)
        elif action == "save":
            response["path"] = str(self._save(flow))
            response["message"] = "已另存工作流版本，原文件未改变"
        elif action == "export":
            parent = self.workspace / "exports" / fingerprint(flow)[:12]
            prepare(parent)
            target, _ = build(flow, parent, self.extra, baseline=self.baseline)
            response["path"] = str(target)
            response["message"] = "已导出 Skill，未安装"
        if action in ("apply", "reset"):
            response["model"] = model(flow, self.extra, baseline=self.baseline, verified=self.verified)
        response["frozen"] = len((self.baseline or {}).get("cases", []))
        response["state"] = inspect_flow(self.original, flow, self.extra, self.baseline)
        return response


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Do not log the per-session URL or the edited content.

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def _send(self, code, obj=None, html=False):
        body = (obj if html else json.dumps(obj, ensure_ascii=False)).encode("utf-8")
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", content_policy(live=True) + "; frame-ancestors 'none'")
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self):
        return self.headers.get("Host") == self.server.host and self.path == self.server.route

    def do_GET(self):
        if not self._allowed():
            return self._send(404)
        with self.server.session.lock:
            page = self.server.session.page()
        self._send(200, page, html=True)

    def do_POST(self):
        if (not self._allowed() or self.headers.get("Origin") != "http://" + self.server.host
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("X-Chat2Flow") != "1" or self.headers.get("Transfer-Encoding")):
            return self._send(403)
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            require(0 < size <= 8 * 1024 * 1024, "修改请求为空或超过 8 MiB，请改用文件方式")
            request = parse_json(self.rfile.read(size).decode("utf-8"))
            with self.server.session.lock:
                response = self.server.session.action(request)
            self._send(200, response)
        except (OSError, ValueError) as exc:
            self._send(400, {"error": str(exc)})


def local_server(session):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.session = session
    server.host = "127.0.0.1:" + str(server.server_port)
    server.route = "/" + secrets.token_urlsafe(24) + "/"
    server.url = "http://" + server.host + server.route
    return server


def serve(flow, path, extra, baseline, *, verified, launch, workspace=None):
    session = Session(flow, path, extra, baseline, verified=verified, workspace=workspace)
    with local_server(session) as server:
        print(f"本机审核地址 {server.url}\n保存位置 {session.workspace}\n请勿分享此地址。按 Ctrl+C 关闭。", flush=True)
        if launch:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("已关闭本机编辑器")
