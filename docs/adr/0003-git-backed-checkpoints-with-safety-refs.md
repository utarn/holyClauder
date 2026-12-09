# Git-backed checkpoints with append-only undo and hidden safety refs

**Status**: accepted

HolyClauder's Time Machine / Undo feature uses standard Git commits inside each `/workspace/<project>` as the sole checkpoint mechanism (no parallel backup store). Undo never discards work destructively: before restoring an earlier state, any dirty working-tree changes and non-ignored untracked files are snapshotted into a hidden Git ref (`refs/holyclauder/undo-backups/<timestamp>`) via a temporary `GIT_INDEX_FILE`, and restoring an earlier checkpoint creates an append-only restore commit rather than rewriting branch history.

## Considered options

- **Bare `git reset --hard HEAD~1`** — rejected: permanently destroys uncommitted edits/untracked files if clicked accidentally, and rewrites pushed commits, causing confusing force-push failures for beginners who push to GitHub.
- **Separate tarball/copy snapshot store outside Git** — rejected: duplicates disk space, drifts from `git status`/GitHub history, and introduces a second versioning model for `claude` and users to reason about.
- **`git stash` for pre-undo safety** — rejected: stashes pollute the user's normal `git stash list`, drop untracked files unless carefully flagged, and are fragile when mixed with agent-invoked git commands.

## Consequences

- Every undo is itself recoverable via `hc-checkpoint redo` (or the dashboard Redo button) from `refs/holyclauder/undo-backups/*`, and every past checkpoint remains reachable in linear history without force-pushing.
- `hc-checkpoint` enforces a secret guardrail before staging: `.env` and `.env*.local` (excluding `.env.example`/`.env.sample`/`.env.template`) and private keys (`*.pem`, `*.key`) are automatically ensured in `.gitignore` and never staged.
- `scripts/seed-claude-checkpoint-rule.sh` seeds `~/.claude/config/rules/holyclauder-checkpoints.md` so `claude` auto-initializes new projects with safe `.gitignore` defaults and saves named checkpoints before risky multi-file edits.
