# TASKS: production loop, batch 4 (draft quotations and product synonyms in Postgres)

> **STATUS: READY TO IMPLEMENT. Copilot, your job is to WRITE the code for Tasks 1–5 now.** Nothing exists
> yet: that is expected, you are the one creating it. Do not review, do not ask what to do. Implement, run the
> tests, fix failures, then write `.ai/IMPLEMENTATION_REPORT.md`. The lead reviews afterwards.

**From:** the lead engineer (Claude Code). **For:** GitHub Copilot Agent, the implementation engineer.
**Read first:**
- `docs/PROJECT_CONTEXT.md`: §2.6 (product synonyms), §3.3 (ports), §7.2, §7.4.
- `.ai/archive/batch-3/REVIEW_REPORT.md`, especially "Open points" 1 and 2.
- `catalogue/ports.py`, `catalogue/memory.py`, `catalogue/text.py`, `domain/quotation.py`, `checks/order.py`
  (`to_quotation_request`, `aliases_to_learn`), `workflow/write_draft.py`, `workflow/learn.py`,
  `workflow/app.py`, `workflow/graph.py`, `db/email_workflows.py`, `jobs/worker.py`, `services/review.py`,
  `scripts/run_workers.py`, `scripts/review.py`, `tests/integration/conftest.py`,
  `tests/integration/test_worker_graph.py`.

**When done:** write `.ai/IMPLEMENTATION_REPORT.md` (format at the end). **Do not commit.**

**The database is needed.** Docker Desktop must be running with `docker compose up -d app-db` (port 5434). Then:
`venv\Scripts\python scripts\migrate.py`, then `venv\Scripts\python -m pytest tests/integration -q`. Today it
reports 33 passed. If the database is unreachable, the integration tests **skip**. A skip is not a pass: say so in
the report.

**Formatting:** format only the lines you change. Do not run `ruff format` on whole files that you only touch.

## Context

The worker and `scripts/review.py` are two processes. Each one builds its own `MemoryCatalogue`, so a draft
quotation or a synonym written by `review.py` is lost when it exits. Only its id survives, in `email_workflows`.
Also, the "same origin → same draft" check and the "forget on conflict" rule only work inside one process.

This batch moves the two **write sides** to Postgres:
1. **`demo_quotations`**: the write side of the demo ERP (an `ErpWriter`). Idempotent in the database, by
   `UNIQUE (tenant_id, origin)`.
2. **`product_synonyms`**: an `AliasStore` + `AliasWriter`. Every learn call is recorded with the email it came
   from, so **re-running the same email changes nothing** (the batch-2 open point).

**Not in this batch:** products, customers and past orders stay in `MemoryCatalogue` (the full `DemoErpAdapter`
is phase 2). Studio keeps the in-memory catalogue (no database needed for `langgraph dev`).

**Tenant scoping, decided by the lead:** each Postgres adapter is built **for one tenant**
(`PostgresDrafts(conn, tenant_id)`), as the `ErpPort` docstring already says ("one instance per tenant"). The
worker and `review.py` build them for `settings.tenant_id`, and the worker **claims only that tenant's jobs**.
One graph per tenant (or a tenant-aware factory) comes with the sandboxes in phase 2/3.

---

## Task 1: migration `0006_demo_quotations_and_synonyms.sql`

**File:** new `src/orderdesk/db/migrations/0006_demo_quotations_and_synonyms.sql`. Never edit 0001–0005.

