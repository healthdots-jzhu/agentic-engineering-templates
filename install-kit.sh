#!/usr/bin/env bash
# install-kit.sh - copy an agentic engineering template's kit into a target repo.
#
# Usage:
#   ./install-kit.sh [options] <template> <target-repo-dir>
#   ./install-kit.sh --list
#
# A template's kit is <template>/kit/ layered over shared/kit/ (files in the template win).
#
# Options:
#   --dry-run          Show what would happen; change nothing.
#   --show-diff        With conflicts, print a unified diff for each one.
#   --skip-conflicts   Copy everything that doesn't conflict and leave conflicting files
#                      untouched (use after you have merged them by hand).
#   --commit           After copying, create a branch and commit the kit files.
#   --branch <name>    Branch for --commit (default: chore/agentic-playbook).
#   --list             List available templates.
#   -h, --help         Show this help.
#
# What counts as a conflict: a file that already exists in the target with different
# content (or a directory where the kit has a file). Identical files are skipped, so the
# script is safe to re-run. When conflicts exist and --skip-conflicts is not given,
# NOTHING is copied: merge the files by hand, then re-run with --skip-conflicts.
#
# .gitignore is never a conflict: the kit's entries are appended once, between markers.
#
# Works with macOS bash 3.2 and Linux bash.

set -euo pipefail

DRY_RUN=0; SHOW_DIFF=0; SKIP_CONFLICTS=0; DO_COMMIT=0; BRANCH="chore/agentic-playbook"; TARGET=""; TEMPLATE=""; LIST=0
POSITIONAL=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --show-diff) SHOW_DIFF=1 ;;
    --skip-conflicts) SKIP_CONFLICTS=1 ;;
    --commit) DO_COMMIT=1 ;;
    --branch) shift; BRANCH="${1:?--branch needs a name}" ;;
    --list) LIST=1 ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    -*) echo "Unknown option: $1" >&2; exit 64 ;;
    *) POSITIONAL+=("$1") ;;
  esac
  shift
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SHARED_DIR="$SCRIPT_DIR/shared/kit"

