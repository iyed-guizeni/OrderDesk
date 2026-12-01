# TASKS: production loop, batch 5 (review feedback in LangSmith, corrections become eval cases)

> **STATUS: READY TO IMPLEMENT. Copilot, your job is to WRITE the code for Tasks 1–5 now.** Nothing exists
> yet: that is expected, you are the one creating it. Do not review, do not ask what to do. Implement, run the
> tests, fix failures, then write `.ai/IMPLEMENTATION_REPORT.md`. The lead reviews afterwards.

**From:** the lead engineer (Claude Code). **For:** GitHub Copilot Agent, the implementation engineer.
**Read first:**
- `docs/PROJECT_CONTEXT.md`: §3.4 (error layers), §3.5 "Privacy / data minimisation", Tech-stack row
  "Observability", §7.4.
- `.ai/archive/batch-4/REVIEW_REPORT.md`.
- `jobs/worker.py`, `jobs/queue.py`, `services/review.py`, `db/email_workflows.py`, `workflow/resolve_agent.py`
  (`agent_tracing`, the `contextvars.Context().run` trick), `domain/draft.py`, `domain/review.py`,
  `domain/resolution.py`, `domain/email.py`, `checks/order.py` (`apply_decision`), `intake/repository.py`,
  `evals/e2e/ondyna.jsonl` (the case format), `evals/run_e2e.py`, `scripts/run_workers.py`, `scripts/review.py`.

**When done:** write `.ai/IMPLEMENTATION_REPORT.md` (format at the end). **Do not commit.**

**The database is needed.** Docker Desktop running, `docker compose up -d app-db` (port 5434), then
`venv\Scripts\python scripts\migrate.py` and `venv\Scripts\python -m pytest tests/integration -q`. Today: 44
passed. A skip is not a pass: say so in the report.

**Formatting:** format only the lines you change. **Never print or paste API keys**, and never print `.env`.

## Context

Batches 3–4 save one `trace_id` per email (`email_workflows.trace_id`) and pass it as the LangGraph `run_id`.
Two problems block the feedback loop today:

1. **The workflow run is not traced at all.** `.env` has `LANGSMITH_TRACING=false`; only the resolver agent is
   traced (`RESOLVER_AGENT_TRACING=true`), as separate traces. So the trace that `trace_id` names **does not exist**
   in LangSmith.
2. Turning on `LANGSMITH_TRACING` globally would send the **whole state** (sender address, storage keys, customer
   name) to LangSmith, against our data-minimisation rule.

This batch:
1. traces **workflow runs only**, through a **redacting** LangSmith client (Task 1);
2. turns each review into a stored **outcome** ("approved unchanged" / "corrected" / "rejected", plus what changed
   per line and which resolve step had proposed it) (Task 2);
3. sends it as **LangSmith feedback on the saved trace**, through the job queue, so a LangSmith outage never blocks
   or loses a review (Task 3);
4. exports **corrected orders as candidate e2e eval cases**, for a person to curate (Task 4).

```
worker: graph.invoke (traced, redacted, run_id = trace_id) ─► pause
review.py approve ─► resume ─► review_outcomes row + feedback job   (one transaction)
worker: send_feedback job ─► LangSmith create_feedback(run_id = trace_id)
scripts/export_corrections.py ─► evals/e2e/candidates.jsonl ─► a person moves good cases into ondyna.jsonl
```

---

## Task 1: trace workflow runs through a redacting client

**Files:** new `src/orderdesk/tracing.py`; `jobs/worker.py`; `services/review.py`; `workflow/resolve_agent.py`;
`scripts/run_workers.py`; `scripts/review.py`; `.env.example`.

### 1a. `tracing.py`

