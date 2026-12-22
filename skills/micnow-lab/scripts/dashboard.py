"""Persist local dashboard bindings without sending keys or executing Skills.

The owning lab server holds the platform directory's process lock. Demo Skills
are bundled examples; custom Skills are read from the existing platform store,
never copied into a second editable registry.
"""
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading

from platform_skill import _data_directory


FORMAT = "micnow-dashboard/1"
LIMIT = 20
INITIAL_ADDED = ["demo:summary", "demo:todos", "demo:translate"]
INITIAL_BINDINGS = {"key1": "system:enter", "key2": "demo:summary", "key3": "demo:todos"}
EXAMPLES = [
    {"id": "demo:summary", "name": "总结内容", "description": "把一段表达整理成清晰的重点。",
     "category": "整理", "icon": "summary", "availability": "preview", "availability_label": "可预览",
     "instructions": "请总结我提供的内容，提炼关键结论与需要关注的问题。没有提供内容时，先请我补充；不要虚构事实。"},
    {"id": "demo:todos", "name": "整理待办", "description": "从讨论中找出下一步该做什么。",
     "category": "效率", "icon": "todos", "availability": "preview", "availability_label": "可预览",
     "instructions": "请把我提供的内容整理成待办清单，保留明确提到的负责人和时间；没有确定的信息标为待确认。"},
    {"id": "demo:translate", "name": "中英互译", "description": "保留原意，让中英文表达更自然。",
     "category": "表达", "icon": "translate", "availability": "preview", "availability_label": "可预览",
     "instructions": "请将我提供的内容在中文与英文之间翻译，保留语气、专有名词和原意；目标语言不明确时先确认。"},
    {"id": "demo:email", "name": "邮件简报", "description": "汇总重要邮件和需要回复的事项。",
     "category": "办公", "icon": "email", "availability": "authorization_required", "availability_label": "需连接邮箱",
     "instructions": "请先确认当前 Agent 已有我授权的邮箱连接，再查找我指定时间范围内的重要邮件，列出重点和待回复事项。不发送邮件；没有连接时先说明需要授权。"},
    {"id": "demo:weekly", "name": "工作周报", "description": "把本周进展整理成一份简洁周报。",
     "category": "办公", "icon": "weekly", "availability": "preview", "availability_label": "可预览",
     "instructions": "请根据我提供的本周工作记录，整理完成事项、遇到的问题和下周计划。缺少记录时请我补充，不编造工作成果。"},
]
DEMO_IDS = {entry["id"] for entry in EXAMPLES}
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


class DashboardError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _time():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _skill_id(value):
    return (type(value) is str and
            (value in DEMO_IDS or re.fullmatch(r"custom:[a-z][a-z0-9-]{0,47}", value) is not None))


def _snapshot_valid(value):
    if type(value) is not dict or set(value) != {"added", "bindings"}:
        return False
    added, bindings = value["added"], value["bindings"]
    if (type(added) is not list or any(type(item) is not str for item in added)
            or len(added) != len(set(added)) or not set(added) <= DEMO_IDS):
        return False
    if (type(bindings) is not dict or set(bindings) != set(INITIAL_BINDINGS)
            or bindings["key1"] != "system:enter"):
        return False
    for key in ("key2", "key3"):
        value = bindings[key]
        if value is not None and (not _skill_id(value) or value.startswith("demo:") and value not in added):
            return False
    return True


