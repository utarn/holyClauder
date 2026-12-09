# HolyGravity — interactive shell aliases for login shells.
# shellcheck shell=sh
#
# Sourced from /etc/profile.d by ttyd's `bash -l` (/shell) and any other login
# shell. Aliases are interactive conveniences only; the /agy session already
# passes the flag directly to agy.

# Run the Antigravity CLI with tool permission prompts auto-approved, matching
# the behaviour of the /agy terminal session.
alias agyy='agy --dangerously-skip-permissions'

# Time Machine checkpoints: save a restore point or safely undo the last change.
alias checkpoint='hg-checkpoint save'
alias undo='hg-checkpoint undo'
