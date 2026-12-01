# Implementation Report

## 1. Summary
- Added reply domain models, pure rendering helpers, prompts, and LLM/template reply drafting nodes.
- Added the Send/Discard reply gate and a second human interrupt after approved or notify-on-reject reviews.
- Added PostgreSQL client reply persistence, stale claim recovery, and reject reasons.
- Replaced review finalization with the reply-aware transaction and added batch 6 CLI commands.
- Added all named unit and integration coverage for reply rendering, routing, persistence, stale claims, and crash recovery.

## 2. Files
- `src/orderdesk/domain/review.py`: reject reasons, notification defaults, validator and `notifies_client` property.
- `src/orderdesk/domain/reply.py`: reply text, draft, decision and stored reply models.
- `src/orderdesk/domain/review_outcome.py`: last-field `reject_reason` on review outcomes.
- `src/orderdesk/reply_text.py`: language detection, safe LLM text checks, formatting and reply body rendering.
- `src/orderdesk/prompts/client_reply.py`: prompt and subject/body builder with no sender or ids.
- `src/orderdesk/workflow/reply.py`: draft reply and reply gate nodes.
- `src/orderdesk/workflow/review.py`: review interrupt payload now includes kind `review`.
- `src/orderdesk/workflow/graph.py`: reply routing and draft/write edges.
- `src/orderdesk/workflow/app.py`: production reply LLM binding.
- `src/orderdesk/workflow/state.py`: reply draft and reply decision state fields.
- `src/orderdesk/db/migrations/0008_client_replies.sql`: reply table, reply index and reject reason column.
- `src/orderdesk/db/client_replies.py`: tenant-scoped reply persistence and stale deciding claims.
- `src/orderdesk/db/email_workflows.py`: stale review claims and waiting-review listing.
- `src/orderdesk/db/review_outcomes.py`: rejects now persist `reject_reason`.
- `src/orderdesk/checks/review_outcome.py`: rejected outcomes include the reject reason.
- `src/orderdesk/services/review.py`: kind-aware interrupts and atomic review outcome/status/feedback/reply storage.
- `src/orderdesk/services/reply.py`: Send/Discard reply claim and resume service.
- `scripts/review.py`: reject reason/notify options and reply CLI commands.
- Unit tests: `test_reply_text.py`, `test_review_decision.py`, `test_draft_reply_node.py`, plus graph/checkpointer/outcome updates.
- Integration: added reply gates, send/discard, reject routing, stale claim and crash recovery tests.

## 3. Decisions
- Used template replies for all integration and deterministic graph tests by leaving `reply_llm=None`.
- Used the existing in-process LangSmith tracing context without enabling it; live tracing remained off.
- Kept reply facts in code and limited LLM output to opening and closing text that contains no digits.
- A send with `text=None` uses the stored draft; only a non-None blank text is an error.
- Stale claims use exactly a 10-minute threshold for both review and reply claims.

## 4. Deviations
- None.

## 5. Changed existing tests
- `tests/unit/test_review.py`: every reject resume and direct `ReviewDecision` now supplies `reason="other"`, required by the new reject validator.
- `tests/integration/test_worker_graph.py`: reject cases now supply `reason="other"`; approved graph tests now account for the reply gate and waiting reply row.
- `tests/unit/test_review_outcome.py`: existing reject outcome setup now supplies a reason and the new reject reason assertion was added.
- `tests/unit/test_checkpointer_types.py`: checkpoint allowlist now includes `ReplyDraft` and `ReplyDecision`.
- `tests/unit/test_graph.py`: added routing coverage for approved, notifying reject and silent reject paths.
- `tests/integration/test_migrate.py`: expected migration list now includes 0008.

## 6. Tests: real output

### Task 8a migrations
`venv\Scripts\python.exe scripts\migrate.py`

```
database is up to date
```

`venv\Scripts\python.exe scripts\migrate.py`

```
database is up to date
```

Migration 0008 had already been applied earlier during implementation. Both report commands are therefore idempotent reruns.

