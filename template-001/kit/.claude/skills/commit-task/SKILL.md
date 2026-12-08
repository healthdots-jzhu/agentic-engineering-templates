---
name: commit-task
description: Run by the engineer when no findings are open. Runs the final gates and makes the closing #AI-assisted commit, or records gate failures as findings and sends the engineer back to review.
disable-model-invocation: true
---

# Commit task

Workflow step 7. Harness: `python3 tools/agentic/agentic.py` (written `agentic` below).

1. Run `agentic findings gate`. If it reports open findings, list them and stop: they must be closed (through
   `/code-review-pipeline`) or justified first.
2. Write a one-line commit summary in imperative mood describing what the task delivered (not the process).
   If the engineer gave arguments to this command, use them as the summary.
3. Run `agentic commit-task --summary "<summary>"`. It runs the final gate set from `agentic.config.toml`
   (format, lint, type check, secret scan, unit tests with coverage, E2E) and then:
   - **All gates pass**: makes the closing commit tagged `#AI-assisted`, marks the task done, archives the local
     findings, and prints `NEXT TASK` if planned sub-tasks remain.
   - **A gate fails**: records each failure as a blocking finding and makes no commit.
4. Report to the engineer:
   - On success: the commit SHA, the gate summary, and the next task from the output (or "all planned tasks
     done"). Remind them the commits are local; pushing and opening the PR is theirs to do.
   - On failure: the failing gates with the key error lines, the new finding IDs, and the next steps: review the
     findings (step 4), justify or ask you to fix (step 5), then `/code-review-pipeline` (step 6), then
     `/commit-task` again.

Never bypass a failing gate, never use `git commit` directly, and never use `--no-verify`.
