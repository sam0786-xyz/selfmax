"use client";

import { useCallback, useEffect, useState } from "react";

import { overBy } from "./meals";
import { Energy } from "./recovery";
import { Ring, Sparkline, WeekDots, lastSevenDays } from "./charts";
import { Training, TrainingWeek, WorkoutHero, preferredPlan } from "./training";
import { hasDraft } from "./workout-form";
import { UpNext } from "./today";
import { Icon, IconName, useSlow, WAKING } from "./ui";

// One-line summaries of each domain for the Today screen, each with its most common action.
// Shapes mirror the endpoints each tile reads; see the matching domain component for the full types.
type FinanceSummary = {
  current_balance: number;
  days_left: number;
  pending_review_count: number;
  data_updated_at: string | null;
  balance_history?: { date: string; balance: number }[]; // from CFOs that send it
};
type DayTotals = { eaten_on: string; calories_kcal: number; protein_g: number; carbs_g: number; fat_g: number };
type Targets = { calories_kcal: number | null; protein_g: number | null; carbs_g: number | null; fat_g: number | null };

type Due = { product_id: string };
type RoutineToday = { routine: "morning" | "evening"; due: Due[]; log: unknown | null; scheduled?: boolean[]; last_7?: boolean[] };

type SkinToday = { date: string; morning: RoutineToday; evening: RoutineToday };
type Observation = { observed_on: string; overall: number };

export type Tab = "today" | "body" | "meals" | "skin" | "money" | "review" | "growth" | "settings";
export type FinanceTileData = { state: "ready"; summary: FinanceSummary } | { state: "loading" } | { state: "unavailable" };

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const round = (n: number) => Math.round(n).toLocaleString("en-IN");

