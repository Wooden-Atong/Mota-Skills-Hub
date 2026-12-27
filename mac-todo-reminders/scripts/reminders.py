#!/usr/bin/env python3
"""CLI for the mac-todo-reminders skill.

The agent turns natural language into JSON, this script validates the payload,
writes to macOS Reminders through osascript, and reads the reminders back to
verify that the fields were actually persisted.

Sandbox note: Apple Events may be blocked by an agent's command sandbox (DSH's
default workspace-write sandbox does this). Run the commands that touch
Reminders with permission to send Apple Events / full local access.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
JXA_SCRIPT = SCRIPT_DIR / "reminders.js"
OSASCRIPT = "/usr/bin/osascript"
CONFIG_ENV = "MAC_TODO_REMINDERS_CONFIG"
DEFAULT_CONFIG_PATH = (
    Path.home() / "Library" / "Application Support" / "mac-todo-reminders" / "config.json"
)
CONFIG_VERSION = 1
PRIORITIES = {
    "none": 0,
    "low": 9,
    "medium": 5,
    "high": 1,
    "无": 0,
    "低": 9,
    "中": 5,
    "高": 1,
}
USAGE = """用法:
  reminders.py status
      查看是否已完成首次引导、默认清单和配置文件路径（不访问提醒事项）。

  reminders.py lists
      列出提醒事项清单（含系统默认清单）。

  reminders.py setup --list NAME [--account ACCOUNT] | --system-default
      设置以后默认使用的清单。--system-default 表示使用系统默认清单。
      选择具体清单时会校验清单存在且不歧义。

  reminders.py add <<'JSON'
      [{"title": "交周报", "due": "2026-12-22T15:00:00+08:00"}]
  JSON
      从 stdin 读取 JSON（单个对象或数组），写入提醒事项并回读校验。

字段:
  title     必填，提醒标题
  list      可选，清单名；不填用配置的默认清单，再没有则用系统默认清单
  account   可选，账户名（如 iCloud / On My Mac），用于区分同名清单
  due       可选，ISO 8601 时间；只给日期时配合 allDay=true
  allDay    可选，true 表示全天提醒
  priority  可选，none / low / medium / high
  notes     可选，备注
