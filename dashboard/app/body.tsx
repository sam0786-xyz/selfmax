"use client";

import { useCallback, useEffect, useState } from "react";

import { CalendarGrid, LineChart } from "./charts";
import { CheckInCard } from "./checkins";
import { Energy, RecoveryEditor } from "./recovery";
import { Training, TrainingWeek, WorkoutHero, ProfileEditor, preferredPlan, shortPlan } from "./training";
import { hasDraft, openForEditing, WorkoutForm } from "./workout-form";
import {
  defaults,
  DayPlan,
  ExerciseProgress,
  formatSets,
  kgText,
  loadHint,
  longDay,
  shortDay,
  today,
  splitLabel,
  WeeklySets,
  Workout,
  WorkoutSummary,
} from "./workouts";

type View = "plan" | "recovery" | "progress" | "history" | "measurements" | "settings";

export function BodyCard({ route }: { route: string }) {
  const [data, setData] = useState<Training | null>(null);
  const [failed, setFailed] = useState(false);
  const [form, setForm] = useState<{ plan: DayPlan | null; count: number }>({ plan: null, count: 0 });
  const [focus, setFocus] = useState(() => ["","start","plan"].includes(route) && hasDraft());
  const [finished, setFinished] = useState<string | null>(null);
  const [shortChoice, setShort] = useState<boolean | null>(null);
  const [error, setError] = useState("");
  const views: View[] = ["plan", "recovery", "progress", "history", "measurements", "settings"];
  const [section, historyDate] = route.split("/");
  const view = views.find((v) => v === section) ?? "plan";
  const refresh = useCallback(async () => {
    setFailed(false);
    try {
      const res = await fetch("/v1/body/training");
      if (!res.ok) throw new Error();
      setData(await res.json());
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [focus]);

  useEffect(() => {
    if (route === "start" && data) {
      if (!hasDraft() && !data.plan.done && !data.plan.rest && data.plan.exercises.length) {
        setForm((f) => ({ plan: preferredPlan(data), count: f.count + 1 }));
        setFocus(true);
      }
      window.history.replaceState(null, "", "#body");
    }
  }, [route, data?.plan.date]);

  async function remove(workout: Workout) {
    if (!window.confirm(`Delete the workout from ${workout.performed_on}?`)) return;
    const res = await fetch(`/v1/body/workouts/${workout.id}`, { method: "DELETE" }).catch(() => null);
    if (!res?.ok) return setError("Could not delete this workout. Try again.");
    setError("");
    refresh();
  }
  function reopen(plan: DayPlan | null) {
    setFinished(null);
    setForm((f) => ({ plan, count: f.count + 1 }));
    setFocus(true);
  }
  function closed(id: string | null) {
    setFocus(false);
    setFinished(id);
    setForm((f) => ({ plan: null, count: f.count + 1 }));
    refresh();
  }
  const plan = data?.plan;
  const limited = !!data && data.plan.minutes > data.profile.minutes;
  const budget = limited ? data.profile.minutes : 30;
  const short = shortChoice ?? limited;
  const current = plan && short && plan.minutes > budget ? shortPlan(plan, budget) : plan;
  const selected = current?.exercises.map((e) => e.name) ?? [];
  const omitted = plan?.exercises.filter((e) => !selected.includes(e.name)) ?? [];
  const result = data?.workouts.find((w) => w.id === finished);

  return (
    <>
      {!focus && (
        <div className="chips wide section-tabs">
          {views.map((v) => (
            <a key={v} className={view === v ? "selected" : ""} href={`#body/${v}`}>
              {v === "measurements" ? "Check-in" : v[0].toUpperCase() + v.slice(1)}
            </a>
          ))}
        </div>
      )}
      {failed && (
        <div className="notice wide">
          <span>{focus ? "Offline · Continue with your local draft" : "Training data unavailable"}</span>
          <button type="button" className="link" onClick={refresh}>
            Retry
          </button>
        </div>
      )}
      {!data && !failed && !focus && <p>Loading training…</p>}
      {!focus && finished && <FinishedCard key={finished} id={finished} workout={result} close={() => setFinished(null)} />}
      {!focus && view === "plan" && current && data && (
        <>
          <div className="stack">
            <Energy plan shorten={!current.rest && !current.done && !short && current.minutes > budget ? () => setShort(true) : undefined} />
            <WorkoutHero plan={current} start={() => reopen(current)} />
            {!current.rest && !current.done && (
              <>
                {plan && plan.minutes > budget && (
                  <div className="chips">
                    <button className={`chip ${short ? "" : "on"}`} onClick={() => setShort(false)}>
                      Full session
                    </button>
                    <button className={`chip ${short ? "on" : ""}`} onClick={() => setShort(true)}>
                      Short session
                    </button>
                  </div>
                )}
                {omitted.length > 0 && <p className="small muted">Left out today · {omitted.map((e) => e.name).join(", ")}</p>}
                <PlanCard plan={current} />
              </>
            )}
          </div>
          <div className="stack">
            <TrainingWeek data={data} />
            {data.drafts.map((w) => (
              <div className="card" key={w.id}>
                <h3>Unfinished · {splitLabel(w.body_parts)}</h3>
                <p className="small">
                  {w.performed_on} · {w.exercises.length} exercises saved
                </p>
                <button
                  onClick={() => {
                    openForEditing(w);
                    reopen(null);
                  }}
                >
                  Recover saved sets
                </button>
                <button className="link" onClick={() => remove(w)}>
                  Discard
                </button>
              </div>
            ))}
            <a className="text-link" href="#body/measurements">
              Weekly body check-in ›
            </a>
          </div>
        </>
      )}
      {(focus || view === "plan") && (data || focus || failed) && (
        <section className={`card ${focus ? "wide live-session" : ""}`}>
          {!focus && <h2>Log another workout</h2>}
          <WorkoutForm
            key={form.count}
            preset={form.plan}
            splits={data?.splits ?? {}}
            profile={data?.profile ?? defaults}
            catalogue={data?.catalogue ?? []}
            progress={data?.progress ?? []}
            workouts={data?.workouts ?? []}
            onFocus={setFocus}
            onClosed={closed}
          />
        </section>
      )}
      {!focus && view === "history" && data && (
        <section className="card wide">
          <h2>Workout history</h2>
          {error && <p className="error">{error}</p>}
          {!data.workouts.length && <p>No finished workouts yet.</p>}
          {historyDate && (
            <a className="text-link" href="#body/history">
              Show all workouts
            </a>
          )}
          {data.workouts
            .filter((w) => !historyDate || w.performed_on === historyDate)
            .map((w) => (
              <details key={w.id} open={!!historyDate}>
                <summary>
                  {shortDay(w.performed_on)} · {splitLabel(w.body_parts)}
                </summary>
                {w.exercises.map((e, i) => (
                  <p key={i} className="small">
                    {e.name} · {formatSets(e)} {e.effort}
                  </p>
                ))}
                {w.notes && <p className="small muted">{w.notes}</p>}
                <div className="links">
                  <button
                    className="link"
                    onClick={() => {
                      setFinished(w.id);
                      window.scrollTo(0, 0);
                    }}
                  >
                    Summary
                  </button>
                  <button
                    className="link"
                    onClick={() => {
                      openForEditing(w);
                      reopen(null);
                    }}
                  >
                    Edit
                  </button>
                  <button className="link" onClick={() => remove(w)}>
                    Delete
                  </button>
                </div>
              </details>
            ))}
        </section>
      )}
      {!focus && view === "progress" && data && (
        <>
          <StrengthCard progress={data.progress} />
          <WeeklySetsCard weekly={data.weekly} />
          <TrainingCalendar workouts={data.workouts} />
        </>
      )}
      {!focus && view === "recovery" && <RecoveryEditor />}
      {!focus && view === "measurements" && <CheckInCard />}
      {!focus && view === "settings" && data && <ProfileEditor data={data} refresh={refresh} />}
    </>
  );
}

const kilos = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const setText = (set: { weight_kg: number; reps: number }, assisted: boolean) =>
  set.weight_kg === 0 ? `${set.reps} reps` : `${kgText(set.weight_kg, assisted)} × ${set.reps}`;

// After Finish: what you lifted, new bests, and what to beat next time.
function FinishedCard({ id, workout, close }: { id: string; workout?: Workout; close: () => void }) {
  const [failed, setFailed] = useState(false);
  const [summary, setSummary] = useState<WorkoutSummary | null>(null);
  useEffect(() => {
    fetch(`/v1/body/training/${id}/summary`, { credentials: "same-origin" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        setSummary(data);
        setFailed(!data);
      })
      .catch(() => setFailed(true));
  }, [id]);

  const s = summary;
  const partial = s && !!workout?.session.planned_sets && s.sets < workout.session.planned_sets;
  const change =
    !partial && !workout?.session.short && s?.previous_volume_kg && s.volume_kg ? Math.round((s.volume_kg / s.previous_volume_kg - 1) * 100) : null;
  return (
    <section className="card">
      <div className="section-head">
        <h2>Workout saved</h2>
        <button type="button" className="link" onClick={close}>
          Close
        </button>
      </div>
      {failed && <p className="error">Summary unavailable. Reopen from History to retry.</p>}
      {workout && (
        <p className="small muted">
          {workout.performed_on}
          {workout.session.duration_seconds > 0 && ` · ${Math.ceil(workout.session.duration_seconds / 60)} min`}
          {workout.session.planned_sets > 0 && ` · ${s?.sets ?? "…"} of ${workout.session.planned_sets} planned sets`}
          {workout.session.energy && ` · ${workout.session.energy} energy`}
        </p>
      )}
      {partial && s && <p className="small">Partial workout · skipped sets are excluded from your totals.</p>}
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
              <h3>New bests · recent 200 sessions</h3>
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

function WeeklySetsCard({ weekly }: { weekly: WeeklySets }) {
  const top = Math.max(1, ...weekly.muscles.flatMap((m) => [m.sets, m.target]));
  return (
    <section className="card">
      <h2>Weekly working sets</h2>
      <p className="small muted">Last seven days against your full routine. Warm-ups are excluded. Older unlabelled sets count as working sets.</p>
      <ul className="muscle-sets small tabular">
        {weekly.muscles.map((m) => (
          <li key={m.muscle}>
            <span>{m.muscle}</span>
            <span className="track" aria-hidden="true">
              <i style={{ width: `${(m.sets / top) * 100}%` }} />
              {m.target > 0 && <b style={{ left: `${(m.target / top) * 100}%` }} />}
            </span>
            <span>
              {m.sets} / {m.target || "—"}
            </span>
          </li>
        ))}
      </ul>
      {weekly.uncounted > 0 && <p className="small muted">{weekly.uncounted} sets without a muscle assignment.</p>}
    </section>
  );
}

// Today's split from the weekly routine, with what to do and at what weight.
function PlanCard({ plan }: { plan: DayPlan }) {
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
                    {set.weight_kg === null
                      ? ""
                      : set.weight_kg === 0
                        ? e.assisted
                          ? "no assistance × "
                          : "bodyweight × "
                        : `${kgText(set.weight_kg, e.assisted)} × `}
                    {set.reps}
                  </li>
                ))}
              </ol>
              <span className="muted small">{e.note}</span>
            </li>
          ))}
        </ul>
      )}
      {!plan.rest && (
        <p className="muted small">
          Build-up sets: stop 2–3 reps short of failure. Top set: 0–1 short, with clean form. Back-off: as many clean reps as you can. Rest 2–3
          minutes after big lifts, 1–2 for arms and raises. Weights follow your own last sessions.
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
  if (last.reps < first.reps) return `Same weight, ${first.reps - last.reps} fewer reps ${since}`;
  return `Same weight and reps ${since}`;
}

// Top weight per session for one exercise at a time, then every exercise as a list.
function StrengthCard({ progress }: { progress: ExerciseProgress[] }) {
  const [weeks, setWeeks] = useState(8);
  const since = new Date(today() + "T12:00:00Z");
  since.setUTCDate(since.getUTCDate() - weeks * 7 + 1);
  const charted = progress
    .map((p) => ({ ...p, history: p.history.filter((h) => h.performed_on >= since.toISOString().slice(0, 10)) }))
    .filter((p) => p.history.length >= 2);
  const [name, setName] = useState("");
  const chosen = charted.find((p) => p.name === name) ?? charted[0];
  return (
    <section className="card">
      <h2>Strength</h2>
      <div className="chips">
        {[4, 8, 12].map((n) => (
          <button key={n} type="button" className={`chip ${weeks === n ? "on" : ""}`} onClick={() => setWeeks(n)}>
            {n} weeks
          </button>
        ))}
      </div>
      {chosen ? (
        <>
          <select aria-label="Exercise to chart" value={chosen.name} onChange={(e) => setName(e.target.value)}>
            {charted.map((p) => (
              <option key={p.name}>{p.name}</option>
            ))}
          </select>
          <LineChart
            label={`${chosen.name}: ${chosen.assisted ? "assistance on the best set (lower is stronger)" : chosen.history.every((t) => t.weight_kg === 0) ? "reps" : "top weight"} per session`}
            summary={trend(chosen)}
            points={chosen.history.map((h) => ({
              value: chosen.history.every((t) => t.weight_kg === 0) ? h.reps : h.weight_kg,
              readout: `${longDay(h.performed_on)} · ${kgText(h.weight_kg, chosen.assisted)} × ${h.reps}`,
            }))}
            start={shortDay(chosen.history[0].performed_on)}
            end={shortDay(chosen.history[chosen.history.length - 1].performed_on)}
            table={{
              head: ["Session", "Top set"],
              rows: chosen.history.map((h) => [longDay(h.performed_on), `${kgText(h.weight_kg, chosen.assisted)} × ${h.reps}`]),
            }}
          />
          <p className="small muted">{loadHint(chosen)}</p>
        </>
      ) : (
        <p className="muted small">Log an exercise in two sessions in this period to see its line here.</p>
      )}
      <details>
        <summary>All exercises</summary>
        <p className="small muted">Bests use the latest 200 workout records. Charts show up to 84 sessions in the selected period.</p>
        <ul className="rows">
          {progress.map((p) => (
            <li key={p.name}>
              <span>{p.name}</span>
              <span>
                {kgText(p.last_top_weight_kg, p.assisted)}
                {p.previous_top_weight_kg !== null && p.last_top_weight_kg !== p.previous_top_weight_kg && (
                  <span className="muted"> (was {p.previous_top_weight_kg})</span>
                )}
                <span className="muted small">
                  {" "}
                  · best {p.best_top_weight_kg} · {p.sessions}×
                </span>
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