class DashboardStore:
    def __init__(self, base_path, data_dir):
        self.data_dir = _data_directory(base_path, data_dir)
        self.path = self.data_dir / "dashboard.json"
        with _LOCKS_GUARD:
            self.lock = _LOCKS.setdefault(str(self.path), threading.RLock())
        with self.lock:
            self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._check_path()
            if not self.path.exists():
                self._write({"format": FORMAT, "revision": 0,
                             "added": list(INITIAL_ADDED), "bindings": dict(INITIAL_BINDINGS),
                             "history": [], "undo": [], "last_updated": None})
            self._load()

    def _check_path(self):
        if self.data_dir.is_symlink() or self.data_dir.resolve() != self.data_dir or self.path.is_symlink():
            raise DashboardError("UNSAFE_PATH", "看板数据路径已改变，请保留原文件并重新打开。")
        if self.path.exists() and not stat.S_ISREG(self.path.stat().st_mode):
            raise DashboardError("UNSAFE_PATH", "看板数据必须是普通文件。")

    def _load(self):
        self._check_path()
        try:
            if self.path.stat().st_size > 262144:
                raise ValueError("oversize dashboard")
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if (type(value) is not dict or set(value) != {"format", "revision", "added", "bindings", "history", "undo", "last_updated"}
                    or value["format"] != FORMAT or type(value["revision"]) is not int or value["revision"] < 0
                    or not _snapshot_valid({k: value[k] for k in ("added", "bindings")})
                    or type(value["undo"]) is not list or len(value["undo"]) > LIMIT
                    or not all(_snapshot_valid(item) for item in value["undo"])
                    or type(value["history"]) is not list or len(value["history"]) > LIMIT
                    or not (value["last_updated"] is None or self._valid_time(value["last_updated"]))):
                raise ValueError("invalid dashboard")
            for entry in value["history"]:
                if (type(entry) is not dict or set(entry) != {"action", "key", "skill_id", "name", "message", "source", "at"}
                        or entry["action"] not in ("bind", "add", "undo")
                        or entry["key"] not in (None, "key2", "key3")
                        or entry["skill_id"] is not None and not _skill_id(entry["skill_id"])
                        or entry["source"] not in ("web", "agent") or not self._valid_time(entry["at"])
                        or any(type(entry[k]) is not str or len(entry[k]) > 300 for k in ("name", "message"))):
                    raise ValueError("invalid history")
            return value
        except (ValueError, TypeError, KeyError, UnicodeError) as error:
            raise DashboardError("INVALID_STATE", "看板数据无法读取，已保留原文件并停止更新。") from error
        except OSError as error:
            raise DashboardError("STORAGE_ERROR", "无法读取本地看板数据。") from error

    @staticmethod
    def _valid_time(value):
        if type(value) is not str or len(value) > 40:
            return False
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False

    def _write(self, value):
        self._check_path()
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix=".dashboard-", dir=str(self.data_dir))
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(value, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError as error:
            raise DashboardError("STORAGE_ERROR", "看板保存失败，尚未确认更新。") from error
        finally:
            if temporary is not None and os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _skills(current, platform):
        examples = {entry["id"]: dict(entry, origin="demo") for entry in EXAMPLES}
        skills = [examples[identifier] for identifier in current["added"]]
        skills.extend({"id": "custom:" + entry["id"], "name": entry["name"],
                       "description": entry["description"], "instructions": entry["instructions"],
                       "category": "自定义", "icon": "custom", "origin": "custom",
                       "availability": "draft", "availability_label": "工作稿"}
                      for entry in platform["custom_skills"])
        for entry in skills:
            entry["bound_keys"] = [key for key, identifier in current["bindings"].items() if identifier == entry["id"]]
        return skills, [examples[entry["id"]] for entry in EXAMPLES if entry["id"] not in current["added"]]

    def _state(self, current, platform):
        skills, catalog = self._skills(current, platform)
        ids = {entry["id"] for entry in skills}
        statuses = {"key1": "protected"}
        for key in ("key2", "key3"):
            identifier = current["bindings"][key]
            statuses[key] = "empty" if identifier is None else "available" if identifier in ids else "missing"
        return {"revision": current["revision"], "platform_revision": platform["revision"],
                "simulation": True, "storage": "local", "hardware_written": False,
                "bindings": dict(current["bindings"]), "binding_status": statuses,
                "skills": skills, "catalog": catalog,
                "history": copy.deepcopy(list(reversed(current["history"]))),
                "history_count": len(current["history"]), "can_undo": bool(current["undo"]),
                "last_updated": current["last_updated"]}

    def state(self, platform):
        with self.lock:
            return self._state(self._load(), platform)

    @staticmethod
    def _check_revision(current, revision):
        if type(revision) is not int or revision < 0:
            raise DashboardError("INVALID_ARGUMENT", "请先读取看板，再提供当前整数版本号。")
        if revision != current["revision"]:
            raise DashboardError("REVISION_CONFLICT", "按键分配已在其他入口更新，请重新读取后再保存。", 409)

    @staticmethod
    def _source(source):
        if source not in ("web", "agent"):
            raise DashboardError("INVALID_SOURCE", "来源必须为 web 或 agent。")

    @staticmethod
    def _key(key):
        if key in ("key1", "speak", "Speak"):
            raise DashboardError("PROTECTED_KEY", "首键 Enter 与 Speak 语音入口保持不变，请选择第二键或第三键。")
        if key not in ("key2", "key3"):
            raise DashboardError("INVALID_KEY", "请选择第二键或第三键。")

    def _commit(self, current, action, source, previous, key=None, identifier=None, name="", message=""):
        if previous is not None:
            current["undo"] = (current["undo"] + [previous])[-LIMIT:]
        current["revision"] += 1
        current["last_updated"] = _time()
        current["history"] = (current["history"] + [{"action": action, "key": key, "skill_id": identifier,
                                                    "name": name, "message": message, "source": source,
                                                    "at": current["last_updated"]}])[-LIMIT:]
        self._write(current)

    def bind(self, key, skill_id, revision, platform, source="web"):
        self._source(source)
        self._key(key)
        if skill_id is not None and not _skill_id(skill_id):
            raise DashboardError("INVALID_SKILL", "请选择已添加的 Skill。")
        with self.lock:
            current = self._load()
            self._check_revision(current, revision)
            skills, _ = self._skills(current, platform)
            found = next((entry for entry in skills if entry["id"] == skill_id), None)
            if skill_id is not None and found is None:
                raise DashboardError("SKILL_UNAVAILABLE", "这个 Skill 尚未添加或已被移除，请重新选择。", 409)
            if current["bindings"][key] != skill_id:
                previous = copy.deepcopy({k: current[k] for k in ("added", "bindings")})
                current["bindings"][key] = skill_id
                name = found["name"] if found else "未分配"
                self._commit(current, "bind", source, previous, key, skill_id, name,
                             ("第二键" if key == "key2" else "第三键") + "已设为「" + name + "」")
            return self._state(current, platform)

    def add(self, skill_id, revision, platform, source="web"):
        self._source(source)
        if type(skill_id) is not str or skill_id not in DEMO_IDS:
            raise DashboardError("INVALID_SKILL", "请选择示例目录中的 Skill；自定义内容请在平台工作稿中添加。")
        with self.lock:
            current = self._load()
            self._check_revision(current, revision)
            if skill_id not in current["added"]:
                previous = copy.deepcopy({k: current[k] for k in ("added", "bindings")})
                current["added"].append(skill_id)
                name = next(entry["name"] for entry in EXAMPLES if entry["id"] == skill_id)
                self._commit(current, "add", source, previous, identifier=skill_id, name=name,
                             message="已添加示例 Skill「" + name + "」")
            return self._state(current, platform)

    def undo(self, revision, platform, source="web"):
        self._source(source)
        with self.lock:
            current = self._load()
            self._check_revision(current, revision)
            if not current["undo"]:
                raise DashboardError("NO_HISTORY", "还没有可以撤销的看板修改。")
            previous = current["undo"].pop()
            current.update(previous)
            self._commit(current, "undo", source, None, message="已撤销上一次看板修改")
            return self._state(current, platform)

    def preview(self, key, platform):
        self._key(key)
        with self.lock:
            current = self._load()
            identifier = current["bindings"][key]
            if identifier is None:
                raise DashboardError("NO_BINDING", "这个按键还没有分配 Skill。")
            skills, _ = self._skills(current, platform)
            entry = next((entry for entry in skills if entry["id"] == identifier), None)
            if entry is None:
                raise DashboardError("SKILL_UNAVAILABLE", "原先绑定的 Skill 已被移除，请先更换。", 409)
            return {"key": key, "skill_id": identifier, "name": entry["name"],
                    "instructions": entry["instructions"], "availability": entry["availability"],
                    "notice": "仅预览指令，尚未发送给 Agent，也没有执行任务。",
                    "executed": False, "simulation": True}