"""


class InputError(Exception):
    pass


def with_hint(message: Any) -> str:
    text = str(message)
    if "-10004" in text or "权限违例" in text:
        return (
            text
            + "\n提示：当前执行环境可能拦截了 Apple Events（常见于命令沙箱）。"
            '在 DSH 中请用 bash 的 sandbox_permissions="danger-full-access" 重新执行；'
            "其他宿主请允许该命令发送 Apple Events 或使用不受限的本地执行。"
            "如果仍有权限问题，到 macOS 系统设置 → 隐私与安全性 → 提醒事项 / 自动化 中允许运行该命令的宿主应用。"
        )
    if "-1743" in text or "Not authorized" in text or "未获得授权" in text:
        return (
            text
            + "\n提示：到 macOS 系统设置 → 隐私与安全性 → 提醒事项 / 自动化 中允许运行该命令的宿主应用。"
        )
    return text


def config_path() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser()
    return DEFAULT_CONFIG_PATH


def load_config() -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    path = config_path()
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, "配置文件无法读取: %s (%s)" % (path, exc)
    if not isinstance(data, dict) or data.get("onboarded") is not True:
        return None, None
    return data, None


def get_default_list(config: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    if not config:
        return None
    value = config.get("defaultList")
    if isinstance(value, dict):
        name = value.get("name")
        account = value.get("account")
        if isinstance(name, str) and name and isinstance(account, str):
            return {"name": name, "account": account}
    return None


def save_config(default_list: Optional[Dict[str, str]]) -> Path:
    path = config_path()
    data = {
        "version": CONFIG_VERSION,
        "onboarded": True,
        "defaultList": default_list,
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, path)
    except OSError as exc:
        raise InputError("无法写入配置文件 %s: %s" % (path, exc)) from exc
    return path


def parse_time(value: str, field: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InputError("%s 不是合法 ISO 8601 时间: %r" % (field, value)) from exc
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def epoch_ms(dt: datetime) -> int:
    return int(round(dt.timestamp() * 1000))


def epoch_to_local_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0).astimezone().isoformat(timespec="seconds")


def utc_iso_to_ms(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    return epoch_ms(datetime.fromisoformat(value.replace("Z", "+00:00")))


def utc_iso_to_local_iso(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")


def utc_iso_to_local_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().date().isoformat()


def normalize_item(raw: Any, index: int) -> Dict[str, Any]:
    label = "第 %d 项" % (index + 1)
    if not isinstance(raw, Dict):
        raise InputError(label + "必须是 JSON 对象")

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise InputError(label + "缺少非空 title")
    item: Dict[str, Any] = {"title": title.strip()}

    for key in ("list", "account"):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise InputError("%s的 %s 必须是字符串" % (label, key))
        if value.strip():
            item[key] = value.strip()

    notes = raw.get("notes")
    if notes is not None:
        if not isinstance(notes, str):
            raise InputError(label + "的 notes 必须是字符串")
        if notes.strip():
            item["notes"] = notes

    all_day = raw.get("allDay", False)
    if not isinstance(all_day, bool):
        raise InputError(label + "的 allDay 必须是 true/false")

    due_raw = raw.get("due")
    due_epoch: Optional[int] = None
    if due_raw is not None:
        if not isinstance(due_raw, str) or not due_raw.strip():
            raise InputError(label + "的 due 必须是非空 ISO 8601 字符串")
        dt = parse_time(due_raw, label + "的 due")
        if all_day:
            local_date = dt.astimezone().date()
            due_epoch = epoch_ms(datetime.combine(local_date, time.min).astimezone())
        else:
            due_epoch = epoch_ms(dt)

    if raw.get("remindAt") is not None:
        raise InputError(
            label
            + " 不支持 remindAt：macOS 提醒事项的 AppleScript 接口无法把提醒时间和截止时间设成不同时刻，"
            "本 skill 只在到期时刻提醒"
        )
    remind_epoch = due_epoch if (due_epoch is not None and not all_day) else None

    priority_raw = raw.get("priority")
    if priority_raw is None:
        priority = 0
    elif isinstance(priority_raw, str):
        key = priority_raw.strip().lower()
        if key not in PRIORITIES:
            raise InputError(label + " 的 priority 只支持 none/low/medium/high")
        priority = PRIORITIES[key]
    elif isinstance(priority_raw, int) and not isinstance(priority_raw, bool) and 0 <= priority_raw <= 9:
        priority = priority_raw
    else:
        raise InputError(label + " 的 priority 只支持 none/low/medium/high 或 0-9")

    item.update(
        {
            "dueEpoch": due_epoch,
            "allDay": all_day,
            "remindEpoch": remind_epoch,
            "priority": priority,
        }
    )
    return item


def run_jxa(payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            [OSASCRIPT, "-l", "JavaScript", str(JXA_SCRIPT), json.dumps(payload, ensure_ascii=False)],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise InputError("找不到 /usr/bin/osascript，无法访问提醒事项") from exc
    except subprocess.TimeoutExpired as exc:
        raise InputError("osascript 执行超时，提醒事项可能没有响应") from exc

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        raise InputError(with_hint(stderr or stdout or "osascript 执行失败"))
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise InputError("osascript 返回内容无法解析: " + (stdout[:500] or stderr[:500])) from exc
    if isinstance(result, dict) and not result.get("ok") and isinstance(result.get("error"), str):
        result["error"] = with_hint(result["error"])
    return result


def resolve_list_for_setup(name: str, account: Optional[str]) -> Dict[str, str]:
    result = run_jxa({"op": "lists"})
    if not result.get("ok"):
        raise InputError(str(result.get("error") or "无法读取提醒事项清单"))
    lists = [l for l in (result.get("lists") or []) if isinstance(l, dict)]
    matches = [
        l for l in lists if l.get("name") == name and (account is None or l.get("account") == account)
    ]
    if len(matches) == 0:
        available = "、".join("%s（%s）" % (l.get("name"), l.get("account")) for l in lists)
        raise InputError(
            "未找到清单 %r%s。可用清单: %s"
            % (name, ("（账户 %s）" % account) if account else "", available or "（空）")
        )
    if len(matches) > 1:
        accounts = "、".join(str(l.get("account")) for l in matches)
        raise InputError("存在多个名为 %r 的清单（账户: %s），请同时提供 --account 指定" % (name, accounts))
    chosen = matches[0]
    return {"name": str(chosen.get("name")), "account": str(chosen.get("account"))}


def parse_setup_args(args: List[str]) -> Dict[str, Any]:
    name: Optional[str] = None
    account: Optional[str] = None
    system_default = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--list", "--account"):
            i += 1
            if i >= len(args):
                raise InputError("%s 需要一个值" % arg)
            if arg == "--list":
                name = args[i]
            else:
                account = args[i]
        elif arg == "--system-default":
            system_default = True
        else:
            raise InputError("setup 不认识参数: %s" % arg)
        i += 1
    if system_default and (name is not None or account is not None):
        raise InputError("--system-default 不能和 --list / --account 同时使用")
    if account is not None and name is None:
        raise InputError("--account 需要和 --list 一起使用")
    if name is not None and not name.strip():
        raise InputError("--list 不能为空")
    if not system_default and name is None:
        raise InputError("setup 需要 --list NAME [--account ACCOUNT] 或 --system-default")
    return {"name": name, "account": account, "system_default": system_default}


def decorate_result(raw_result: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    written = bool(raw_result.get("ok"))
    result: Dict[str, Any] = {
        "ok": False,
        "written": written,
        "index": raw_result.get("index"),
        "id": raw_result.get("id"),
        "title": raw_result.get("title", item["title"]),
        "list": raw_result.get("list"),
        "account": raw_result.get("account"),
        "priority": raw_result.get("priority"),
        "notes": raw_result.get("notes") or None,
        "verified": False,
    }
    if not written:
        result["error"] = with_hint(raw_result.get("error") or "写入失败")
        return result

    raw = raw_result.get("raw") or {}
    problems: List[str] = []
    if result["title"] != item["title"]:
        problems.append("标题回读不一致")
    if item.get("list") and result["list"] != item["list"]:
        problems.append("清单回读不一致：期望 %s，实际 %s" % (item["list"], result["list"]))
    if item.get("account") and result["account"] != item["account"]:
        problems.append("账户回读不一致：期望 %s，实际 %s" % (item["account"], result["account"]))
    if result["priority"] != item["priority"]:
        problems.append("优先级回读不一致：期望 %s，实际 %s" % (item["priority"], result["priority"]))
    expected_notes = item.get("notes") or None
    if (raw_result.get("notes") or None) != expected_notes:
        problems.append("备注回读不一致")

    if item["dueEpoch"] is None:
        result["allDay"] = False
        result["due"] = None
        result["remindAt"] = None
        if raw.get("dueDate"):
            problems.append("本应无截止时间，但回读到 " + str(utc_iso_to_local_iso(raw.get("dueDate"))))
    elif item["allDay"]:
        expected = datetime.fromtimestamp(item["dueEpoch"] / 1000.0).date().isoformat()
        actual = utc_iso_to_local_date(raw.get("alldayDueDate"))
        result["allDay"] = True
        result["due"] = actual
        result["remindAt"] = None
        if actual != expected:
            problems.append("全天日期回读不一致：期望 %s，实际 %s" % (expected, actual))
    else:
        actual_due_ms = utc_iso_to_ms(raw.get("dueDate"))
        actual_remind_ms = utc_iso_to_ms(raw.get("remindMeDate"))
        result["allDay"] = False
        result["due"] = utc_iso_to_local_iso(raw.get("dueDate"))
        result["remindAt"] = utc_iso_to_local_iso(raw.get("remindMeDate"))
        if actual_due_ms != item["dueEpoch"]:
            problems.append(
                "截止时间回读不一致：期望 %s，实际 %s"
                % (epoch_to_local_iso(item["dueEpoch"]), result["due"])
            )
        if actual_remind_ms != item["remindEpoch"]:
            problems.append(
                "提醒时间回读不一致：期望 %s，实际 %s"
                % (epoch_to_local_iso(item["remindEpoch"]), result["remindAt"])
            )

    result["verified"] = not problems
    result["ok"] = written and result["verified"]
    if problems:
        result["problems"] = problems
    return result


def main(argv: List[str]) -> int:
    if len(argv) < 2 or argv[1] in ("-h", "--help", "help"):
        print(USAGE)
        return 0 if len(argv) >= 2 else 2

    command = argv[1]
    try:
        if command == "status":
            if len(argv) > 2:
                raise InputError("status 不接受额外参数")
            config, warning = load_config()
            output: Dict[str, Any] = {
                "ok": True,
                "configured": config is not None,
                "configPath": str(config_path()),
                "defaultList": get_default_list(config),
            }
            if warning:
                output["warning"] = warning
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0

        if command == "setup":
            options = parse_setup_args(argv[2:])
            if options["system_default"]:
                default_list = None
            else:
                default_list = resolve_list_for_setup(options["name"], options["account"])
            path = save_config(default_list)
            output = {
                "ok": True,
                "configured": True,
                "configPath": str(path),
                "defaultList": default_list,
                "mode": "system-default" if default_list is None else "list",
            }
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0

        if command == "lists":
            if len(argv) > 2:
                raise InputError("lists 不接受额外参数")
            result = run_jxa({"op": "lists"})
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("ok") else 1

        if command == "add":
            if len(argv) > 2:
                raise InputError("add 不接受额外参数，数据请通过 stdin 传入")
            text = sys.stdin.read()
            if not text.strip():
                raise InputError("add 需要从 stdin 读取 JSON")
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise InputError("stdin 不是合法 JSON: %s" % exc) from exc
            if isinstance(data, dict):
                data = [data]
            if not isinstance(data, list) or not data:
                raise InputError("JSON 必须是非空对象或对象数组")

            items = [normalize_item(raw, i) for i, raw in enumerate(data)]
            config, _warning = load_config()
            default_list = get_default_list(config)
            if default_list:
                for item in items:
                    if "list" not in item:
                        item["list"] = default_list["name"]
                        item.setdefault("account", default_list["account"])

            result = run_jxa({"op": "add", "items": items})
            raw_results = result.get("results")
            if not isinstance(raw_results, list):
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 1

            final_results = []
            for index, item in enumerate(items):
                raw_result = raw_results[index] if index < len(raw_results) else {
                    "ok": False,
                    "index": index,
                    "title": item["title"],
                    "error": "脚本未返回该条结果",
                }
                final_results.append(decorate_result(raw_result, item))
            output = {"ok": all(r["ok"] for r in final_results), "results": final_results}
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0 if output["ok"] else 1

        raise InputError("未知命令: " + command + "\n" + USAGE)
    except InputError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
