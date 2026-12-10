# OrderDesk frontend

React + TypeScript (Vite). The visitor's page: client mailbox, live workflow, company desk (review, reply, ERP view).

## Run it locally

Three terminals, from the repository root (Docker's `app-db` must be up):

```powershell
venv\Scripts\python scripts\run_api.py        # the API on http://127.0.0.1:8000
venv\Scripts\python scripts\run_workers.py    # runs the workflow for every sandbox
cd frontend; npm install; npm run dev         # the page on http://localhost:5173
```

Open http://localhost:5173 and click **Try the demo**. Copy `.env.example` to `.env` first if you have no `.env`.
Vite forwards `/api` to the API, so the page and the API share one origin: the sandbox cookie is first-party, as in
production behind CloudFront.

The captcha (Cloudflare Turnstile) is off while `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` are unset: no
Cloudflare script is loaded. To try it locally, set both to Cloudflare's test keys listed in `.env.example`.

## Checks

```powershell
npm run typecheck   # TypeScript, strict
npm test            # unit tests (Vitest)
npm run build       # production build in dist/
```

## Layout

- `src/api/`: the API's JSON types (mirrored from the Python models) and a small fetch client.
- `src/workflow/guide.ts`: the guide strip's step and "next" hint, from the emails' statuses (pure, unit-tested).
- `src/workflow/steps.ts`: turns workflow events into step names, states and log lines (pure, unit-tested).
- `src/hooks/`: the live event stream (SSE), the sandbox's data (refreshed on each event), the Turnstile widget.
- `src/workflow/layout.ts`: where each step sits in the graph drawing, and the edges (a fixed layout, plain SVG).
- `src/components/`: the landing page and the three desks. `WorkflowGraph.tsx` draws the live graph: lit edges, the
  envelope travelling the email's real path, the agent's tool calls; `Inspector.tsx` shows a step's events as JSON.

The envelope only flies for events that arrive live. Events replayed when the page loads (the first second after the
stream connects) place it directly, so a reload never replays old flights.

The page enforces nothing: approval limits and the four-eyes rule are checked by the server, and the buttons stay
clickable so a visitor can see a refusal.
