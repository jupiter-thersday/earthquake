#!/usr/bin/env bash
# Sync this repository's literature-meeting-deck/ subdirectory to the directory
# WorkBuddy loads the skill from.
#
#   repo (source of truth):  ~/Documents/earthquake/literature-meeting-deck/
#   deployed copy (loaded):  ~/.workbuddy/skills/literature-meeting-deck/
#
# WorkBuddy finds a skill only when SKILL.md sits at the TOP of a directory under
# ~/.workbuddy/skills/. In this repository the skill is a sub-project inside a bigger
# repository, so the deployed copy cannot be a checkout of the repository: it has to
# be a plain copy with the subdirectory's contents lifted to its top level. Git has
# no native way to do that (a sparse checkout keeps the repository root, which nests
# the skill one level too deep), hence this script.
#
# usage:  bash sync-skill.sh            copy repo -> deployed (default)
#         bash sync-skill.sh --check    exit 1 if the two differ (no copying)
#         bash sync-skill.sh --reverse  copy deployed -> repo (after editing in place)
#
# _versions/ (pre-edit backups, gitignored) is NOT synced; each side keeps its own.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$HERE"
DEPLOY_DIR="${WORKBUDDY_SKILLS_DIR:-$HOME/.workbuddy/skills}/literature-meeting-deck"
ITEMS=(SKILL.md README.md .gitignore .gitattributes references scripts)

mode="${1:-}"
case "$mode" in
  ""|--reverse) ;;
  --check) ;;
  -h|--help) sed -n '2,20p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) echo "unknown option: $mode (use --check or --reverse)" >&2; exit 2 ;;
esac

if [[ "$mode" == "--reverse" ]]; then src="$DEPLOY_DIR"; dst="$REPO_DIR"; else src="$REPO_DIR"; dst="$DEPLOY_DIR"; fi

[[ -d "$src" ]] || { echo "source missing: $src" >&2; exit 1; }
[[ -f "$src/SKILL.md" ]] || { echo "not a skill directory (no SKILL.md): $src" >&2; exit 1; }

if [[ "$mode" == "--check" ]]; then
  if [[ ! -d "$dst" ]]; then echo "deployed copy missing: $dst (run sync-skill.sh)"; exit 1; fi
  # sync-skill.sh itself lives only in the repository; it is not part of the deployed skill
  if diff -rq "$src" "$dst" --exclude=_versions --exclude=__pycache__ --exclude=.slidep --exclude=sync-skill.sh >/dev/null; then
    echo "in sync: $dst"; exit 0
  fi
  echo "OUT OF SYNC (repo -> deployed would change):"; diff -rq "$src" "$dst" --exclude=_versions --exclude=__pycache__ --exclude=.slidep --exclude=sync-skill.sh || true
  exit 1
fi

mkdir -p "$dst"
for item in "${ITEMS[@]}"; do
  [[ -e "$src/$item" ]] || { echo "missing in source: $item" >&2; exit 1; }
  rm -rf "$dst/$item"
  cp -r "$src/$item" "$dst/$item"
done
find "$dst/scripts" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
echo "synced ($([[ "$mode" == "--reverse" ]] && echo 'deployed -> repo' || echo 'repo -> deployed')): $dst"
