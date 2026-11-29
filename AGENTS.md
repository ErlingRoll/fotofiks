# Fotofiks agent guidelines

## Check for concurrent work

- Assume other agents or the user may be working in the repository. Check the current branch and working tree with `git status --short --branch` before starting.
- If the current working tree is in use or contains changes you did not make, use a separate Git worktree for your task. Preserve other people's files, staged changes, and branches.

## Start each task from current `main`

- Always do feature work on your own uniquely named feature branch. Fetch `origin` and create a new branch from `origin/main` before editing. Use a task-specific name such as `feature/raw-preview`.
- Before starting more work on an existing feature branch, pull and merge the latest `main` into that branch with `git pull --no-rebase origin main`. Resolve merge conflicts before continuing, and coordinate with the owner if a resolution would affect their in-progress work.
- If `main` cannot be fetched or merged, report the blocker before starting feature work.

## Review and ship features

- Have a subagent review every feature diff against the requirements and check the validation results before publishing it to `main`. If you cannot start a subagent, tell the user and hand off the branch, diff, and check results so a human can review the code manually or another worker can take over and arrange the review.
- Fix the issues the reviewer finds, rerun the relevant checks, and send the updated diff back for review. Repeat until the checks pass and the reviewer explicitly approves the final code.
- Once the final code is approved, always merge the feature branch into `main` and push it to `origin/main`. If branch protection requires a pull request, use the required merge process to land the feature on `main`.
- If it becomes clear that further fixes cannot meet the acceptance criteria, stop. Tell the user what failed, what you tried, and why the feature cannot pass review. Keep unapproved code off `main`.

## Hand off your changes

- Review the diff and stage only files that belong to your task. In your handoff, include your branch name, what changed, and how you verified it.
