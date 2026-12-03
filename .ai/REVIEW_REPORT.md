# Review Report: batch 6 (client reply with Send/Discard gate, reject reasons, stale claims)

**Verdict: accepted, with 2 small fixes by the lead.** Reviewed **by reading** (new workflow, since 2026-12-01): the
commit `8411fc3`, the report and its pasted evidence. The lead ran only the new test file and ruff for its own fixes.

## Evidence in the report
- Unit 331 passed, integration 57 passed, strict msgpack 57 passed, 0 skipped; ruff clean.
- Migrations: both pasted runs say `database is up to date`, because 0008 was applied earlier during implementation.
  Acceptable, but the first-application output is missing.
- Live run (emails 1661–1663) matched every expected result:
  - A: French, `drafted by llm`, `5 × PF60375`, total `1 325,00 € HT`, `DRAFT-0115`; sent once, then `not_waiting`;
  - B: English, kind `rejection`, the `cannot_fulfil` sentence; discarded;
  - C: `duplicate` → no reply; `check.py` confirms statuses, reasons and done feedback jobs.
- The two reply texts read well. The LLM wrote no numbers, and every fact came from code.
- Small integrity note: the report prints `reply waiting: scripts\review.py …`, but the code prints
  `scripts/review.py …`. The output was edited or comes from an earlier version. Evidence must be pasted verbatim.

## Checked by reading
- All 38 required test names exist (checked by a script). The changed existing tests are listed with their reasons.
- `submit_review` and `submit_reply` follow the specified logic line by line: kind-aware resume, one transaction for
  outcome + status + feedback job + waiting reply, `asked_again` and release paths.
- `draft_reply`: catches only `AllProvidersFailed`; `text_is_safe` runs on every LLM answer; the template fallback
  never fails an approval.
- SQL: every query filters by `tenant_id`; the stale-claim conditions are as specified; `CHECK (sent ⇔ final_body)`.
- The prompt gets only the subject and the body: no sender address, no ids.

## Fixes by the lead
1. **Reviews paused before this batch would get stuck.** Their interrupt payload has no `"kind"`
   (`{"draft", "errors"}`). With the new code, `submit_review` would see "no review pause", skip the resume, then
   raise `RuntimeError` **outside** the try block, leaving the status `reviewing`. This affects emails 790/791 in the
   dev DB, and any review waiting during a real deployment. `pending_interrupt` now treats a payload with `"draft"`
   and no `"kind"` as a review. Test: `tests/unit/test_pending_interrupt.py` (2 tests).
2. `--notify` was declared as `"--notify", "--no-notify"` with `BooleanOptionalAction`. The action already creates
   `--no-notify` itself, so this also produced a stray `--no-no-notify`. Now only `--notify`. Checked: no flag → None,
   `--notify` → True, `--no-notify` → False.

## Open points
1. The signature says "L'équipe commerciale ONDYNA": the LLM takes the company name from the ONDYNA profile. That's fine
   for the private CEO demo. The public sandboxes (phase 2) must use fictional-brand profiles.
2. A stale review claim can be re-taken while a very slow first process is still running. The checkpoint keeps the
   first decision (the second sees `finished_earlier`), so no double write. Accepted.
3. The phase 1 new-order flow is complete: email → quotation → approved reply. Next: phase 2 (demo ERP in Postgres,
   sandbox templates).
