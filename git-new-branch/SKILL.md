---
name: git-new-branch
description: >
  Use when the user wants to start a new development branch from the latest master (falling back to the remote default branch): check the workspace, switch to the base branch and update it, confirm a lmt/-prefixed branch name with the user, then create and switch to the new branch.
  Triggers: 新建分支/开个新分支/拉个新分支/新建一个分支/切新分支/new branch/git-new-branch
---

# 新建分支（git-new-branch）

从当前分支出发，切到最新 master，确认分支名后创建并切到新分支。所有新分支统一使用 `lmt/` 前缀。

## 输入

`$ARGUMENTS` 可选：

- 规范分支名（如 `fix-login-timeout`、`lmt/fix-login-timeout`）
- 业务描述（如“修复登录超时”）
- 没有参数

## 交互原则

- 凡是需要问用户的地方，用当前宿主的提问工具（DSH 用 `ask_user_question`，其他宿主用等价的 AskUserQuestion 或直接文字提问），**问完等用户回答再继续**。
- 禁止在用户没有确认分支名的情况下创建分支。
- 不要自动 commit、push、reset --hard 或删除任何分支。

## Step 1: 记录状态并检查工作区

```bash
git branch --show-current
git status --porcelain
```

- 如果当前分支为空（detached HEAD），记录为 `(detached)` 后继续。
- 如果工作区有未提交修改，**先问用户，不要自己 stash、不要继续切换**。把修改文件列给用户，问怎么处理：
  - 我先 `git stash`（含未跟踪文件）后继续
  - 用户先自行 commit，完成后告诉我（此时重新检查工作区）
  - 取消本次操作

  用户选择 stash 时才执行：

  ```bash
  git stash push -u -m "git-new-branch: 切分支前暂存"
  ```

  记住已暂存，最后询问用户是否在新分支上 `git stash pop`。
- 用户选择取消则停止，不做任何 git 变更。

## Step 2: 确定基线分支并拉取最新

```bash
git fetch origin --prune
```

先确认基线分支，**优先 master**：

```bash
git rev-parse --verify refs/remotes/origin/master
```

- 存在 → 基线分支为 `master`。
- 不存在 → 用远程默认分支：`git symbolic-ref --short refs/remotes/origin/HEAD`（例如 `origin/main`，去掉 `origin/` 得到 `main`）。
- 两者都取不到 → 问用户基线分支名，不要猜。
- 实际基线不是 master 时，要在最终输出里明确说明，例如“本仓库没有 origin/master，基线使用远程默认分支 main”。

然后切到基线并快进到最新：

```bash
git switch <base>
git merge --ff-only origin/<base>
```

- 本地没有 `<base>` 分支时，用 `git switch -c <base> --track origin/<base>` 创建跟踪分支。
- `--ff-only` 失败（本地基线领先/分叉）→ **停止**，把 `git status -sb` 和 `git log --oneline` 的差异给用户看，让用户处理；不要 reset、不要强拉。
- fetch / switch 失败 → 展示错误并停止，不要创建新分支。

## Step 3: 收集并确认新分支名

1. `$ARGUMENTS` 是规范分支名（纯英文/数字/`-`/`_`/`/`，可直接作为分支名）→ 进入第 5 步规范化。
2. `$ARGUMENTS` 是业务描述 → 进入第 4 步起名。
3. 没有参数：问用户“新分支名是什么？也可以直接给我业务描述，我来按 `lmt/` 前缀起名。”
   - 用户给了名字 → 进入第 5 步规范化。
   - 用户说“没有”“你起”或给出业务描述 → 进入第 4 步；没有业务信息时必须先问：“这次要做什么？简单描述一下业务，我来起名。”
   - 不要在没有业务信息时凭空起名。

4. 根据业务描述起名：
   - 把业务翻译成简洁英文 kebab-case（2~5 个词），可带类型词：`fix-` / `feature-` / `refactor-` / `chore-`（如“修复登录超时” → `lmt/fix-login-timeout`）。
   - 分支名总长度尽量 ≤ 40 字符，全部小写，只含字母、数字、`-`。
   - **起名后必须回问用户确认**：“我起的名字是 `lmt/xxx`，可以吗？”
     - 用户确认 → 创建。
     - 用户说“没有”“不行”或不满意 → 追问更具体的业务信息（或让用户直接给名字），重新起名再确认；不要反复推销同一个名字。
     - 用户否决后给了名字 → 用用户的名字，仍按第 5 步规范化前缀。

5. 规范化前缀：
   - 一律以 `lmt/` 开头；用户只给了 `fix-login-timeout` → 变成 `lmt/fix-login-timeout`。
   - 已经是 `lmt/xxx` → 保持不变。
   - 用户给的完整名字带了别的前缀 → 问是否改用 `lmt/`。

6. 校验：
   ```bash
   git check-ref-format --branch "<name>"
   ```
   - 不合法 → 告诉用户并要求重给，直到合法。
   - 本地或远端已存在同名分支（`git rev-parse --verify refs/heads/<name>` / `refs/remotes/origin/<name>`）→ 问用户换名，或经用户明确同意后切到已有本地分支；不要覆盖或删除。

## Step 4: 创建并切换

```bash
git switch -c "<name>"
```

- 创建成功后校验当前分支：`git branch --show-current`。
- 失败 → 展示错误并停止，不要重试危险操作。

## Step 5: 输出与收尾

告诉用户：

- 原分支 → 基线分支（含最新 commit `git log -1 --oneline`）
- 基线不是 master 时的原因（回退到远程默认分支）
- 新分支名、当前所在分支
- 如果切分支前 stash 过：告知用户，并在用户同意后执行 `git stash pop`（冲突时交给用户处理）
- 当前分支状态 `git status -sb`
