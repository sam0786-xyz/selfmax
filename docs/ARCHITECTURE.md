# SELFMAX

**A private, personal intelligence platform for improving financial, physical, personal, and professional outcomes.**

SELFMAX brings together four domain agents behind one unified dashboard and mobile-friendly capture experience. Finance is the existing, separately deployed Personal CFO; Body, Skin, and Growth are separate modules inside one SELFMAX application.

The goal is not to build another chatbot. The goal is to maintain reliable personal records, analyse them over time, surface useful recommendations, and let the user decide which actions to take.

> **Product principle:** SELFMAX should improve everyday decisions while demanding as little attention and maintenance as possible.

## Table of contents

- [Vision and goals](#vision-and-goals)
- [Product principles](#product-principles)
- [System overview](#system-overview)
- [Independent agents](#independent-agents)
- [Repository strategy](#repository-strategy)
- [Architecture](#architecture)
- [Data ownership](#data-ownership)
- [Privacy and security](#privacy-and-security)
- [AI and model strategy](#ai-and-model-strategy)
- [Recommendations and actions](#recommendations-and-actions)
- [User experience](#user-experience)
- [Technology direction](#technology-direction)
- [Hosting and cost](#hosting-and-cost)
- [Delivery roadmap](#delivery-roadmap)
- [Success criteria](#success-criteria)
- [Out of scope initially](#out-of-scope-initially)
- [Engineering principles](#engineering-principles)
- [Open decisions](#open-decisions)
- [Definition of done](#definition-of-done)

## Vision and goals

SELFMAX is a personal system that turns everyday information into useful, evidence-based insights and actions across four domains:

1. **Finance:** understand money, manage budgets, research investments, and improve financial decisions.
2. **Body:** track nutrition, workouts, recovery, and physical progress.
3. **Skin:** track skincare routines, products, observations, and changes over time.
4. **Growth:** manage learning, career development, projects, productivity, and personal goals.

The four agents are separate domain components: Finance is a separate service, and Body, Skin, and Growth are modules in one shared application. SELFMAX is the shared platform that provides identity, navigation, permissions, integrations, recommendations, and a unified experience.

### Primary objectives

- Make personal data capture quick and low-friction.
- Keep reliable, structured historical records.
- Generate recommendations grounded in actual records and trustworthy sources.
- Keep sensitive information private and under the user's control.
- Allow each agent to evolve independently behind clear module boundaries.
- Avoid unnecessary infrastructure and ongoing maintenance.
- Keep total running cost (hosting, storage, and model APIs) under ₹500/month.
- Make SELFMAX useful in everyday life, not merely technically impressive.

### Non-goals

SELFMAX is not intended to be:
- An autonomous system that makes consequential decisions without approval.
- A replacement for doctors, dermatologists, financial advisers, or other qualified professionals.
- A general chatbot with unrestricted access to all personal information.
- A platform that requires constant manual data entry.
- A distributed microservices system built for hypothetical scale.

## Product principles

### 1. Personal usefulness before technical sophistication

Every feature should solve a real recurring problem. Do not add an agent, model, integration, database, or service simply because it is available.

### 2. Data is the foundation; models are replaceable

Personal records, calculations, and domain rules must not depend on an LLM being correct. LLMs assist with interpretation and recommendations; validated application logic remains authoritative.

### 3. Independent agents, unified experience

Each domain agent owns its logic, API routes, tests, and domain data. Body, Skin, and Growth are modules in one SELFMAX application; Finance remains the separately deployed Personal CFO. The user interacts through one SELFMAX dashboard and a lightweight mobile capture experience.

### 4. Privacy by default

Sensitive information stays within its designated private store and the approved processors listed under [Privacy and security](#privacy-and-security), unless the user explicitly authorises a specific transfer. Photographs stay on the user's devices in the initial scope.

### 5. Human approval for consequential actions

Agents may propose actions. The platform validates permissions and obtains approval before executing consequential operations.

### 6. Low-friction daily use

Routine capture should take seconds. The system should process records asynchronously where appropriate and avoid notification fatigue.

### 7. Build incrementally

Start with a working vertical slice. Add complexity only when actual usage demonstrates the need.

### 8. Low running cost

Prefer managed services that scale to zero and stay within free tiers. The total budget is ₹500/month; anything that would exceed it needs a written justification first.

## System overview

```mermaid
flowchart TD
    USER["User"] --> IOS["iPhone: Shortcuts"]
    USER --> WEB["SELFMAX Web Dashboard"]
    IOS --> AUTH
    WEB --> AUTH
    subgraph APP["SELFMAX app: one Cloud Run service"]
        AUTH["Authentication"] --> POLICY["Privacy policy checks"]
        POLICY --> ROUTER["Agent router"]
        ROUTER --> BODY["Body module"]
        ROUTER --> SKIN["Skin module"]
        ROUTER --> GROW["Growth module"]
        ROUTER --> FIN["Finance adapter"]
        BODY --> REC["Recommendations"]
        SKIN --> REC
        GROW --> REC
        FIN --> REC
        BODY --> MODEL["call_model()"]
        SKIN --> MODEL
        GROW --> MODEL
    end
    FIN --> CFO["Existing Personal CFO: separate Cloud Run service"]
    CFO --> CFO_DB[("CFO Firestore")]
    BODY --> FS[("SELFMAX Firestore: collections per domain")]
    SKIN --> FS
    GROW --> FS
    MODEL --> GEMINI["Gemini through OpenRouter"]
    PHOTOS["Apple Photos: private album"] -.->|"date and notes only"| BODY
    PHOTOS -.->|"date and notes only"| SKIN
```

### Main components

| Component | Responsibility |
|---|---|
| SELFMAX Dashboard | Unified overview, agent pages, history, recommendations, and settings; static files served by the SELFMAX app |
| SELFMAX app | One FastAPI service on Cloud Run: authentication, routing, aggregation, permissions, and the Body, Skin, and Growth modules |
| Domain modules | Body, Skin, Growth: domain logic, records, analysis, and recommendations; each a separate Python package |
| Finance adapter | Authenticated integration with the separately deployed Personal CFO |
| `call_model()` | The single entry point for model calls: provider allowlist by data class, output validation, cost logging |
| Recommendation framework | Shared recommendation format, decisions, execution, and audit |
| Shared contracts | Versioned schemas (Pydantic models) for module interfaces and the CFO integration |

SELFMAX is a **modular monolith**: one application and one deployment, with Body, Skin, and Growth as separate packages. Their boundaries are enforced in code: separate packages, separate Firestore collections, and an automated import rule that stops one module from reaching into another's internals. The Personal CFO stays a separate service because it already exists and works. A module moves into its own service only if real use shows it needs a separate release cycle or runtime.

Body, Skin, and Growth are therefore **domain modules, not independently deployed agents**. Their code, routes, collections, and tests are separate, but they share one process. Import rules give code isolation, not runtime isolation: a crash or memory problem in the shared process affects all three.

## Independent agents

### 1. Finance Agent

**Repository:** existing `personal-cfo` project  
**Ownership:** existing Personal CFO remains the source of truth for financial records.

The Finance Agent should remain independently maintainable. SELFMAX must integrate with its API rather than absorb or rewrite its internal architecture.

#### Existing responsibilities

- Income and expense tracking.
- Transaction ingestion and classification.
- Wallet and balance state.
- Budget and spending summaries.
- Existing financial workflows.

#### Potential additions

- Savings and emergency-fund planning.
- Investment education and research.
- Company fundamentals and financial-statement analysis.
- Valuation comparisons and risk summaries.
- Investment watchlists and portfolio monitoring.

Investment research must distinguish verified financial data from model-generated interpretation. Recommendations must include sources and data timestamps. Do not implement automated buy/sell execution in the initial scope. Personalised investment advice and any future service offered to others require an appropriate regulatory review.

#### Kept in SELFMAX

SelfMax reads the authenticated CFO summary and keeps the following records separately.

- **Money overview** subtracts family entitlements, recorded unpaid bills and savings earmarked in the same wallet from the CFO balance. A missing statement amount is flagged. The net worth estimate uses tracked investments, outstanding reimbursements and card balances. Alert balances can lag payments.
- **Activity** combines personal bank spending with card purchases. Open Personal CFO to correct categories, match reimbursement credits or review individual transactions. The monthly income plan is separate from actual income.
- **Family money** tracks shared, Father and Mother entitlements against pooled cash. Earlier entries remain shared. A cash count establishes a baseline. New entries after the count adjust it automatically. Returning held money reduces both cash and the entitlement. Direct repayment from personal funds reduces only the entitlement.
- **Bills** stores each card statement's amount and any payment the user typed. What a statement still owes is worked out in one place (`app/finance/card.py`, `bills`), in whole paise, and Money, Bills, Today's reminders and the command bar all show that result: *Payment due*, *Partially paid*, *Payment detected, verify balance* or *Fully paid*. Saved balances remain editable after the due date. Monthly bank bills and savings goals share the plan document.
- **Card payments** the banks emailed come from the CFO with an ID each. A payment counts by itself only when it falls between one statement and the next, no earlier saved bill is open, and the user had not already typed a payment for that bill. Otherwise the user is asked what it was for, and it is not counted until answered. The answer is kept on the card by payment ID, so one payment never settles two statements and a settled bill stays settled after the CFO drops the payment. While the CFO is unreachable, open bills say that newer payments are unavailable. Every card write carries the revision it was based on; an outdated one is refused (`409`).
- **Portfolio** holds NSE stocks, ETFs, AMFI mutual funds and estimated fixed deposits. Buy and sell entries use weighted average cost for performance tracking. An updated holdings snapshot records new totals without inferring execution prices. Only an explicit sale or redemption can close a holding. Undo restores the preceding position. The public price downloads contain the whole market and disclose no holdings.
- **Screenshot imports** run Tesseract with English language data in the SelfMax container. Install the same command for local development. The preview processes images in memory without an external model or persistent upload. Use labelled quantities, average prices or invested amounts. Confirm each change after matching the instrument. The optional equity CSV reader expects Trade Date, Stock Code, Action (Buy, Sell, B or S), Quantity and Price columns; any other action on a trade row stops the import and names the row. Imports never place orders or write bank transactions.

#### Integration rule

- Preserve the existing CFO database and business logic.
- Use a dedicated, authenticated service-to-service API.
- Expose only the finance summaries and capabilities required by SELFMAX.
- Do not give other agents direct access to CFO Firestore.
- Do not migrate CFO data without a separately reviewed migration plan.

#### Integration contract (v1)

SELFMAX reads one endpoint from the CFO:

```http
GET /v1/selfmax/finance-summary
Authorization: Bearer <Google-signed ID token>
```

| Field | Meaning |
|---|---|
| `schema_version` | Contract version, currently `1` |
| `current_balance` | Runway balance in ₹ |
| `days_left` | Days left to the runway target |
| `month` | Current month in IST, `YYYY-MM` |
| `spending_by_category` | This month's bank-synced debits (ground truth, not voice intents), ₹ per category |
| `spending_complete` | `false` if the CFO's recent-transactions window no longer covers the whole month; show totals as partial |
| `personal_spending_by_category` | Optional personal share of bank spending, excluding transfers, investments, lending and card settlements |
| `income_received` | Monthly credits classified as income |
| `reimbursements_due` | Aggregate outstanding amount for family expenses paid on behalf of others |
| `pending_review_count` | Bank debits and credits awaiting classification in the CFO |
| `data_updated_at` | When the CFO's data last changed, or `null` |
| `card` | Optional (added within v1): `available_limit`, `available_limit_at`, `spent_this_month`, `tracking_since` from the IDFC card's purchase alerts, or `null` before any alert is read. Kept for older SELFMAX versions |
| `cards` | Optional (added within v1): every card with an alert read, each with `key` (`idfc` or `icici`), the fields of `card`, and `total_limit`, `last_payment_on`, `last_payment_amount` where the bank sends them |
| `card_payments` | Optional (added within v1): the bill payments kept for each card key, each with `id`, `paid_on` and `amount_paise`. Also sent for a card whose limit is not known yet, which `cards` leaves out |
| `balance_history` | Optional (added within v1): end-of-day runway balances for the last 30 days, oldest first, as `date` and `balance`; days before the CFO's oldest kept entry are left out. Today's is the current balance |

Individual transactions, payees, UPI IDs and debt records stay in Personal CFO.

**Compatibility:** adding an optional field is allowed within v1. SELFMAX ignores fields it does not know, so the CFO can be deployed first, and logs their names (never their values) so a field that should not be sent is noticed. Removing or changing a field needs a new `schema_version`.

**Authentication:** the SELFMAX Cloud Run service account requests a Google-signed ID token for the CFO's `SELFMAX_AUDIENCE`. The CFO verifies the signature, the audience, and that the token's verified email is `SELFMAX_SERVICE_ACCOUNT`. There is no shared secret to store or rotate. The CFO refuses all requests (`503`) until both values are configured, and it rejects its own dashboard token on this endpoint.

**Failure handling:** the Finance adapter waits up to 15 seconds, enough for a CFO that has scaled to zero to start, and requests made at the same time share one call. The dashboard says it is waking the CFO after about 3 seconds. The adapter treats any error or non-`200` response as "Finance unavailable" for the dashboard, without affecting other modules.

#### Existing cloud processing

The CFO sends Class C financial data to Gemini through OpenRouter (`google/gemini-4-hydrogen` by default, with low thinking) in three places (audited 2026-12-02; moved to OpenRouter with the owner's approval on 2026-12-25):

| Call | What Gemini receives |
|---|---|
| Bank email extraction (`parse_bank_email`) | The full bank alert email body, after the OTP firewall redacts OTP-like codes and standalone 6-digit numbers |
| Fallback classification (`classify_structured_transaction`) | Structured fields only: direction, channel, amount, merchant, raw and normalised payee, UPI VPA and handle |
| Spending check (`/cfo-check`) | The user's spoken request, current balance, names and amounts of people who owe money, and points/credit balances |

Removing OTPs does not anonymise this data: merchant, amount, date, UPI IDs, and payment patterns remain sensitive and identifying, and the spending check includes other people's names. This is a documented exception to the Class C policy (see [Approved processors](#approved-processors)), allowed only on zero-retention endpoints and only for these inputs. Sending any new field requires updating this table first.

### 2. Body Agent

**Location:** `body` module in the `selfmax` repository

A personal training and nutrition tracking system.

#### Capabilities

- Meal logging, including photograph-assisted capture (the photo is sent for recognition and not stored).
- Food items, portions, calories, and macronutrients.
- Workout history, and a daily plan from fixed rules (`app/body/plan.py`, `GET /v1/body/plan`; no model). The routine is Back + Biceps, Chest + Triceps, Shoulders + Legs, each twice a week from Monday, with Sunday as rest. The three splits are a rotation: after a missed day the plan suggests the split after the last one logged, and says so. Each muscle has slots for an aesthetic physique (chest: upper chest, a flat press, a fly; back: a vertical pull for width, a row for thickness, a one-arm row or lat isolation; shoulders: a press, side delts, rear delts; legs: a squat pattern, hamstrings, quad isolation, calves; biceps: a heavy curl, a stretched or hammer curl; triceps: a pushdown, an overhead extension). The plan carries on the last session's exercises for the split and fills any open slot with the option done most recently, so lifts stay the same from week to week and can progress. Every exercise gets set-by-set targets: lighter build-up sets (about 80% and 90% of the top weight, 12 and 10 reps, 2–3 reps short of failure) into one top set at next session's load (8–12 reps, 0–1 short). When last session's top set fell under 8 reps or lost 3 reps across sets, the last set becomes a back-off set at about 85% for 10–15 reps instead, so the sets go lighter, top, lighter. Studies find pyramid, straight, and top-set-with-back-off schemes build about the same muscle when effort and total work match, so the build-up is for getting the top set in fresh and safely. It flags an exercise stuck at one weight for 3 sessions with a swap from the same slot, and notes a part trained in the last 2 days. Choosing any group in the workout form fills it in with that group's plan (`?parts=`); "Start this workout" does the same for the day's plan.
- Exercises, sets, repetitions, loads, and progression. Workouts are entered by picking an exercise from a built-in list of common gym exercises and cardio machines (`app/body/exercises.py`; any other name can be typed) and filling in kg and reps for each set, or minutes and optional distance for cardio. A treadmill session is logged as segments of minutes at a speed and incline (for example 5 min at 5 km/h flat, 20 min at 5 km/h on 12%, 5 min at 6.5 km/h on 2%), from which the total minutes and distance are worked out; picking Treadmill starts from the last treadmill session's segments. After choosing a split, only that split's body parts' exercises are listed (plus names typed earlier for those parts); "Other" combines any parts. The older one-line text log is still accepted.
- Workouts save themselves. The form keeps the open workout in the browser's local storage (cleared when it is finished or discarded), so a tab switch, a reload, or no signal loses nothing, and sends the finished sets to `PUT /v1/body/workouts/{id}` 1.5 seconds after the last change and when the app is left. The browser chooses the id, so saving again updates one record. A set counts as finished once it has kg and reps; planned sets without reps are left out. Minutes filled in from the last cardio session wait for a change or a tap on Confirm. The record is a draft, left out of history, progress and plans, until Finish. Each save carries a revision, so an older save cannot replace a newer one (409). A failed save retries every 15 seconds. Save sends everything at once and keeps the form open. Finish closes it; a workout left for 6 hours is finished by itself the next time the app opens, timed to the last entry. A draft lost from the phone can be recovered from the Body tab.
- While a workout is open it is the only thing on the Body tab, with one exercise unfolded at a time (`dashboard/app/workout-form.tsx`). Each planned set shows its target reps, and ticking it logs the set as planned: for a range, last time's reps at the same weight, otherwise the low end. A tick never changes reps already entered; clearing the reps undoes a set. Finishing a set today starts a rest countdown (2:30 after big lifts, 1:30 for arms, core and single-joint moves; `rest_seconds` in the exercise list) and keeps the screen on; there is no sound or notification. Exercises are found by search, recent ones first. A past workout can be edited from History; the changes are kept on the phone and saved on Finish editing, and "Undo changes" drops them.
- Training preferences (`body_settings/training`, `PUT /v1/body/training/profile`): workout days, minutes, goal, experience, and per exercise the weight step, rep range, rest, setup note, and whether to prefer or exclude it. The plan, targets and rest timer follow them. `GET /v1/body/training` returns the plan, history, drafts, progress and weekly sets together.
- After Finish, `GET /v1/body/workouts/{id}/summary` (`app/body/insights.py`; no model) gives the weight lifted against the last workout of the same split, new bests, and what to aim for next. Weight lifted leaves out assisted machines. A best is more weight (or less assistance) than ever, or more reps at the best weight; a first session is not one.
- Weekly sets: `GET /v1/body/workouts/weekly-sets` counts direct sets per muscle over the last 7 days, with legs split into quads, hamstrings and calves, against 10–20 a week (a [2017 meta-analysis](https://link.springer.com/10.1007/s40279-017-0762-7) found more growth with more weekly sets, and a [2022 review](https://pubmed.ncbi.nlm.nih.gov/35291645/) suggests 12–20 for trained young men).
- Next-session loads by double progression (`suggest_load` in `app/body/workouts.py`): when every set at the top weight reached 12 reps, add 2.5 kg; when the reps fell away under 6 within the session, drop about 10%; otherwise keep the weight. Steady low reps such as 5x5 keep their weight. Bodyweight exercises get no load suggestion. On an assisted machine (any name containing "assisted", such as the assisted pull-up and dip machines) the weight is assistance, so the hardest set is the one with the least, progress means 5 kg less assistance, and charts, stall checks, and suggestions all read it that way. The workout form shows the plan's note or this suggestion under each exercise, with a one-tap "Use".
- Body → Recovery accepts dated readings and Noise REP screenshots. The preview uses server-side Tesseract in memory and pairs each label with the number beside, above or below it by position (`app/body/screenshot.py`). A figure that was hard to read or fits two labels is left blank and listed as unclear. Confirmed fields replace matching counters for the date in `body_recovery`, with a revision check. Images and OCR text are discarded. Today, Meals and Weekly review use total burn or the sum of resting and active energy. Weekly net energy includes only days the user confirms, and a change to logged calories invalidates that confirmation. Score thresholds are display heuristics. They never change scheduled workouts or loads.
- Weight and body measurements, in a weekly check-in (`body_checkins`: date, bodyweight, waist, whether the photos were taken, and a note).
- Dated physique progress photographs, kept in a private Apple Photos album; SELFMAX stores only the weekly check-in, never the photos. A Today reminder (`body.weekly_checkin`, keyed by ISO week so a dismissal lasts the week) asks for a check-in a week after the last one, or once training has been logged if there is none yet.
- Apple Health and Apple Watch integration, subject to user-granted permissions.

#### Recommendation capabilities

- Suggest training plans based on actual history and available days.
- Suggest progressive-overload adjustments using recorded performance.
- Identify nutrition trends and possible gaps.
- Summarise recovery and consistency.
- Explain the evidence behind each proposed adjustment.

A photograph cannot reliably establish exact food weight, ingredients, or cooking oil. Uncertain portions must be confirmed or recorded as estimates. Nutrition calculations should use structured food data and deterministic code where possible.

The agent must not diagnose medical conditions or independently determine medical fitness for exercise. Health-related warnings should be conservative and should direct the user to qualified care where appropriate.

### 3. Skin Agent

**Location:** `skin` module in the `selfmax` repository

A private skincare history and routine assistant.

#### Capabilities

- Dated skin observations; photographs stay in a private Apple Photos album and SELFMAX stores only the date and notes.
- Morning and evening routine tracking.
- Product and ingredient catalogue.
- Product usage history.
- Reaction and irritation tracking.
- Progress comparisons over time, based on recorded observations (automatic image comparison is deferred).
- Routine consistency and product reminders.

#### Recommendation capabilities

- Suggest routine adjustments based on recorded observations.
- Identify possible product conflicts for review.
- Highlight repeated irritation patterns.
- Explain ingredient information and evidence limitations.

Image analysis must be treated as an observation, not a medical diagnosis. Persistent, severe, or concerning symptoms should be referred to a dermatologist. Skin photographs are sensitive personal data: in the initial scope they are not uploaded to SELFMAX or sent to any model.

### 4. Growth Agent

**Location:** `growth` module in the `selfmax` repository

A focused personal development and career execution system.

#### Capabilities

- Learning sessions and skill tracking.
- Career goals and job preparation.
- Project planning and milestones.
- Work logs and productivity summaries.
- Professional networking and events.
- Personal goals and weekly reviews.
- Earnings and side-project tracking where useful.

#### Recommendation capabilities

- Identify the next useful task for an active goal.
- Suggest realistic weekly priorities.
- Highlight stalled projects and incomplete milestones.
- Recommend learning topics based on career objectives.
- Track whether planned work was completed.

Growth must not become an unrestricted catch-all chatbot. Its recommendations should connect to explicit goals, projects, or measurable outcomes.

## Repository strategy

There are two repositories:

| Repository | Responsibility |
|---|---|
| `personal-cfo` | Existing independent Finance Agent (unchanged) |
| `selfmax` | SELFMAX app: dashboard, platform layer, and the Body, Skin, and Growth modules |

Suggested layout:

```text
selfmax/
  app/
    platform/    # auth, routing, policy checks, recommendations, call_model(), shared schemas
    finance/     # adapter for the Personal CFO API
    body/
    skin/
    growth/
  dashboard/     # static frontend served by the app
  tests/
```

Shared schemas live in one place and are versioned. Do not copy slightly different versions of the same schema into each module or into the CFO.

### Module independence requirements

Each domain module should have:

- Its own architecture notes.
- Its own domain logic and API routes under its own prefix.
- Its own tests and evaluation cases.
- Its own Firestore collections, which no other module reads or writes.
- A documented public interface; other modules call only that interface, never its internals.

Enforce these boundaries automatically (for example, with import-linter in CI) rather than by convention. Firestore security rules do not apply to the backend's own service account, so collection boundaries are enforced only by code; add tests that check no module reads or writes another module's collections. A module moves into its own service only if real use demonstrates the need.

## Architecture

### Platform responsibilities

The platform should provide:

1. User-facing API gateway / Backend for Frontend (BFF).
2. Authentication integration and user identity.
3. Agent routing.
4. Privacy and data-access policy enforcement.
5. Recommendation aggregation.
6. Action approval and execution coordination.
7. `call_model()`: the single entry point for model calls.
8. Cross-agent summaries with explicit permissions.
9. Platform-level audit and operational metadata.

The platform should not become the owner of all domain records. Each agent owns its own domain data.

### Today assistant

The home command bar (`dashboard/app/commands.ts`) matches supported requests in the browser. Navigation opens a dashboard route. Summaries read authenticated domain APIs and report unavailable sections independently. Writes use those same domain APIs after a preview and explicit confirmation. The browser may process microphone audio remotely, so dictation asks first and leaves an editable transcript. Only an explicitly requested meal estimate passes its description to the existing model workflow. Neither raw commands nor band images are submitted to a language model.

### Agent communication

Modules inside the SELFMAX app call each other only through their public Python interfaces. The Personal CFO is called over authenticated HTTP. Introduce asynchronous events or a queue only when background workloads, retries, or reliable delivery justify them.

Agents must not read each other's collections or databases directly.

### Suggested common agent interface

These are proposed conventions for each module's routes (prefixed by the module, for example `/v1/body/summary`) and for the CFO adapter. They are not a requirement that every agent implement every endpoint immediately:

```http
GET  /v1/agent/manifest
GET  /v1/agent/health
GET  /v1/agent/summary
POST /v1/agent/chat
GET  /v1/recommendations
POST /v1/recommendations/{recommendation_id}/decision
```

Domain-specific APIs remain independent:

```text
Finance:
  /v1/finance/transactions
  /v1/finance/budgets
  /v1/finance/investment-research

Body:
  /v1/body/meals
  /v1/body/workouts
  /v1/body/progress

Skin:
  /v1/skin/observations
  /v1/skin/routines
  /v1/skin/products

Growth:
  /v1/growth/goals
  /v1/growth/projects
  /v1/growth/learning-sessions
```

Use OpenAPI to document HTTP interfaces. Validate requests and responses with explicit schemas. Version breaking API changes and maintain compatibility tests.

### Failure isolation

The dashboard must remain usable if one agent is unavailable. Show the unavailable agent's status and preserve the other agents' results. Do not make the whole platform depend on every agent responding successfully.

Inside the SELFMAX app, catch errors per module so a failing module returns an error for its own section only. This does not protect against a crash of the whole process.

## Data ownership

Use domain ownership rather than one giant shared database.

| Domain | Source of truth |
|---|---|
| Finance | Existing CFO Firestore and its existing application, for transactions, balance, and budgets. SELFMAX's `finance` collections hold only what the CFO does not: the income plan (`finance_income`), credit card settings (`finance_card`), money held for parents (`finance_parents`, and the amount on hand in `finance_parents_on_hand`), investment holdings (`finance_holdings`), and the last official price of each held instrument (`finance_prices`) |
| Body | `body` collections in the SELFMAX Firestore database |
| Skin | `skin` collections in the SELFMAX Firestore database: products (`skin_products`), the morning and evening routines (`skin_routines`), one log per routine per day (`skin_logs`), one check-in per day (`skin_observations`), and Gemini ingredient explanations (`skin_ingredients`) |
| Growth | `growth` collections in the SELFMAX Firestore database: goals with their milestones (`growth_goals`) and weekly priorities (`growth_weeks`) |
| Platform | `platform` collections: recommendations and their decisions (`platform_recommendations`), the decision audit trail (`platform_audit`), and model usage (`platform_model_usage`) |
| Photographs | Private Apple Photos album on the user's devices; not uploaded in the initial scope |

New domains use **Firestore**, the same technology as the CFO, in a separate Google Cloud project from the CFO's. That leaves one database technology to learn, secure, and back up, and it stays within the free tier at personal scale. Historical analytics at this scale can be done in application code; revisit the database choice only if queries become a real limitation.

Every record stores its domain, owner, schema version, and provenance (user-entered, device-sourced, model-estimated, or externally sourced), so document shapes can be migrated safely.

Images and other binary files are not stored in the initial scope. If storing them becomes necessary, use private Cloud Storage with short-lived signed URLs, keep only references and metadata in Firestore, and never store binaries in Firestore documents.

The platform may maintain limited read models or cached summaries for the dashboard, but these must not silently become competing sources of truth.

### Cross-agent context

Agents may request narrowly scoped summaries from other agents when there is a clear user benefit and permission exists.

For example:

```json
{
  "capability": "growth.weekly_summary",
  "period": "last_7_days",
  "fields": ["learning_hours", "completed_milestones"]
}
```

Do not expose an entire domain database when a small summary is sufficient. Cross-agent access must be explicit, authorised, and auditable.

## Privacy and security

Privacy is a core architectural requirement, not a later feature.

### Data classification

| Class | Examples | Default handling |
|---|---|---|
| A: Low sensitivity | Public technical topics, generic learning questions | Approved cloud processing may be allowed |
| B: Personal | Work schedule, habits, meal logs, meal photographs, weight trends | Private storage; send only the fields a task needs to an approved model |
| C: Highly sensitive | Financial transactions, health records, skin/body photographs, identifying documents | Stored only in the domain's private collections; sent only to processors the table below allows; photographs not uploaded in the initial scope |

Classification must be enforced by application policy, not left to an LLM to decide.

Skin check-ins the user records (an overall rating, cosmetic concerns such as acne or dryness with a level, a short note, and reactions with suspected products) are treated as Class B, like meal logs: they are self-reported notes, not medical records. Skin photographs remain Class C and are never stored or sent to a model.

### Approved processors

| Processor | Allowed data | Conditions |
|---|---|---|
| Google Cloud (Cloud Run, Firestore, Cloud Scheduler) | A, B, C | Hosting and storage for SELFMAX and the CFO, in separate projects |
| Gemini through OpenRouter (Google Vertex AI; Exa for product lookups) | A; B (meal descriptions for nutrition estimates, corrected meal drafts and the user's answers to the model's questions for re-estimates, a goal's title, kind and milestone titles for next-step suggestions, recent skin check-ins with routine product names and key ingredients for skin summaries, routine product names, key ingredients and weekdays for routine checks, and a skincare product's name and brand, or a photo of its packaging, for filling in its key ingredients, see [SELFMAX model calls](#selfmax-model-calls); meal photographs only with location and other metadata stripped, for one-time recognition, not stored); C only for the CFO inputs listed under [Existing cloud processing](#existing-cloud-processing) | Zero-retention endpoints only, data collection denied, no fallback provider; each task sends only the fields it needs |

Storage and model processing are separate decisions: Google Cloud storing a record does not permit sending it to Gemini. Body and skin photographs are not sent to any model in the initial scope; a product packaging photo is not a skin photograph, and the dashboard says never to photograph skin for it. A photo that is analysed but not stored has still left the device, so the provider's retention terms apply to it.

Adding a processor or widening what it may receive requires updating this table first.

### Privacy requirements

- Never embed provider API keys in Shortcuts, browser code, or mobile applications.
- Keep secrets in server-side secret management or protected environment configuration.
- Use authenticated user requests and scoped service-to-service credentials.
- Enforce authorisation at every endpoint and for every object.
- Deny all direct client access in Firestore security rules; only the app's service account may read or write. SELFMAX's rules are in `firestore.rules` and published to the `(default)` database.
- Use TLS for network traffic.
- Rely on Google-managed encryption at rest, and encrypt any exports or local backups.
- Consider application-level encryption for particularly sensitive fields.
- Keep raw request bodies, prompts, image bytes, model responses, tokens, and financial data out of logs, error traces, and monitoring tools. Log request IDs and error metadata instead.
- If images are ever stored, use private storage and short-lived signed URLs.
- Strip unnecessary EXIF metadata, especially location metadata, from uploaded photographs.
- Maintain data export and deletion workflows.
- Back up Firestore data regularly to a location outside the primary project and test restoration (see [Backups and recovery](#backups-and-recovery)).
- Maintain an audit trail for access to sensitive records and execution of actions.
- Treat uploaded documents, images, and model outputs as untrusted input.
- Restrict agent tools to narrowly scoped operations.
- Never send data to a model that is not approved for its class; there is no automatic fallback to another provider.

### Cloud model policy

A provider's no-training policy does not automatically mean zero retention or zero risk. Before enabling a provider, document:

- Whether inputs and outputs are used for training.
- Abuse-monitoring and application-state retention.
- Available zero-retention or reduced-retention controls.
- Regional processing and contractual terms.
- Which models and API features are eligible for those controls.

Do not send personal or sensitive information to any free-tier inference service: free tiers may use inputs to improve the provider's products.

### Backups and recovery

Both databases (SELFMAX and the CFO) are backed up in two ways:

- **Managed daily backups**, kept 7 days, in each project. They protect against a bad migration or an accidental delete; a backup restores into a new database (`gcloud firestore databases restore`). Both `(default)` databases also have delete protection on.
- **Encrypted local backups** with `scripts/firestore_backup.py`, which protect against losing a Google Cloud project or account. The file holds every document as JSON, encrypted with a random key kept in the macOS Keychain (`selfmax-backup`), and is written to `~/selfmax-backups`, outside the iCloud-synced Desktop and Documents folders. Keep a copy of the key in a password manager. Take one at least monthly and before any migration:

```bash
uv run python scripts/firestore_backup.py backup --project selfmax-2027
uv run python scripts/firestore_backup.py backup --project <CFO project>
```

A restore writes into an empty database and then reads everything back and compares it with the backup. Restoration was tested on 2026-12-02 for both databases, each into a temporary database that was then deleted. The decrypted backup is also the data export.

### Deleting data

Single records (a meal, workout, product, check-in, goal, holding, and so on) are deleted in the dashboard. To delete a whole module's data, or everything:

```bash
uv run python scripts/delete_data.py --project selfmax-2027 --domain skin          # lists what would go
uv run python scripts/delete_data.py --project selfmax-2027 --domain skin --yes    # backs up, deletes, checks
uv run python scripts/delete_data.py --project selfmax-2027 --all --yes
```

A domain is `finance`, `body`, `skin`, or `growth`: its collections, plus its recommendations and their audit entries in the shared `platform_` collections. Model usage counts hold no personal data and are kept unless `--all` is used. SELFMAX's `finance` domain holds only the income plan, card settings, and holdings; the CFO's own data is deleted with `--all` on the CFO's project, and the bank emails stay in Gmail. Tested on 2026-12-02 on a restored copy of the SELFMAX database.

Deleting from Firestore does not remove every copy at once:

| Copy | Kept for | To remove sooner |
|---|---|---|
| The backup the script takes first, and older local backups | Until deleted | Delete the files in `~/selfmax-backups` |
| Managed daily backups | 7 days | `gcloud firestore backups list --location us-central1 --project <project>`, then `gcloud firestore backups delete --backup <id> --location us-central1 --project <project>` (this removes every module's data in that backup) |
| Cloud Logging | 30 days | Logs hold request URLs (with IDs, dates, and the text typed into the stock and fund search), status codes, and token counts, not record contents. Delete them sooner with `gcloud logging logs delete run.googleapis.com%2Frequests --project <project>` (and `run.googleapis.com%2Fstderr`), which removes all of that log |
| OpenRouter, and Google Vertex AI behind it | Every request requires a zero-retention endpoint and denies data collection. OpenRouter keeps request metadata (time, model, tokens, cost), and prompt logging must stay off in its account settings. Product lookups also send the search to Exa | Cannot be recalled once sent; not used for training ([OpenRouter zero data retention](https://openrouter.ai/docs/guides/features/zdr)) |

### Private cloud does not mean risk-free

The data lives on Google Cloud. It can still be exposed through a leaked access token, a stolen phone or laptop with an active session, misconfigured security rules, weak Google account security, or malicious dependencies. Protect the Google account with strong two-factor authentication, keep Shortcut tokens rotatable, review security rules, and keep tested backups.

## AI and model strategy

SELFMAX must be model-provider independent.

Agents should request capabilities, not hard-code themselves to one provider or model family.

The code stays provider-independent, but the initial deployment uses one provider:

- **Default:** `google/gemini-4-hydrogen` through OpenRouter (from 2026-12-25; the Gemini API before that), the same model the CFO uses. `OPENROUTER_MODEL` overrides it per service. No request falls back to another provider.
- **Meal photos:** the same model. `gemini-4-neon` read them from 2026-12-10 to 2026-12-25, judging portions a little more finely for about 2.4 times the cost, but OpenRouter refuses it and `google/gemini-helium` ("Model is banned", 2026-12-25).
- **Later, only if justified:** Apple on-device Foundation Models, local open-weight models, or other hosted providers.

Model availability, names, pricing, and provider retention policies change. Verify current documentation before selecting or changing a model.

### `call_model()` responsibilities

In the initial scope the model gateway is a single function, not a separate service. It should:

- Take a task name and the data class of its input.
- Refuse the call if the provider is not approved for that data class.
- Validate structured output against a schema.
- Apply timeouts, a small retry limit, and a maximum output-token limit on every call.
- Enforce daily and monthly limits on calls and estimated cost, and refuse further calls once a limit is reached.
- Log token usage and estimated cost, never prompts or outputs.
- Record the model name and version with any stored result.

Turn it into a separate component only if several providers or services actually need it.

#### SELFMAX model calls

Every task is registered in `app/platform/model.py` with its data class and output-token cap. Low thinking is used throughout. Cost is what OpenRouter reports for the call; before a call the worst case is counted at $3 per million input and $15 per million output tokens, which is also the most a request may be routed at.

| Task | Data class | What Gemini receives | Output tokens (incl. thinking) |
|---|---|---|---|
| `body.meal_estimate` | B | The meal description the user typed or dictated, nothing else | 2,048 |
| `body.meal_recheck` | B | Only when the user taps Recheck on a draft they corrected: the meal's name, each item's name, portion and current values (marked if the user changed it), and the user's answers to the model's questions. Never the photo | 2,048 |
| `growth.next_steps` | B | One goal's title and kind, and the titles of its done and open milestones, only when the user taps "Suggest next steps". Due dates, other goals, and weekly plans are not sent | 1,024 |
| `skin.summary` | B | Only when the user taps "Summarise": the last 28 skin check-ins (date, overall rating, concern levels, note, whether it was a reaction and the suspected product names), the current routines' product names, key ingredients and weekdays, and the computed comparisons. No photos (only whether some were taken is stored, and it is not sent), brands, or record IDs | 1,024 |
| `skin.routine_check` | B | Only when the user taps "Check with Gemini": the current routines' product names, key ingredients and weekdays, and the conflicts the fixed rules already found. No brands, record IDs, check-ins, or photos. Findings naming a product not in the routines are dropped | 1,024 |
| `skin.ingredient_explain` | A | Only when the user taps "Explain" for a key ingredient the built-in guide does not cover: that one ingredient's name without its strength, which says nothing about the user. The explanation is saved in `skin_ingredients`, so each ingredient is sent once | 1,024 |
| `body.meal_photo_estimate` | B | One meal photo, re-encoded by the server as a JPEG of at most 1,024 px with no metadata (no EXIF, GPS location, XMP, or colour profile), plus the user's optional note. The photo is not stored or logged. | 2,048 |
| `skin.product_lookup` | A | Only when the user taps "Find ingredients": the product name and optional brand they typed. The only task allowed web search; it returns plain-text notes and the sites it used | 2,048 |
| `skin.product_notes` | A | The notes `skin.product_lookup` just returned, with the name and brand, to turn them into a draft of name, brand, and key ingredients. A separate call because the model skips searching when asked for structured output | 1,024 |
| `skin.product_photo` | B | Only when the user picks "From a photo": one photo of a product's packaging, re-encoded like meal photos, to read its name, brand, and key ingredients. Not stored or logged | 1,024 |

Limits are counted per UTC day and month in the `platform_model_usage` Firestore collection. A call is refused if the limit would be crossed at its worst case (one token per input character, every output token used):

| Limit | Calls | Cost |
|---|---|---|
| Daily | 40 | $0.20 |
| Monthly | 600 | $3.00 (about ₹255) |

Measured on 2026-12-02: a meal estimate is about 690 input and 375–500 output tokens, about $0.004–0.005, so 4 meals a day costs about ₹45 a month. A photo estimate on `gemini-4-hydrogen` was about 1,850 input and 520–610 output tokens, about $0.007. Since the model can ask questions, a busy plate needs 900–1,200 output tokens, and two photo estimates failed on 2026-12-09 and 2026-12-10 when they hit the old 1,024 cap; meal tasks now allow 2,048. Measured on 2026-12-10 with `gemini-4-neon`: about 1,960 input and 1,170 output tokens, about $0.023, in about 17 seconds, so 3 photo meals a day cost about ₹175 a month. The client waits up to 60 seconds for a reply. A next-step suggestion is about 440 input and 350 output tokens, about $0.003. Every image passes through `app/platform/images.py` inside `call_model()`, so no caller can send one with metadata. The worst-case check counts an image as 3,000 input tokens. A refused or failed estimate falls back to entering the meal by hand.

Product lookups use OpenRouter's web plugin (Exa, up to three results), and the worst case reserves $0.04 for it. Lookups and photo reads only fill in a draft the user checks; if one is refused or fails, the ingredients are entered by hand.

### Model selection principles

- Use deterministic code for financial arithmetic, nutrition totals, workout metrics, and other calculations where possible.
- Use LLMs for interpretation, extraction, summarisation, and proposing recommendations.
- Use vision models for image interpretation, but require confirmation for uncertain portions or observations.
- Store provenance for important facts: source, timestamp, model/version if applicable, and whether the value was user-confirmed or estimated.
- Do not treat a model's self-reported confidence as calibrated probability.
- Provide an abstain/ask-user path when evidence is insufficient.
- Evaluate models on SELFMAX-specific test cases rather than choosing solely from public benchmark rankings.
- Never send Class C data to a model unless the [approved processors](#approved-processors) table allows it.

### Local inference (deferred)

Local models (MLX, Ollama, or llama.cpp on the MacBook Air M4) are out of the initial scope: the laptop is not always on, so it cannot serve phone capture. Revisit them if a task involves data that must not go to any cloud model, or if model costs approach the budget.

The iPhone can later use native Apple frameworks for supported on-device tasks. Shortcuts alone should not be assumed to expose every native model or HealthKit capability; a Swift companion application may be needed.

## Recommendations and actions

Recommendations are first-class, structured records, not just chat text with a button.

### Shared recommendation fields

A recommendation should contain, at minimum:

```json
{
  "id": "recommendation-id",
  "agent": "body",
  "title": "Review training progression",
  "summary": "A concise explanation of the proposed adjustment.",
  "rationale": "Evidence and records supporting the recommendation.",
  "evidence": [],
  "created_at": "ISO-8601 timestamp",
  "expires_at": null,
  "priority": "normal",
  "status": "pending",
  "proposed_action": {
    "type": "review",
    "payload": {}
  },
  "requires_approval": true
}
```

The example is illustrative. The authoritative, validated schemas are in [`app/platform/schemas.py`](../app/platform/schemas.py).

### Recommendation lifecycle

```mermaid
flowchart TD
    A["Agent proposes recommendation"] --> B["Validate schema and permissions"]
    B --> C["Store recommendation"]
    C --> D["Display in dashboard"]
    D --> E{"User decision"}
    E -->|"Approve"| F["Authorisation check"]
    E -->|"Edit"| G["Revise proposal"]
    E -->|"Dismiss"| H["Mark dismissed"]
    E -->|"Snooze"| I["Schedule review"]
    G --> D
    F --> J{"Action permitted?"}
    J -->|"Yes"| K["Execute through authorised tool"]
    J -->|"No"| L["Request additional approval"]
    L --> K
    K --> M["Record result and audit"]
```

### Initial action types

What a recommendation proposes:

- `review`: open a recommendation or report.
- `accept`: add an approved plan or goal.
- `schedule`: create a scheduled activity.
- `track`: begin tracking an item or observation.
- `watchlist`: add an investment research item.

### User decisions

How the user responds to a recommendation:

- `approve`: allow the proposed action to run.
- `edit`: modify the proposal before approving it.
- `dismiss`: reject the recommendation.
- `snooze`: revisit it later, at a given time.

The action executor must validate the user, agent, action type, resource ownership, and permissions. Consequential actions require explicit user approval. An LLM must never be able to bypass these checks.

### Implemented rules (Stage 3)

The daily overview (`GET /v1/today`) asks each agent for recommendations every time it loads. Each agent is asked separately with a timeout, so an agent that fails is reported as unavailable and the rest still show. All rules are deterministic code over the user's own records; no model is called. Every recommendation proposes a `review`; approving one ("Done") acknowledges it.

| Agent | Rule | Raised when |
|---|---|---|
| Body | Training balance | A split trained at least twice has not been trained for 7 days (or nothing at all for 7 days) |
| Body | Progression stall | An exercise done in the last 14 days has the same top weight for 3 sessions in a row without more reps |
| Body | Nutrition | 3 logged days in a row, ending yesterday, under the protein target, or more than 10% over the calorie, carbs or fat limit (all optional, set in the Meals card) |
| Finance | Review | The CFO has bank transactions marked for review |
| Growth | Weekly priorities | No priorities picked yet this week (weeks start Monday) while active goals have open milestones; names last week's unfinished priorities to carry over or drop |
| Growth | Overdue milestone | An open milestone is past its due date |
| Growth | Stalled goal | An active goal has had no milestone finished for 14 days (counting from its creation); names the next open milestone |
| Skin | Routine gap | A routine that has steps and has been logged before has not been logged on 3 days when it had a step due |
| Skin | Ingredient conflict | Two products in the same routine, used on at least one shared weekday, match a fixed pair: a retinoid with an AHA, a BHA, or benzoyl peroxide (moderate evidence); vitamin C with an AHA, a BHA, or benzoyl peroxide, or an AHA with a BHA (limited evidence). Actives are matched by keyword in product names and key ingredients; a single product combining actives is not flagged |
| Skin | Check-in | No skin check-in for 7 days, once the user has done one |
| Skin | Repeated reaction | A product is suspected in 2 or more reactions within 30 days (high priority); suggests pausing it and seeing a dermatologist if a reaction is severe, spreads, or does not settle |
| Finance | Spending pace | From day 5 of the month, bank debits so far per day would use up the balance at least 2 days before month-end |
| Finance | Card bill | Saved unpaid amounts are flagged within seven days and when overdue. A bill with no saved amount, or with a payment to confirm, asks the user to verify it; a fully paid one is not mentioned |
| Finance | Collect EMIs | From a statement until its due date (or 15 days if the due day is not set): the installments of EMIs someone else pays the user for that the statement bills |
| Finance | Parents' money owed | What the user has of their parents' money is less than what is theirs (at most once a week; high priority 30 days after the amount on hand was entered) |
| Finance | Card balance | A card's limit minus the newest alert's available limit is over 30% of the limit (at most once a statement cycle); names the EMI principal not yet billed and the user's own use |
| Finance | Spending over income | From day 5 of the month, bank debits so far per day, over the whole month, would come to more than the income plan (at most once a week) |

A recommendation's ID comes from a key naming the condition behind it, such as the first day of a low-protein run. A dismissed recommendation therefore stays dismissed while that condition lasts, and only a new condition raises a new one. A recommendation whose condition has cleared is not shown.

Approval runs an action only if the recommendation's owner is the user, its agent may propose that action type (`ALLOWED_ACTIONS` in `app/platform/recommendations.py`), and the type has an executor. Every decision, including a refused approval, is written to the `platform_audit` collection with the request ID, holding IDs and types only. The platform layer may not import any domain module; import-linter enforces this.

Notifications are deferred: recommendations appear only in the dashboard. Notification limits and quiet hours will be built with the first push channel.

### Recommendation quality

Track whether recommendations are viewed, accepted, edited, dismissed, snoozed, completed, and rated useful. Use this feedback to reduce repetitive or low-value recommendations.

Do not optimise for recommendation volume.

## User experience

### Initial interfaces

1. **Web dashboard:** primary unified overview and history.
2. **Dedicated agent pages:** focused views for Finance, Body, Skin, and Growth.
3. **iPhone Shortcuts:** quick capture and common requests.
4. **Future native iOS companion:** consider when HealthKit, on-device inference, or richer capture requires native capabilities.

### Dashboard priorities

The home screen should answer:

1. What is happening?
2. What deserves attention?
3. What should I do next?

It should include:

- A concise overview from available agents.
- Recent activity and trends.
- A prioritised recommendation list.
- Pending approvals and actions.
- Quick capture entry points.
- Agent availability and data freshness.

The dashboard should degrade gracefully if an agent is offline. It should not block all content while waiting for every agent.

### Daily interaction target

Routine capture should take seconds. Normal daily review should take less than ten minutes. Notifications should be limited, configurable, and respect quiet hours.

## Technology direction

These are preferred directions, not a requirement to introduce every technology immediately.

| Area | Direction |
|---|---|
| Dashboard | TypeScript static frontend (for example, a Next.js static export) served by the SELFMAX app |
| Platform and domain modules | Python + FastAPI, one Cloud Run service |
| Finance | Preserve existing Personal CFO stack |
| New domain database | Firestore, in a separate Google Cloud project from the CFO |
| Finance database | Preserve existing Firestore |
| Data migrations | Versioned scripts for changes to Firestore document shapes |
| API contracts | Pydantic schemas; OpenAPI generated by FastAPI |
| Model calls | Gemini through OpenRouter, in `call_model()` |
| Local inference | Deferred |
| Photographs | Private Apple Photos album; not uploaded |
| Deployment | Docker image on Cloud Run; minimum instances 0, maximum 1–2 |
| Background work | Cloud Scheduler calling authenticated app endpoints |
| Monitoring | Health checks, structured privacy-safe logs, and a GCP budget alert |

### Avoid premature infrastructure

Do not introduce Kubernetes, Kafka, multiple brokers, a vector database, a second database technology, Cloud SQL, object storage, a load balancer, an always-on VM, or a complex multi-agent framework without a demonstrated need.

Start with straightforward HTTP APIs and a modular platform. Add background queues, semantic search, or more sophisticated orchestration only when actual workflows require them.

## Hosting and cost

**Budget:** the total running cost of SELFMAX and the Personal CFO together is targeted at under **₹500/month**. This figure is unverified until Gemini usage is estimated in Stage 0 and measured in use.

**Personal CFO:** also minimum instances 0 (maximum 2, 1 vCPU, 512 MiB; it runs as its own service account, `personal-cfo-run`, with only Firestore and its own secrets), so idle time is not billed. The first request after a quiet period waits about 7–8 seconds for it to start.

### Setup

- **Two Google Cloud projects on one billing account:** the existing CFO project and a new SELFMAX project. Separate projects keep data and credentials apart.
- **Cloud Run:** minimum instances 0, so the service scales to zero when idle; maximum instances 1–2, so heavy traffic or a bug cannot run up a large bill. A short cold start on the first request is acceptable.
- **Firestore:** personal-scale usage is expected to stay within the free daily quota.
- **Cloud Scheduler:** weekly summaries and other recurring jobs.
- **Gemini through OpenRouter:** expected to be the main cost. `google/gemini-4-hydrogen` is $1.50 per million input tokens and $7.50 per million output tokens, and thinking tokens are billed as output, so calls set the lowest thinking level that does the job (`low` for extraction and classification).
- **Phone access:** Shortcuts call the HTTPS endpoint with a private access token, as the CFO already does. No VPN, VM, or always-on machine.
- **Photographs:** stay on the user's devices, so there is no storage cost.

### Cost controls

GCP budget alerts only notify; they do not stop spending, and capping Cloud Run instances does not cap model costs. Spending is enforced by:

- Daily and monthly call and cost limits in `call_model()`, which refuse calls once reached.
- A maximum output-token limit and timeout on every model call.
- A maximum request body size.
- A rate limit per access token, so a leaked token cannot run up calls.
- Cloud Run maximum instances of 1–2.

Monitoring:

- GCP budget alerts at 50%, 90%, and 100% of ₹500.
- A monthly per-task token and cost total from the `call_model()` logs.
- Review the bill once a month, and whenever an alert fires.

If costs spike: disable the OpenRouter keys, rotate the Shortcuts access tokens, then investigate the logs.

Free-tier limits and prices change. Check the current Google Cloud and Gemini pricing pages before relying on them.

## Delivery roadmap

The roadmap is sequential and conditional. Do not start all workstreams at once. If a stage does not meet its acceptance criteria, fix it before expanding scope.

### Stage 0: Architecture and contracts

- Create the `selfmax` repository with the module layout and automated boundary checks.
- Document the Finance API integration and authentication contract.
- Confirm each service's OpenRouter key has a credit limit, and that prompt logging is off in the OpenRouter account.
- Estimate monthly Gemini cost (tokens per call × expected calls per day) using current pricing.
- Define agent manifests, health checks, and common response formats.
- Define recommendation and action schemas.
- Define data classification, privacy policies, and the approved-processors table.
- Set up the SELFMAX Google Cloud project, Cloud Run instance limits, and budget alerts.

**Exit criteria:** a documented, testable integration contract and a clear data-ownership model.

### Stage 1: Platform foundation and Finance integration

Keep this stage deliberately thin: sign-in, routing, and one Finance summary card. The CFO already has its own dashboard, so do not rebuild it here.

- Create the platform API and authentication integration.
- Create the agent router (a simple configuration list is enough initially).
- Build the dashboard shell.
- Integrate the existing CFO through a dedicated adapter.
- Display Finance status and permitted summaries.
- Add platform health checks and privacy-safe logs.

**Exit criteria:** the dashboard can display the existing Finance Agent without taking ownership of its database or requiring changes to its internal architecture.

### Stage 2: Body Agent vertical slice

- Create the Body module.
- Implement a minimal structured meal log.
- Implement workout and exercise records.
- Add historical queries and basic summaries.
- Add photograph-assisted meal logging (photos are sent for recognition only, not stored).
- Evaluate food recognition and portion-confirmation workflow.
- Design HealthKit integration; do not assume Shortcuts provides every required capability.

**Exit criteria:** meal and workout capture is reliable, quick, and more useful than maintaining separate notes.

### Stage 3: Daily dashboard and recommendation framework

- Aggregate agent summaries.
- Add structured recommendations.
- Add approve, edit, dismiss, and snooze decisions.
- Add permission checks and action audit records.
- Add notification limits and quiet hours (deferred until a push channel exists; recommendations are dashboard-only for now).
- Handle unavailable agents gracefully.

**Exit criteria:** the user has a useful daily overview and can safely manage recommendations.

### Stage 4: Growth Agent

First slice (done): goals of four kinds (career, learning, project, personal) with ordered milestones, up to three weekly priorities chosen from open milestones, the week's progress, Gemini next-step suggestions on request, and the Growth rules in the daily overview. Projects are goals of kind `project`. Focus sessions record minutes spent on a goal.

- Create the Growth module.
- Implement goals, projects, milestones, and learning sessions.
- Add weekly priorities and progress summaries.
- Evaluate whether recommendations lead to completed work.

**Exit criteria:** the agent helps complete measurable goals rather than generating plans without follow-through.

### Stage 5: Skin Agent

First slice (done): products with key ingredients, ordered morning and evening routines whose steps can be limited to certain weekdays, a one-tap daily log with skipped steps (backfill up to 7 days), streaks, product usage, and the Skin rule in the daily overview. No model is called. Observations and photo links come in a later slice.

Second slice (done): daily check-ins (overall 1–5, concern levels, a note, whether photos were taken in Apple Photos, and reactions with suspected products), comparisons of the last 4 weeks against the 4 before and of before against since starting each product (at least 3 check-ins each side; differences under 0.5 read as "about the same"), a Gemini summary on request, and the check-in and repeated-reaction rules. Comparisons describe what was recorded, not what caused it. Ingredient conflict checks come later.

Third slice (done): ingredient conflict checks. Fixed rules flag the pairs in the rules table, with why, what to do, and the strength of evidence, in the Routines section and the daily overview; a Gemini check on request looks for other combinations the rules miss. These are general cautions, not a diagnosis. Ingredient explanations come later.

Fourth slice (done): ingredient explanations. Every key ingredient of the active products is listed once with what it does, how it is used, cautions, and the strength of evidence. Twelve common actives (retinoids, AHAs, BHA, benzoyl peroxide, vitamin C, niacinamide, azelaic acid, hyaluronic acid, ceramides, sunscreen filters, tranexamic acid, alpha arbutin) come from a built-in guide reviewed with the code; any other ingredient is explained by Gemini on request and saved. Explanations are general information, not medical advice.

- Create the Skin module.
- Implement routines, products, and dated observations.
- Link observations to dated photos kept in the private Apple Photos album (no upload).
- Add conservative progress comparisons and routine suggestions.

**Exit criteria:** reliable personal history and useful, appropriately qualified suggestions.

### Stage 6: Integration, privacy, and reliability review

- Review monthly costs against the ₹500 budget.
- Review cloud provider policies and model settings.
- Test access isolation and service credentials.
- Test backup restoration and data export/deletion.
- Test agent failure isolation and API compatibility.
- Evaluate recommendation quality and daily usage.
- Remove unused infrastructure and features.

**Exit criteria:** SELFMAX is useful, secure, recoverable, and maintainable within the user's weekly time budget and the ₹500/month cost budget.

## Success criteria

The initial six-month targets are:

| Metric | Target |
|---|---:|
| Average usage | At least 5 days per week |
| Normal daily interaction | Under 10 minutes |
| Weekly maintenance | Under 3 hours |
| Monthly running cost | Under ₹500 |
| Capture processing | At least 95% correctly processed or explicitly flagged for correction |
| Unauthorised sensitive cloud disclosure | Zero |
| Recommendation usefulness | Measured through user feedback and outcomes |
| Backup recovery | Successfully tested |

These are acceptance targets, not guaranteed results. A record that is uncertain or incomplete should be flagged rather than silently counted as correct.

Daily opens alone do not prove value. Measure whether SELFMAX improves decisions, reduces administrative effort, and helps complete meaningful goals.

## Out of scope initially

- Four fully autonomous agents.
- Automated stock purchases or sales.
- Medical diagnosis or automated exercise clearance.
- Automated skincare diagnosis.
- Training custom foundation models.
- Kubernetes or distributed infrastructure for hypothetical scale.
- Kafka or multiple task brokers before they are needed.
- A full native iOS app before Shortcuts and the backend validate the workflows.
- Automatic fallback to unapproved model providers.
- Local model hosting.
- Storing photographs on the server, or sending body or skin photographs to any model.
- A separately deployed service per agent.
- Always-on servers, VMs, or paid managed databases.
- Large-scale multi-agent conversations.
- Features without a demonstrated recurring use case.

## Engineering principles

1. **Keep domain boundaries explicit.** Agents own their records and business rules.
2. **Keep contracts versioned.** Breaking changes require migration plans and compatibility tests.
3. **Make operations idempotent.** Retries must not create duplicate meals, workouts, transactions, or actions.
4. **Validate all model output.** Treat model output as untrusted input.
5. **Preserve provenance.** Distinguish user-entered, device-sourced, database-sourced, estimated, and model-generated values.
6. **Use deterministic calculations.** Do not delegate arithmetic or critical business rules to an LLM.
7. **Enforce least privilege.** Each agent and service receives only the access it needs.
8. **Design for failure.** One unavailable agent must not take down the dashboard.
9. **Test restoration.** A backup that has never been restored is not a proven recovery plan.
10. **Prefer boring technology.** Complexity must be justified by actual requirements.
11. **Measure maintenance.** If the system consumes more time than it saves, simplify it.
12. **Do not claim success prematurely.** A feature is complete only after its behaviour, privacy, and failure cases are tested.

## Open decisions

### Decided

- Hosting: one Cloud Run service in a dedicated SELFMAX Google Cloud project; no always-on machine.
- Database: Firestore.
- Model provider: Gemini through OpenRouter.
- Background jobs: Cloud Scheduler.
- Budget: under ₹500/month for SELFMAX and the CFO together (see [Hosting and cost](#hosting-and-cost)).
- Sign-in: one private access token, exchanged for an httpOnly session cookie (the CFO's pattern); Shortcuts send it as a header. Firebase Authentication is deferred until there is a need for it.
- Region: `us-central1`, the same as the CFO.
- Finance integration: one read-only summary endpoint, authenticated with Google-signed ID tokens (see [Integration contract (v1)](#integration-contract-v1)).

### Still open

These decisions must be confirmed before the corresponding implementation stage:

- Whether body or skin photographs ever need server-side analysis or storage, and if so, their storage, encryption, and retention.
- Exact Gemini model for each task, after task-specific evaluation.
- HealthKit integration approach and native iOS timing.

Do not treat a proposed technology in this README as already deployed or configured.

## Definition of done

A feature is not done merely because an endpoint or UI component exists.

It is done when:

- The user workflow works end to end.
- Data is validated and stored in the correct domain.
- Permissions are enforced.
- Sensitive data is handled according to its classification.
- Errors and retries are safe.
- Tests cover expected and failure behaviour.
- The API and documentation are updated.
- The feature can be operated without excessive manual maintenance.

---

**SELFMAX should earn its complexity through demonstrated usefulness. Build the smallest reliable system that makes everyday life easier, then expand it based on real usage.**
