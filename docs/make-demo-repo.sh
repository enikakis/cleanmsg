#!/usr/bin/env bash
# Creates a throwaway repo with AI-attributed commits, for the demo recording.
set -euo pipefail
dir="${1:-/tmp/cleanmsg-demo}"
rm -rf "$dir" "$dir.git"
git init -q --bare -b main "$dir.git"
git init -q -b main "$dir"
cd "$dir"
git config user.email you@example.com
git config user.name You
git config commit.gpgsign false
footer=$'\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n\nCo-Authored-By: Claude <noreply@anthropic.com>'
c() { echo "$RANDOM" > "file$RANDOM"; git add -A; git commit -qm "$1"; }
c "Initial commit"
c "Add login form${footer}"
c $'Validate e-mail on submit\n\nCo-authored-by: Copilot <175728472+Copilot@users.noreply.github.com>'
c "Fix typo in README"
c "Add password reset flow${footer}"
git remote add origin "$dir.git"
git push -q -u origin main