```sql
CREATE TABLE IF NOT EXISTS demo_quotations (
    id           BIGSERIAL    PRIMARY KEY,
    tenant_id    INT          NOT NULL,
    origin       TEXT         NOT NULL,
    customer_id  INT          NOT NULL,
    client_ref   TEXT,
    state        TEXT         NOT NULL DEFAULT 'draft' CHECK (state IN ('draft')),
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, origin)
);

CREATE TABLE IF NOT EXISTS demo_quotation_lines (
    quotation_id  BIGINT   NOT NULL REFERENCES demo_quotations (id) ON DELETE CASCADE,
    position      INT      NOT NULL,
    code          TEXT     NOT NULL,
    quantity      NUMERIC  NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC,
    PRIMARY KEY (quotation_id, position)
);

-- The current synonyms: one product per (tenant, customer, normalised words).
CREATE TABLE IF NOT EXISTS product_synonyms (
    tenant_id     INT          NOT NULL,
    customer_id   INT          NOT NULL,
    text_norm     TEXT         NOT NULL,
    product_code  TEXT         NOT NULL,
    times_used    INT          NOT NULL DEFAULT 1,
    last_used     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, customer_id, text_norm)
);

-- One row per learn call: which email taught what, and the outcome. Makes a re-run of the same email a no-op.
CREATE TABLE IF NOT EXISTS product_synonym_events (
    tenant_id     INT          NOT NULL,
    email_id      BIGINT       NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    customer_id   INT          NOT NULL,
    text_norm     TEXT         NOT NULL,
    product_code  TEXT         NOT NULL,
    outcome       TEXT         NOT NULL CHECK (outcome IN ('learned', 'unchanged', 'forgotten')),
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, email_id, customer_id, text_norm)
);
```

- `product_synonym_events` cascades with the email, so the test cleanup already removes it.
- `demo_quotations` and `product_synonyms` don't reference emails. **Add their test-tenant rows to `_clean` in
  `tests/integration/conftest.py`** (`DELETE … WHERE tenant_id = ANY(%s)`).

**Tests:** extend `tests/integration/test_migrate.py` to expect `0006_demo_quotations_and_synonyms`.

---

## Task 2: the Postgres draft writer (`ErpWriter`)

**File:** new `src/orderdesk/db/demo_quotations.py`.

```python
DRAFT_PREFIX = "DRAFT"   # import it from catalogue/memory.py, don't redefine it

class PostgresDrafts:
    """The write side of the demo ERP, for ONE tenant. Implements ErpWriter."""
    def __init__(self, conn: psycopg.Connection, tenant_id: int) -> None: ...

    def create_draft_quotation(self, request: QuotationRequest) -> str:
        """Same contract as ErpWriter: idempotent by origin. Returns 'DRAFT-0042' (the row id, 4 digits min)."""

    def get_quotation(self, quotation_id: str) -> tuple[QuotationRequest, str] | None:
        """The stored request and its state, for this tenant only. For review.py `show` and the tests."""
```

1. **Guard:** the request's origin must be `orderdesk_origin(self.tenant_id, <some email id>)`, i.e. start with
   `f"{ORIGIN_PREFIX} {self.tenant_id}-"`. Otherwise raise `ValueError`. A request for another tenant must never be
   written by this adapter.
2. **One transaction** (`with conn.transaction():`) for the header and its lines:
   ```sql
   INSERT INTO demo_quotations (tenant_id, origin, customer_id, client_ref) VALUES (...)
   ON CONFLICT (tenant_id, origin) DO NOTHING RETURNING id
   ```
   - A row returned → insert the lines (position = index in `request.lines`), return the new id.
   - No row → `SELECT id … WHERE tenant_id = %s AND origin = %s`, return that id, **insert no lines**.
3. Two processes writing the same origin at once get the same id, and only one set of lines exists. The
   `UNIQUE` constraint does the work: no Python-side locking.
4. `get_quotation` parses `DRAFT-0042` back to `42`. A malformed id returns `None`. It filters by `tenant_id`.
5. `NUMERIC` comes back as `Decimal`: convert to `float` when you build the `QuotationLine`s.

**Tests** (integration, new `tests/integration/test_demo_quotations.py`; create the emails through `ingest_email`
or use any origin built with `orderdesk_origin(TEST_TENANT, n)`):
1. A write returns `DRAFT-…`, and `get_quotation` gives back the same request (lines in order, prices).
2. **Two writes with the same origin, from two adapters on two connections,** return the same id, and
   `demo_quotation_lines` holds the lines once.
