# Review rules

Repo-specific rules for the code review pipeline. Every specialist reviewer, the finding verifier and the
external reviewer (Codex) read this file. Add a rule whenever reviewers keep making the same correction, or
keep dismissing the same kind of AI finding. Replace the examples with your real rules.

## Always-full-review paths
Changes under these paths get every specialist regardless of diff size.
- services/*/Auth/**
- services/claims-api/Adjudication/**
- services/*/Billing/**
- **/Migrations/**
- web/src/auth/**

## Conventions
- (example) Money is stored as integer cents (C#: `long`, Python: `int`, TS: `number` of cents); flag float arithmetic on amounts.
- (example) .NET: every external HTTP call goes through `IHttpClientFactory` with the shared retry policy.
- (example) Dates are stored in UTC and converted only in the UI.
- (example) React: server state goes through the shared query client; no ad-hoc `fetch` in components.

## Data handling
- (example) Member IDs may be logged only in hashed form (`LogSafe.Id()` in .NET, `log_safe_id()` in Python).
- (example) No member or claim data in LLM prompts except through the redaction service.
- (example) Data residency: storage and backups must stay in ca-central-1.
- (example) Test fixtures use the synthetic data generators in `testdata/`; never copy production records.

## Do not flag
Known false positives to suppress.
- (example) Generated clients under `web/src/api/generated/**` and `services/*/Generated/**`.
- (example) `TODO(JIRA-123)` comments; these are tracked in Jira.

## Severity overrides
- (example) Missing tests on `services/claims-api/Adjudication/**` are always `blocking`.
- (example) Accessibility violations in `web/` member-facing pages are `blocking`.
