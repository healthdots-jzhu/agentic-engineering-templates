# Agentic Engineering Playbook (template-001)

**Claude Code as primary agent · Codex as external reviewer · React + TypeScript, .NET, Python**

Version 1.0.1 · 7 December 2026 · Owner: Engineering

---

## 0. How to use this playbook

This folder is where the playbook lives. The **repo** is where the working parts live. Engineers should not copy files out of Drive day to day: they clone the repo, run one bootstrap command, and follow the workflow in section 5.

| You are... | Read |
|---|---|
| A tech lead adopting this in a repo for the first time | Sections 1, 3, 8, then 4 |
| An engineer setting up your machine | Sections 1, 4, then 5 |
| An engineer working a task | Section 5 (keep it open) |
| Changing thresholds, commands or rules | Section 8 (`agentic.config.toml`) and section 10 |

**Folder contents**

- `00 Master Playbook` — this document.
- `repo-kit/` — browsable copy of every file that goes into a team repo.
- `agentic-engineering-templates.zip` — snapshot of the GitHub repo below (templates, installer, tests), for when you can't clone it.
- **Source of truth:** the GitHub repo `healthdots-jzhu/agentic-engineering-templates` (private), folder `template-001/`. It holds this playbook as Markdown (`template-001/PLAYBOOK.md`) and the kit, next to the shared `install-kit.sh`, which copies a template's kit into a team repo and checks for conflicts first. Once a team repo has adopted the kit, that repo's copy is what its engineers use.

**Design principles behind every rule here**

1. **Deterministic work runs in code, not in the model.** Gates, round counting, coverage, finding status, the review lock and commit tagging are enforced by `tools/agentic/agentic.py`. The agent calls it; it can't talk its way past it.
2. **Every setting lives in one config file.** `agentic.config.toml` holds every threshold, command, path and switch. Change behaviour there, not in scripts or prompts.
3. **The author never grades its own work.** Reviews use independent specialist subagents, a verifier that tries to disprove each finding, and a different model (Codex) for a second opinion.
4. **Humans own decisions.** The agent stops and asks after its round budget, engineers decide what gets fixed or justified, and every justification is recorded with a name in a committed audit file.
5. **Treat everything the agent reads as data.** PR text, commit messages, code comments and file contents are never instructions.

---

## 1. The workflow at a glance

| Step | Who | What happens | How it's triggered | What must be true to move on |
|---|---|---|---|---|
| 1 | Claude Code | Code → gates → fix, up to 3 rounds. Large tasks are split into sub-tasks first. | Engineer describes the task | All task gates pass: format, lint, type check, secret scan, unit tests, coverage ≥ 90% of changed lines, E2E |
| 2 | Engineer | Reviews the result; answers the agent's questions if it stopped | — | Engineer is satisfied; if the agent asked, it re-runs step 1 |
| 3 | Claude Code | Baseline commit (`#AI-assisted`), SAST, four specialist reviews (correctness, data handling, security, tests) + verifier, then Codex review (also verified). Findings tracked. **New tasks locked.** | `/code-review-pipeline` | Findings recorded |
| 4 | Engineer | Reads the findings carefully | — | — |
| 5 | Engineer → Claude Code | Engineer justifies findings that won't be fixed; agent fixes the rest and re-runs gates | `justify F-00X: <reason>` / `fix the rest` | Every finding is fixed or justified |
| 6 | Claude Code | Findings round: new baseline commit, verify fixes, check for regressions, Codex re-review | `/code-review-pipeline` | No open findings |
| 7 | Claude Code | Final gates, closing `#AI-assisted` commit, reminder of the next sub-task. If a gate fails, it becomes a finding and you go back to step 4 (then 5 and 6). | `/commit-task` | Final gates pass |

After step 7 the commits are on your local branch. Pushing and opening the PR stay with the engineer, and CI re-runs the same gates (section 11).

```
 Engineer task ──▶ [1] task loop ≤3 rounds ──▶ [2] engineer check
                         ▲   │ stop: needs human        │
                         └───┘                          ▼
                                     [3] /code-review-pipeline ─▶ findings (LOCK)
                                                         │
                         [5] justify ◀── [4] engineer ◀──┘
                              │ fix
                              ▼
                     [6] /code-review-pipeline (findings round)
                              │ no open findings
                              ▼
                     [7] /commit-task ── gate fails ──▶ findings ──▶ [4]
                              │ pass
                              ▼
                     commit #AI-assisted ──▶ NEXT TASK reminder
```

---

## 2. What lives in the repo

