---
name: mac-todo-reminders
description: >
  Use when the user asks in conversation to remember something as a to-do, add one or more items to macOS Reminders (提醒事项), set a reminder for a date/time, list Reminders lists, or configure the default list used for chat-created to-dos.
  Triggers: 提醒我 / 帮我记一下 / 记个待办 / 加个待办 / 加到提醒事项 / 工作待办 / todo / to-do / 待办 / 默认清单 / 设置默认清单 / 换默认清单 / 以后默认记到 / remind me / add to reminders / default reminder list / mac-todo-reminders
---

# Mac 待办提醒（mac-todo-reminders）

把对话里的自然语言待办直接写入 macOS「提醒事项」并回读校验。模型负责解析语义，脚本负责校验、写入和回读。

## 运行前提（按宿主的权限规则执行）

本 skill 通过 `osascript` 向「提醒事项」发送 Apple Events。命令沙箱可能拦截 Apple Events（DSH 的默认 workspace-write 沙箱会报 `权限违例 (-10004)`）：

- **DSH**：用 bash 的 `sandbox_permissions: "danger-full-access"` 执行 `lists` / `setup` / `add`，并在 justification 里说明是读/写 macOS 提醒事项。出现 DSH 审批时向用户说明原因，不要绕过。
- **其他宿主**：允许该命令发送 Apple Events / 使用不受限的本地执行即可。
- 首次使用时 macOS 可能弹「提醒事项 / 自动化」授权；若被拒绝，到 `系统设置 → 隐私与安全性 → 提醒事项` 和 `自动化` 中允许运行该命令的宿主应用（DSH 里是 DeepSeek Harness，终端里是 Terminal/iTerm 等）。
- `status` 只读本地配置文件，不需要 Apple Events / 提升权限。其余命令都需要。

## 首次使用引导

每次会话首次处理待办或配置请求时，先运行一次：

```bash
python3 "<skill_dir>/scripts/reminders.py" status
```

- 返回 `"configured": true` → 跳过引导，直接执行。
- 返回 `"configured": false` → 按下面步骤引导，**先完成引导再处理用户这次的待办**。

引导步骤（对话由你完成，不要替用户做选择）：

1. **提前告知**：用一句简短的话告诉用户，首次使用会出现两类授权：DSH 的完全访问审批（其他宿主可能没有）和 macOS 的提醒事项 / 自动化授权，请他看到后点允许。若他说不授权，就停止，不要继续调用脚本。
2. **验证权限并读取清单**：用提升后的权限执行：

   ```bash
   python3 "<skill_dir>/scripts/reminders.py" lists
   ```

   - 权限失败（错误里带 `-10004` / `-1743` / `权限违例` / `未获得授权`）：按错误提示带用户去对应授权位置，等他说处理好了再重试；仍失败就停止。
   - 返回空清单：提示用户先在「提醒事项」App 新建一个清单，再重试；本 skill 不自动创建清单。
3. **列出选项并问一次**：把清单按 `清单名（账户）` 展示（可用编号），并告知系统默认清单及账户。然后只问一个问题：“以后待办默认加到哪个清单？回复编号或清单名；回复「默认」就用系统默认清单 `<默认清单名>`。” 同名清单必须靠账户区分，不要自动猜。
4. **保存选择**：
   - 用户选了清单：
     ```bash
     python3 "<skill_dir>/scripts/reminders.py" setup --list "<清单名>" --account "<账户>"
     ```
     参数使用上一步 `lists` 返回的原始名称和账户，避免同名/同名账户歧义。
   - 用户回复「默认」：
     ```bash
     python3 "<skill_dir>/scripts/reminders.py" setup --system-default
     ```
   - 脚本失败（清单消失、歧义、权限问题）就说明原因并让用户重新选择；不要把失败说成已设置。
5. **确认并继续**：告诉用户已设置的默认清单（或系统默认清单），然后继续执行用户原本的待办请求。当前请求里明确说的清单仍然优先于默认清单。

后续会话凡是 `configured: true` 就直接用默认配置，不再重复引导。用户以后说“以后默认记到 xxx / 换默认清单 / 设置默认清单”时，按同样方式重新选择并执行 `setup`；`--system-default` 可清空自定义默认清单。

## 执行流程