```python
REDACTED = "[redacted]"
SENSITIVE_KEYS = {"sender", "from_address", "reply_to", "to", "cc", "message_id", "in_reply_to", "references",
                  "storage_key", "sha256"}
EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

def workflow_tracing_enabled() -> bool:
    """WORKFLOW_TRACING=true. Read at call time (after .env is loaded)."""

def redact(data: Any) -> Any:
    """What LangSmith may keep of a run's inputs/outputs."""

def make_tracing_client() -> langsmith.Client:
    """A LangSmith client whose hide_inputs and hide_outputs are redact."""

@contextmanager
def workflow_trace(client: langsmith.Client | None) -> Iterator[None]:
    """tracing_context(enabled=True, client=client) when client is not None, otherwise a no-op."""
```

`redact` rules. It's a pure function, recursive, and never mutates its input:
1. First turn Pydantic models into JSON data (`model_dump(mode="json")`), recursively, so it works on the raw
   state objects LangGraph hands to the tracer.
2. A dict key in `SENSITIVE_KEYS` → its value becomes `REDACTED`.
3. A dict under the key `"customer"` → keep only `{"id": …}` (the name goes).
4. Every string, anywhere (including LLM prompt text) → email addresses replaced by `REDACTED`.
5. Everything else is kept. The email body and the LLM prompts stay: they are what makes a trace useful, and the
   project uses synthetic data only (§0).

### 1b. Use it

- `make_process_email(graph, tracing_client: langsmith.Client | None = None)`: wrap `graph.invoke(...)` in
  `workflow_trace(tracing_client)`. Keep `run_id = trace_id` in the config: that is what makes the trace's id
  our `trace_id`.
- `submit_review(..., tracing_client=None)`: wrap the resume (and the `invoke(None)` recovery) in
  `workflow_trace`. Add `"metadata": {"tenant_id": …, "email_id": …, "trace_id": str(run.trace_id)}` and
  `"run_name": "orderdesk_review"` to the resume config, so trace B can be found from trace A.
- `scripts/run_workers.py` and `scripts/review.py`: build
  `tracing_client = make_tracing_client() if workflow_tracing_enabled() else None` **once at start**, pass it in.
  In `finally`, when it is not None, call `langchain_core.tracers.langchain.wait_for_all_tracers()`; otherwise a
  `--once` run or the CLI can exit before the traces are uploaded.
- `.env.example`: add `WORKFLOW_TRACING=false` with a one-line comment. Don't touch `.env`; the lead sets it.

### 1c. The resolver agent inside a traced workflow

`resolve_agent.py` runs the agent lines in a fresh `contextvars.Context()` when `RESOLVER_AGENT_TRACING=true`, so
each line becomes its own trace. Inside a traced workflow, the agent runs must instead **nest under the workflow
trace**. Change the condition to: fresh context only if agent tracing is on **and** there is no current trace
(`langsmith.run_helpers.get_current_run_tree() is None`). Verify in a unit test that, inside a traced parent, the
agent line's run has that parent. A `@traceable` parent built with a fake client is enough; don't call the real
LangSmith API.

**Tests** (unit, new `tests/unit/test_tracing.py`):
1. `redact` on a real `WorkflowState` (with an `EmailContext`, attachments and a `ResolvedOrder` with a customer):
   - no sender address, storage key or customer name is left **anywhere** in `json.dumps(redact(...))`;
   - `email_id`, the body text and product codes are still there.
2. An address inside a free-text string (a prompt) is replaced.
3. `redact` doesn't mutate its input.
4. `workflow_trace(None)` doesn't enable tracing (`langsmith.utils.tracing_is_enabled()` stays False).
5. `make_tracing_client()` returns a client whose hide-inputs hook is `redact`. Build it with a dummy key from
   `monkeypatch.setenv`; no network.

---

## Task 2: the review outcome, stored with the decision

**Files:** new `src/orderdesk/domain/review_outcome.py`; new `src/orderdesk/checks/review_outcome.py`; migration
`0007_review_outcomes.sql`; new `src/orderdesk/db/review_outcomes.py`; `services/review.py`.

### 2a. Model and pure function

