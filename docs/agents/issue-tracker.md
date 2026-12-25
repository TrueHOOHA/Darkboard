# Issue tracker: Gitee

Issues and specs for this repo live as Gitee issues in `TrueHOOHA/Darkboard` (private). Use the configured Gitee MCP server for all tracker operations.

## Conventions

- **Create an issue**: call Gitee MCP `create_issue` with `owner: "TrueHOOHA"`, `repo: "Darkboard"`, `title`, `body` and comma-separated `labels`.
- **Read an issue**: call `get_repo_issue_detail` with the issue number, then `list_comments` with `resource_type: "issue"`.
- **List issues**: call `list_repo_issues` with `owner`/`repo` and the needed `state`, `labels` or `q` filters.
- **Comment on an issue**: call `create_comment` with `resource_type: "issue"`.
- **Update / label / assign**: call `update_issue` with the new `title`, `body`, comma-separated `labels`, `assignee` or `state`.
- **Blocking**: Gitee MCP has no native blocking-edge operation. Put a `Blocked by: #<n>, #<n>` line at the top of the child issue body. A ticket is unblocked when every listed blocker issue is closed.
- **Close**: post the explanation with `create_comment`, then call `update_issue` with `state: "closed"`.
- **Pull requests as a triage surface**: no. Do not treat external PRs as feature requests; the triage skill only reads issues.

The target repository is `TrueHOOHA/Darkboard`, matching `git remote -v`.

## When a skill says "publish to the issue tracker"

Create a Gitee issue in `TrueHOOHA/Darkboard` with the appropriate labels (`ready-for-agent` for ready specs/tickets).

## When a skill says "fetch the relevant ticket"

Read the Gitee issue with `get_repo_issue_detail`, then read its comments with `list_comments`.

## Wayfinding operations

Used by `/wayfinder`.

- **Map**: a Gitee issue labelled `wayfinder:map` carrying the Notes / Decisions-so-far / Fog body.
- **Child ticket**: a Gitee issue with `Part of #<map>`, a `Blocked by:` line when applicable, and label `wayfinder:<type>` (`research`, `prototype`, `grilling` or `task`).
- **Frontier query**: list open issues with `list_repo_issues`, keep children of the map that are unassigned and have no open blocker in their `Blocked by` line; first in issue order wins.
- **Claim**: call `update_issue` to assign the issue to the authenticated Gitee user from `get_user_info`.
- **Resolve**: call `create_comment` with the answer, `update_issue` to `state: "closed"`, then add a context pointer under the map's `## Decisions so far` heading.
