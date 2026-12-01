#!/usr/bin/env bash
# Deploy this repository's literature-meeting-deck/ subdirectory to the directory
# WorkBuddy loads the skill from. Thin wrapper over scripts/install.py --host workbuddy,
# kept so the old habit (bash sync-skill.sh) keeps working.
#
#   repo (source of truth):  ~/Documents/earthquake/literature-meeting-deck/
#   deployed copy (loaded):  ~/.workbuddy/skills/literature-meeting-deck/
#
# Why this is a wrapper and not a copy any more: the source SKILL.md is host-neutral
# (open Agent Skills front matter). WorkBuddy's private fields (display_name,
# description_zh/en, category, version, the ViewImage whitelist) are injected at deploy
# time by install.py. A plain copy of the source would overwrite them and break the skill
# in WorkBuddy, and a byte-wise diff of the two SKILL.md files would always report drift.
# So: deploy = install.py --host workbuddy, check = install.py --check --host workbuddy.
#
# usage:  bash sync-skill.sh            deploy repo -> WorkBuddy (install.py --host workbuddy)
#         bash sync-skill.sh --check    exit 1 if the deployed copy drifted from the repo
#         bash sync-skill.sh --reverse  copy deployed -> repo (see the caveat below)
#
# --reverse copies the deployed files back into the repository EXCEPT SKILL.md, because the
# deployed SKILL.md carries WorkBuddy's private fields and the source must stay open. To bring
# back a SKILL.md edit made in place, copy the body yourself (below the closing ---) and keep
# the source front matter.
#
# _versions/ (pre-edit backups, gitignored) is NOT synced; each side keeps its own.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="${WORKBUDDY_SKILLS_DIR:-$HOME/.workbuddy/skills}/literature-meeting-deck"
PY=python3
command -v python3 >/dev/null 2>&1 || PY=python

mode="${1:-}"
case "$mode" in
  ""|--check) ;;
  --reverse) ;;
  -h|--help) sed -n '16,20p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "unknown option: $mode (use --check or --reverse)" >&2; exit 2 ;;
esac

if [[ "$mode" != "--reverse" ]]; then
  if [[ "$mode" == "--check" ]]; then
    if [ -n "${WORKBUDDY_SKILLS_DIR:-}" ]; then
      exec "$PY" "$HERE/scripts/install.py" --check --host workbuddy --dest "$DEPLOY_DIR"
    fi
    exec "$PY" "$HERE/scripts/install.py" --check --host workbuddy
  fi
  if [ -n "${WORKBUDDY_SKILLS_DIR:-}" ]; then
    exec "$PY" "$HERE/scripts/install.py" --host workbuddy --dest "$DEPLOY_DIR"
  fi
  exec "$PY" "$HERE/scripts/install.py" --host workbuddy
fi

# --reverse: deployed -> repo, every file except SKILL.md (see the caveat above)
src="$DEPLOY_DIR"; dst="$HERE"
[[ -d "$src" ]] || { echo "deployed copy missing: $src" >&2; exit 1; }
[[ -f "$src/SKILL.md" ]] || { echo "not a skill directory (no SKILL.md): $src" >&2; exit 1; }
changed=0
for rel in README.md references scripts; do
  [[ -e "$src/$rel" ]] || { echo "missing in deployed copy: $rel" >&2; exit 1; }
  if ! diff -rq "$src/$rel" "$dst/$rel" --exclude=__pycache__ --exclude=.slidep >/dev/null 2>&1; then
    echo "reverse: $rel differs (deployed -> repo)"
    if [[ "$rel" == "README.md" ]]; then cp "$src/$rel" "$dst/$rel"; else
      rm -rf "$dst/$rel"; cp -r "$src/$rel" "$dst/$rel"; fi
    changed=1
  fi
done
find "$dst/scripts" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
if [[ $changed -eq 0 ]]; then echo "reverse: nothing to copy (README.md, references, scripts identical)"; else
  echo "reverse: copied. SKILL.md was NOT copied back - move body edits by hand (source front matter must stay open)."; fi
