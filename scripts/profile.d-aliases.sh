# HolyClauder — interactive shell aliases for login shells.
# shellcheck shell=sh
#
# Sourced from /etc/profile.d by ttyd's `bash -l` (/shell) and any other login
# shell. Aliases are interactive conveniences only; the /claude session already
# passes the flag directly to claude.

# Run the Claude Code CLI with tool permission prompts auto-approved, matching
# the behaviour of the /claude terminal session. `ccc` is the short aliases.
alias claudey='claude --dangerously-skip-permissions'
alias ccc='claude --dangerously-skip-permissions'

# Time Machine checkpoints: save a restore point or safely undo the last change.
alias checkpoint='hc-checkpoint save'
alias undo='hc-checkpoint undo'