export function localDate(date = new Date()): string {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

// Loads several endpoints together; null while loading, "error" if any fails.
function useLoad<T extends unknown[]>(urls: string[]): [T | null | "error", () => Promise<void>] {
  const [data, setData] = useState<T | null | "error">(null);
  const key = urls.join(" ");
  const load = useCallback(async () => {
    try {
      const responses = await Promise.all(key.split(" ").map((url) => fetch(url, { credentials: "same-origin" })));
      if (responses.some((response) => !response.ok)) return setData("error");
      setData((await Promise.all(responses.map((response) => response.json()))) as T);
    } catch {
      setData("error");
    }
  }, [key]);
  useEffect(() => {
    load();
  }, [load]);
  return [data, load];
}

function Tile({
  tab,
  icon,
  title,
  value,
  sub,
  text = false,
  children,
}: {
  tab: Tab;
  icon: IconName;
  title: string;
  value: React.ReactNode;
  sub: React.ReactNode;
  text?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className="tile" data-area={tab}>
      <a href={`#${tab}`} className="tile-link">
        <span className="tile-head">
          <Icon name={icon} /> {title} <Icon name="chevron" size={18} />
        </span>
        <span className="stack">
          <span className={`tile-value${text ? " text" : ""}`}>{value}</span>
          <span className="tile-sub">{sub}</span>
        </span>
      </a>
      {children}
    </div>
  );
}

const loading = <span className="muted">…</span>;
const unavailable = "Unavailable right now";

type Week = { priorities: { title: string; done: boolean }[]; completed: { title: string }[] };

export function Tiles({ finance, review }: { finance: FinanceTileData; review: boolean }) {
  const [training, retry] = useLoad<[Training]>(["/v1/body/training"]);
  const [growth] = useLoad<[Week]>(["/v1/growth/weeks/current"]);
  const [checkins] = useLoad<[{ checked_on: string; weight_kg: number | null; waist_cm: number | null }[]]>(["/v1/body/checkins"]);
  const data = training && training !== "error" ? training[0] : null;
  const week = growth && growth !== "error" ? growth[0] : null;
  const focus = week?.priorities.find((p) => !p.done);
  const changes = data?.progress.filter((p) => p.history.length > 1 && p.last_performed_on >= lastSevenDays()[0].date);
  const last = checkins && checkins !== "error" ? checkins[0][0] : null;
  return (
    <div className="overview wide">
      <div className="stack">
        {!review && (data || hasDraft()) && <WorkoutHero plan={data ? preferredPlan(data) : undefined} />}
        {training === null && !hasDraft() && <div className="card skeleton">Loading your plan…</div>}
        {training === "error" && (
          <div className="notice">
            <span>Plan unavailable</span>
            <button className="link" onClick={retry}>
              Retry
            </button>
          </div>
        )}
        {data && <TrainingWeek data={data} />}
        {review && data && (
          <section className="card">
            <div className="section-head">
              <h2>Strength changes</h2>
              <a href="#body/progress" className="text-link">
                Progress
              </a>
            </div>
            <p className="muted small">Lifts from the last seven days compared with the preceding session for each.</p>
            {!changes?.length && <p>Two sessions with the same lift are needed.</p>}
            {changes?.map((p) => {
              const previous = p.history.at(-2)!;
              const current = p.history.at(-1)!;
              return (
                <div key={p.name} className="section-head small">
                  <strong>{p.name}</strong>
                  <span>
                    {previous.weight_kg} × {previous.reps} → {current.weight_kg} × {current.reps}
                    {p.assisted ? " assist" : ""}
                  </span>
                </div>
              );
            })}
            <a href="#body/measurements" className="text-link">
              {last ? `${last.checked_on} · ${last.weight_kg ?? "—"} kg · ${last.waist_cm ?? "—"} cm` : "Weekly measurements"}
            </a>
          </section>
        )}
        <section className="card focus-panel">
          <div className="section-head">
            <h2>{review ? "Weekly priorities" : "Today’s focus"}</h2>
            <a href="#growth" className="text-link">
              Growth ›
            </a>
          </div>
          <p>
            {growth === "error"
              ? unavailable
              : !week
                ? "Loading…"
                : (focus?.title ?? (week.priorities.length ? "Weekly priorities complete" : "Pick up to three priorities for this week."))}
          </p>
          {week && <p className="muted small">{week.completed.length} milestones completed this week</p>}
          {review &&
            week?.priorities.map((p) => (
              <span key={p.title} className="small">
                {p.done ? "✓" : "Open ·"} {p.title}
              </span>
            ))}
        </section>
      </div>
      <div className="stack">
        <Energy review={review} />
        <MealsTile review={review} />
        <div className="tiles">
          <SkinTile />
          <FinanceTile finance={finance} />
        </div>
        <UpNext />
      </div>
    </div>
  );
}

type Budget = {
  configured: boolean;
  model: string;
  daily: { calls: number; cost_usd: number };
  monthly: { calls: number; cost_usd: number };
  monthly_limit: number;
};

export function Settings() {
  const [error, setError] = useState("");
  async function signOut() {
    if (
      !window.confirm("Sign out and remove this device’s workout draft and favourite meals? Unsynced edits will be lost. Server records stay saved.")
    )
      return;
    const response = await fetch("/auth/session", { method: "DELETE" }).catch(() => null);
    if (!response?.ok) return setError("Sign-out failed. Check your connection and try again.");
    for (const key of ["selfmax.workout-draft", "selfmax.foods", "selfmax.signed-in"]) localStorage.removeItem(key);
    window.history.replaceState(null, "", "/");
    location.reload();
  }
  const [data, retry] = useLoad<[Budget]>(["/v1/model/usage"]);
  const usage = data && data !== "error" ? data[0] : null;
  return (
    <>
      <section className="card">
        <h2>Preferences</h2>
        <a className="text-link" href="#body/settings">
          Schedule, equipment & training goals
        </a>
        <a className="text-link" href="#meals">
          Nutrition targets
        </a>
        <a className="text-link" href="#skin">
          Routine schedule
        </a>
        <a className="text-link" href="#growth">
          Growth priorities
        </a>
        <button className="secondary" onClick={signOut}>
          Sign out of this device
        </button>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </section>
      <section className="card">
        <h2>Gemini usage</h2>
        {usage ? (
          <>
            <p>{usage.configured ? usage.model : "No key configured"}</p>
            <p>
              {usage.daily.calls} calls today · {usage.monthly.calls} this month (UTC)
            </p>
            <p>
              ${usage.monthly.cost_usd.toFixed(3)} used · ${Math.max(0, usage.monthly_limit - usage.monthly.cost_usd).toFixed(3)} left
            </p>
          </>
        ) : data === "error" ? (
          <button className="secondary" onClick={retry}>
            Retry usage
          </button>
        ) : (
          <p>Loading…</p>
        )}
        <p className="muted small">
          SELFMAX estimates only. Meal and packaging photos are cleaned before sending. Body and skin progress photos stay on your device. Workout
          targets use local rules.
        </p>
      </section>
    </>
  );
}

function FinanceTile({ finance }: { finance: FinanceTileData }) {
  const slow = useSlow(finance.state === "loading");
  if (finance.state === "loading") return <Tile tab="money" icon="finance" title="Finance" value={loading} sub={slow ? WAKING : "Balance"} />;
  if (finance.state === "unavailable") return <Tile tab="money" icon="finance" title="Finance" value="—" sub={unavailable} />;
  const { summary } = finance;
  const synced = summary.data_updated_at
    ? new Date(summary.data_updated_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })
    : null;
  return (
    <Tile
      tab="money"
      icon="finance"
      title="Finance"
      value={inr.format(summary.current_balance)}
      sub={`${summary.days_left} days left${synced ? ` · synced ${synced}` : ""}`}
    >
      {(summary.balance_history?.length ?? 0) > 1 && <Sparkline values={summary.balance_history!.map((d) => d.balance)} />}
    </Tile>
  );
}

