#!/usr/bin/env bash
# tests/test-install.sh - exercises install-kit.sh against throwaway git repos.
# Run from the repo root:  bash tests/test-install.sh [template]   (default: template-001)
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
INSTALL="$ROOT/install-kit.sh"
TPL="${1:-template-001}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PASS=0; FAIL=0

check() { # check <description> <command...>
  local desc="$1"; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS + 1)); echo "  ok    $desc"
  else FAIL=$((FAIL + 1)); echo "  FAIL  $desc"; fi
}
new_repo() {
  local d="$WORK/$1"; mkdir -p "$d"
  git -C "$d" init -q -b main
  git -C "$d" config user.name "Test"; git -C "$d" config user.email "test@example.com"
  echo "# app" > "$d/README.md"; printf 'node_modules/\n' > "$d/.gitignore"
  git -C "$d" add -A; git -C "$d" commit -q -m init
  echo "$d"
}
run() { local n=$#; local tgt="${!n}"; bash "$INSTALL" "${@:1:$((n - 1))}" "$TPL" "$tgt"; }

echo "1. clean install with --commit"
R="$(new_repo clean)"
check "install exits 0" run --commit "$R"
check "agentic.py copied and executable" test -x "$R/tools/agentic/agentic.py"
check "skills copied" test -f "$R/.claude/skills/commit-task/SKILL.md"
check "gitignore has kit block once" bash -c "[ \$(grep -c 'managed by install-kit.sh' '$R/.gitignore') -eq 1 ]"
check "gitignore kept existing entries" grep -q '^node_modules/$' "$R/.gitignore"
check "committed on chore/agentic-playbook" bash -c "[ \$(git -C '$R' rev-parse --abbrev-ref HEAD) = chore/agentic-playbook ]"
check "working tree clean after commit" bash -c "[ -z \"\$(git -C '$R' status --porcelain)\" ]"
check "commit message names kit version" bash -c "git -C '$R' log -1 --format=%s | grep -q 'kit v'"

echo "2. re-run is idempotent"
check "second run exits 0" run "$R"
check "gitignore block still once" bash -c "[ \$(grep -c 'managed by install-kit.sh' '$R/.gitignore') -eq 1 ]"
check "nothing changed" bash -c "[ -z \"\$(git -C '$R' status --porcelain)\" ]"

echo "3. conflicts stop the copy"
C="$(new_repo conflict)"
echo "# our existing rules" > "$C/CLAUDE.md"; mkdir -p "$C/.claude"; echo '{"hooks":{}}' > "$C/.claude/settings.json"
git -C "$C" add -A; git -C "$C" commit -q -m "existing claude files"
run "$C" > "$WORK/conflict.out" 2>&1; rc=$?
check "exit code 2 on conflicts" test "$rc" -eq 2
check "conflicts listed" bash -c "grep -q '^  CLAUDE.md$' '$WORK/conflict.out' && grep -q '^  .claude/settings.json$' '$WORK/conflict.out'"
check "nothing copied" test ! -e "$C/agentic.config.toml"
check "existing CLAUDE.md untouched" grep -q 'our existing rules' "$C/CLAUDE.md"
check "--show-diff prints a diff" bash -c "bash '$INSTALL' --show-diff $TPL '$C' | grep -q '^--- '"

echo "4. --skip-conflicts after a manual merge"
cat "$ROOT/$TPL/kit/CLAUDE.md" >> "$C/CLAUDE.md"   # simulate a manual merge (uncommitted)
check "skip-conflicts exits 0 with a merged kit file uncommitted" run --skip-conflicts --commit "$C"
check "merged CLAUDE.md kept" grep -q 'our existing rules' "$C/CLAUDE.md"
check "other files copied" test -f "$C/agentic.config.toml"
check "merged file included in commit" bash -c "git -C '$C' show --stat HEAD | grep -q CLAUDE.md"

echo "5. templates and shared layer"
check "shared .gitleaks.toml copied" cmp -s "$ROOT/shared/kit/.gitleaks.toml" "$R/.gitleaks.toml"
check "template marker copied" grep -qx "$TPL" "$R/tools/agentic/TEMPLATE"
check "--list shows the template" bash -c "bash '$INSTALL' --list | grep -q '$TPL'"
check "unknown template refused" bash -c "! bash '$INSTALL' template-999 '$R'"
check "missing target argument refused" bash -c "! bash '$INSTALL' $TPL"
O="$WORK/override-src"; cp -r "$ROOT" "$O"; printf 'title = "template override"\n' > "$O/$TPL/kit/.gitleaks.toml"
V="$(new_repo override)"
check "template file overrides shared file" bash -c "bash '$O/install-kit.sh' $TPL '$V' && grep -q 'template override' '$V/.gitleaks.toml'"

echo "6. guard rails"
D="$(new_repo dirty)"; echo "wip" > "$D/feature.txt"
check "refuses unrelated uncommitted changes" bash -c "! bash '$INSTALL' $TPL '$D'"
check "dirty repo untouched" test ! -e "$D/agentic.config.toml"
S="$(new_repo sub)"; mkdir -p "$S/src"
check "refuses a subfolder target" bash -c "! bash '$INSTALL' $TPL '$S/src'"
check "refuses a non-git folder" bash -c "mkdir -p '$WORK/plain' && ! bash '$INSTALL' $TPL '$WORK/plain'"
B="$(new_repo blocked)"; echo "x" > "$B/tools"; git -C "$B" add -A; git -C "$B" commit -q -m tools-file
check "refuses when a file blocks a kit folder" bash -c "! bash '$INSTALL' $TPL '$B'"
P="$(new_repo dry)"
check "dry run exits 0" run --dry-run "$P"
check "dry run copies nothing" test ! -e "$P/agentic.config.toml"

echo
echo "Passed: $PASS  Failed: $FAIL"
[[ $FAIL -eq 0 ]]
