# SELFMAX

A private, personal platform for improving financial, physical, personal, and professional outcomes. Body, Skin, and Growth are modules in this app; Finance is the separate [Personal CFO](https://github.com/sam0786-xyz/personal-cfo).

The full plan, architecture, privacy rules, and roadmap are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Deployment steps are in [docs/DEPLOY.md](docs/DEPLOY.md); iPhone use (Home Screen app and Shortcut) is in [docs/SHORTCUTS.md](docs/SHORTCUTS.md).

## Layout

```text
app/
  main.py     # FastAPI app: request IDs, error format, routers, serves the dashboard
  today.py    # daily overview: asks each agent for recommendations, reports unavailable agents
  platform/   # shared schemas, config, access-token auth, Firestore client, call_model(), image cleaning, recommendations and decisions
  finance/    # Personal CFO summary client, income plan, card settings, parents' money, and investments (NSE and AMFI end-of-day prices)
  body/       # workouts (exercise list, sets of kg and reps, cardio, splits, progression) and meals (Gemini estimate from text or photo, you confirm, daily totals)
  skin/       # products (key ingredients found by Gemini with Google Search or read from a packaging photo), ingredient guide and explanations, routines, conflicts, daily log, streaks, check-ins, comparisons, Gemini summary
  growth/     # goals and milestones, weekly priorities, Gemini next-step suggestions on request
dashboard/    # Next.js static export, built into dashboard/out
tests/
docs/
```

Domain modules (`finance`, `body`, `skin`, `growth`) must not import each other, and `platform` must not import any of them; shared code goes in `platform`. Both rules are enforced by import-linter.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Node.js 22.

```bash
uv sync
uv run ruff check .
uv run lint-imports
uv run pytest

cd dashboard && npm ci && npm run build && cd ..
SELFMAX_ACCESS_TOKEN=dev-token uv run uvicorn app.main:app --reload
```

Back up a Firestore database to an encrypted file in `~/selfmax-backups` with `uv run python scripts/firestore_backup.py backup --project <project>` (see [Backups and recovery](docs/ARCHITECTURE.md#backups-and-recovery)). Delete a module's data, or everything, with `scripts/delete_data.py` (see [Deleting data](docs/ARCHITECTURE.md#deleting-data)).

Open http://localhost:8000 and sign in with the token. Finance shows as unavailable locally: the CFO client gets its ID token from the Cloud Run metadata server. Workouts need Firestore: locally, run `gcloud auth application-default login` and set `GOOGLE_CLOUD_PROJECT`, or they show as unavailable.

## Configuration

| Variable | Purpose |
|---|---|
| `SELFMAX_ACCESS_TOKEN` | Private access token for the dashboard and Shortcuts. Without it, every private endpoint returns `503`. |
| `CFO_BASE_URL` | Personal CFO base URL |
| `CFO_AUDIENCE` | ID-token audience; must equal the CFO's `SELFMAX_AUDIENCE` |
| `GEMINI_API_KEY` | Paid-tier Gemini key for meal estimates, used only through `call_model()`. Without it, estimates are unavailable and meals are entered by hand. |
| `GEMINI_MODEL` | Optional; defaults to `gemini-4-hydrogen` |