3. A request whose origin is for `OTHER_TENANT` raises `ValueError`, and nothing is written.
4. `get_quotation` from an `OTHER_TENANT` adapter returns `None` for a `TEST_TENANT` quotation.
5. Two different origins get two different ids.

---

## Task 3: the Postgres synonyms (`AliasStore` + `AliasWriter`), learning tied to an email

### 3a. Change the `AliasWriter` port: the learn call names its source email

```python
def learn_alias(self, customer_id: int, text: str, code: str, email_id: int) -> AliasOutcome:
    """… existing contract …
    Idempotent per email: calling it again with the same email and words returns the outcome recorded the
    first time and changes nothing."""
```

- Update `catalogue/ports.py` (keep the full docstring, add the sentence above).
- Update `MemoryCatalogue.learn_alias` to take `email_id` and give the **same** per-email idempotency, with a
  small dict `(email_id, customer_id, normalised text) -> outcome`. Fakes and the memory adapter must keep the
  same contract as the Postgres one.
- Update `workflow/learn.py`: pass `state.email.email_id`.
- Update every caller and test (`tests/unit/test_memory_catalogue.py`, `tests/unit/test_learn.py`, …).

### 3b. `src/orderdesk/db/product_synonyms.py`

```python
class PostgresSynonyms:
    """Product synonyms for ONE tenant. Implements AliasStore and AliasWriter."""
    def __init__(self, conn: psycopg.Connection, tenant_id: int) -> None: ...
    def find_alias(self, customer_id: int, text: str) -> str | None: ...
    def learn_alias(self, customer_id: int, text: str, code: str, email_id: int) -> AliasOutcome: ...
```

- **Normalise** with `catalogue.text.normalize`, exactly like `MemoryCatalogue`. An empty normalised text:
  `find_alias` returns None, `learn_alias` raises `ValueError`.
- `find_alias`: `SELECT product_code … WHERE tenant_id AND customer_id AND text_norm`. Read only: it doesn't
  bump `times_used` (that happens on learn).
- `learn_alias`, all in **one transaction**:
  1. Look for an event `(tenant_id, email_id, customer_id, text_norm)`. Found → return its `outcome`. Nothing
     else changes.
  2. The email must belong to this tenant: if `SELECT 1 FROM emails WHERE id = %s AND tenant_id = %s` finds
     nothing, raise `LookupError`.
  3. Lock and read the current synonym: `SELECT product_code … FOR UPDATE`.
     - none → `INSERT` it, outcome `learned`;
     - same code → `UPDATE times_used = times_used + 1, last_used = now()`, outcome `unchanged`;
     - another code → `DELETE` it, outcome `forgotten`.
  4. Insert the event with the outcome. Return the outcome.
- Two processes learning for the same words at once: the first one creates the row; use
  `INSERT … ON CONFLICT DO NOTHING` and, if it inserted nothing, read again with `FOR UPDATE` and apply the
  "same / other code" rule. Keep it simple; one retry of the read is enough.

**Tests** (integration, new `tests/integration/test_product_synonyms.py`; the emails must exist: ingest fixtures):
1. learn → `learned`, and `find_alias` finds it, including with different case and accents
   (`"Colonne Thermostatique"` vs `"colonne thermostatique"`).
2. A second email, same words, same code → `unchanged`, `times_used == 2`.
3. A third email, same words, **another** code → `forgotten`, and `find_alias` returns None.
4. **Re-run, the key test:** after step 3, call `learn_alias` again with the **third email** and the same
   arguments → returns `forgotten` again, and the synonym is **still absent** (it is not learned again).
5. The same re-run idea after `learned`: the same email twice gives `times_used == 1`.
6. `OTHER_TENANT`'s adapter does not see `TEST_TENANT`'s synonyms, and refuses a `TEST_TENANT` email
   (`LookupError`).