```python
LineChangeKind = Literal["unchanged", "filled", "code_changed", "quantity_changed", "code_and_quantity_changed",
                         "removed"]

class LineOutcome(BaseModel):            # frozen, extra="forbid"
    line_index: int
    kind: LineChangeKind
    proposed_code: str | None            # None: the workflow proposed nothing (unresolved line)
    final_code: str | None               # None: removed
    proposed_quantity: float | None
    final_quantity: float | None
    proposed_by: Method | None           # which resolve step proposed it: alias, exact_code, search, llm_choice, agent

class ReviewOutcome(BaseModel):          # frozen, extra="forbid"
    outcome: Literal["approved_unchanged", "corrected", "rejected"]
    po_number: str | None
    lines: list[LineOutcome]             # one per DRAFT line, in order (empty for rejected)
```

`checks/review_outcome.py`:
```python
def review_outcome(draft: DraftOrder, approved: DraftOrder | None, resolved: ResolvedOrder | None,
                   decision: ReviewDecision) -> ReviewOutcome
```
- `decision.action == "reject"` → `rejected`, `lines=[]`, `po_number` from the draft.
- Otherwise, for each draft line, find the approved line with the same `line_index`:
  - no approved line → `removed`;
  - draft had no product, approved has one → `filled`;
  - compare codes with `code_key` and quantities exactly → `unchanged`, `code_changed`, `quantity_changed` or
    `code_and_quantity_changed`.
- `proposed_by`: from `resolved.lines[line_index].method` when that line is `resolved`, else None.
- `approved_unchanged` only if **every** line is `unchanged`; otherwise `corrected`.
- **No client wording in the outcome** (no `raw_text`, no evidence): codes, quantities and methods only. It goes to
  LangSmith.

### 2b. Migration `0007_review_outcomes.sql` and repository

```sql
CREATE TABLE IF NOT EXISTS review_outcomes (
    email_id     BIGINT       PRIMARY KEY REFERENCES emails (id) ON DELETE CASCADE,
    tenant_id    INT          NOT NULL,
    trace_id     UUID,
    outcome      TEXT         NOT NULL CHECK (outcome IN ('approved_unchanged', 'corrected', 'rejected')),
    reviewer     TEXT         NOT NULL,
    po_number    TEXT,
    lines        JSONB        NOT NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS review_outcomes_tenant_outcome_idx ON review_outcomes (tenant_id, outcome);
```

`db/review_outcomes.py`: `record(conn, tenant_id, email_id, trace_id, reviewer, outcome: ReviewOutcome)`
(`ON CONFLICT (email_id) DO NOTHING`: the first decision wins), `get(conn, tenant_id, email_id) -> StoredOutcome | None`,
`list_corrected(conn, tenant_id) -> list[StoredOutcome]` (oldest first). `StoredOutcome` = the `ReviewOutcome`
plus email_id, trace_id, reviewer and created_at. Every query filters by `tenant_id`.

### 2c. `submit_review` records it

When the final result is `approved` or `rejected`, including the `finished_earlier_decision` paths, build the
outcome from the **final state** (`draft_order`, `approved_order`, `resolved_order`, `review_decision`), then do in
**one transaction** (`with conn.transaction():`):
1. `review_outcomes.record(...)` (reviewer: `review_decision.reviewer` from the state, i.e. the decision that was
   really applied);
2. `email_workflows.finish_review(...)`, as today;
3. `enqueue(conn, tenant_id, email_id, kind=SEND_FEEDBACK)`. Add `SEND_FEEDBACK = "send_feedback"` to
   `jobs/queue.py`. The `UNIQUE (email_id, kind)` keeps it at one job per email.

If the transaction fails, nothing is half-written, and the existing `except` restores `waiting_review` only for
errors raised by `graph.invoke`. An error **after** a successful resume must not reset the status to
`waiting_review`. Put the try/except around the invoke only, and say in the report how you did it.

**Tests:**
- Unit (new `tests/unit/test_review_outcome.py`): one test per kind (`unchanged`, `filled`, `code_changed`,
  `quantity_changed`, `code_and_quantity_changed`, `removed`); `approved_unchanged` versus `corrected`; `rejected`;
  `proposed_by` taken from the resolution; codes compared with `code_key` (`pf 60375` = `PF60375`).
