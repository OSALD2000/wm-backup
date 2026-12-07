#!/bin/sh
# Beide Anleitungen und Skill-Kopien gleich halten (CLAUDE.md "Codex und Claude Code"):
# sh tests/docs.sh
cd "$(dirname "$0")/.." || exit 1
cmp -s CLAUDE.md AGENTS.md || { echo "CLAUDE.md != AGENTS.md"; exit 1; }
for f in $(cd .claude/skills && find . -type f); do
    # Kopien unterscheiden sich nur durch Anleitungsnamen und Werkzeugpfad
    sed 's/CLAUDE\.md/AGENTS.md/g; s/\.claude\/skills/.agents\/skills/g' ".claude/skills/$f" |
        sed 's|`AGENTS.md`/`AGENTS.md`|`AGENTS.md`/`CLAUDE.md`|g' | cmp -s - ".agents/skills/$f" ||
        { echo "Skill-Kopie weicht ab: $f"; exit 1; }
done
echo ok