function MealsTile({ review }: { review: boolean }) {
  const [data, retry] = useLoad<[DayTotals[], Targets]>(["/v1/body/meals/days?days=14", "/v1/body/targets"]);
  if (!data) return <div className="card">Loading nutrition…</div>;
  if (data === "error")
    return (
      <div className="notice">
        Nutrition unavailable
        <button className="link" onClick={retry}>
          Retry
        </button>
      </div>
    );
  const [days, targets] = data;
  const recent = days.filter((day) => day.eaten_on >= lastSevenDays()[0].date && day.eaten_on <= localDate());
  const values = review ? recent : days.filter((day) => day.eaten_on === localDate());
  const average = (key: keyof Targets) => Math.round(values.reduce((sum, d) => sum + d[key], 0) / Math.max(1, values.length));
  const kcal = average("calories_kcal");
  return (
    <section className="card nutrition">
      <div className="section-head">
        <h2>Nutrition</h2>
        <a className="text-link" href="#meals">
          {review ? "Food log" : "+ Log meal"}
        </a>
      </div>
      {review && <p className="muted small">Daily averages on {recent.length} logged days out of seven. Partial logs are included.</p>}
      <div className="macro-row">
        <div className={overBy(kcal, targets.calories_kcal) ? "calorie-ring over" : "calorie-ring"}>
          <Ring value={kcal} target={targets.calories_kcal} label={round(kcal)} size={110} />
          <span>{targets.calories_kcal ? "of " + round(targets.calories_kcal) : ""} kcal</span>
        </div>
        <div className="stack">
          {(
            [
              ["Protein", "protein_g"],
              ["Carbs", "carbs_g"],
              ["Fat", "fat_g"],
            ] as const
          ).map(([label, key]) => (
            <div key={key} className={key !== "protein_g" && overBy(average(key), targets[key]) ? "over" : undefined}>
              <div className="section-head">
                <strong>{label}</strong>
                <span className="amount">
                  {average(key)}
                  {targets[key] ? " / " + targets[key] : ""} g
                </span>
              </div>
              <progress aria-label={label} value={average(key)} max={targets[key] || Math.max(1, average(key))} />
            </div>
          ))}
        </div>
      </div>
      {!values.length ? (
        <p className="muted small">No meals logged yet.</p>
      ) : (
        <div className="section-head small muted">
          <span className={overBy(kcal, targets.calories_kcal) ? "small over" : undefined}>
            {targets.calories_kcal
              ? `${round(Math.abs(targets.calories_kcal - kcal))} kcal ${kcal > targets.calories_kcal ? "above food target" : "to food target"}`
              : "Set a calorie target"}
          </span>
          <span>{targets.protein_g ? `${round(Math.max(0, targets.protein_g - average("protein_g")))} g protein to go` : ""}</span>
        </div>
      )}
    </section>
  );
}