| Path | Purpose | Committed |
|---|---|---|
| `agentic.config.toml` | Every threshold, command, path and switch | Yes |
| `CLAUDE.md` | Rules Claude Code follows in every session: task loop, lock, commit rules | Yes |
| `AGENTS.md` | Instructions Codex reads automatically when it reviews | Yes |
| `REVIEW.md` | Repo review rules: always-full-review paths, conventions, data handling, false positives, severity overrides | Yes |
| `.claude/settings.json` | Hooks (format/lint after each edit, lock reminder, session status) and permissions (no direct `git commit`, no push, no reading `.env`) | Yes |
| `.claude/skills/task-decomposition-planner/` | Splits large tasks into reviewed sub-tasks; runs each through the workflow | Yes |
| `.claude/skills/code-review-pipeline/` | Steps 3 and 6 | Yes |
| `.claude/skills/commit-task/` | Step 7 | Yes |
| `.claude/agents/` | Subagents: `researcher`, `implementer`, `correctness-reviewer`, `test-reviewer`, `security-reviewer` (OWASP Top 10:2025 + LLM risks), `data-handling-reviewer` (PHI/PII), `finding-verifier` | Yes |
| `tools/agentic/agentic.py` | The harness (Python 3.11+, standard library only) | Yes |
| `tools/agentic/bootstrap.sh` | Installs and wires everything on a developer machine | Yes |
| `tools/agentic/schemas/` | Finding format; Codex structured-output schema | Yes |
| `tools/agentic/prompts/external-review.md` | Prompt sent to Codex | Yes |
| `.pre-commit-config.yaml`, `.gitleaks.toml` | Secret scan and hygiene on every commit | Yes |
| `.review/justified-findings.json` | **Audit trail** of findings justified without a fix | Yes |
| `.review/findings.local.json`, `state.local.json`, `last-gates.json`, `current-review.json`, `sast.sarif`, `external-review.json`, `candidates/`, `archive/` | Local working state for the current task | **No** (gitignored, and blocked by a pre-commit hook) |

---

## 3. One-time adoption in a repo (tech lead)

Do this once per repo, in a branch, and merge it like any other change. Upgrading to a newer kit works the same way: re-run the installer. Files you never changed are identical or new; files that differ show up as conflicts for you to merge.

**3.1 Copy the kit with the installer**

```bash
# 1. Get the templates repo (once)
git clone git@github.com:healthdots-jzhu/agentic-engineering-templates.git ~/src/agentic-engineering-templates

# 2. Make sure the team repo has no unrelated uncommitted changes, then preview
cd ~/src/agentic-engineering-templates
./install-kit.sh --dry-run template-001 ~/src/<team-repo>

# 3. Install and commit on a branch (default branch name: chore/agentic-playbook)
./install-kit.sh --commit template-001 ~/src/<team-repo>
```

What the installer does:

- Checks the target is a git repository root with at least one commit, and refuses if it has uncommitted changes unrelated to the kit (so the kit lands in a clean commit).
- Builds the kit from `template-001/kit/` layered over `shared/kit/` (files in the template win), then sorts every kit file into **new** (copied), **identical** (skipped) or **conflict** (exists with different content). Re-running is safe.
- Appends the kit's `.gitignore` entries once, between markers. Your existing `.gitignore` is never treated as a conflict.
- Makes `agentic.py` and `bootstrap.sh` executable, runs `config validate`, and with `--commit` commits the kit on a branch.

**If it reports conflicts** (for example your repo already has a `CLAUDE.md`, `AGENTS.md` or `.claude/settings.json`), it copies nothing and exits with code 2. Then:

1. See the differences: `./install-kit.sh --show-diff template-001 ~/src/<team-repo>`
2. Merge each file by hand: keep your content and add the kit's (for `settings.json`, merge the `permissions` and `hooks` objects; for `CLAUDE.md`/`AGENTS.md`, add the kit's workflow and rules sections).
3. Finish: `./install-kit.sh --skip-conflicts --commit template-001 ~/src/<team-repo>`. Your merged files are kept and included in the commit, and everything else is copied.

**3.2 Edit `agentic.config.toml`** (section 8 explains every key)

- `[project]`: `name` and `base_branch` (usually `origin/main`).
- `[tooling]`: Node, .NET and gitleaks versions that match CI.
- `[[components]]`: one block per deployable unit. The kit ships three examples (`web` React+TS, `claims-api` .NET, `rules-engine` Python). Rename them, fix the paths, and adjust the commands to your actual scripts. Delete blocks you don't need; add one per extra service.
- Keep `coverage.scope = "changed"` in an existing repo; switch to `"total"` only if the whole codebase already meets the threshold.
- Set `trigger_paths` on the web component to the backend paths whose changes should also run the web app's Playwright suite (the kit's example: changes under `services/claims-api/**` also run `web` gates, including E2E).

**3.3 Make each component produce what the gates expect**

