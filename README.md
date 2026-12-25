# SELFMAX

A private, single-user platform for improving financial, physical, personal, and professional outcomes. It runs as one FastAPI service on Cloud Run that also serves a phone-first dashboard, installed on the iPhone Home Screen. Finance data comes from the separate [Personal CFO](https://github.com/sam0786-xyz/personal-cfo).

The full plan, architecture, privacy rules, and roadmap are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Deployment is in [docs/DEPLOY.md](docs/DEPLOY.md). iPhone use (Home Screen app and Siri Shortcut) is in [docs/SHORTCUTS.md](docs/SHORTCUTS.md).

## What it does

The dashboard has five tabs.

| Tab | What is in it |
|---|---|
| **Today** | Start or resume training, open a day in the weekly log, see nutrition and upcoming tasks, and review priorities in Growth. Open Weekly review to see recent changes. |
| **Body** | Choose workout days, goals, time, exercise preferences, rep ranges, equipment steps and rest intervals. Preview a full or short session. Log strength sets, effort, cardio and recovery. Pause and resume, swap remaining work, or finish a partial session. Review progress, summaries and measurements in Body. |
| **Meals** | Type, dictate, or photograph a meal and Gemini estimates its items, portions, and macros. Correct a portion and **Recheck** to re-estimate it. Gemini may ask up to 3 short questions when the answer would change the total noticeably. Confirm the estimate to save it. Edit or repeat meals and keep favourites on this device. Today's totals are shown against your targets: protein to reach, and calorie, carbs, and fat limits to stay under. Two-week charts track calories and protein. |
| **Skin** | Products, with key ingredients found by Gemini or read from a packaging photo. An ingredient guide, morning and evening routines, and conflict checks. A daily routine log, with streaks and missed or wrong days fixable for the last 7 days. Skin check-ins with concern trends and reactions, and a Gemini summary on request. |
| **Money** | The Personal CFO summary (balance, spending, days left in the month), credit cards and EMIs, money held for parents, and investments valued at NSE and AMFI end-of-day prices. |

On a previously signed-in device, the cached dashboard can reopen the current workout offline. Unsynced edits and favourite meals live in local browser storage. Settings → Sign out clears those local copies. Server-side drafts contain confirmed sets and cardio. Only finished sessions count toward training history.

The workout panel uses [Victor Freitas’s photograph on Unsplash](https://unsplash.com/photos/person-about-to-lift-the-barbel-WvDYdXDzkhs). The emphasis on the next session draws on [Lando Norris’s sports calendar](https://landonorris.com/). Barlow Condensed and Inter are bundled through Fontsource.

### Privacy in brief

- **Model calls:** every model call goes through `call_model()` in `app/platform/model.py`. It enforces per-task data classes, output-token caps, and daily and monthly cost limits.
- **Photos:**
  - Skin and body photos never leave the phone.
  - Meal and packaging photos have their metadata removed. They are sent once for recognition and never stored.
- **No model:** workout plans, load suggestions, and every recommendation are deterministic code.
- **Access:** one private access token protects every endpoint.

## Layout

```text
app/
  main.py     # FastAPI app: request IDs, error format, routers, serves the dashboard
  today.py    # daily overview: asks each agent for recommendations, reports unavailable agents
  platform/   # shared schemas, config, access-token auth, Firestore client, call_model(), image cleaning, recommendations and decisions
  finance/    # Personal CFO summary client, income plan, card settings, parents' money, and investments (NSE and AMFI end-of-day prices)
  body/       # workouts (exercise list, sets, cardio, splits, progression, daily plan, summaries, weekly sets), weekly check-ins, and meals (Gemini estimate and recheck, daily totals, targets)
  skin/       # products and ingredient lookup, ingredient guide, routines, conflicts, daily log, check-ins, comparisons, Gemini summary
  growth/     # goals and milestones, weekly priorities, Gemini next-step suggestions on request
dashboard/    # Next.js static export (built into dashboard/out), one component per card
scripts/      # encrypted Firestore backup and restore, and data deletion
tests/
docs/
```

Domain modules (`finance`, `body`, `skin`, `growth`) must not import each other, and `platform` must not import any of them. Shared code goes in `platform`. Both rules are enforced by import-linter.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Node.js 22.

```bash
uv sync
uv run ruff check .
uv run lint-imports
uv run pytest

cd dashboard && npm ci && npm run typecheck && npm run build && cd ..
SELFMAX_ACCESS_TOKEN=dev-token uv run uvicorn app.main:app --reload
```

Open <http://localhost:8000> and sign in with the token. Locally:

- **Finance** shows as unavailable, because the CFO client gets its ID token from the Cloud Run metadata server.
- **Stored data** (workouts, meals, skin, growth) needs Firestore. Run `gcloud auth application-default login` and set `GOOGLE_CLOUD_PROJECT`, or those cards show as unavailable.
- **Gemini features** need `OPENROUTER_API_KEY`. Without it, meals and products are entered by hand.

CI runs ruff, import-linter, and pytest, and builds the dashboard. Every change goes through a pull request.

## Data tools

- **Back up** a Firestore database to an encrypted file in `~/selfmax-backups`:
  `uv run python scripts/firestore_backup.py backup --project <project>`.
  See [Backups and recovery](docs/ARCHITECTURE.md#backups-and-recovery).
- **Delete** a module's data, or everything, with `scripts/delete_data.py`.
  See [Deleting data](docs/ARCHITECTURE.md#deleting-data).

## Configuration

| Variable | Purpose |
|---|---|
| `SELFMAX_ACCESS_TOKEN` | Private access token for the dashboard and Shortcuts. Without it, every private endpoint returns `503`. |
| `CFO_BASE_URL` | Personal CFO base URL |
| `CFO_AUDIENCE` | ID-token audience; must equal the CFO's `SELFMAX_AUDIENCE` |
| `OPENROUTER_API_KEY` | OpenRouter key, used only through `call_model()` to reach Gemini: meal estimates and rechecks, product lookups, skin summaries, routine checks, and growth suggestions. Without it, these are unavailable and entries are made by hand. |
| `OPENROUTER_MODEL` | Optional; defaults to `google/gemini-4-hydrogen`. Meal photos always use `google/gemini-4-neon` (set in `app/platform/model.py`). |
| `GOOGLE_CLOUD_PROJECT` | Firestore project, for local runs (Cloud Run sets it) |
