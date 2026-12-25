# Fotofiks agent guidelines

## Keep Navi’s Main chat private

- Main is for the owner and Navi herself. Agents, automations and integrations must never use Main to send messages, tasks, approvals or tests. Never steer, edit or delete messages there. An agent working on Navi has no special access.
- Never read, search or monitor Main, its previews, replies or records. The sole exception for others is an explicitly owner-authorized, scoped, read-only review through the `review-navi` skill and the enrolled `navi_review` tool. Stop if either is unavailable. Each review requires its own authorization. Never use another route or delegate access.
- Use only named project chats for Fotofiks and fictional fixtures for tests. Use dedicated health or release endpoints to check a deployment. If the only route requires Main, stop and explain.

## Keep agent work in separate worktrees

- Treat the primary checkout and any checkout used by the user or another agent as their workspace. Keep their current branch and use your own worktree for development, even if their checkout is clean. The only routine integration in the primary checkout is the final fast-forward of clean local main described below.
- Before editing, run `git status --short --branch` and `git worktree list` to identify the current checkouts. Fetch `origin` and create a separate worktree on your own task-specific branch from `origin/main`. Use `git worktree add -b codex/<task> <worktree-path> origin/main`. Verify the branch from inside that worktree and use that checkout for edits, builds, and merges.
- Before resuming work on an existing feature branch, merge the latest main into your own worktree with `git pull --no-rebase origin main`. If main cannot be fetched or merged, report the blocker before starting feature work.

## Coordinate overlapping work

- Check the other worktrees and active coordination notes for overlapping files or behaviors before editing. Contact the agent doing the overlapping work and agree who owns each affected section before either agent edits the same code.
- Use an agent message when available. Across chats, post a short per-branch note in the shared `agent-coordination/` directory under the path printed by `git rev-parse --path-format=absolute --git-common-dir`. Include your branch, contact, scope, affected files, and status. Read and update the notes when scope changes, when there is a conflict, and when work is complete.
- Coordinate with the other owner before resolving a merge conflict that affects their work. Share the conflicting section and both intended behaviors. Continue after agreeing on the resolution, or ask the user if the other intent cannot be established. Preserve unrelated files, staged changes, and branches.

## Isolate development servers

- Reserve the default ports for the user, even when idle. These are 5173 (Vite), 8001 (development API) and 8000 (production). Plain `npm run dev` uses the defaults. For agent testing, use your own worktree, check for free non-default loopback ports and point your test frontend at your test backend.
- Record each server’s port and process ID or command session. Verify ownership before stopping or restarting any process. Leave the user’s and other agents’ servers alone unless the user explicitly asks you to manage them.
- Stop every development or test server you started as soon as you finish using it, including frontend, backend, reloaders and child processes. Do this before handoff, even if the task fails, is blocked or is cancelled. Verify that none of your processes still listens on the test or default ports. Report any cleanup failure and the affected ports.

## Inspect UI changes before any push

- Open the running app from your task worktree and reproduce the affected screen or interaction. For layout fixes, capture the before state and the fixed state with matching data and viewport. Inspect the result at desktop width and at the affected narrower width when the layout is responsive.
- Exercise the changed controls and record screenshots of the relevant states, viewport sizes, and interactions checked. Keep screenshot evidence outside the tracked source tree unless the task calls for tracked fixtures. Share the evidence with the reviewer and include it in the handoff.
- Complete visual verification before pushing any UI change, including to a feature branch. A successful build and automated tests are additional checks. If the visual check is blocked, hold the push and report the blocker.

## Review and ship features

- Have a subagent review every feature diff against the requirements and check the validation results before publishing it to `main`. For a UI change, have them inspect the visual evidence too. If you cannot start a subagent, tell the user and hand off the branch, diff, and check results so a human can review the code manually or another worker can take over and arrange the review.
- Fix the issues the reviewer finds, rerun the relevant checks, and send the updated diff back for review. Repeat until the checks pass and the reviewer explicitly approves the final code.
- Once the final code is approved, land the feature on `origin/main` from your own worktree. Use a fast-forward push from the reviewed branch when it contains the current remote main. If branch protection requires a pull request, use the required merge process.
- After publishing to `origin/main`, fetch and fast-forward the user's local `main` as part of the same task. If `main` is checked out in the clean primary checkout, run `git -C <primary-checkout> merge --ff-only origin/main`. If `main` is not checked out in any worktree, run `git fetch --no-tags origin refs/heads/main:refs/heads/main` from your own worktree. Verify that local `main` matches `origin/main` and that the primary checkout's selected branch is unchanged.
- If local `main` has diverged, has uncommitted changes in its checkout, or is checked out in another agent's worktree, preserve that state and coordinate with its owner. Report any blocker to local synchronization. Keep existing processes running during the update.
- If further fixes cannot meet the acceptance criteria, stop. Tell the user what failed, what you tried, and why the feature cannot pass review. Keep unapproved code off `main`.

## Hand off your changes

- Review the diff and stage only files that belong to your task. In your handoff, include your branch name, what changed, and how you verified it.
