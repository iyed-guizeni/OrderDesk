# Implementation Report

## 1. Summary
- Added migration 0006 for persisted demo quotations and customer product synonyms.
- Implemented tenant-scoped PostgreSQL draft and synonym adapters with idempotent writes.
- Wired Postgres writers into the production worker and review CLI while preserving Studio's memory catalogue.
- Fixed worker crash recovery around review interruption and review resume recovery after a write failure.
- Added integration coverage for concurrent drafts, tenant isolation, synonym idempotency and recovery paths.

## 2. Files
- `src/orderdesk/db/migrations/0006_demo_quotations_and_synonyms.sql`: creates quotation, quotation-line and synonym tables.
- `src/orderdesk/db/demo_quotations.py`: implements tenant-scoped `PostgresDrafts` and idempotent draft retrieval.
- `src/orderdesk/db/product_synonyms.py`: implements tenant-scoped `PostgresSynonyms` with email-tied learning events.
- `src/orderdesk/catalogue/ports.py`: adds `SynonymStore` and the email-id-based `AliasWriter` contract.
- `src/orderdesk/catalogue/memory.py`: adds memory-side per-email alias learning idempotency.
- `src/orderdesk/workflow/app.py`: accepts optional persistent writer and synonym adapters.
- `src/orderdesk/workflow/learn.py`: passes the source email id to synonym learning.
- `src/orderdesk/db/email_workflows.py`: adds saved trace-id updates for crash recovery.
- `src/orderdesk/jobs/worker.py`: recovers existing review interrupts and supports tenant-filtered foreground workers.
- `src/orderdesk/services/review.py`: resumes failed post-review work or restores an already-finished decision.
- `scripts/run_workers.py`: opens one adapter connection and tenant-scoped Postgres adapters at startup.
- `scripts/review.py`: uses the shared adapters and prints persisted approved quotations.
- `tests/integration/conftest.py`: cleans batch-4 test rows for test tenants.
- `tests/integration/test_migrate.py`: expects migration 0006.
- `tests/unit/test_memory_catalogue.py`: tests memory alias idempotency by source email.
- `tests/integration/test_demo_quotations.py`: tests draft persistence, concurrency, tenant isolation and retrieval.
- `tests/integration/test_product_synonyms.py`: tests learning outcomes, reruns, conflicts and tenant isolation.
- `tests/integration/test_worker_graph.py`: tests crash recovery and recovery after a failed post-review write.

## 3. Decisions
- Draft line insertion uses individual parameterised inserts because the psycopg connections used here do not expose `executemany`.
- `DRAFT` remains the shared prefix imported from `catalogue/memory.py`; PostgreSQL row ids provide the 4-digit-or-more suffix.
- `mark_finished` clears `trace_id` for non-review workflows, preserving the existing batch-3 expectation that only review workflows need a trace id.
- Review recovery first checks `snapshot.next`: if work remains, it resumes with `invoke(None)` and ignores a new decision; if the thread ended, it restores the final state directly.
- Adapter connections are separate from queue and checkpointer connections, with one tenant-bound adapter instance per process.

## 4. Deviations
- The manual approval for email 790 resulted in `asked_again`, not a stored quotation, because the real extracted lines remained unresolved and the fixture sender was not a known demo customer. This matches the workflow's validation rules; no prompts or fixtures were changed.

## 5. Tests
- `venv\Scripts\python.exe scripts\migrate.py`
  - Applied 0006 on the first run.
  - `database is up to date` on the second run.
- `venv\Scripts\python.exe -m pytest tests/unit -q`
  - `268 passed in 3.29s`
- `venv\Scripts\python.exe -m pytest tests/integration -q`
  - `42 passed in 11.64s`
- Touched-file Ruff check
  - `All checks passed!`
- `git diff --check`
  - Passed after removing an extra EOF blank line.

Manual end-to-end output:
- Ingest: `new: 3  duplicate: 1  rejected: 0`
- Worker: `processed 3 job(s)`
- Review list found emails 790 and 791 waiting for review.
- Email 790 showed an unresolved three-line draft with PO BM-2291 and total 0.00.
- `approve 790 --reviewer copilot` returned `asked_again` with unresolved-line and unknown-customer errors.
- A second show retained the waiting draft and printed the review errors.
- No sender address or sender subject/body data was pasted in this report.

## 6. Open points
- The manual fixture run reached review, but unresolved products and the unknown customer prevented approval and persisted-quotation display.
- Real-provider calls showed timeout and invalid-output fallback activity; this was provider behavior, not a code-test failure.
- No evaluation scripts were run and no commit was created.