list_templates() {
  local d
  for d in "$SCRIPT_DIR"/template-*/; do
    [[ -d "$d/kit" ]] || continue
    d="${d%/}"; printf '  %-16s %s\n' "$(basename "$d")" "$(head -1 "$d/README.md" 2>/dev/null | sed 's/^# *//')"
  done
}
if [[ $LIST -eq 1 ]]; then echo "Available templates:"; list_templates; exit 0; fi
if [[ ${#POSITIONAL[@]} -ne 2 ]]; then
  sed -n '2,28p' "$0"; echo; echo "Available templates:"; list_templates; exit 64
fi
TEMPLATE="${POSITIONAL[0]%/}"; TARGET="${POSITIONAL[1]}"
TPL_DIR="$SCRIPT_DIR/$TEMPLATE/kit"
if [[ "$TEMPLATE" == */* || ! -d "$TPL_DIR" ]]; then
  echo "Unknown template '$TEMPLATE'. Available templates:" >&2; list_templates >&2; exit 64
fi
KIT_VERSION="$(cat "$TPL_DIR/tools/agentic/KIT_VERSION" 2>/dev/null || echo unknown)"
# Source folder for a kit file: the template's version if it has one, else the shared one.
src_for() { if [[ -e "$TPL_DIR/$1" ]]; then echo "$TPL_DIR"; else echo "$SHARED_DIR"; fi; }
MARK_BEGIN="# >>> Agentic Engineering Playbook (managed by install-kit.sh) >>>"
MARK_END="# <<< Agentic Engineering Playbook <<<"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
die()  { echo "ERROR: $*" >&2; exit 1; }

# ------------------------------------------------------------------ preflight
[[ -d "$TARGET" ]] || die "target '$TARGET' is not a directory."
TARGET="$(cd "$TARGET" && pwd -P)"
TOP="$(git -C "$TARGET" rev-parse --show-toplevel 2>/dev/null || true)"
[[ -n "$TOP" ]] || die "target '$TARGET' is not inside a git repository."
TOP="$(cd "$TOP" && pwd -P)"
[[ "$TOP" == "$TARGET" ]] || die "target must be the repository root ($TOP), not a subfolder."
[[ "$TARGET" != "$SCRIPT_DIR" ]] || die "target is the playbook repo itself."
git -C "$TARGET" rev-parse --verify -q HEAD >/dev/null || die "target repo has no commits yet; make an initial commit first."

# Kit file list (relative paths), excluding the .gitignore fragment which is handled separately.
KIT_FILES=()
while IFS= read -r f; do KIT_FILES+=("$f"); done < <(
  { (cd "$TPL_DIR" && find . -type f); [[ -d "$SHARED_DIR" ]] && (cd "$SHARED_DIR" && find . -type f); } \
    | grep -v -e '/\.gitignore\.agentic$' -e '/__pycache__/' | sed 's#^\./##' | LC_ALL=C sort -u)
GITIGNORE_SRC="$(src_for .gitignore.agentic)/.gitignore.agentic"

is_kit_path() { local p="$1" k; for k in "${KIT_FILES[@]}"; do [[ "$k" == "$p" ]] && return 0; done; [[ "$p" == ".gitignore" ]]; }

# Uncommitted changes outside kit paths would end up mixed into the kit commit: refuse.
DIRTY_OUTSIDE=()
while IFS= read -r -d '' entry; do
  path="${entry:3}"
  is_kit_path "$path" || DIRTY_OUTSIDE+=("$path")
done < <(git -C "$TARGET" status --porcelain -z --untracked-files=all)
if [[ ${#DIRTY_OUTSIDE[@]} -gt 0 ]]; then
  echo "The target has uncommitted changes unrelated to the kit:" >&2
  printf '  %s\n' "${DIRTY_OUTSIDE[@]:0:20}" >&2
  die "commit or stash them first, so the kit lands in a clean commit."
fi

# ------------------------------------------------------------------ classify
NEW=(); SAME=(); CONFLICT=()
for f in "${KIT_FILES[@]}"; do
  t="$TARGET/$f"
  if [[ -d "$t" ]]; then CONFLICT+=("$f")
  elif [[ ! -e "$t" ]]; then NEW+=("$f")
  elif cmp -s "$(src_for "$f")/$f" "$t"; then SAME+=("$f")
  else CONFLICT+=("$f")
  fi
done
# A parent path that exists as a file blocks creating the directory.
BLOCKED=()
for f in "${NEW[@]+"${NEW[@]}"}"; do
  d="$(dirname "$f")"
  while [[ "$d" != "." ]]; do
    if [[ -e "$TARGET/$d" && ! -d "$TARGET/$d" ]]; then BLOCKED+=("$f (parent '$d' is a file)"); break; fi
    d="$(dirname "$d")"
  done
done
GITIGNORE_ACTION="append"
if [[ -f "$TARGET/.gitignore" ]] && grep -qF "$MARK_BEGIN" "$TARGET/.gitignore"; then GITIGNORE_ACTION="present"; fi

# ------------------------------------------------------------------ report
bold "Template $TEMPLATE (kit v$KIT_VERSION) -> $TARGET"
echo "  new files to copy:     ${#NEW[@]}"
echo "  identical (skip):      ${#SAME[@]}"
echo "  conflicts:             ${#CONFLICT[@]}"
echo "  .gitignore entries:    $GITIGNORE_ACTION"
if [[ ${#BLOCKED[@]} -gt 0 ]]; then
  echo; bold "Blocked paths (a file exists where the kit needs a folder):"
  printf '  %s\n' "${BLOCKED[@]}"
  die "rename or remove those files, then re-run."
fi

if [[ ${#CONFLICT[@]} -gt 0 ]]; then
  echo; bold "Conflicts: these files already exist in the target with different content"
  for f in "${CONFLICT[@]}"; do echo "  $f"; done
  if [[ $SHOW_DIFF -eq 1 ]]; then
    for f in "${CONFLICT[@]}"; do
      [[ -f "$TARGET/$f" ]] || continue
      echo; bold "--- diff: target/$f  vs  $TEMPLATE/$f"
      diff -u "$TARGET/$f" "$(src_for "$f")/$f" || true
    done
  fi
  if [[ $SKIP_CONFLICTS -eq 0 ]]; then
    cat <<EOF

Nothing was copied. Merge each conflicting file by hand, then re-run with --skip-conflicts.
  Compare one file:   diff -u "$TARGET/<file>" "$TPL_DIR/<file>"   (shared files: $SHARED_DIR/<file>)
  Compare all:        $0 --show-diff $TEMPLATE "$TARGET"
Merge tips:
  - CLAUDE.md / AGENTS.md: keep your existing content and add the kit's sections
    (workflow, task loop, hard rules) at the top.
  - .claude/settings.json: merge the "permissions" and "hooks" objects; keep both sides' entries.
  - .pre-commit-config.yaml: add the kit's repos/hooks to your existing list.
  - Any other file: decide which version wins; the kit version is in $TPL_DIR (or $SHARED_DIR).
After merging:      $0 --skip-conflicts $TEMPLATE "$TARGET"
EOF
    exit 2
  fi
  echo; echo "--skip-conflicts given: leaving these files as they are (make sure you merged them)."
fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo; bold "Dry run: would copy"
  for f in "${NEW[@]+"${NEW[@]}"}"; do echo "  + $f"; done
  [[ "$GITIGNORE_ACTION" == "append" ]] && echo "  + .gitignore (append kit entries)"
  exit 0
fi

# ------------------------------------------------------------------ copy
for f in "${NEW[@]+"${NEW[@]}"}"; do
  mkdir -p "$TARGET/$(dirname "$f")"
  cp -p "$(src_for "$f")/$f" "$TARGET/$f"
done
for x in tools/agentic/agentic.py tools/agentic/bootstrap.sh; do
  [[ -f "$TARGET/$x" ]] && chmod +x "$TARGET/$x"
done
if [[ "$GITIGNORE_ACTION" == "append" ]]; then
  {
    [[ -s "$TARGET/.gitignore" && -n "$(tail -c1 "$TARGET/.gitignore")" ]] && echo
    echo "$MARK_BEGIN"
    grep -v '^# --- Agentic Engineering Playbook' "$GITIGNORE_SRC"
    echo "$MARK_END"
  } >> "$TARGET/.gitignore"
fi
echo; bold "Copied ${#NEW[@]} file(s)."

# ------------------------------------------------------------------ validate
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  (cd "$TARGET" && python3 tools/agentic/agentic.py config validate) || echo "  (fix agentic.config.toml, then re-run: python3 tools/agentic/agentic.py config validate)"
else
  echo "  Python 3.11+ not found; skipped config validation."
fi

# ------------------------------------------------------------------ commit
COMMITTED=0
if [[ $DO_COMMIT -eq 1 ]]; then
  current="$(git -C "$TARGET" rev-parse --abbrev-ref HEAD)"
  if [[ "$current" != "$BRANCH" ]]; then
    if git -C "$TARGET" show-ref --verify -q "refs/heads/$BRANCH"; then
      git -C "$TARGET" checkout -q "$BRANCH"
    else
      git -C "$TARGET" checkout -q -b "$BRANCH"
    fi
  fi
  paths=(.gitignore)
  for f in "${KIT_FILES[@]}"; do [[ -e "$TARGET/$f" ]] && paths+=("$f"); done
  git -C "$TARGET" add -- "${paths[@]}"
  if git -C "$TARGET" diff --cached --quiet; then
    echo "Nothing new to commit."
  else
    # The kit's own pre-commit hooks aren't installed yet in a fresh adoption; normal hooks still run.
    git -C "$TARGET" commit -q -m "chore: adopt agentic engineering $TEMPLATE (kit v$KIT_VERSION)" \
      -m "Adds agentic.config.toml, CLAUDE.md, AGENTS.md, REVIEW.md, .claude/ (skills, agents, hooks), tools/agentic/ and pre-commit config."
    echo "Committed on branch $BRANCH: $(git -C "$TARGET" rev-parse --short HEAD)"
    COMMITTED=1
  fi
fi

# ------------------------------------------------------------------ next steps
cat <<EOF

Next steps (see $TEMPLATE/PLAYBOOK.md, section 3):
  1. Edit agentic.config.toml: project name, base_branch, and one [[components]] block per
     app/service with your real paths and commands (the kit ships web / claims-api / rules-engine examples).
  2. Fill in REVIEW.md and the "Repo notes" section of CLAUDE.md.
  3. Check:  python3 tools/agentic/agentic.py config validate
             bash tools/agentic/bootstrap.sh --check
EOF
if [[ ${#CONFLICT[@]} -gt 0 ]]; then
  echo "  !  You skipped ${#CONFLICT[@]} conflicting file(s); make sure your merged versions include the kit's content."
fi
if [[ $COMMITTED -eq 1 ]]; then
  echo "  4. Commit your config edits, push $BRANCH and open a PR. After it merges, each engineer runs:"
else
  echo "  4. Commit:  git checkout -b $BRANCH && git add -A && git commit -m \"chore: adopt agentic engineering $TEMPLATE (kit v$KIT_VERSION)\""
  echo "     Push and open a PR. After it merges, each engineer runs:"
fi
echo "       bash tools/agentic/bootstrap.sh"
echo "  The team is then ready to work tasks with Claude Code (section 5 of the playbook)."