- Integration (add to `tests/integration/test_worker_graph.py`):
  - approve with a quantity change → a `corrected` row whose `trace_id` equals `email_workflows.trace_id`, and
    one pending `send_feedback` job;
  - approve unchanged → `approved_unchanged`;
  - reject → `rejected`;
  - the `finished_earlier_decision` path records the earlier decision's reviewer, not the new one.

---

## Task 3: send the outcome as LangSmith feedback, through the job queue

**Files:** new `src/orderdesk/feedback.py`; `jobs/worker.py`; `scripts/run_workers.py`.

```python
class FeedbackSender(Protocol):
    def send(self, *, trace_id: UUID, key: str, score: float | None, value: dict | str | None,
             comment: str | None, feedback_id: UUID) -> None: ...

class LangSmithFeedback:      # wraps langsmith.Client.create_feedback(run_id=trace_id, ...)
    ...

def feedback_items(stored: StoredOutcome) -> list[dict]: ...       # pure: what we send

def make_send_feedback(sender: FeedbackSender | None) -> Handler: ...
```

`feedback_items`:
- Key `review_outcome`:
  - `score`: 1 for `approved_unchanged`, 0 for `corrected`, None for `rejected` (a rejection is often a business
    reason, not a model mistake);
  - `value`: the outcome string;
  - `comment`: e.g. `"2 of 3 lines changed"`.
- Key `line_changes`, **only for `corrected`**: `value = {"lines": [LineOutcome dumps, changed lines only]}`,
  `score` = the share of lines unchanged.
- **Never** send the reviewer's name or the review comment (free text, may quote the client).
- `feedback_id = uuid5(trace_id, key)`: deterministic, so a retried job doesn't create a second feedback.
  `LangSmithFeedback.send` treats a "conflict / already exists" error from LangSmith as success. Find the exception
  class in `langsmith.utils` (e.g. `LangSmithConflictError`); don't catch `Exception`.

`make_send_feedback(sender)`'s handler:
1. `stored = review_outcomes.get(conn, job.tenant_id, job.email_id)`; missing → raise `LookupError`, so the queue
   retries and then fails visibly.
2. `sender is None` (tracing off) or `stored.trace_id is None` → log "feedback skipped" with tenant/email ids,
   return. The job is done.
3. Otherwise send every item. Any other error propagates, and the queue retries with its backoff.

`scripts/run_workers.py`: `handlers = {**HANDLERS, PROCESS_EMAIL: …, SEND_FEEDBACK: make_send_feedback(sender)}`,
with `sender = LangSmithFeedback(tracing_client)` when tracing is on, else None.

**Tests:**
- Unit (new `tests/unit/test_feedback.py`): `feedback_items` for each outcome; there is no reviewer and no comment
  text anywhere in the items; `feedback_id` is stable for the same trace and key; the handler skips without a
  sender or without a trace (using a `FakeFeedback` that records calls).
- Integration: approve with a correction, then run the worker with `FakeFeedback`:
  - the `send_feedback` job is `done`;
  - FakeFeedback got `review_outcome` and `line_changes` with `trace_id` equal to the saved one;
  - running the job again (reset it to pending) sends the same `feedback_id`s.

---

## Task 4: corrections become candidate eval cases

**Files:** new `src/orderdesk/evals_export.py` (pure builder); new `scripts/export_corrections.py`.

```python
def eval_case(stored: StoredOutcome, email: EmailContext) -> dict:
    """One e2e case in evals/e2e/ondyna.jsonl's format, built from a corrected review."""
```
- `id`: `f"review-{email.email_id}"`; `difficulty`: `"from_review"`.
- `note`: what the person changed, codes and kinds only, e.g. `"line 1: PF60375 -> PF60376 (proposed by search)"`.
- `email`: `sender`, `sent_at` (ISO), `subject`, `body`, `is_reply`, exactly the keys the existing cases use.
- `expected`: `{"label": "new_order", "po_number": stored.po_number, "lines": [{"code": final_code}, …]}` for the
  lines that weren't removed, in order. Copy any other key the existing cases always have.

