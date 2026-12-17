"""Local workspaces. Never edit a project's own Git configuration or ignore file."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from .runner import read_text, require


def as_json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def _is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                               & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def private_root(path):
    path = Path(os.path.abspath(path))
    return next((p for p in reversed([path, *path.parents]) if p.name.lower() == ".chat2flow"), None)


def _write_exclusive(path, text):
    # The directory is private on newly created POSIX workspaces. The OS's
    # inherited permissions still apply on existing directories and Windows.
    with open(path, "x", encoding="utf-8", newline="\n",
              opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(text)


def prepare(directory):
    """Protect a .chat2flow directory before writing even the initial transcript."""
    directory = Path(os.path.abspath(directory))
    root = private_root(directory)
    if root is None:
        directory.mkdir(exist_ok=True, parents=True)
        return
    root.parent.mkdir(parents=True, exist_ok=True)
    current = root
    for part in ("", *directory.relative_to(root).parts):
        current = current / part
        require(not _is_link(current), f"私有目录不能使用链接或联接点：{current}")
        current.mkdir(mode=0o700, exist_ok=True)
        if current == root:
            ignore = root / ".gitignore"
            require(not _is_link(ignore), "私有目录中的 .gitignore 不能使用链接")
            try:
                _write_exclusive(ignore, "*\n")
            except FileExistsError:
                patterns = [s for s in read_text(ignore).splitlines() if s and not s.startswith("#")]
                require("*" in patterns and not any(s.startswith("!") for s in patterns),
                        "已有 .chat2flow/.gitignore 未完整忽略草稿，已停止写入。请检查 * 规则及例外项。")


def write_new(path, text):
    path = Path(path)
    prepare(path.parent)
    _write_exclusive(path, text)
