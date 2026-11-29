# Review Report: batch 5 (LangSmith review feedback, corrections become eval cases)

**Verdict: accepted, after corrections by the lead** (2 findings from the live run fixed, 1 bug fixed, 1 refactor,
missing tests added).

## Checked independently
- `pytest tests/unit -q`: **295 passed** (286 from Copilot + 9 added by the lead).
- `pytest tests/integration -q`: **45 passed, 0 skipped**, also with `LANGGRAPH_STRICT_MSGPACK=true`.
- Migrate: 0007 applied; a second run reports `database is up to date`.
- `ruff check` on every touched file: clean. (Old files still have ruff errors; not part of this batch.)
- `.env` and `evals/e2e/ondyna.jsonl` are unchanged.
- **Live LangSmith check, run by the lead** (real LLMs, synthetic emails from the demo customer, `WORKFLOW_TRACING=true`
  set for the process only):
  - email 1344: the worker created **one** trace `orderdesk_workflow` whose id **equals** `email_workflows.trace_id`
    (16 runs). Approved with `--qty 0=5` → `DRAFT-0081`; the feedback job sent `review_outcome` (score 0,
    `corrected`) and `line_changes` (score 0.5, line 0 `quantity_changed`, `proposed_by: alias`);
  - the feedback job reset to pending and run again (a retry): still **exactly 2** feedbacks, so no duplicate;
  - email 1346: approved unchanged → `review_outcome` score 1, `approved_unchanged`, "0 of 2 lines changed";
  - in both traces: **no email address, no sender domain, no storage key**. The customer name appears **only** in the
    email body and the prompts built from it (the email signature). See finding 2.
- Agent nesting was proven with a small probe graph (the agent's `@traceable` runs nest under the workflow run and use
  the redacting client). The live emails resolved by alias, so the agent didn't run in them.

## Acceptance criteria
- [x] Unit and integration suites pass, no skips. Migrate applies 0007 once. Ruff clean on touched files.
- [x] Tracing on: one trace with id = `trace_id`; agent runs nest; no address or storage key; customer name only in
      the body (agreed trade-off, see finding 2).
- [x] Tracing off: nothing sent; the feedback job is done as "skipped" (unit test added by the lead).
- [x] One `review_outcomes` row and one `send_feedback` job per decision, in one transaction; the first decision
      wins (claim + `ON CONFLICT DO NOTHING`).
- [x] Feedback on the saved trace; a retry never duplicates it (checked live and in integration); no reviewer name,
      no comment text.
- [x] A LangSmith error only fails the feedback job, which retries (seen live: `LangSmithNotFoundError` → job
      `pending`, review untouched).
- [x] `write_candidates` writes the e2e format; `ondyna.jsonl` untouched.
- [x] No SQL outside `db/`; every query filters by `tenant_id`.

## Findings from the live run, fixed by the lead
1. **Feedback would stop working in a future LangSmith release.** Creating feedback without naming the trace's
   project gives *"Creating feedback for a run without session_id is deprecated and will stop working"*.
   - First idea, `get_tracer_project()`, failed live: `.env` traces to an **agent address** (`LANGSMITH_AGENT_*`),
     stored in the project `orderdesk-local`, while `get_tracer_project()` returned `"default"` → not found.
   - `read_run(trace_id).session_id` works but is itself deprecated, and its replacement needs the project id
     already.
   - **Fix:** `LangSmithFeedback` uses `langsmith.address.resolve_destination()`, the SDK's own rule for where a root
     run goes. With an agent address it passes `address=` (no lookup); with a project it looks up the project id once
     and passes `session_id=`. Live: no warning, feedback lands. 3 unit tests.
2. **The customer name was in structured trace fields.** Extract copies the signature into
   `customer_name_as_written` and `contact_name`, and these appeared in 10+ runs (state, tool-call args, parser
   output). Added both keys to `SENSITIVE_KEYS`; live check: they are redacted everywhere. The body itself still
   contains the signature. That was the agreed trade-off (synthetic data only; a trace without the body is useless
   for debugging). For real data, see open point 1.

## Other corrections by the lead
3. Bug: the `approved_unchanged` comment always said "0 of 0 lines changed". It now counts the lines.
4. `scripts/export_corrections.py` had its logic in `main()` behind `load_settings()`, so it couldn't be tested on the
   test tenant. Moved to `evals_export.write_candidates(conn, tenant_id, target)`; the script is now thin.
5. Missing tests added (the task asked for them):
   - unit: the handler skips without a sender or without a trace, raises when the outcome is missing, and sends every
     item on the saved trace; a conflict counts as sent; feedback destination (project / address); redaction of the
     signature fields;
   - integration: reject → a `rejected` row and a pending feedback job; the earlier-decision path records the
     **earlier** reviewer and `approved_unchanged`; a retried feedback job sends the same `feedback_id`s;
     `write_candidates` writes one case with the approved codes.

## Good decisions by Copilot
- The try/except is around the invoke only. The outcome, status and job are written together afterwards.
- The resolver agent opens a fresh context only when there is no current run tree, so agent-only tracing still
  works with workflow tracing off.
- An honest report: no live LangSmith call was claimed.

## Open points
1. **Real data (company pilot):** the body and prompts go to LangSmith as written. Before any real email, either
   self-host Langfuse or trace metadata only (no inputs/outputs) for production tenants.
2. **A crash between a successful resume and the outcome transaction** leaves the status `reviewing` (not
   `waiting_review`), so no one can retry the review. The quotation itself is safe (idempotent origin). It's rare and
   predates this batch. A later fix: treat a `reviewing` row older than N minutes as claimable again.
3. The review resume is its own trace (`orderdesk_review`), linked to the workflow trace by `metadata.trace_id`.
   That's fine; feedback goes on the workflow trace.
4. Dev DB: emails 790 and 791 are still `waiting_review` (unknown customer). They're harmless.
