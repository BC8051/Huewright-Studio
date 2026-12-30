#!/bin/bash
# c.sh MESSAGE_FILE files...: a commit in the worktree
cd /home/claude/work/qa-window; m=$1; shift; git add "$@"; (cat $m; echo; echo "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>") > /tmp/qaw/m.full; git -c user.name=Claude -c user.email=noreply@anthropic.com commit -qF /tmp/qaw/m.full && git log --oneline | head -1
