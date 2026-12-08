# Claude Code + Codex review workflow (React/TS, .NET, Python)

**template-001** · kit v1.0.0

Claude Code is the primary coding agent; Codex is an independent external reviewer. Quality gates, review rounds, finding tracking and tagged commits are enforced by a small harness (`tools/agentic/agentic.py`), and every setting lives in `agentic.config.toml`.

Full guide: [PLAYBOOK.md](PLAYBOOK.md)

## Workflow

| Step | Who | Trigger | What must be true to move on |
|---|---|---|---|
| 1 | Claude Code | Engineer gives a task | Up to 3 rounds of code → gates (format, lint, type check, secret scan, unit tests, ≥ 90% coverage of changed lines, Playwright E2E) until all pass. Large tasks are split into sub-tasks first |
| 2 | Engineer | — | Result checked; agent's questions answered |
| 3 | Claude Code | `/code-review-pipeline` | Baseline commit `#AI-assisted` → SAST → correctness, data handling, security and test reviews + verifier → Codex review. Findings tracked; new tasks locked |
| 4–5 | Engineer → Claude Code | `justify F-00X: …` / `fix the rest` | Every finding fixed or justified (justifications go to a committed audit file) |
| 6 | Claude Code | `/code-review-pipeline` | Findings round verifies the fixes; no open findings |
| 7 | Claude Code | `/commit-task` | Final gates pass → closing `#AI-assisted` commit → next-task reminder |

## What the kit adds to a team repo

| Path | Purpose |
|---|---|
| `agentic.config.toml` | Every threshold, command, path and switch; one `[[components]]` block per app or service |
| `CLAUDE.md`, `AGENTS.md`, `REVIEW.md` | Rules for Claude Code, instructions for Codex, repo review rules |
| `.claude/settings.json` | Hooks (format/lint after edits, review lock, session status) and permissions |
| `.claude/skills/` | `task-decomposition-planner`, `code-review-pipeline`, `commit-task` |
| `.claude/agents/` | researcher, implementer, correctness / test / security (OWASP Top 10:2025 + LLM risks) / data-handling reviewers, finding-verifier |
| `tools/agentic/` | Harness, `bootstrap.sh` (machine setup), schemas, Codex prompt, `TEMPLATE` and `KIT_VERSION` markers |
| `.pre-commit-config.yaml`, `.gitleaks.toml` | Secret scanning and hygiene on every commit (`.gitleaks.toml` comes from `shared/kit/`) |
| `.review/justified-findings.json` | Committed audit trail of findings left unfixed |

## Stack assumptions

React + TypeScript front end (Vite, Vitest, ESLint, Prettier, Playwright), .NET services (xUnit, coverlet, `dotnet format`), Python services (uv, pytest, ruff, mypy). Coverage reports in Cobertura XML. Engineers on macOS, Linux, or Windows via WSL2.

## Install

From the repo root:

```bash
./install-kit.sh --dry-run template-001 ~/src/<team-repo>
./install-kit.sh --commit  template-001 ~/src/<team-repo>
```

Then follow [PLAYBOOK.md](PLAYBOOK.md) section 3 (configure) and section 4 (engineer setup).
