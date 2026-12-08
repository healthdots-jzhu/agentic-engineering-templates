---
name: task-decomposition-planner
description: Use before any substantial task - pipelines, migrations, batch or multi-file work, multiple deliverables, external writes, irreversible actions, or PHI/PII. Triage size, propose sub-tasks, await review, then run each through the task loop.
---

# Task decomposition planner

Turn a large request into a reviewed list of sub-tasks. Each sub-task then goes through the full repo
workflow (task loop -> review -> commit-task) on its own. Small requests skip the plan.

Harness: `python3 tools/agentic/agentic.py` (written `agentic` below). Settings: `agentic.config.toml`.

## 1. Check the lock

Run `agentic findings gate`. If it reports a REVIEW LOCK, stop: tell the engineer which findings are open and
that new work starts after they are closed or justified.

## 2. Triage

State the result in one line.

- **SMALL**: one deliverable, one component, no schema or API contract change, no irreversible step, a handful
  of files. Skip the plan: go straight to the task loop in CLAUDE.md.
- **LARGE**: any of: several deliverables; more than one component (web, a .NET service, a Python service);
  database migrations; API contract changes; auth, payments, adjudication or other always-full-review paths
  in `REVIEW.md`; personal or health data; infrastructure or CI changes; more than ~15 files or more than a
  day of work. If unsure, treat it as LARGE.

## 3. Propose sub-tasks (do not code yet)

Each sub-task must be small enough to pass review on its own and leave the repo releasable (tests green,
feature-flagged if needed). Present a numbered list. For each:

| Field | What to write |
|---|---|
| Title | Short imperative, used as the task title and commit summary |
| Scope | Components and main files touched |
| Done when | Observable result plus the tests that prove it (unit, and E2E for user-facing flows) |
| Gates | Any gate that needs special attention (e.g. migration rollback test, new E2E spec) |
| Review focus | Specialists likely to matter (security, data handling) and why |
| Depends on | Earlier sub-tasks it needs |

Then add:
- **Order** and which sub-tasks could be done in parallel by different engineers
- **Assumptions**
- **Open questions** that would change the plan
- **Risks**: migrations, contract changes, data handling, rollout

## 4. Wait for approval

Stop. The engineer approves or edits the list. Do not start coding until they approve.

## 5. Register and run

1. Register the approved sub-tasks in order:
   `agentic task plan "<title 1>" "<title 2>" ...`
2. Start the first: `agentic task start "<title 1>"` and follow the task loop in CLAUDE.md.
3. When its gates pass, stop and hand over to the engineer for `/code-review-pipeline`. Do not start the next
   sub-task yourself.
4. `/commit-task` prints `NEXT TASK: ...` after each commit. When the engineer says to continue, start that
   task with `agentic task start "<title>"`.
5. At the end of every sub-task report, remind the engineer which sub-task is next and how many remain
   (`agentic task queue`).

## 6. Close out

When the queue is empty, summarize what was delivered, which findings were justified rather than fixed
(`.review/justified-findings.json`), and any follow-ups. If the engineer corrected the plan in ways that
should become standing rules, propose edits to this skill.
