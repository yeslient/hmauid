# Issue tracker: GitHub

本仓库的需求、规格和任务存放在 GitHub Issues：
https://github.com/yeslient/hmauid

使用 gh CLI，操作时显式指定 --repo yeslient/hmauid。

## 操作约定

- 读取：gh issue view <number> --repo yeslient/hmauid
  --json number,title,body,labels,comments
- 列表：gh issue list --repo yeslient/hmauid --state open
  --json number,title,labels
- 创建：gh issue create --repo yeslient/hmauid
  --title "..." --body-file <path>
- 评论：gh issue comment <number> --repo yeslient/hmauid
  --body-file <path>
- 标签：gh issue edit <number> --repo yeslient/hmauid
  --add-label "..." / --remove-label "..."
- 关闭：先发表结论评论，再执行 gh issue close <number>
  --repo yeslient/hmauid。已关闭的问题也应单独发表评论。

多行正文使用 UTF-8 文件和 --body-file，保留真实换行。
以上命令示意中的换行仅为排版，执行时应组成完整命令。

创建前用 gh repo view --repo yeslient/hmauid
--json nameWithOwner 确认目标；不得向技能上游仓库创建问题。

这些配置记录操作方式，不自动授权创建问题、发表评论、
提交代码或推送；具体行动遵循用户任务授权和 AGENTS.md。

## 层级和依赖

优先使用 GitHub 原生子问题和阻塞依赖。

- 子问题：gh issue create --parent <parent> ...
- 阻塞关系：gh issue edit <child> --add-blocked-by <blocker> ...
- 查询未关闭的阻塞项：
  gh api repos/yeslient/hmauid/issues/<number>
  --jq .issue_dependencies_summary.blocked_by

原生功能不可用时，在子问题正文顶部记录：
Part of #<parent>
Blocked by: #<blocker>

所有阻塞项关闭后，任务才算解除阻塞。

## 技能语义

- “publish to the issue tracker”：创建 GitHub Issue。
- “fetch the relevant ticket”：读取对应 GitHub Issue。

## Pull requests as a triage surface

PRs as a request surface: no.

## Wayfinding operations

- Map：一个带 wayfinder:map 标签的问题，保存
  Notes、Decisions-so-far、Fog。
- 子任务：作为 Map 的子问题，使用 wayfinder:<type> 标签；
  type 为 research、prototype、grilling 或 task。
- Frontier：按 Map 顺序选择未关闭、无未关闭阻塞项、
  且尚未分配负责人的子任务。
- Claim：将任务分配给当前操作者。
- Resolve：发表评论记录答案，关闭任务，并向 Map 的
  Decisions-so-far 补充结论摘要及链接。
