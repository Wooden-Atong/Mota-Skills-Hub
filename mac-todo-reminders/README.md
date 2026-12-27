# mac-todo-reminders

A macOS Reminders skill for agents: turn chat sentences into Apple Reminders (提醒事项) to-dos, with first-use onboarding, default-list memory and read-after-write verification.

把聊天里的待办直接写进 macOS「提醒事项」。支持一次添加多条、截止时间/全天、优先级、备注和清单选择，写入后会回读校验。

## 功能

- 自然语言 → 提醒事项：标题、日期/时间、全天、优先级、备注
- 一次添加多条
- 查询清单；同名清单按账户区分
- 首次使用对话引导：授权说明 + 选择默认清单
- 默认清单记忆：消息中指定清单 > 配置的默认清单 > 系统默认清单
- 回读校验：只有真正写入并校验通过才报告成功

暂不支持：修改 / 删除 / 完成已有提醒、与截止时间不同的提前提醒、循环提醒、位置提醒、子任务、附件、自动创建清单、自动去重。

## 环境要求

- macOS，使用系统自带「提醒事项」
- Python 3（`/usr/bin/python3`；如果系统没有，可安装 Xcode Command Line Tools 或 Python 3）
- 支持 `SKILL.md` 的 agent（已在 macOS 27.2.1 + DSH 上实测，其他版本/宿主未验证）

## 安装

把本目录放到 agent 的 skills 目录，目录名保持 `mac-todo-reminders`：

- DSH：`~/.agents/skills/mac-todo-reminders`
- Claude Code：`~/.claude/skills/mac-todo-reminders`
- 其他宿主：按其 skills 目录规则放置

安装后在新会话里说一句类似“提醒我明天下午 3 点交周报”，agent 就会加载本 skill。

> 在 DSH 中，发送 Apple Events 会被默认 workspace-write 沙箱拦截；本 skill 会让 agent 用完全访问执行并请求审批，这是写入系统提醒事项所必需的。其他宿主也需要允许命令发送 Apple Events。

## 首次使用

首次触发时，agent 会先运行 `status` 检查配置，然后按引导完成：

1. 说明会出现的 DSH / macOS 权限提示
2. 读取并展示你的提醒事项清单
3. 询问一次默认清单（也可以选择系统默认清单）
4. 保存配置，并继续完成你这次的待办

配置保存在：

```
~/Library/Application Support/mac-todo-reminders/config.json
```

可用环境变量 `MAC_TODO_REMINDERS_CONFIG` 指向其他配置文件。

重设默认清单：对 agent 说“以后默认记到 工作待办”，或运行下面的 `setup` 命令。

## 用法

直接对 agent 说：

- “提醒我明天下午 3 点交周报”
- “帮我记两个待办：买牛奶；周五前写周报”
- “记到 日常清单：整理接口文档”
- “以后默认记到 工作待办”

直接运行 CLI：

```bash
python3 scripts/reminders.py status
python3 scripts/reminders.py lists

# 选一个已有清单作为默认清单（同名清单要带 --account）
python3 scripts/reminders.py setup --list "工作待办" --account "iCloud"

# 使用系统默认清单
python3 scripts/reminders.py setup --system-default

python3 scripts/reminders.py add <<'JSON'
[
  {"title": "交周报", "due": "2026-12-22T15:00:00+08:00", "priority": "high"},
  {"title": "买牛奶", "notes": "下班路上"}
]
JSON
```

字段说明：

| 字段 | 说明 |
|---|---|
| `title` | 必填，提醒标题 |
| `list` | 可选，清单名；不填用配置的默认清单，再没有则用系统默认清单 |
| `account` | 可选，账户名（如 `iCloud` / `On My Mac`），用于区分同名清单 |
| `due` | 可选，ISO 8601 时间；有具体时间时默认在同一时刻提醒 |
| `allDay` | 可选，`true` 表示全天提醒；只给日期时使用 |
| `priority` | 可选，`none` / `low` / `medium` / `high` |
| `notes` | 可选，备注 |

## 权限与排障

- `权限违例 (-10004)`：命令沙箱拦截了 Apple Events。DSH 下需要 `danger-full-access`；其他宿主需要允许命令发送 Apple Events。
- `未获得授权 / -1743`：到 `系统设置 → 隐私与安全性 → 提醒事项 / 自动化` 中允许运行该命令的宿主应用（DSH 是 DeepSeek Harness，终端里是 Terminal/iTerm 等）。
- 找不到清单：用 `lists` 查看实时清单；同名清单需同时指定 `account`。本 skill 不会自动创建清单。
- 默认清单失效：重新运行 `setup`，或对 agent 说“换默认清单”。
- 配置文件损坏：`status` 会给出 `warning`，重新运行 `setup` 覆盖即可。

## 隐私

- 所有数据只在本机：脚本通过 `osascript` 调用 macOS 提醒事项，不发送网络请求。
- 配置只保存默认清单的名称、账户和引导状态。
- 只添加新提醒，不会修改或删除已有提醒；新增项会回读校验。

## 文件

- `SKILL.md`：agent 使用说明（首次引导、字段、限制）
- `scripts/reminders.py`：CLI（`status` / `lists` / `setup` / `add`）
- `scripts/reminders.js`：osascript JXA 桥接