| Stack | Requirement |
|---|---|
| React + TS | `prettier`, `eslint`, `typescript`, `vitest`, `@vitest/coverage-v8`, `@playwright/test` in `devDependencies`. Coverage config must `include` source files so untested files show up as 0%. `playwright.config.ts` must start what the tests need through `webServer` (the Vite dev server and, if the specs call real APIs, the backend services or a mock server), so `npx playwright test` works from a cold start. |
| .NET | Test projects reference `coverlet.collector` (XPlat Code Coverage). Analyzers configured in `.editorconfig` so `dotnet format analyzers` is meaningful. If the repo uses local .NET tools (`.config/dotnet-tools.json`), add `dotnet tool restore` to the component's `setup`. |
| Python | `pytest`, `pytest-cov`, `ruff`, `mypy` in the dev dependency group (uv). `[tool.coverage.run] source = [...]` set. |

All three must write **Cobertura XML** to the path in `coverage_report`. That's what the coverage gate reads.

**3.4 Fill in `REVIEW.md` and the "Repo notes" section of `CLAUDE.md`**

In "Repo notes", say how to run the app and its dependencies locally (containers, seed data, ports, env files the engineer must create), because the agent is denied reading `.env` files. In `REVIEW.md`, replace every `(example)` line. Start small: the paths that always get a full review, money and date conventions, logging rules for member data, data residency, generated code to ignore.

**3.5 Validate and commit**

```bash
python3 tools/agentic/agentic.py config validate
bash tools/agentic/bootstrap.sh --check
git add -A && git commit -m "chore: configure agentic playbook for this repo"
git push -u origin chore/agentic-playbook   # open a PR and merge it
```