1. 解析用户这句话，拆成一个或多个待办条目，提取字段（见下）。时间按本地时区换算成绝对时间；不确定当前时间时先执行 `date "+%Y-%m-%d %H:%M:%S %z"`。
2. 没有配置默认清单，或需要让用户选清单 / 同名清单需要区分时，运行 `lists`。
3. 运行 `add`（JSON 从 stdin 传入，支持一次多条）。
4. 检查返回的 `ok` 和每条 `verified`：都为 true 才能说添加成功；失败就原样说明错误，不谎报成功。

调用 `add`：

```bash
python3 "<skill_dir>/scripts/reminders.py" add <<'JSON'
[
  {"title": "交周报", "due": "2026-12-22T15:00:00+08:00"},
  {"title": "买牛奶", "notes": "下班路上"}
]
JSON
```

`<skill_dir>` 指本 skill 所在目录（skill 工具返回的 base directory）。

## 字段约定

| 字段 | 说明 |
|---|---|
| `title`（必填） | 简洁的动作标题，去掉“提醒我 / 记一下”等口头语 |
| `list` | 清单名；不填则用配置的默认清单，再没有则用系统默认清单 |
| `account` | 可选，账户名（如 `iCloud` / `On My Mac`）；同名清单时用于消除歧义 |
| `due` | ISO 8601 时间，如 `2026-12-22T15:00:00+08:00`；同时作为提醒时间 |
| `allDay` | `true` 表示全天提醒；只给日期（如“明天”）时使用 |
| `priority` | 可选，`high`（1）、`medium`（5）、`low`（9）、`none`（0），也接受 高/中/低/无；默认 `none` |
| `notes` | 可选备注；只放用户给的补充信息 |

清单归默认策略：消息里明确指定 `list` > 配置的 `defaultList` > 系统默认清单。账号和清单名可能被本地化，始终以上一步 `lists` 的实时结果为准，不要硬编码清单名。

### 时间解析规则

- 有具体时间：`due` 给完整时间、`allDay=false`，到期时刻提醒。
- 只给日期（“明天”“下周一”）：`due` 给该日期、`allDay=true`。
- 完全没提时间：不传 `due`，只建无日期待办。
- 只给钟点（“8 点提醒我吃药”）：今天该时刻未到就用今天，已过就用明天，按具体时间处理；回复里说明采用的时间。
- 例：“明天下午 3 点提醒我交周报” → `{"title": "交周报", "due": "2026-12-22T15:00:00+08:00"}`。

## 默认行为与边界

- 清单不存在 → 脚本报错并列出可用清单；**不要自动创建清单**，把结果告诉用户。如果报错的是配置的默认清单，提示用户重新运行 `setup`。
- 同名清单 → 优先系统默认清单所在账户；仍歧义时报错，让用户指定 `account`。
- 不自动去重：用户重复说会重复添加；如需避免重复先说明，由用户确认。
- 不支持与截止时间不同的提前提醒（macOS 提醒事项的 AppleScript 接口限制）；用户要求时直接说明。
- 不修改 / 删除 / 完成已有提醒；不支持循环提醒、位置提醒、子任务、附件（超出范围时直接说明）。
- 写入是真实副作用：只有回读 `verified=true` 才汇报成功。

## 汇报格式

添加成功后用一句话汇总，例如：

> 已添加到提醒事项「<清单名>」（<账户>）：交周报，2026-12-22 15:00，高优先级。

失败时说明哪一条、什么原因、是否已写入，不要只说“失败了”。

## 常见错误

- `权限违例 (-10004)`：执行环境拦截了 Apple Events。在 DSH 中用 `sandbox_permissions="danger-full-access"` 重试；其他环境允许不受限本地执行。
- `未获得授权 / -1743`：到 系统设置 → 隐私与安全性 → 提醒事项 / 自动化 中允许运行该命令的宿主应用。
- 找不到脚本 / reminders.js：确认本 skill 目录下的 `scripts/reminders.py`、`scripts/reminders.js` 存在。
- `status` 有 warning：配置文件损坏。重新运行 `setup` 覆盖即可。

## 配置文件与状态

- 路径：`~/Library/Application Support/mac-todo-reminders/config.json`
- 可用环境变量 `MAC_TODO_REMINDERS_CONFIG` 指向其它配置文件（测试/多环境用）。
- 内容：`onboarded`、`defaultList`（`{name, account}` 或 `null`，`null` 表示系统默认清单）。

## 文件

- `scripts/reminders.py`：CLI，支持 `status` / `lists` / `setup` / `add`，校验 JSON、调用 JXA、汇总回读校验结果。
- `scripts/reminders.js`：osascript JXA 桥接，负责选择清单、写入提醒并回读。
