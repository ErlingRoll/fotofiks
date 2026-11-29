# Fotofiks agent guidelines

## Check for concurrent work

- Assume other agents or the user may be working in the repository. Check the current branch and working tree with `git status --short --branch` before starting.
- If the current working tree is in use or contains changes you did not make, use a separate Git worktree for your task. Preserve other people's files, staged changes, and branches.

## Start each task from current `main`

- Always do feature work on your own uniquely named feature branch. Fetch `origin` and create a new branch from `origin/main` before editing. Use a task-specific name such as `feature/raw-preview`.
- Before starting more work on an existing feature branch, pull and merge the latest `main` into that branch with `git pull --no-rebase origin main`. Resolve merge conflicts before continuing, and coordinate with the owner if a resolution would affect their in-progress work.
- If `main` cannot be fetched or merged, report the blocker before starting feature work.

## Hand off your changes

- Review the diff and stage only files that belong to your task. In your handoff, include your branch name, what changed, and how you verified it.