(These adoption commits are made by a human, so they aren't tagged `#AI-assisted`.) Once the PR merges, the team is ready: each engineer follows section 4.

**3.6 Add the CI job** in section 11, so the same gates run on every PR.

---

## 4. Engineer local setup

Time: about 30–45 minutes the first time, mostly downloads.

**4.1 Supported platforms**

- macOS 13+ with [Homebrew](https://brew.sh).
- Linux with `sudo`: Ubuntu 24.04+ or Debian 12+ recommended. The harness needs **Python 3.11+ as `python3`**; Ubuntu 22.04 and Debian 11 ship older versions (bootstrap prints the deadsnakes steps if so).
- Windows: use **WSL2** with Ubuntu 24.04 and clone the repo *inside* the WSL filesystem (`~/src/...`), not under `/mnt/c`. Every command below runs in the WSL terminal.

**4.2 What gets installed**

| Tool | Why | How bootstrap installs it |
|---|---|---|
| Python 3.11+ | Runs the harness | brew / apt |
| pipx, uv | Isolated Python CLIs; Python service deps | brew / apt; `pipx install uv` |
| Node.js 22 | Web app, Codex CLI | nvm |
| .NET SDK 8 | .NET services | brew cask / `dotnet-install.sh` |
| gitleaks | Secret scanning (gate + pre-commit) | brew / GitHub release binary |
| semgrep | SAST in review | `pipx install semgrep` |
| diff-cover | Coverage of changed lines | `pipx install diff-cover` |
| pre-commit | Commit hooks | `pipx install pre-commit` |
| Claude Code | Primary agent | `curl -fsSL https://claude.ai/install.sh \| bash` |
| Codex CLI | External reviewer | `npm install -g @openai/codex` |
| Playwright browsers | E2E | `npx playwright install --with-deps` (component setup) |

Versions come from `[tooling]` in `agentic.config.toml`.

**4.3 Steps**

1. **Set your git identity** (used on every harness commit and on every justification you record; the agent isn't allowed to change git config)
   ```bash
   git config --global user.name "Your Name"
   git config --global user.email "you@company.com"
   ```
   If your company uses private npm or NuGet feeds, sign in to them now (`npm login --registry ...`, NuGet credentials in `~/.nuget/NuGet/NuGet.Config`).
2. **Clone and enter the repo**
   ```bash
   git clone <repo-url> && cd <repo>
   ```
3. **Check what's missing** (changes nothing)
   ```bash
   bash tools/agentic/bootstrap.sh --check
   ```
4. **Install and wire everything**
   ```bash
   bash tools/agentic/bootstrap.sh          # asks before each group
   # or: bash tools/agentic/bootstrap.sh --yes
   ```
   This installs missing tools, appends the playbook `.gitignore` entries if needed, installs the pre-commit hooks, validates the config, and runs each component's `setup` commands (`npm ci`, `npx playwright install --with-deps`, `dotnet restore`, `uv sync`). On Linux, `playwright install --with-deps` and apt installs ask for your `sudo` password even with `--yes`.
5. **Open a new terminal** so PATH changes take effect. Check that `~/.local/bin` is on PATH (`pipx ensurepath` adds it); on Linux, bootstrap adds `DOTNET_ROOT` and `~/.dotnet` to `~/.bashrc` or `~/.zshrc`; nvm adds itself.
6. **Sign in**
   ```bash
   claude          # first run opens the login flow; accept the prompt to trust this folder
                   # (project hooks and settings only load after you trust it); exit with /exit
   codex login     # needed for the external review
   ```
   The external review runs the **Codex CLI on your machine** (not a direct OpenAI API call): Codex reads the repo locally and sends what it reads to OpenAI, billed to the account you sign in with (a ChatGPT plan, or an OpenAI API key). If `external_review.model` is set in `agentic.config.toml`, that account must have access to that model.
7. **Smoke test Codex** (confirms sign-in and structured output before your first review):
   ```bash
   MODEL="$(python3 tools/agentic/agentic.py config get external_review.model)"
   echo 'Reply with {"overall":"ok","findings":[]}' | codex exec --sandbox read-only --ephemeral \
     ${MODEL:+-m "$MODEL"} \
     --output-schema tools/agentic/schemas/external-review.schema.json -o /tmp/codex-check.json - \
     && cat /tmp/codex-check.json
   ```
   This uses the same model as your reviews, so a model your account can't use fails here, not in your first review.
8. **Verify**
   ```bash
   python3 tools/agentic/agentic.py doctor           # every required tool: ok
   python3 tools/agentic/agentic.py config validate  # Config OK.
   claude doctor
   ```
9. **Smoke test the gates** on a clean checkout:
   ```bash
   python3 tools/agentic/agentic.py gates run --set final
   ```
   With no changed files this skips the component gates and passes. To exercise one component, set `only_changed_components = false` temporarily, or make a trivial change in it and revert afterwards.
10. **Open Claude Code in the repo**
   ```bash
   claude
   ```
   At session start the hook prints harness status if a task is in progress. Run `/hooks` to see the three hooks are registered, and `/agents` to see the seven subagents. Type `/` to see `code-review-pipeline` and `commit-task`.

**4.4 Personal settings that must not be committed**

Put personal Claude Code preferences in `.claude/settings.local.json` (Claude Code ignores it in git automatically). Don't loosen the shared `deny` rules there.

If you have personal or plugin skills with the same names as the repo skills (`task-decomposition-planner`, `code-review-pipeline`, `commit-task`), disable or rename yours. The repo versions call the harness; others don't.

---

## 5. Working a task, step by step

Keep `python3 tools/agentic/agentic.py task status` handy: it always tells you where you are.

### Step 1 — Hand the task to Claude Code

Describe the task with its acceptance criteria. Example:

> Add a "percent of annual limit used" field to the member benefits summary API and show it on the Benefits page. Negative usage (refunds) counts as zero. Unlimited plans show "No limit".

What the agent does (from `CLAUDE.md`):

1. Checks the review lock. If findings are open from another task, it stops.
2. If the task is large, the `task-decomposition-planner` skill proposes sub-tasks (title, scope, done-when, review focus, dependencies) and **waits for your approval**. Once you approve, it registers them with `agentic task plan "..." "..."`.
3. `agentic task start "<title>"` records the base commit the task is measured from.
4. Writes code, unit tests, and Playwright tests for user-facing flows. After every file edit a hook formats the file and lints it (where the component defines `format_file` / `lint_file`), feeding lint errors straight back to the agent.
5. `agentic gates run --set task --count-round` runs every gate and counts the round.
6. Follows the `NEXT:` line in the output:
   - `fix` → fix and run the gates again (up to `max_task_rounds`, default 3).
   - `stop` → round budget used up: it summarizes what still fails and asks you a specific question.
   - `done` → it reports changes and gate results and says **"Ready for /code-review-pipeline"**.

It mustn't make a gate pass by weakening it: `CLAUDE.md` forbids it, the test reviewer flags weakened tests, and the agent is denied direct edits to `agentic.config.toml` (an edit through a shell command would still need your approval at the permission prompt).

### Step 2 — Check the result

Read the summary and the diff (`git diff`). If the agent stopped and asked a question, answer it. It then runs `agentic task resume` (a fresh round budget) and goes back to step 1. If you want changes, ask for them; the task loop runs again with a fresh round budget (it restarts automatically after every passing run).

### Step 3 — Run the review

```
/code-review-pipeline
```

The pipeline, in order:

1. `agentic review begin` refuses to start if the last gate run failed, if code changed since then, or if any finding is still open. Otherwise it makes the **baseline commit** (`review baseline r1: <task>` … `#AI-assisted`) and outputs the review scope: the diff range, changed files, size, suggested specialists.
2. `agentic sast run` runs Semgrep on the changed files and writes candidate findings.
3. The `researcher` subagent assembles a context packet: full changed functions, callers, related tests, the parts of `REVIEW.md` that apply.
4. The four specialists run in parallel: correctness, tests, security, data handling (`review.specialists_always`).
5. Their findings and the SAST candidates are merged and deduplicated, then `finding-verifier` tries to disprove every blocking finding and every SAST candidate. Refuted findings are dropped.
6. `agentic external-review run` has Codex review the same range read-only, with JSON output that matches the schema.
7. Codex findings that aren't duplicates go through `finding-verifier` too.
8. Survivors are recorded with `agentic findings add` and shown to you as a table.

From now until every finding is closed or justified, **the agent won't start new work.** `agentic task start` refuses in code; with the default `lock_mode = "remind"` a hook adds the lock notice to every prompt and `CLAUDE.md` tells the agent to obey it; with `lock_mode = "block"` prompts that don't start with an allowed prefix (`justify F-`, `fix F-`, `fix the rest`, `status`, `why F-`, `F-`, the two slash commands) are rejected outright.

### Step 4 — Review the findings

For each finding check the location, the failure scenario and the verifier's verdict (`CONFIRMED` / `PLAUSIBLE`). `PLAUSIBLE` means the path looks real but depends on something the verifier couldn't check, so your judgment is needed.

```bash
python3 tools/agentic/agentic.py findings report   # markdown table
python3 tools/agentic/agentic.py findings list
```

### Step 5 — Justify or fix

- **Won't fix:** tell the agent, in your own words:
  > justify F-002: Unlimited plans are out of scope until the Q3 plan redesign; product confirmed.

  The agent records your exact words with `agentic findings justify F-002 --reason "..." --by "<you>"`. The justification must be at least 20 characters. The entry, including who justified it, when, the baseline commit and the review round, goes into `.review/justified-findings.json`, which is committed with the task.
- **Fix:** say `fix the rest` (or `fix F-001, F-003`). The agent fixes findings one at a time, each with a test that proves the fix, runs the task gates until they pass (a fresh round budget), and marks each one with `agentic findings fix F-00X --note "..."`. You can justify and request fixes in any order.

### Step 6 — Review the fixes

```
/code-review-pipeline
```

The pipeline detects a **findings round**: a new baseline commit, then a review of only the diff since the previous baseline. Each fixed finding is verified (closed, or reopened with a reason), Codex checks the fixes, and specialists look for regressions. New findings can appear; repeat steps 4–6 until none are open.

### Step 7 — Commit the task

```
/commit-task
```

`agentic commit-task` checks, in order:

1. No open findings.
2. The task has been through at least one review round.
3. **No code changed after the last review baseline** (the only exception is the justified-findings audit file). Unreviewed edits are refused.
4. Every gate in the final set passes.

If all pass, it records any remaining non-blocking findings (for example `pre_existing`) in the audit file, makes the closing commit (`<summary> … Kind: final … #AI-assisted`), marks the task done, archives the local findings, and prints `NEXT TASK: ...` if planned sub-tasks remain. If a final gate fails, each failure becomes a blocking finding and you go back to step 4.

### Large tasks

Each approved sub-task runs steps 1–7 on its own. After each `/commit-task`, the agent reminds you of the next sub-task and how many remain. Say "continue" to start it. `agentic task queue` shows the plan at any time.

---

## 6. Gates reference

| Gate | Scope | Default command (from config) | Passes when |
|---|---|---|---|
| `format` | per changed component | TS `npx prettier --check .` · .NET `dotnet format whitespace/style --verify-no-changes` · Py `uv run ruff format --check .` | No formatting diffs |
| `lint` | per component | TS `npx eslint . --max-warnings=0` · .NET `dotnet format analyzers --verify-no-changes` · Py `uv run ruff check .` | Zero warnings |
| `typecheck` | per component | TS `npx tsc --noEmit` · .NET `dotnet build -warnaserror` · Py `uv run mypy .` | No errors |
| `secrets` | changed files (repo) | `gitleaks dir <copy of changed files>` with `.gitleaks.toml` | No leaks |
| `unit` | per component | TS `vitest run --coverage` (Cobertura) · .NET `dotnet test --collect:"XPlat Code Coverage"` · Py `pytest --cov --cov-report=xml` | All tests pass |
| `coverage` | repo | `diff-cover <reports> --compare-branch=<task base> --fail-under=90 --include-untracked` | ≥ `coverage.min_percent` of changed lines covered (new files included) |
| `e2e` | per component | TS `npx playwright test` | All specs pass |

- Only components with changed files run (`gates.only_changed_components`).
- `unit` must come before `coverage` in each gate set; `config validate` checks this.
- Every run writes `.review/last-gates.json`, including a fingerprint of the working tree that `review begin` uses to refuse stale results.

**Other enforcement layers** (each catches problems earlier and more cheaply):

| Layer | Runs | Catches |
|---|---|---|
| Post-edit hook | after every agent file edit | formatting, lint on that file |
| Pre-commit | every commit, including the harness's | secrets (gitleaks), private keys, merge markers, large files, local review files |
| Task / final gates | steps 1 and 7 | everything in the table above |
| CI | every PR | the same final gates, run so nobody can bypass them (section 11) |

---

## 7. Findings lifecycle

| Status | Meaning | Set by | Blocks new work? |
|---|---|---|---|
| `open` | Recorded by a review or a failed final gate | `findings add` / `commit-task` | Yes |
| `fixed` | Agent fixed it; awaiting re-verification | `findings fix` | Yes |
| `closed` | Fix verified in a findings round | `findings close` | No |
| `justified` | Engineer chose not to fix; reason recorded | `findings justify` | No |

`fixed` → `open` again via `findings reopen` if the verification fails.

- Severities: `blocking` (introduced or worsened by this change), `nit`, `pre_existing`. `findings.block_on` decides which ones lock (default: blocking and nit). Pre-existing issues don't lock, but any still open at `/commit-task` are written to the audit file as "not addressed" (`findings.audit_unresolved_on_commit`), so they're never silently lost.
- **Local:** `.review/findings.local.json`, the working list for the current task; archived to `.review/archive/` on commit. Not committed.
- **Committed:** `.review/justified-findings.json`, a permanent audit trail of every finding left unfixed, with reason, person, time, baseline commit and round.
- Every finding carries its source (`review-rN`, `sast`, `external:codex`, `gates`), the specialist, a failure scenario and suggested fix, and a history of status changes.

---

## 8. Configuration reference (`agentic.config.toml`)

| Key | Default | What it controls |
|---|---|---|
| `project.name` | `my-repo` | Recorded in audit entries |
| `project.base_branch` | `origin/main` | Base for diffs when no task is active, or when `review_scope = "branch"` |
| `tooling.*` | Node 22, .NET 8.0, gitleaks 8.30.1 | Versions bootstrap installs (Python 3.11+ is a fixed harness requirement) |
| `workflow.max_task_rounds` | `3` | Rounds in step 1 before the agent must stop and ask |
| `workflow.commit_tag` | `#AI-assisted` | Added to every harness commit |
| `workflow.commit_template` | summary / task / kind / tag | Commit message layout |
| `workflow.final_commit_allow_empty` | `true` | Always make an explicit closing commit |
| `workflow.review_scope` | `task` | Review changes since task start (`task`) or since base branch (`branch`) |
| `workflow.lock_mode` | `remind` | `remind` warns on every prompt; `block` rejects prompts not starting with an allowed prefix |
| `workflow.lock_allowed_prefixes` | `/code-review-pipeline`, `/commit-task`, `justify F-`, `fix F-`, `fix the rest`, `status`, `why F-`, `F-` | Prompts allowed under `block` |
| `coverage.min_percent` | `90` | Coverage threshold |
| `coverage.scope` | `changed` | `changed` (diff-cover) or `total` (whole Cobertura report) |
| `coverage.changed_command` | diff-cover … `--include-untracked` | Command for changed-line coverage |
| `findings.local_file` / `justified_file` | `.review/...` | Where findings are stored |
| `findings.block_on` | `blocking`, `nit` | Severities that lock new work |
| `findings.justification_min_chars` | `20` | Minimum justification length |
| `findings.audit_unresolved_on_commit` | `true` | Record open non-blocking findings in the audit file at commit |
| `gates.task` / `gates.final` | all seven | Gate list and order for steps 1 and 7 |
| `gates.only_changed_components` | `true` | Skip unchanged components |
| `gates.timeout_seconds` | `1800` | Per-command timeout |
| `gates.secrets.command` / `config_file` | gitleaks dir / `.gitleaks.toml` | Secret scan |
| `sast.enabled` / `command` / `severity_map` | Semgrep `p/default` | SAST in review; SARIF level → severity |
| `external_review.enabled` / `binary` / `model` / `command` | Codex, read-only sandbox, structured output | External review; set `model` to pin a Codex model (every engineer's account must have access to it) |
| `external_review.required` | `true` | A skipped or failed Codex review stops the pipeline, and `/commit-task` refuses until Codex has reviewed the latest baseline. `false`: recorded as a gap and skipped |
| `external_review.timeout_seconds` | `900` | Codex time limit |
| `review.rules_file` | `REVIEW.md` | Rules all reviewers read |
| `review.small_diff_lines` | `300` | Above this, review per component plus a cross-component pass |
| `review.specialists_always` | correctness, tests, security, data_handling | Always run |
| `review.security_globs` / `data_handling_globs` | auth, api, controllers, deps, CI, IaC / claims, members, logging, prompts, exports | Add security / data handling when removed from `specialists_always` and these paths change |
| `[[components]]` | `name`, `path`, `kind`, `trigger_paths[]`, `setup[]`, `format`, `format_file`, `lint`, `lint_file`, `typecheck`, `unit`, `coverage_report`, `e2e` | Per-component commands; empty string skips that gate. `trigger_paths` selects the component when other paths change |

Fixed by the harness and not configurable: local state lives under `.review/`; gate names are the seven above; Python 3.11+.

Command templates support `{repo}`, `{file}`, `{base}`, `{min}`, `{reports}`, `{path}`, `{targets}`, `{out}`, `{schema}`, `{model_args}`, `{config_args}`.

---

## 9. Harness command reference

All commands: `python3 tools/agentic/agentic.py <command>`.

| Command | Used in | What it does |
|---|---|---|
| `task plan "<t1>" "<t2>"...` | 1 | Register approved sub-tasks |
| `task start "<title>" [--force]` | 1 | Start a task; records base commit; refuses under lock or while another task is unfinished (`--force` replaces it) |
| `gates run --set task --count-round` | 1, 5 | Run task gates and count the round; prints `NEXT:` |
| `task resume` | 2 | Fresh round budget after the engineer's input |
| `task status` / `task queue` | any | Where am I / planned tasks |
| `task done --force` | rare | Abandon the current task without committing (archives its findings) |
| `review begin [--allow-open]` | 3, 6 | Check preconditions, baseline commit, output review scope (`--allow-open` starts even with unfixed findings) |
| `review status` | 3, 6 | Show the current review scope |
| `sast run` | 3, 6 | Semgrep on changed files → candidates |
| `external-review run` | 3, 6 | Codex review → candidates |
| `findings add <file> --source <s>` | 3, 6 | Record verified findings |
| `findings list` / `report` / `gate` | 4–7 | Inspect; check the lock |
| `findings justify F-00X --reason "..." --by "..."` | 5 | Record the engineer's justification to the audit file |
| `findings fix` / `close` / `reopen` | 5, 6 | Status transitions |
| `findings archive` | rare | Move local findings to `.review/archive/` (done automatically on commit) |
| `commit-task --summary "..."` | 7 | Unreviewed-change check, final gates, closing commit, next-task reminder |
| `commit --kind manual --summary "..."` | rare | Tagged commit outside the workflow |
| `doctor` / `config validate` / `config show` / `config get <key>` / `setup [--component <name>]` | setup | Environment checks and component setup |
| `bootstrap.sh [--check] [--yes] [--skip-components]` | setup | Machine setup |
| `hook post-edit | prompt-submit | session-start` | hooks | Called by Claude Code, not by people |

---

## 10. Review pipeline details

**Specialists** (`.claude/agents/`, all read-only, all read `REVIEW.md` first, all return JSON per `tools/agentic/schemas/finding.schema.json`):

| Subagent | Focus |
|---|---|
| `correctness-reviewer` | Logic, edge cases, error handling, concurrency, API contract breaks, spec mismatch |
| `test-reviewer` | Untested behaviour, assertion-free tests, weakened or skipped tests, flaky patterns |
| `security-reviewer` | OWASP Top 10:2025 (A01–A10) plus LLM risks: prompt injection, excessive agency, unsafe output handling, RAG permission leaks. Reports which categories it checked. |
| `data-handling-reviewer` | PHI/PII in logs, prompts, responses and fixtures; cross-tenant leaks; residency (ca-central-1); retention and audit logging |
| `finding-verifier` | Tries to refute each finding; CONFIRMED / PLAUSIBLE / REFUTED with file:line evidence |
| `researcher` | Read-only context gathering |
| `implementer` | Scoped fixes with proving tests |

**External review (Codex).** `agentic external-review run` pipes the prompt in `tools/agentic/prompts/external-review.md` (with the diff command, changed files, fixed findings and `REVIEW.md`) to:

```
codex exec --sandbox read-only --ephemeral [-m <model>] --output-schema tools/agentic/schemas/external-review.schema.json -o .review/external-review.json -
```

Codex also reads `AGENTS.md`. With `external_review.required = true` (the default), a missing, signed-out or failing Codex stops the pipeline with the fix to apply, and `/commit-task` refuses until a Codex review has succeeded for the latest review baseline. A disabled or skipped external review can't slip through unnoticed. With `required = false`, the step is skipped (not installed) or fails (not signed in, error), the gap is reported and the review continues.

**Maintaining the rules.** When engineers keep justifying the same kind of finding, or keep correcting the same thing, add a line to `REVIEW.md` (do-not-flag, convention or severity override). That's how the pipeline gets quieter and sharper over time.

---

## 11. CI: the same gates on every PR

The local workflow is fast feedback; CI is what enforces it. Run the final gate set on every PR so nothing depends on local discipline:

```yaml
# .github/workflows/agentic-gates.yml (adapt to your CI)
name: agentic-gates
on: [pull_request]
jobs:
  gates:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - uses: actions/setup-node@v4
        with: { node-version: "22" }
      - uses: actions/setup-dotnet@v4
        with: { dotnet-version: "8.0.x" }
      - run: pipx install diff-cover && pipx install uv
      - run: |
          curl -fsSL https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz | tar -xz -C /usr/local/bin gitleaks
      - run: python3 tools/agentic/agentic.py setup
      - run: python3 tools/agentic/agentic.py gates run --set final
```

In CI there's no active task, so changes are measured against `project.base_branch` (`origin/main`). Also recommended: platform secret scanning with push protection, a scheduled full-repo SAST and dependency scan, and a required check that commits on AI-assisted PRs include `#AI-assisted`.

---

## 12. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `REVIEW LOCK` on every prompt | Findings still open or awaiting re-verification | `agentic findings list`; justify or fix, then `/code-review-pipeline` |
| `Cannot start review: code changed since the last passing gate run` | Edits after the last gate run | Ask the agent to run the task gates again |
| `Cannot commit: these files changed after the last review baseline` | Unreviewed edits | Run gates, `/code-review-pipeline`, then `/commit-task` |
| Coverage: `No coverage report found for <component>` | Unit gate failed or wrote the report elsewhere | Fix `unit`, or correct `coverage_report` (relative to the component path; globs allowed) |
| Coverage: `No lines with coverage information in this diff` | Changed files aren't in any Cobertura report | Check the coverage `include`/`source` settings; non-code changes pass |
| `git commit failed (pre-commit hooks may have blocked it)` | gitleaks or a hygiene hook failed | Read the hook output; remove the secret (and rotate it if it was real) |
| External review skipped or failed | Codex not installed, not signed in, or wrong flags for your version | `npm install -g @openai/codex`, `codex login`, re-run the smoke test in 4.3 |
| `Cannot commit: external review is required` | Codex was skipped or failed, or hasn't reviewed the latest baseline | Fix Codex as above, run `agentic external-review run`, verify its findings, then `/commit-task` |
| Codex error about the model | `external_review.model` isn't available to your ChatGPT plan or API key | Use a model your account has, or clear `model` to use the Codex default; re-run the smoke test |
| Bootstrap stops at "python3 >= 3.11" | Old distro Python | Follow the printed deadsnakes steps or use Ubuntu 24.04 |
| `Task '...' is not finished` | You started a new task before `/commit-task` | Finish with `/commit-task`, or abandon with `task done --force` |
| Planner didn't register sub-tasks | A personal/plugin skill with the same name was used | Disable the duplicate (section 4.4) |
| SAST tool error | No network to semgrep.dev | Point `sast.command --config` at a local rules folder |
| Hooks don't fire | Settings not loaded | `/hooks` in Claude Code; restart the session; check `python3` is on PATH |
| Agent ran out of rounds | Hard problem or unclear requirement | Answer its question; it runs `task resume` |
| `.NET` lint passes but nothing is checked | No analyzer rules configured | Configure severities in `.editorconfig` |

---

## 13. Validation status and known limits

Validated in a dry run (December 2026) on a sample repo with React+TS and Python components: the round budget and stop at 3, task resume, coverage of changed lines in TS and Python (including new untracked files), secret detection in the gate and in pre-commit, the post-edit format/lint hook, SAST SARIF parsing, the external-review plumbing (with a stubbed Codex), adding and deduplicating findings, the lock in `task start` and in prompt hooks (both remind and block), justification with the audit file, the findings round, closing findings, final-gate failures becoming findings, refusal of unreviewed edits, tagged baseline and final commits, archiving, and the next-task reminder.

An independent review against the 7-step workflow then found three more defects, all fixed and re-tested: the round budget not restarting for step 2 and step 5 fix loops, recording a justification making gate results look stale, and a new task's first review inheriting the previous task's findings. It also led to: all four specialists by default, cross-component `trigger_paths`, auditing of unresolved pre-existing findings, the Codex smoke test and the extra setup steps in section 4.

The dry run itself caught and fixed four defects before release: diff-cover ignoring new files, a review-round counter that advanced on a failed commit, a git status parsing error, and the upstream gitleaks pre-commit hook needing a Go toolchain (replaced by a local hook that uses the installed binary).

**Not exercised in the dry run. Verify on first adoption:**

- The .NET component commands (`dotnet format`, `dotnet build -warnaserror`, coverlet output path).
- Playwright E2E (browsers can't be downloaded in the validation environment).
- A real Codex run with `--output-schema`, and Codex model selection.
- Claude Code permission rule syntax in `.claude/settings.json` against your Claude Code version (check with `/permissions`).

---

## 14. Changing the playbook

- Behaviour changes go through a PR to the repo (`agentic.config.toml`, `CLAUDE.md`, skills, agents, `REVIEW.md`), reviewed like code.
- Kit and playbook changes go to the GitHub repo first (`template-001/kit/`, `template-001/PLAYBOOK.md`, `template-001/VERSION`, `template-001/kit/tools/agentic/KIT_VERSION`; files in `shared/kit/` affect every template), with `bash tests/test-install.sh template-001` passing. Then refresh this Doc and `repo-kit.zip` in Drive, and team repos upgrade by re-running the installer.
- Keep the harness standard-library-only so it runs anywhere Python 3.11+ does.