function SkinTile() {
  const [data, reload] = useLoad<[SkinToday, Observation[]]>(["/v1/skin/today", "/v1/skin/observations"]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  if (data === null) return <Tile tab="skin" icon="skin" title="Skin" value={loading} sub="Routine" text />;
  if (data === "error") return <Tile tab="skin" icon="skin" title="Skin" value="—" sub={unavailable} text />;

  const [today, observations] = data;
  const order = new Date().getHours() < 15 ? [today.morning, today.evening] : [today.evening, today.morning];
  const next = order.find((routine) => routine.due.length > 0 && !routine.log);
  const checkIn = observations.find((o) => o.observed_on === today.date);
  const sub = checkIn ? `Checked in · ${checkIn.overall}/5` : "Check-in pending";
  const name = (routine: RoutineToday) => (routine.routine === "morning" ? "Morning" : "Evening");

  // One tap logs every due step as used; skipping individual steps happens on the Skin screen.
  async function done(routine: RoutineToday) {
    setSaving(true);
    setError(false);
    const response = await fetch(`/v1/skin/logs/${today.date}/${routine.routine}`, {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ used: routine.due.map((step) => step.product_id), skipped: [] }),
    }).catch(() => null);
    setError(!response?.ok);
    await reload();
    setSaving(false);
  }

  const letters = lastSevenDays();
  const dots = today.morning.last_7 && today.evening.last_7 && (
    <span className="dots-rows">
      <span className="muted small">
        {[today.morning, today.evening].reduce((n, r) => n + (r.scheduled?.filter((on, i) => on && r.last_7?.[i]).length ?? 0), 0)} of{" "}
        {[today.morning, today.evening].reduce((n, r) => n + (r.scheduled?.filter(Boolean).length ?? 0), 0)} due · 7 days
      </span>
      {[today.morning, today.evening].map((routine) => (
        <span key={routine.routine} className="dots-row">
          {routine.routine === "morning" ? "AM" : "PM"}
          <WeekDots days={letters.map(({ day }, i) => ({ day, on: routine.last_7![i] }))} label={`${name(routine)} routine done`} />
        </span>
      ))}
    </span>
  );

  if (!next) {
    const any = today.morning.due.length + today.evening.due.length > 0 || today.morning.log || today.evening.log;
    const scheduled = order.some((routine) => routine.scheduled?.some(Boolean));
    return (
      <Tile
        tab="skin"
        icon="skin"
        title="Skin"
        value={any ? "Routines logged" : scheduled ? "Nothing due" : "No routine yet"}
        sub={any || scheduled ? sub : "Set up on the Skin tab"}
        text
      >
        {any || scheduled ? dots : null}
      </Tile>
    );
  }
  return (
    <Tile tab="skin" icon="skin" title="Skin" value={`${name(next)} routine`} sub={`${next.due.length} steps · ${sub}`} text>
      {dots}
      <button type="button" className="secondary" disabled={saving} onClick={() => done(next)}>
        {saving ? "Saving…" : error ? "Try again" : "Done"}
      </button>
    </Tile>
  );
}