7. Unit, in `tests/unit/test_memory_catalogue.py`: the memory adapter's re-run of the same email gives the
   recorded outcome.

---

## Task 4: wire the Postgres adapters into the worker and `review.py`

### 4a. `workflow/app.py`

```python
def build_app_graph(
    storage: Storage,
    catalogue: MemoryCatalogue,
    checkpointer: BaseCheckpointSaver | None,
    writer: ErpWriter | None = None,           # None -> the catalogue (Studio)
    synonyms: SynonymStore | None = None,      # None -> the catalogue (Studio)
) -> CompiledStateGraph:
```

- `SynonymStore` is a small Protocol in `catalogue/ports.py`, `class SynonymStore(AliasStore, AliasWriter,
  Protocol)`, so one object can be passed for both `aliases` and `alias_writer`. **The resolve ladder must read
  the same synonyms that the learn node writes.** Pass `synonyms` as both `aliases` and `alias_writer` to
  `build_graph`.
- Studio does not change (it passes neither).

### 4b. One adapter connection per process, opened at start

- Use the existing `connect()`; no new helper. The worker and `review.py` open **one extra connection** at start
  for the adapters (`adapter_conn`), separate from the queue connection and the checkpointer's, and close it in
  `finally`.
- `scripts/run_workers.py`:
  ```python
  drafts = PostgresDrafts(adapter_conn, settings.tenant_id)
  synonyms = PostgresSynonyms(adapter_conn, settings.tenant_id)
  graph = build_app_graph(storage, make_demo_catalogue(), checkpointer, drafts, synonyms)
  ```
  and pass `tenant_ids=[settings.tenant_id]` to `run_until_empty` **and** `run_forever`. `run_forever` gets the
  `tenant_ids: list[int] | None = None` parameter, passed on to `run_one`.
- `scripts/review.py`: the same adapters. `show` also prints, when the run is `approved`, the stored quotation
  (`get_quotation`): its id, lines and state. Today it only shows a waiting draft.

### 4c. Fix batch-3 open point 1: a crash between "graph paused" and `mark_waiting_review`

In `make_process_email`:
1. Generate `run_id` and **save it before** invoking: new repository function
   `email_workflows.set_trace_id(conn, tenant_id, email_id, trace_id)` (status stays `running`).
2. Before invoking, read `graph.get_state(config)`. If the thread **already has a pending interrupt** (the
   earlier run paused but the status was never saved), call `mark_waiting_review` with the **saved**
   `run.trace_id` and return. Do not invoke the graph again: no LLM call.
3. Otherwise invoke as today.

**Tests** (add to `tests/integration/test_worker_graph.py`):
- Simulate the crash: run the worker, then `UPDATE email_workflows SET status = 'running'` for that email, reset
  the job to pending, run again. The FakeLLMs are **not called again**; the status is `waiting_review` and the
  `trace_id` is the first run's.

### 4d. Fix batch-3 open point 2: a resume that failed after the review node

In `services/review.py`, `submit_review`, after a successful claim:
1. Read `snapshot = graph.get_state(config)`.
2. **Pending review interrupt** → resume with `Command(resume=decision)`, as today.
3. **No interrupt, but `snapshot.next` is not empty** (the decision was already applied, then `write_draft` or
   `learn` failed) → `graph.invoke(None, config)` to finish the remaining nodes. **The new decision is ignored**:
   the earlier one was already validated and stored in the state. Set `ReviewResult.finished_earlier_decision =
   True` (new field, default False) and return `approved` or `rejected` from the final state, as today.
   This is safe only because the write is now idempotent in Postgres (Task 2) and learn is idempotent per email
   (Task 3).
4. **No interrupt and nothing next** (the thread already ended) → put the status back to its real final value
   (`approved` with `erp_quotation_id` from the state, or `rejected`) and return that outcome.
- `pending_draft`: return None (instead of raising) when there is no review interrupt. `scripts/review.py show`
  then prints "a decision was already given; run approve or reject to finish it" when the status is
  `waiting_review` but there is no draft to show.