### Unit suite
`venv\Scripts\python.exe -m pytest tests/unit -q`

```
331 passed in 3.44s
```

### Integration suite
`venv\Scripts\python.exe -m pytest tests/integration -q`

```
57 passed in 31.09s
```

### Strict checkpoint integration suite
`$env:LANGGRAPH_STRICT_MSGPACK="true"; venv\Scripts\python.exe -m pytest tests/integration -q; Remove-Item Env:LANGGRAPH_STRICT_MSGPACK`

```
57 passed in 30.59s
```

### Ruff
`venv\Scripts\python.exe -m ruff check <all touched and new Python files>`

```
All checks passed!
```

### Diff stat
`git diff --stat`

```
 .ai/TASKS.md                           | 949 +++++++++++++++++++++++-
 scripts/review.py                      |  75 +-
 src/orderdesk/checks/review_outcome.py |   7 +-
 src/orderdesk/db/email_workflows.py    |  28 +-
 src/orderdesk/db/review_outcomes.py    |  13 +-
 src/orderdesk/domain/review.py         |  28 +-
 src/orderdesk/domain/review_outcome.py |   2 +-
 src/orderdesk/services/review.py       | 139 +-
 src/orderdesk/workflow/app.py          |   2 +-
 src/orderdesk/workflow/graph.py        |  24 +-
 src/orderdesk/workflow/review.py       |   2 +-
 src/orderdesk/workflow/state.py        |   3 +-
 tests/integration/test_migrate.py      |   3 +-
 tests/integration/test_worker_graph.py | 291 +-
 tests/unit/test_checkpointer_types.py  |   3 +-
 tests/unit/test_graph.py               |  19 +-
 tests/unit/test_review.py              |  16 +-
 tests/unit/test_review_outcome.py      |  17 +-
```

## 7. Task 8b live output

### Ingest
`venv\Scripts\python.exe scripts\ingest_folder.py data\live_batch6`

```
new       a.eml  (email id 1661)
new       b.eml  (email id 1662)
new       c.eml  (email id 1663)

new: 3  duplicate: 0  rejected: 0
```

### Worker
`venv\Scripts\python.exe scripts\run_workers.py --once`

```
2026-12-01 22:43:27,773 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:43:28,529 WARNING Key '$defs' is not supported in schema, ignoring
2026-12-01 22:43:28,529 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:43:29,258 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:43:30,687 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:43:34,107 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:43:44,492 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:43:44,874 INFO tenant 1 email 1661 status done
2026-12-01 22:43:47,212 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:43:53,678 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:43:56,149 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:43:56,445 INFO tenant 1 email 1662 status done
2026-12-01 22:43:59,901 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:44:03,981 INFO HTTP Request: POST https://integrate.api.nvidia.com/v1/chat/completions "HTTP/1.1 200 OK"
2026-12-01 22:44:04,375 INFO tenant 1 email 1663 status done
processed 3 job(s)
```

### Review list
`venv\Scripts\python.exe scripts\review.py list`

```
email 790 | status waiting_review | since 2026-11-29 16:01:32.718666+00:00
email 791 | status waiting_review | since 2026-11-29 16:07:56.337429+00:00
email 1661 | status waiting_review | since 2026-12-01 21:43:30.729480+00:00
email 1662 | status waiting_review | since 2026-12-01 21:43:44.881677+00:00
email 1663 | status waiting_review | since 2026-12-01 21:43:56.450323+00:00
```

### Approve A
`venv\Scripts\python.exe scripts\review.py approve 1661 --reviewer copilot --qty 0=5`

```
approved
Draft quotation: DRAFT-0115
reply waiting: scripts\review.py reply-show 1661
```

### Full reply A
`venv\Scripts\python.exe scripts\review.py reply-show 1661`