`scripts/export_corrections.py`: for `settings.tenant_id`, `list_corrected(...)` →
`load_email_context(...)` → `eval_case(...)` → write `evals/e2e/candidates.jsonl` (overwrite; one JSON per line,
`ensure_ascii=False`). Print how many cases were written. **Never** write into `ondyna.jsonl`: a person reads the
candidates and moves the good ones by hand. The eval set must stay curated.

- Add `evals/e2e/candidates.jsonl` to `.gitignore`. It's generated, and it holds whatever the reviewer saw.
- Check that `evals/run_e2e.py` can read a candidate file. If it has a fixed `CASES` path, add `--cases PATH`
  (default unchanged). **Don't run the eval.**

**Tests:**
- Unit (new `tests/unit/test_evals_export.py`): `eval_case` gives the expected keys and lines (removed lines are
  left out); the note has no client wording (no `raw_text`); the result round-trips through `json.dumps`.
- Integration: one corrected review → the script's main function writes one case whose `expected.lines` are the
  approved codes. Point it at a tmp path through a parameter; don't write into the repo during tests.

---

## Task 5: manual check

Run it and paste the summaries (no addresses, no keys):
```powershell
venv\Scripts\python scripts\migrate.py
venv\Scripts\python -m pytest tests/unit -q
venv\Scripts\python -m pytest tests/integration -q
```
**Leave `WORKFLOW_TRACING` off** in `.env`. The lead does the live LangSmith check (a traced run, a review with a
correction, then the feedback visible on the trace, with no sender in the trace).

---

## Acceptance criteria (the lead checks each one)

- [ ] Unit tests: the 269 earlier plus the new ones pass. Integration tests: the 44 earlier plus the new ones pass,
      with no skips.
- [ ] Migrate applies 0007; a second run changes nothing. Ruff is clean on touched files.
- [ ] With `WORKFLOW_TRACING=true`, a worker run creates **one** LangSmith trace whose id equals
      `email_workflows.trace_id`. The agent runs nest inside it. There is no sender address, storage key or
      customer name in its inputs or outputs.
- [ ] With it off, nothing is sent to LangSmith, and the feedback job is done as "skipped".
- [ ] Each approve or reject writes one `review_outcomes` row and one `send_feedback` job in **one transaction**;
      the first decision wins.
- [ ] Feedback lands on the saved trace: `review_outcome`, plus `line_changes` when corrected. A retried job never
      duplicates it. There's no reviewer name and no comment text in it.
- [ ] A LangSmith error never blocks or undoes a review: it only retries the feedback job.
- [ ] `export_corrections.py` writes `evals/e2e/candidates.jsonl` in the e2e format; `ondyna.jsonl` is untouched.
- [ ] No SQL outside `db/`; every query filters by `tenant_id`; no client wording in logs or feedback.

## `.ai/IMPLEMENTATION_REPORT.md` format

1. **Summary:** what was built, in 5 lines or fewer.
2. **Files:** each file created or changed, with one line on why.
3. **Decisions:** every place where you chose something this file didn't specify, and why.
4. **Deviations:** anything done differently from this file, and why. Write "none" if there are none.
5. **Tests:** the exact commands run, and the pasted summary lines of the output (pass/fail/**skip** counts).
6. **Open points:** anything unsure, unfinished or worth the lead's attention.

---

## Later (for context only, do not build)

- **Phase 1 leftovers:** the drafted reply to the client and its Send / Discard interrupt.
- **Phase 2:** the full `DemoErpAdapter` (products, customers, past orders in Postgres), sandbox templates, one
  graph per tenant.
- **Metrics:** the human correction rate per resolve step (`proposed_by`), straight from `review_outcomes`, for
  the README and the demo.