- `scripts/review.py approve/reject`: when `finished_earlier_decision` is True, print
  "finished the earlier decision; your new answer was not used".

**Tests** (add to `tests/integration/test_worker_graph.py`, graph made of fakes + the Postgres adapters):
1. **The worker and the reviewer share the writes:** pause with one graph, approve from a second graph built on
   **new** `PostgresDrafts`/`PostgresSynonyms` objects and a new connection. The quotation is readable with a
   **third** adapter object (`get_quotation`), and the synonym too (`find_alias`).
2. **The synonym is used next time:** a second email with the same wording from the same customer resolves at
   the alias step (`method == "alias"`) with no choose-LLM or agent call. Use a `named` line without
   `code_as_written` so a synonym is learned on the first email.
3. **Resume failed after review:** a writer whose first `create_draft_quotation` raises, then works (a small
   wrapper around `PostgresDrafts`). The first `submit_review` raises, the status goes back to
   `waiting_review`. The second `submit_review` (even with `reject`) gives `approved` with
   `finished_earlier_decision=True`, and exactly **one** quotation exists for that origin.

---

## Task 5: a manual end-to-end check (the lead will also run it)

No code beyond what's above. Run it and paste the output in the report. **Don't paste sender addresses.**

```powershell
venv\Scripts\python scripts\migrate.py
venv\Scripts\python scripts\ingest_folder.py tests\fixtures\emails
venv\Scripts\python scripts\run_workers.py --once
venv\Scripts\python scripts\review.py list
venv\Scripts\python scripts\review.py show <id>
venv\Scripts\python scripts\review.py approve <id> --reviewer copilot
venv\Scripts\python scripts\review.py show <id>                         # now prints the stored quotation
```

- This calls the real LLMs (free tiers). If every provider fails, say so in the report; that is not a code
  failure. Do not change prompts.
- If no fixture email reaches review (for example, the sender is not a demo customer), write that in the report
  instead of inventing data.

---

## Acceptance criteria (the lead checks each one)

- [ ] `venv\Scripts\python -m pytest tests/unit -q` passes: the 267 earlier tests plus the new ones.
- [ ] `venv\Scripts\python -m pytest tests/integration -q` passes **with the database up**: the 33 earlier tests
      plus the new ones. No skips.
- [ ] `scripts/migrate.py` applies 0006, and a second run changes nothing.
- [ ] `ruff check` is clean on the touched files, with no reformatting of untouched lines.
- [ ] The same origin written twice, from two processes, gives **one** quotation and one set of lines.
- [ ] Re-running learn for the same email changes nothing, including after `forgotten`.
- [ ] The worker and the reviewer share drafts and synonyms through Postgres; a learned synonym is used by the
      next email.
- [ ] Batch-3 open points 1 and 2 are fixed and tested.
- [ ] Every query filters by `tenant_id`; an adapter never writes or reads another tenant's rows.
- [ ] No SQL outside `db/` modules. No sender, subject, body or client wording in logs.
- [ ] Studio still builds (`from orderdesk.workflow.studio import make_graph`).

## `.ai/IMPLEMENTATION_REPORT.md` format

1. **Summary:** what was built, in 5 lines or fewer.
2. **Files:** each file created or changed, with one line on why.
3. **Decisions:** every place where you chose something this file didn't specify, and why.
4. **Deviations:** anything done differently from this file, and why. Write "none" if there are none.
5. **Tests:** the exact commands run, and the pasted summary lines of the output (pass/fail/**skip** counts).
6. **Open points:** anything unsure, unfinished or worth the lead's attention.

---

## Later batches (for context only, do not build)

- **Batch 5:** LangSmith feedback on the saved `trace_id`: "approved unchanged" or "corrected" per line, and the
  corrected lines become e2e eval cases.
- **Phase 2:** the full `DemoErpAdapter` (products, customers, past orders in Postgres), sandbox templates, and
  one graph per tenant.