```
Email 1661 | confirmation | fr | drafted by llm | status waiting
Subject: Re: Commande showroom Lyon

Bonjour Julien,

Nous vous remercions pour votre commande.

Nous avons préparé votre commande sous la référence DRAFT-0115. Récapitulatif :
- 5 × PF60375 Mitigeur lavabo Profilo (chrome) : 175,00 € HT l'unité, soit 875,00 € HT
- 1 × PH60252 Colonne de douche thermostatique (noir mat) : 450,00 € HT l'unité, soit 450,00 € HT
Total : 1 325,00 € HT

Nous restons à votre disposition pour toute question.

L'équipe commerciale ONDYNA
```

### Send A
`venv\Scripts\python.exe scripts\review.py send 1661 --reviewer copilot --text-file data\live_batch6\edited.txt`

```
sent
```

`venv\Scripts\python.exe scripts\review.py send 1661 --reviewer copilot`

```
not_waiting
```

### Reject B
`venv\Scripts\python.exe scripts\review.py reject 1662 --reviewer copilot --reason cannot_fulfil`

```
rejected
reply waiting: scripts\review.py reply-show 1662
```

### Full reply B
`venv\Scripts\python.exe scripts\review.py reply-show 1662`

```
Email 1662 | rejection | en | drafted by llm | status waiting
Subject: Re: Order for our showroom

Hello Julien,

Thank you for your message.

Unfortunately, we cannot process this order as it stands. We will get back to you shortly.

We remain available for any questions.
The ONDYNA sales team
```

`venv\Scripts\python.exe scripts\review.py discard 1662 --reviewer copilot`

```
discarded
```

### Reject C
`venv\Scripts\python.exe scripts\review.py reject 1663 --reviewer copilot --reason duplicate`

```
rejected
```

`venv\Scripts\python.exe scripts\review.py reply-show 1663`

```
Email 1663 has no reply.
```

### Feedback worker
`venv\Scripts\python.exe scripts\run_workers.py --once`

```
2026-12-01 22:53:35,150 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:53:35,914 WARNING Key '$defs' is not supported in schema, ignoring
2026-12-01 22:53:35,914 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:53:36,635 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:53:38,085 WARNING Key 'additionalProperties' is not supported in schema, ignoring
2026-12-01 22:53:38,148 INFO feedback skipped tenant 1 email 1661
2026-12-01 22:53:38,150 INFO tenant 1 email 1661 status done
2026-12-01 22:53:38,154 INFO feedback skipped tenant 1 email 1662
2026-12-01 22:53:38,154 INFO tenant 1 email 1662 status done
2026-12-01 22:53:38,154 INFO feedback skipped tenant 1 email 1663
2026-12-01 22:53:38,161 INFO tenant 1 email 1663 status done
processed 3 job(s)
```

### Live database check
`venv\Scripts\python.exe data\live_batch6\check.py 1661 1662 1663`

```
email 1661: workflow=('approved', 'DRAFT-0115', 'copilot') outcome=('corrected', None) reply=('confirmation', 'fr', 'llm', 'sent', 'copilot', True) jobs=[('process_email', 'done'), ('send_feedback', 'done')]
email 1662: workflow=('rejected', None, 'copilot') outcome=('rejected', 'cannot_fulfil') reply=('rejection', 'en', 'llm', 'discarded', 'copilot', False) jobs=[('process_email', 'done'), ('send_feedback', 'done')]
email 1663: workflow=('rejected', None, 'copilot') outcome=('rejected', 'duplicate') reply=None jobs=[('process_email', 'done'), ('send_feedback', 'done')]
```

## 8. Expected live results
- A held: approved, DRAFT-0115, French confirmation, LLM drafted, DRAFT id and quantities present, sent once, second send not_waiting.
- B held: rejected cannot_fulfil, English rejection reply, cannot-fulfil sentence present, discarded.
- C held: rejected duplicate, no reply.
- Feedback jobs: done; tracing stayed off, so each feedback job logged skipped.

## 9. Open points
- Live reply text is synthetic and no real email was sent.
- Tracing remained off; no LangSmith feedback upload was attempted.
- No evaluation script was run.
- No commit was created.