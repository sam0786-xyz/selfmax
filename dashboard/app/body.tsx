"use client";

import { useCallback, useEffect, useState } from "react";

import { CalendarGrid, LineChart } from "./charts";
import { CheckInCard } from "./checkins";
import { hasDraft, openForEditing, WorkoutForm } from "./workout-form";
import {
  CatalogueEntry,
  DayPlan,
  errorOf,
  ExerciseProgress,
  formatSets,
  kgText,
  loadHint,
  longDay,
  shortDay,
  Split,
  splitLabel,
  WeeklySets,
  Workout,
  WorkoutSummary,
} from "./workouts";

type Data =
  | { state: "loading" }
  | {
      state: "ready";
      workouts: Workout[];
      splits: Record<string, Split>;
      progress: ExerciseProgress[];
      catalogue: CatalogueEntry[];
      plan: DayPlan;
      weekly: WeeklySets;
    }
  | { state: "unavailable"; requestId?: string };

async function loadBody(): Promise<Data> {
  try {
    const responses = await Promise.all(
      [
        "/v1/body/workouts?limit=120",
        "/v1/body/splits",
        "/v1/body/workouts/progress",
        "/v1/body/exercises",
        "/v1/body/plan",
        "/v1/body/workouts/weekly-sets",
      ].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [workouts, splits, progress, catalogue, plan, weekly] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", workouts, splits, progress, catalogue, plan, weekly };
  } catch {
    return { state: "unavailable" };
  }
}

// The Body tab. While a workout is open it is the only thing on the page.
export function BodyCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [form, setForm] = useState<{ plan: DayPlan | null; count: number }>({ plan: null, count: 0 }); // count remounts the form
  const [focus, setFocus] = useState(hasDraft);
  const [finished, setFinished] = useState<string | null>(null); // the workout to sum up
  const refresh = useCallback(() => loadBody().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [focus]);

  async function remove(workout: Workout) {
    if (!window.confirm(`Delete the workout from ${workout.performed_on}?`)) return;
    await fetch(`/v1/body/workouts/${workout.id}`, { method: "DELETE", credentials: "same-origin" });
    refresh();
  }

  const reopen = (plan: DayPlan | null) => setForm((f) => ({ plan, count: f.count + 1 }));

  function start(plan: DayPlan) {
    setFinished(null);
    reopen(plan);
  }

  function edit(workout: Workout) {
    setFinished(null);
    openForEditing(workout);
    reopen(null);
  }

  function closed(id: string | null) {
    setFinished(id);
    reopen(null);
    refresh();
  }

  return (
    <>
      {!focus && finished && <FinishedCard key={finished} id={finished} close={() => setFinished(null)} />}
      {!focus && data.state === "ready" && <PlanCard plan={data.plan} start={start} />}
      <section className={`card${focus ? " wide" : ""}`}>
        {!focus && <h2>Workouts</h2>}
        {data.state === "loading" && <p className="muted">Loading…</p>}
        {data.state === "unavailable" && (
          <>
            <p className="muted">Workouts are unavailable right now.{focus && " Your open workout is safe on this phone."}</p>
            <button type="button" className="secondary" onClick={refresh}>
              Try again
            </button>
            {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
          </>
        )}
        {data.state === "ready" && (
          <>
            <WorkoutForm
              key={form.count}
              preset={form.plan}
              splits={data.splits}
              catalogue={data.catalogue}
              progress={data.progress}
              workouts={data.workouts}
              onFocus={setFocus}
              onClosed={closed}
            />
            {!focus && data.workouts.length > 0 && (
              <details>
                <summary>History</summary>
                {data.workouts.map((workout) => (
                  <div key={workout.id} className="workout">
                    <div className="workout-head">
                      <strong>
                        {workout.performed_on} · {splitLabel(workout.body_parts)}
                      </strong>
                      <span className="links">
                        <button type="button" className="link quiet" onClick={() => edit(workout)}>
                          Edit
                        </button>
                        <button type="button" className="link" onClick={() => remove(workout)}>
                          Delete
                        </button>
                      </span>
                    </div>
                    {workout.exercises.map((exercise, index) => (
                      <div key={index} className="small">
                        {exercise.name}: {formatSets(exercise)}
                      </div>
                    ))}
                    {workout.notes && <div className="muted small">{workout.notes}</div>}
                  </div>
                ))}
              </details>
            )}
          </>
        )}
      </section>
      {!focus && data.state === "ready" && data.workouts.length > 0 && <WeeklySetsCard weekly={data.weekly} />}
      {!focus && data.state === "ready" && data.progress.length > 0 && <StrengthCard progress={data.progress} />}
      {!focus && data.state === "ready" && data.workouts.length > 0 && <TrainingCalendar workouts={data.workouts} />}
      {!focus && <CheckInCard />}
    </>
  );
}

const kilos = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const setText = (set: { weight_kg: number; reps: number }, assisted: boolean) =>
  set.weight_kg === 0 ? `${set.reps} reps` : `${kgText(set.weight_kg, assisted)} × ${set.reps}`;

// After Finish: what you lifted, new bests, and what to beat next time.
function FinishedCard({ id, close }: { id: string; close: () => void }) {
  const [summary, setSummary] = useState<WorkoutSummary | null>(null);
  useEffect(() => {
    fetch(`/v1/body/workouts/${id}/summary`, { credentials: "same-origin" })
      .then((response) => (response.ok ? response.json() : null))
      .then(setSummary)
      .catch(() => {});
  }, [id]);

  const s = summary;
  const change = s?.previous_volume_kg && s.volume_kg ? Math.round((s.volume_kg / s.previous_volume_kg - 1) * 100) : null;
  return (
    <section className="card">
      <div className="section-head">
        <h2>Workout saved</h2>
        <button type="button" className="link" onClick={close}>
          Close
        </button>
      </div>
      {s && (
        <>
          <span className="label">{s.label}</span>
          <div className="stats">
            <div>
              <span className="label">Lifted</span>
              <span className="value">{kilos.format(s.volume_kg)} kg</span>
            </div>
            <div>
              <span className="label">Sets</span>
              <span className="value">{s.sets}</span>
            </div>
            <div>
              <span className="label">{s.minutes > 0 ? "Cardio" : "Exercises"}</span>
              <span className="value">{s.minutes > 0 ? `${kilos.format(s.minutes)} min` : s.exercises}</span>
            </div>
          </div>
          {change !== null && s.previous_on && (
            <p className="small muted">
              {change === 0 ? "The same total as" : `${Math.abs(change)}% ${change > 0 ? "more" : "less"} than`} your last {s.label} on{" "}
              {shortDay(s.previous_on)} ({kilos.format(s.previous_volume_kg as number)} kg).
            </p>
          )}
          {s.bests.length > 0 && (
            <>
              <h3>New bests</h3>
              <ul className="rows small">
                {s.bests.map((b) => (
                  <li key={b.name}>
                    <span>{b.name}</span>
                    <span>
                      {setText(b.set, b.assisted)} <span className="muted">(was {setText(b.previous, b.assisted)})</span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {s.next.length > 0 && (
            <>
              <h3>Next time</h3>
              <ul className="rows small">
                {s.next.map((n) => (
                  <li key={n.name}>
                    <span>{n.name}</span>
                    <span>{n.weight_kg === 0 ? `${n.reps} reps` : `${kgText(n.weight_kg, n.assisted)} × ${n.reps}`}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}

// Sets per muscle over the last 7 days, with a mark where the useful range starts.
function WeeklySetsCard({ weekly }: { weekly: WeeklySets }) {
  const top = Math.max(weekly.high, ...weekly.muscles.map((m) => m.sets));
  const low = weekly.muscles.filter((m) => m.sets < weekly.low);
  return (
    <section className="card">
      <h2>Weekly sets</h2>
      <p className="readout">
        {low.length === 0 ? `Every muscle got ${weekly.low} sets or more` : `${weekly.muscles.length - low.length} of ${weekly.muscles.length} muscles at ${weekly.low} sets or more`}
      </p>
      <ul className="muscle-sets small tabular">
        {weekly.muscles.map((m) => (
          <li key={m.muscle}>
            <span>{m.muscle}</span>
            <span className="track" aria-hidden="true">
              {m.sets > 0 && <i style={{ width: `${(m.sets / top) * 100}%` }} />}
              <b style={{ left: `${(weekly.low / top) * 100}%` }} />
            </span>
            <span>
              {m.sets}
              {m.sets < weekly.low && <span className="muted"> · {weekly.low - m.sets} short</span>}
            </span>
          </li>
        ))}
      </ul>
      <p className="muted small">
        Last 7 days. The line marks {weekly.low} sets; {weekly.low}–{weekly.high} a week suits most people for growth. Only direct sets count:
        presses also work triceps, and rows and pull-downs biceps.
        {weekly.uncounted > 0 && ` ${weekly.uncounted} sets of core, glutes or your own exercises are not shown.`}
      </p>
    </section>
  );
}

// Today's split from the weekly routine, with what to do and at what weight.
function PlanCard({ plan, start }: { plan: DayPlan; start: (plan: DayPlan) => void }) {
  const weekday = new Date(`${plan.date}T00:00:00`).toLocaleDateString("en-IN", { weekday: "long" });
  return (
    <section className="card">
      <div className="section-head">
        <h2>Today&apos;s plan</h2>
        {plan.done && <span className="count">Logged ✓</span>}
      </div>
      <span className="label">
        {weekday} · {plan.label}
      </span>
      {plan.notes.map((note) => (
        <p key={note} className="muted small">
          {note}
        </p>
      ))}
      {plan.exercises.length > 0 && (
        <ul className="plan">
          {plan.exercises.map((e) => (
            <li key={e.name}>
              <strong className="small">{e.name}</strong>
              <ol className="planned-sets small tabular">
                {e.sets.map((set, i) => (
                  <li key={i} className={set.kind === "top" ? "top" : undefined}>
                    <span className="muted">{set.kind === "build-up" ? `Set ${i + 1}` : set.kind === "top" ? "Top" : "Back-off"}</span>{" "}
                    {set.weight_kg === null ? "" : set.weight_kg === 0 ? (e.assisted ? "no assistance × " : "bodyweight × ") : `${kgText(set.weight_kg, e.assisted)} × `}
                    {set.reps}
                  </li>
                ))}
              </ol>
              <span className="muted small">{e.note}</span>
            </li>
          ))}
        </ul>
      )}
      {!plan.rest && !plan.done && (
        <button type="button" onClick={() => start(plan)}>
          Start this workout
        </button>
      )}
      {!plan.rest && (
        <p className="muted small">
          Build-up sets: stop 2–3 reps short of failure. Top set: 0–1 short, with clean form. Back-off: as many clean reps as you can. Rest
          2–3 minutes after big lifts, 1–2 for arms and raises. Weights follow your own last sessions.
        </p>
      )}
    </section>
  );
}

// The headline for an exercise's line: what changed between its first and last charted session.
function trend(p: ExerciseProgress): string {
  const first = p.history[0];
  const last = p.history[p.history.length - 1];
  const since = `since ${shortDay(first.performed_on)}`;
  const kg = Math.round((last.weight_kg - first.weight_kg) * 10) / 10;
  if (p.assisted && kg < 0) return `${-kg} kg less assistance ${since}`;
  if (p.assisted && kg > 0) return `${kg} kg more assistance ${since}`;
  if (kg > 0) return `Up ${kg} kg ${since}`;
  if (kg < 0) return `Down ${-kg} kg ${since}`;
  if (last.reps > first.reps) return `Same weight, ${last.reps - first.reps} more reps ${since}`;
  return `Same weight ${since}`;
}

// Top weight per session for one exercise at a time, then every exercise as a list.
function StrengthCard({ progress }: { progress: ExerciseProgress[] }) {
  const charted = progress.filter((p) => p.history.length >= 2 && p.last_top_weight_kg > 0);
  const [name, setName] = useState("");
  const chosen = charted.find((p) => p.name === name) ?? charted[0];
  return (
    <section className="card">
      <h2>Strength</h2>
      {chosen ? (
        <>
          <select aria-label="Exercise to chart" value={chosen.name} onChange={(e) => setName(e.target.value)}>
            {charted.map((p) => (
              <option key={p.name}>{p.name}</option>
            ))}
          </select>
          <LineChart
            label={`${chosen.name}: ${chosen.assisted ? "assistance on the best set (lower is stronger)" : "top weight"} per session`}
            summary={trend(chosen)}
            points={chosen.history.map((h) => ({ value: h.weight_kg, readout: `${longDay(h.performed_on)} · ${kgText(h.weight_kg, chosen.assisted)} × ${h.reps}` }))}
            start={shortDay(chosen.history[0].performed_on)}
            end={shortDay(chosen.history[chosen.history.length - 1].performed_on)}
            table={{ head: ["Session", "Top set"], rows: chosen.history.map((h) => [longDay(h.performed_on), `${kgText(h.weight_kg, chosen.assisted)} × ${h.reps}`]) }}
          />
          <p className="small muted">{loadHint(chosen)}</p>
        </>
      ) : (
        <p className="muted small">Log a weighted exercise in two sessions to see its line here.</p>
      )}
      <details>
        <summary>All exercises</summary>
        <ul className="rows">
          {progress.map((p) => (
            <li key={p.name}>
              <span>{p.name}</span>
              <span>
                {kgText(p.last_top_weight_kg, p.assisted)}
                {p.previous_top_weight_kg !== null && p.last_top_weight_kg !== p.previous_top_weight_kg && (
                  <span className="muted"> (was {p.previous_top_weight_kg})</span>
                )}
                <span className="muted small"> · best {p.best_top_weight_kg} · {p.sessions}×</span>
                {p.suggestion && p.suggestion !== "keep" && <span className="small accent"> · next {p.suggested_weight_kg} kg</span>}
              </span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

const CALENDAR_WEEKS = 12;

// Twelve weeks of training days, Monday to Sunday down each column, this week on the right.
function TrainingCalendar({ workouts }: { workouts: Workout[] }) {
  const byDay = new Map<string, Workout[]>();
  workouts.forEach((w) => byDay.set(w.performed_on, [...(byDay.get(w.performed_on) ?? []), w]));
  const today = new Date();
  const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - ((today.getDay() + 6) % 7));
  const first = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() - (CALENDAR_WEEKS - 1) * 7);
  const days = Array.from({ length: CALENDAR_WEEKS * 7 }, (_, i) => {
    const d = new Date(first.getFullYear(), first.getMonth(), first.getDate() + i);
    const iso = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const trained = byDay.get(iso) ?? [];
    const future = d > today;
    return {
      date: iso,
      on: trained.length > 0,
      future,
      readout: trained.length ? `${longDay(iso)} · ${trained.map((w) => splitLabel(w.body_parts)).join(", ")}` : `${longDay(iso)} · rest`,
    };
  });
  const past = days.filter((d) => !d.future);
  const trainedDays = past.filter((d) => d.on).length;
  const perWeek = Math.round((trainedDays / CALENDAR_WEEKS) * 10) / 10;
  return (
    <section className="card">
      <h2>Training calendar</h2>
      <CalendarGrid
        label="Training days, last 12 weeks"
        summary={`${trainedDays} training days in 12 weeks · about ${perWeek} a week`}
        days={days}
        start={shortDay(days[0].date)}
        table={{ head: ["Day", "Trained"], rows: past.filter((d) => d.on).map((d) => [longDay(d.date), d.readout.split(" · ")[1]]) }}
      />
    </section>
  );
}
