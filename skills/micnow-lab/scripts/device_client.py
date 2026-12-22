#!/usr/bin/env python3
"""Invoke the running local MicNow lab; outputs actual replies without credentials."""
import argparse
import http.client
import json
import os
from pathlib import Path
import stat
import sys
import time
import uuid
from urllib.parse import urlsplit


def read_connection(value):
    path = Path(value).expanduser().absolute()
    info = path.lstat()
    if (path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_size > 4096
            or (hasattr(os, "getuid") and info.st_uid != os.getuid())):
        raise ValueError("连接文件无效或不属于当前用户。")
    connection = json.loads(path.read_text())
    url = urlsplit(connection.get("url", ""))
    if (connection.get("format") != "micnow-lab-connection/0.4" or url.scheme != "http"
            or url.hostname != "127.0.0.1" or not url.port or url.path not in ("", "/")
            or url.username is not None or url.query or url.fragment
            or not isinstance(connection.get("token"), str)):
        raise ValueError("仅允许连接本机 MicNow 配置服务。")
    return url.port, connection["token"]


def invoke(connection_file, path, data=None):
    port, token = read_connection(connection_file)
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        client.request("GET" if data is None else "POST", path,
                       body=None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       headers={"Content-Type": "application/json", "X-MicNow-Token": token})
        response = client.getresponse()
        result = json.loads(response.read())
        result.pop("token", None)
        return result
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connection", required=True)
    subs = parser.add_subparsers(dest="operation", required=True)
    subs.add_parser("state", aliases=["status"])
    inspect = subs.add_parser("inspect-typeless", help="Read this Mac's Typeless settings without modifying them or recording audio.")
    inspect.add_argument("--status", action="store_true")
    inspect.add_argument("--observation-file", help="Narrow UI evidence JSON from this Agent's actual on-screen check.")
    setup = subs.add_parser("setup")
    setup.add_argument("--shortcut")
    setup.add_argument("--speak-mode", choices=["hold", "toggle"])
    setup.add_argument("--target-app", choices=["codex", "workbuddy", "general"])
    setup.add_argument("--id")
    auto = subs.add_parser("auto-setup", help="Start or observe receipt-backed simulated setup directly from the Agent.")
    auto.add_argument("--host", choices=["codex", "workbuddy", "local"], default="local")
    auto.add_argument("--id")
    auto.add_argument("--shortcut")
    auto.add_argument("--speak-mode", choices=["hold", "toggle"])
    auto.add_argument("--target-app", choices=["codex", "workbuddy", "general"])
    auto.add_argument("--watch", action="store_true")
    auto.add_argument("--status", action="store_true")
    auto.add_argument("--cancel", action="store_true")
    command = subs.add_parser("command")
    command.add_argument("name")
    command.add_argument("--args", default="{}")
    command.add_argument("--id")
    platform = subs.add_parser("platform-skill", help="Read or update the one local platform Skill draft, without executing its content.")
    platform.add_argument("action", choices=["state", "apply", "rollback"])
    platform.add_argument("--expected-revision", type=int)
    platform.add_argument("--input-file", help="UTF-8 JSON array of custom skills (apply only).")
    dashboard = subs.add_parser("dashboard", help="View or change local Skill bindings without executing tasks or writing to hardware.")
    dashboard.add_argument("action", choices=["state", "bind", "add", "undo", "preview"])
    dashboard.add_argument("--expected-revision", type=int)
    dashboard.add_argument("--key", choices=["key1", "key2", "key3", "speak"])
    binding = dashboard.add_mutually_exclusive_group()
    binding.add_argument("--skill-id")
    binding.add_argument("--clear", action="store_true", help="Unbind the selected key (bind only).")
    subs.add_parser("reset")
    subs.add_parser("shutdown")
    args = parser.parse_args()
    try:
        if args.operation in ("state", "status"):
            result = invoke(args.connection, "/api/state")
        elif args.operation == "inspect-typeless":
            if args.status and args.observation_file:
                raise ValueError("查看状态不能同时提交界面核对。")
            if args.observation_file:
                status = invoke(args.connection, "/api/agent-setup/host")
                if not status.get('host_inspection'):
                    raise ValueError("先执行 inspect-typeless，再核对界面。")
                path = Path(args.observation_file)
                if not path.is_file() or path.is_symlink() or path.stat().st_size > 4096:
                    raise ValueError("界面核对文件无效。")
                evidence = json.loads(path.read_text(encoding='utf-8'))
                result = invoke(args.connection, "/api/agent-setup/observe-typeless", {
                    "source": "agent", "report_id": status['host_inspection']['id'], "evidence": evidence})
            elif args.status:
                result = invoke(args.connection, "/api/agent-setup/host")
            else:
                result = invoke(args.connection, "/api/agent-setup/inspect-typeless", {"source": "agent"})
        elif args.operation == "auto-setup":
            status = invoke(args.connection, "/api/agent-setup")
            if args.cancel:
                if not status.get("run"):
                    raise ValueError("没有正在配置的任务。")
                result = invoke(args.connection, "/api/agent-setup/cancel", {"id": status["run"]["id"], "source": "agent"})
            elif args.status:
                result = status
            else:
                data = {"id": args.id or str(uuid.uuid4()), "source": "agent", "host": args.host,
                        "session_id": status["current"]["session_id"], "expected_revision": status["current"]["revision"]}
                data.update({key: getattr(args, key) for key in ("shortcut", "speak_mode", "target_app") if getattr(args, key) is not None})
                result = invoke(args.connection, "/api/agent-setup/start", data)
                if args.watch and result.get("ok"):
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline:
                        result = invoke(args.connection, "/api/agent-setup")
                        if not result.get("run") or result["run"]["id"] != data["id"]:
                            raise ValueError("当前配置会话已变化。")
                        if result["run"]["status"] != "running":
                            result["ok"] = result["run"]["status"] == "completed" and result["run"]["current"]
                            break
                        time.sleep(.1)
                    else:
                        result = {"ok": False, "error": {"code": "WAIT_TIMEOUT", "message": "观察超时；任务可能仍在进行，请读取状态，不要重复写入。"}}
        elif args.operation == "setup":
            data = {key: getattr(args, key) for key in ("shortcut", "speak_mode", "target_app", "id")
                    if getattr(args, key) is not None}
            result = invoke(args.connection, "/api/setup", dict(data, source="agent"))
        elif args.operation == "command":
            data = {"command": args.name, "args": json.loads(args.args), "source": "agent"}
            if args.id is not None:
                data["id"] = args.id
            result = invoke(args.connection, "/api/command", data)
        elif args.operation == "dashboard":
            provided = {key for key in ("expected_revision", "key", "skill_id") if getattr(args, key) is not None}
            if args.clear:
                provided.add("clear")
            allowed = {"state": set(), "bind": {"expected_revision", "key", "skill_id", "clear"},
                       "add": {"expected_revision", "skill_id"}, "undo": {"expected_revision"}, "preview": {"key"}}[args.action]
            if provided - allowed:
                raise ValueError("当前看板操作不接受这些额外参数。")
            if args.action == "state":
                result = invoke(args.connection, "/api/dashboard")
            else:
                data = {"source": "agent"}
                if args.action in ("bind", "add", "undo"):
                    if args.expected_revision is None:
                        raise ValueError("先读取看板，再提供 --expected-revision。")
                    data["expected_revision"] = args.expected_revision
                if args.action in ("bind", "preview"):
                    if args.key is None:
                        raise ValueError("请提供 --key key2 或 key3。")
                    data["key"] = args.key
                if args.action in ("bind", "add"):
                    if args.skill_id is None and not (args.action == "bind" and args.clear):
                        raise ValueError("请提供 --skill-id；解除绑定可使用 bind --clear。")
                    data["skill_id"] = args.skill_id
                result = invoke(args.connection, "/api/dashboard/" + args.action, data)
        elif args.operation == "platform-skill":
            if args.action == "state":
                if args.input_file is not None or args.expected_revision is not None:
                    raise ValueError("查看工作稿不接受修改参数。")
                result = invoke(args.connection, "/api/platform-skill")
            else:
                if args.expected_revision is None:
                    raise ValueError("先读取平台 Skill 工作稿，再提供 --expected-revision。")
                data = {"source": "agent", "expected_revision": args.expected_revision}
                if args.action == "apply":
                    if args.input_file is None:
                        raise ValueError("更新需要 --input-file，文件内容为自定义 Skill 的 JSON 数组。")
                    path = Path(args.input_file)
                    if not path.is_file() or path.stat().st_size > 98304:
                        raise ValueError("自定义 Skill 文件不存在或过大。")
                    data["custom_skills"] = json.loads(path.read_text(encoding="utf-8"))
                elif args.input_file is not None:
                    raise ValueError("撤销不接受输入文件。")
                result = invoke(args.connection, "/api/platform-skill/" + args.action, data)
        else:
            result = invoke(args.connection, "/api/" + args.operation, {"source": "agent"})
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    except (OSError, ValueError, http.client.HTTPException) as error:
        print(json.dumps({"ok": False, "simulation": True,
                          "error": {"code": "LOCAL_CONNECTION_ERROR", "message": str(error)}}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
