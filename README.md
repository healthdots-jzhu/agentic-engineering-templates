# Agentic Engineering Templates

Ready-to-install templates for agentic software engineering workflows. Each template is a **kit** (files that go into a team repo) plus a **playbook** (how the team works with it). One shared installer copies a template's kit into a team repo after checking for conflicts.

## Templates

| Template | Workflow | Stack | Kit version |
|---|---|---|---|
| [template-001](template-001/) | Claude Code as primary agent; Codex as external reviewer. Gated task loop, multi-specialist review with verification, tracked findings, `#AI-assisted` commits | React/TS, .NET, Python | 1.0.0 |

## Repository layout

```
install-kit.sh            shared installer: ./install-kit.sh [options] <template> <target-repo>
tests/test-install.sh     installer tests: bash tests/test-install.sh [template]
shared/kit/               files identical across templates (layered under each template's kit)
template-001/
  README.md               one-page summary (first line is the template title used by --list)
  PLAYBOOK.md             the full playbook for this template
  VERSION                 template version
  kit/                    files copied into the team repo
```

## Install a template into a team repo

```bash
git clone git@github.com:healthdots-jzhu/agentic-engineering-templates.git
cd agentic-engineering-templates

./install-kit.sh --list                                  # available templates
./install-kit.sh --dry-run template-001 ~/src/<team-repo> # preview
./install-kit.sh --commit  template-001 ~/src/<team-repo> # copy + commit on branch chore/agentic-playbook
```

The installer:

- **Checks the target first.** It must be a git repo root with at least one commit. It refuses if there are uncommitted changes unrelated to the kit, so the kit lands in a clean commit.
- **Builds the kit** from `<template>/kit/` layered over `shared/kit/`. Where both have a file, the template's version wins.
- **Sorts each file** into new (copied), identical (skipped) or **conflict** (the target already has the file with different content).
- **Stops on conflicts.** If any file conflicts, it copies **nothing**, lists the conflicting files and exits with code 2. Inspect them with `--show-diff`, merge each by hand, then run again with `--skip-conflicts`. Your merged versions are kept, everything else is copied, and with `--commit` your merged files are included in the commit.
- **Appends `.gitignore` entries** once, between markers, and keeps your existing entries.
- **Validates the config** and, with `--commit`, commits on a branch.

| Option | Effect |
|---|---|
| `--list` | List templates |
| `--dry-run` | Report what would happen; change nothing |
| `--show-diff` | Print a unified diff for each conflict |
| `--skip-conflicts` | Copy non-conflicting files; leave conflicting ones as they are |
| `--commit` | Commit the kit files on a branch |
| `--branch <name>` | Branch for `--commit` (default `chore/agentic-playbook`) |

Exit codes: `0` done, `1` a precondition failed, `2` conflicts found (nothing copied), `64` bad arguments.

Re-running is safe, and it is also how team repos upgrade to a newer kit version: files you never changed are identical or new, and files that differ show up as conflicts for you to merge.

After installing, configure the template for the repo, push, open a PR and merge it. Each engineer then sets up their machine. The template's `PLAYBOOK.md` covers both: section 3 for configuring, section 4 for engineer setup.

## Adding a template

1. Create `template-NNN/` with `README.md` (the first line is the title), `PLAYBOOK.md`, `VERSION`, and `kit/`.
2. Put a `kit/tools/agentic/TEMPLATE` file containing `template-NNN`, and a `kit/tools/agentic/KIT_VERSION` file.
3. Reuse a file from `shared/kit/` by simply not including it in the template. To change it for one template, add that file to the template's kit and the template's version wins. Only move a file into `shared/kit/` when it really is identical for every template, because a change there affects all of them.
4. Run `bash tests/test-install.sh template-NNN` and add the template to the table above.

Each template kit must work on its own in a team repo. Templates aren't meant to be installed on top of each other in the same repo: a second template's `TEMPLATE` marker shows up as a conflict.

## Changing a template

Edit it in a branch, bump `VERSION` and `KIT_VERSION`, run the tests, and open a PR. After merging, refresh the matching Google Doc and zip snapshot in the Drive folder "Agentic Engineering Playbook". Team repos upgrade by re-running the installer.
