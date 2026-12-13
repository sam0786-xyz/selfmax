"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { CalendarGrid, LineChart } from "./charts";

// Mirror BodyPart, Exercise, Workout, Split and ExerciseProgress in app/body/workouts.py, and CatalogueEntry in app/body/exercises.py.
const BODY_PARTS = ["chest", "back", "shoulders", "biceps", "triceps", "legs", "core", "cardio"] as const;
type BodyPart = (typeof BODY_PARTS)[number];
type WorkoutSet = { weight_kg: number; reps: number };
type Segment = { minutes: number; speed_kmh: number | null; incline_pct: number | null };
type Exercise = { name: string; sets: WorkoutSet[]; minutes: number | null; distance_km: number | null; segments: Segment[] };
type Workout = {
  id: string;
  performed_on: string;
  body_parts: BodyPart[];
  exercises: Exercise[];
  notes: string | null;
};
type Split = { body_parts: BodyPart[]; last_performed_on: string | null; log: string; exercises: Exercise[] };
type CatalogueEntry = { name: string; body_part: BodyPart; kind: "strength" | "cardio" };
// Mirror PlannedExercise and DayPlan in app/body/plan.py.
type PlannedSet = { kind: "build-up" | "top" | "back-off"; weight_kg: number | null; reps: string };
type PlannedExercise = { name: string; body_part: BodyPart | null; assisted: boolean; weight_kg: number | null; sets: PlannedSet[]; note: string };
type DayPlan = { date: string; rest: boolean; body_parts: BodyPart[]; label: string; done: boolean; notes: string[]; exercises: PlannedExercise[] };
type ExerciseProgress = {
  name: string;
  sessions: number;
  last_performed_on: string;
  last_top_weight_kg: number;
  last_volume_kg: number;
  previous_top_weight_kg: number | null;
  best_top_weight_kg: number;
  last_top_reps: number[];
  assisted: boolean; // the weight is assistance: less is harder
  suggestion: "increase" | "keep" | "decrease" | null;
  suggested_weight_kg: number | null;
  history: { performed_on: string; weight_kg: number; reps: number }[]; // oldest first
};

type Data =
  | { state: "loading" }
  | { state: "ready"; workouts: Workout[]; splits: Record<string, Split>; progress: ExerciseProgress[]; catalogue: CatalogueEntry[]; plan: DayPlan }
  | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadBody(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/body/workouts?limit=120", "/v1/body/splits", "/v1/body/workouts/progress", "/v1/body/exercises", "/v1/body/plan"].map((url) =>
        fetch(url, { credentials: "same-origin" }),
      ),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [workouts, splits, progress, catalogue, plan] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", workouts, splits, progress, catalogue, plan };
  } catch {
    return { state: "unavailable" };
  }
}

// Mirrors canonical_parts and split_label in app/body/workouts.py: cardio is a split only on its own.
function splitLabel(parts: BodyPart[]): string {
  return BODY_PARTS.filter((part) => parts.includes(part) && (part !== "cardio" || parts.length === 1))
    .map((part) => part[0].toUpperCase() + part.slice(1))
    .join(" + ");
}

// Same format as the text log: repeated sets written once with x count; cardio as minutes and km.
// Mirrors format_segment in app/body/workouts.py.
const formatSegment = (s: Segment) =>
  `${s.minutes} min @${s.speed_kmh !== null ? ` ${s.speed_kmh} km/h` : ""}${s.incline_pct !== null ? ` ${s.incline_pct}%` : ""}`;

function formatSets(exercise: Exercise): string {
  if (exercise.segments?.length) {
    const distance = exercise.distance_km !== null ? `, ${exercise.distance_km} km` : "";
    return `${exercise.segments.map(formatSegment).join(", ")} (${exercise.minutes} min${distance})`;
  }
  if (exercise.minutes !== null) return `${exercise.minutes} min${exercise.distance_km !== null ? `, ${exercise.distance_km} km` : ""}`;
  const sets = exercise.sets;
  const groups: { set: WorkoutSet; count: number }[] = [];
  for (const set of sets) {
    const last = groups[groups.length - 1];
    if (last && last.set.weight_kg === set.weight_kg && last.set.reps === set.reps) last.count += 1;
    else groups.push({ set, count: 1 });
  }
  return groups.map(({ set, count }) => `${set.weight_kg}x${set.reps}${count > 1 ? `x${count}` : ""}`).join(", ");
}

// Mirrors exercise_key in app/body/workouts.py.
const exerciseKey = (name: string) => name.toLowerCase().split(/\s+/).filter(Boolean).join(" ");

// Mirrors TARGET_REPS in app/body/workouts.py.
const TARGET_REPS = 12;

// On an assisted machine the weight is help, so the words say so and progress means less of it.
const kgText = (kg: number, assisted: boolean) => `${kg} kg${assisted ? " assistance" : ""}`;

function loadHint(p: ExerciseProgress): string {
  const a = p.assisted;
  const last = `Last: ${kgText(p.last_top_weight_kg, a)} × ${p.last_top_reps.join(", ")}`;
  const next = p.suggested_weight_kg === null ? "" : kgText(p.suggested_weight_kg, a);
  if (p.suggestion === "increase") return `${last}. It reached ${TARGET_REPS}: ${a ? "drop" : "go up"} to ${next}.`;
  if (p.suggestion === "decrease") return `${last}. ${a ? "Too hard" : "Too heavy"} for now: use ${next} and build back up.`;
  if (p.suggestion === "keep") return `${last}. Stay at ${next} until the top set reaches ${TARGET_REPS}.`;
  return `${last}. ${a ? "No assistance left" : "Bodyweight"}: aim for more reps.`;
}

function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export function BodyCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [preset, setPreset] = useState<{ plan: DayPlan; count: number } | null>(null); // count remounts the form
  const refresh = useCallback(() => loadBody().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function remove(workout: Workout) {
    if (!window.confirm(`Delete the workout from ${workout.performed_on}?`)) return;
    await fetch(`/v1/body/workouts/${workout.id}`, { method: "DELETE", credentials: "same-origin" });
    refresh();
  }

  function start(plan: DayPlan) {
    setPreset({ plan, count: (preset?.count ?? 0) + 1 });
    requestAnimationFrame(() => document.getElementById("workouts")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  return (
    <>
    {data.state === "ready" && <PlanCard plan={data.plan} start={start} />}
    <section className="card" id="workouts">
      <h2>Workouts</h2>
      {data.state === "loading" && <p className="muted">Loading…</p>}
      {data.state === "unavailable" && (
        <>
          <p className="muted">Workouts are unavailable right now.</p>
          {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
        </>
      )}
      {data.state === "ready" && (
        <>
          <WorkoutForm
            key={preset?.count ?? 0}
            preset={preset?.plan}
            splits={data.splits}
            catalogue={data.catalogue}
            progress={data.progress}
            workouts={data.workouts}
            onSaved={() => {
              setPreset(null);
              refresh();
            }}
          />
          {data.workouts.length > 0 && (
            <details>
              <summary>History</summary>
              {data.workouts.map((workout) => (
                <div key={workout.id} className="workout">
                  <div className="workout-head">
                    <strong>
                      {workout.performed_on} · {splitLabel(workout.body_parts)}
                    </strong>
                    <button type="button" className="link" onClick={() => remove(workout)}>
                      Delete
                    </button>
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
    {data.state === "ready" && data.progress.length > 0 && <StrengthCard progress={data.progress} />}
    {data.state === "ready" && data.workouts.length > 0 && <TrainingCalendar workouts={data.workouts} />}
    </>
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

const shortDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const longDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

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

// One exercise in the form; numbers stay as typed until saved.
type SegmentEntry = { minutes: string; speed: string; incline: string };
type Entry = { name: string; custom: boolean; sets: { kg: string; reps: string }[]; minutes: string; km: string; segments: SegmentEntry[] };
const OTHER = "__other";
const KG_STEP = 2.5; // matches STEP_KG in app/body/workouts.py
const blankSets = (count: number) => Array.from({ length: count }, () => ({ kg: "", reps: "" }));
const blankEntry = (): Entry => ({ name: "", custom: false, sets: blankSets(3), minutes: "", km: "", segments: [] });
const blankSegment = (): SegmentEntry => ({ minutes: "", speed: "", incline: "" });
// A treadmill session is logged in segments, as you change the speed and incline.
const segmented = (name: string) => name.toLowerCase().includes("treadmill");
const toSegmentEntry = (s: Segment): SegmentEntry => ({
  minutes: String(s.minutes),
  speed: s.speed_kmh === null ? "" : String(s.speed_kmh),
  incline: s.incline_pct === null ? "" : String(s.incline_pct),
});

// A planned exercise with its planned sets, the weight filled in and the reps left to enter.
function fromPlan(plan: DayPlan, progress: ExerciseProgress[]): Entry[] {
  return plan.exercises.map((e) => ({
    name: e.name,
    custom: e.body_part === null && !progress.some((p) => p.name === e.name),
    sets: e.sets.map((s) => ({ kg: s.weight_kg === null ? "" : String(s.weight_kg), reps: "" })),
    minutes: "",
    km: "",
    segments: [],
  }));
}

function fromExercise(exercise: Exercise, known: Set<string>): Entry {
  return {
    name: exercise.name,
    custom: !known.has(exercise.name),
    sets: exercise.sets.map((s) => ({ kg: String(s.weight_kg), reps: String(s.reps) })),
    minutes: exercise.minutes === null ? "" : String(exercise.minutes),
    km: exercise.distance_km === null ? "" : String(exercise.distance_km),
    segments: (exercise.segments ?? []).map(toSegmentEntry),
  };
}

// Treadmill segments: minutes at a speed and incline, one row per change, with the totals below.
function Segments({ entry, onChange }: { entry: Entry; onChange: (segments: SegmentEntry[]) => void }) {
  const decimal = { inputMode: "decimal" as const };
  const set = (i: number, change: Partial<SegmentEntry>) => onChange(entry.segments.map((g, j) => (j === i ? { ...g, ...change } : g)));
  const minutes = entry.segments.reduce((sum, g) => sum + (Number(g.minutes) || 0), 0);
  const allSpeeds = entry.segments.every((g) => Number(g.speed) > 0);
  const km = entry.segments.reduce((sum, g) => sum + ((Number(g.minutes) || 0) / 60) * (Number(g.speed) || 0), 0);
  return (
    <div className="stack">
      <div className="segment-row muted small" aria-hidden="true">
        <span>min</span>
        <span>km/h</span>
        <span>incline %</span>
        <span />
      </div>
      {entry.segments.map((g, i) => (
        <div key={i} className="segment-row">
          <input aria-label={`Segment ${i + 1} minutes`} placeholder="min" {...decimal} value={g.minutes} onChange={(e) => set(i, { minutes: e.target.value })} />
          <input aria-label={`Segment ${i + 1} speed in km/h`} placeholder="km/h" {...decimal} value={g.speed} onChange={(e) => set(i, { speed: e.target.value })} />
          <input aria-label={`Segment ${i + 1} incline in %`} placeholder="%" {...decimal} value={g.incline} onChange={(e) => set(i, { incline: e.target.value })} />
          <button
            type="button"
            className="link"
            aria-label={`Remove segment ${i + 1}`}
            disabled={entry.segments.length === 1}
            onClick={() => onChange(entry.segments.filter((_, j) => j !== i))}
          >
            ×
          </button>
        </div>
      ))}
      <div className="workout-head">
        <button type="button" className="link" onClick={() => onChange([...entry.segments, blankSegment()])}>
          + Add segment
        </button>
        <span className="muted small tabular">
          {Math.round(minutes * 10) / 10} min{allSpeeds && km > 0 ? ` · ${Math.round(km * 100) / 100} km` : ""}
        </span>
      </div>
    </div>
  );
}

// A number field with − and + either side, for one-handed logging between sets.
function Stepper({
  label,
  unit,
  step,
  decimal = false,
  value,
  onChange,
}: {
  label: string;
  unit: string;
  step: number;
  decimal?: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  const current = Number(value) || 0;
  const nudge = (by: number) => onChange(String(Math.max(0, Math.round((current + by) * 100) / 100)));
  return (
    <span className="stepper">
      <button type="button" aria-label={`${label}: ${step} less`} disabled={current <= 0} onClick={() => nudge(-step)}>
        −
      </button>
      <input aria-label={label} placeholder={unit} inputMode={decimal ? "decimal" : "numeric"} value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="button" aria-label={`${label}: ${step} more`} onClick={() => nudge(step)}>
        +
      </button>
    </span>
  );
}

function WorkoutForm({
  preset,
  splits,
  catalogue,
  progress,
  workouts,
  onSaved,
}: {
  preset?: DayPlan;
  splits: Record<string, Split>;
  catalogue: CatalogueEntry[];
  progress: ExerciseProgress[];
  workouts: Workout[];
  onSaved: () => void;
}) {
  const [parts, setParts] = useState<BodyPart[]>(preset?.body_parts ?? []);
  const [other, setOther] = useState(false);
  const [performedOn, setPerformedOn] = useState(today);
  const [entries, setEntries] = useState<Entry[]>(() => (preset ? fromPlan(preset, progress) : []));
  const [planned, setPlanned] = useState<DayPlan | null>(preset ?? null); // the plan the entries came from
  const request = useRef(0); // only the latest group's plan is used
  const [edited, setEdited] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  // Names you logged as minutes before (an old treadmill name, a sport) are cardio too.
  const kinds = new Map<string, CatalogueEntry["kind"]>([
    ...workouts.flatMap((w) => w.exercises.filter((e) => e.minutes !== null).map((e) => [e.name, "cardio"] as const)),
    ...catalogue.map((e) => [e.name, e.kind] as const),
  ]);
  // Names logged before that are not in the list, so their progress carries on.
  const known = new Set([...catalogue.map((e) => e.name), ...progress.map((p) => p.name)]);
  const isCardio = (entry: Entry) => kinds.get(entry.name) === "cardio" || (entry.sets.length === 0 && entry.minutes !== "");

  // Fill in the plan for the chosen group, unless the form has been edited. Without a plan
  // (cardio only, or offline) start from the last workout of the same split.
  async function choose(nextParts: BodyPart[]) {
    setParts(nextParts);
    if (edited) return;
    const id = ++request.current;
    const last = splits[splitLabel(nextParts)]?.exercises ?? [];
    const fallback = last.length > 0 ? last.map((e) => fromExercise(e, known)) : [blankEntry()];
    let plan: DayPlan | null = null;
    if (nextParts.length > 0) {
      try {
        const response = await fetch(`/v1/body/plan?${nextParts.map((p) => `parts=${p}`).join("&")}`, { credentials: "same-origin" });
        if (response.ok) plan = await response.json();
      } catch {
        // offline: the last workout below
      }
    }
    if (id !== request.current) return;
    const usable = plan && !plan.rest && plan.exercises.length > 0 ? plan : null;
    setPlanned(usable);
    setEntries(usable ? fromPlan(usable, progress) : fallback);
  }

  function toggle(part: BodyPart) {
    choose(parts.includes(part) ? parts.filter((p) => p !== part) : [...parts, part]);
  }

  function update(index: number, change: Partial<Entry>) {
    setEdited(true);
    setEntries(entries.map((entry, i) => (i === index ? { ...entry, ...change } : entry)));
  }

  function pick(index: number, value: string) {
    if (value === OTHER) return update(index, { name: "", custom: true });
    const cardio = kinds.get(value) === "cardio";
    const entry = entries[index];
    // A treadmill starts from your last treadmill session's segments, to change what differs.
    const lastSegments = workouts.flatMap((w) => w.exercises).find((e) => segmented(e.name) && e.segments?.length)?.segments ?? [];
    update(index, {
      name: value,
      custom: false,
      sets: cardio ? [] : entry.sets.length > 0 ? entry.sets : blankSets(3),
      minutes: cardio ? entry.minutes : "",
      km: cardio ? entry.km : "",
      segments: cardio && segmented(value) ? (lastSegments.length > 0 ? lastSegments.map(toSegmentEntry) : [blankSegment()]) : [],
    });
  }

  function toExercise(entry: Entry): Exercise | string {
    const name = entry.name.trim();
    if (!name) return "Choose an exercise for each row, or remove the empty ones.";
    if (isCardio(entry) && entry.segments.length > 0) {
      const segments = entry.segments.filter((g) => g.minutes || g.speed || g.incline);
      if (segments.length === 0 || segments.some((g) => !g.minutes)) return `${name}: enter the minutes for each segment.`;
      return {
        name,
        sets: [],
        minutes: segments.reduce((sum, g) => sum + Number(g.minutes), 0),
        distance_km: null, // worked out on the server from the segments' speeds
        segments: segments.map((g) => ({
          minutes: Number(g.minutes),
          speed_kmh: g.speed ? Number(g.speed) : null,
          incline_pct: g.incline ? Number(g.incline) : null,
        })),
      };
    }
    if (isCardio(entry)) {
      if (!entry.minutes) return `${name}: enter the minutes.`;
      return { name, sets: [], minutes: Number(entry.minutes), distance_km: entry.km ? Number(entry.km) : null, segments: [] };
    }
    const sets = entry.sets.filter((s) => s.kg !== "" || s.reps !== "");
    if (sets.length === 0 || sets.some((s) => s.kg === "" || s.reps === "")) return `${name}: enter kg and reps for each set (0 kg for bodyweight).`;
    return { name, sets: sets.map((s) => ({ weight_kg: Number(s.kg), reps: Number(s.reps) })), minutes: null, distance_km: null, segments: [] };
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (parts.length === 0) return setError("Choose what you trained.");
    const exercises = entries.map(toExercise);
    const problem = exercises.find((e) => typeof e === "string");
    if (problem !== undefined) return setError(problem as string);
    if (exercises.length === 0) return setError("Add at least one exercise.");
    setSaving(true);
    setError("");
    try {
      const response = await fetch("/v1/body/workouts", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ performed_on: performedOn, body_parts: parts, exercises, notes: notes || null }),
      });
      if (response.ok) {
        setParts([]);
        setOther(false);
        setEntries([]);
        setPlanned(null);
        setEdited(false);
        setNotes("");
        onSaved();
      } else {
        setError((await errorOf(response)).message ?? "Could not save the workout.");
      }
    } catch {
      setError("Could not save the workout.");
    } finally {
      setSaving(false);
    }
  }

  const selected = splitLabel(parts);
  const last = splits[selected];
  // Only the chosen parts' exercises; "Other" combines any parts.
  const shownParts = BODY_PARTS.filter((part) => parts.includes(part));
  const shown = new Set(catalogue.filter((e) => parts.includes(e.body_part)).map((e) => e.name));
  // Names you typed yourself, from earlier workouts of these parts.
  const yours = [
    ...new Set(
      workouts
        .filter((w) => w.body_parts.some((part) => parts.includes(part)))
        .flatMap((w) => w.exercises.map((e) => e.name))
        .filter((name) => !catalogue.some((e) => e.name === name)),
    ),
  ];
  const progressByKey = new Map(progress.map((p) => [exerciseKey(p.name), p]));
  const decimal = { inputMode: "decimal" as const };

  // Sets at last time's top weight move to the suggested weight; lighter warm-up sets stay.
  function applySuggestion(index: number, p: ExerciseProgress) {
    const entry = entries[index];
    const sets = entry.sets.map((s) => (Number(s.kg) === p.last_top_weight_kg ? { ...s, kg: String(p.suggested_weight_kg) } : s));
    update(index, { sets });
  }

  return (
    <form className="stack" onSubmit={submit}>
      <span className="label">What did you train?</span>
      <div className="chips">
        {Object.entries(splits).map(([label, split]) => (
          <button
            type="button"
            key={label}
            className={`chip${!other && selected === label ? " on" : ""}`}
            onClick={() => {
              setOther(false);
              choose(split.body_parts);
            }}
          >
            {label}
          </button>
        ))}
        <button type="button" className={`chip${other ? " on" : ""}`} onClick={() => setOther(true)}>
          Other
        </button>
      </div>
      {other && (
        <div className="chips">
          {BODY_PARTS.map((part) => (
            <button type="button" key={part} className={`chip${parts.includes(part) ? " on" : ""}`} onClick={() => toggle(part)}>
              {splitLabel([part])}
            </button>
          ))}
        </div>
      )}

      {parts.length > 0 && (
        <>
          {planned && planned.label === selected ? (
            <>
              <p className="muted small">
                Recommended for {selected}: your last exercises at their next weights, topped up for balance. Enter the reps you do, and
                change anything.
              </p>
              {planned.notes.map((note) => (
                <p key={note} className="muted small">
                  {note}
                </p>
              ))}
            </>
          ) : (
            !edited &&
            last?.last_performed_on &&
            entries.length > 0 && (
              <p className="muted small">From your last {selected} workout ({last.last_performed_on}). Change what&apos;s different.</p>
            )
          )}
          {entries.map((entry, index) => {
            const p = entry.name ? progressByKey.get(exerciseKey(entry.name)) : undefined;
            const canUse =
              p?.suggestion === "increase" || p?.suggestion === "decrease"
                ? entry.sets.some((s) => Number(s.kg) === p.last_top_weight_kg) &&
                  !entry.sets.some((s) => Number(s.kg) === p.suggested_weight_kg) // already planned at the new weight
                : false;
            // An exercise carried over from last time stays selectable even if it belongs to another part.
            const extra = entry.name && !entry.custom && !shown.has(entry.name) && !yours.includes(entry.name) ? [entry.name] : [];
            return (
            <div key={index} className="stack exercise">
              <div className="row search">
                <select aria-label="Exercise" value={entry.custom ? OTHER : entry.name} onChange={(e) => pick(index, e.target.value)}>
                  <option value="" disabled>
                    Choose an exercise…
                  </option>
                  {yours.length + extra.length > 0 && (
                    <optgroup label="Your exercises">
                      {[...yours, ...extra].map((name) => (
                        <option key={name}>{name}</option>
                      ))}
                    </optgroup>
                  )}
                  {shownParts.map((part) => (
                    <optgroup key={part} label={splitLabel([part])}>
                      {catalogue
                        .filter((e) => e.body_part === part)
                        .map((e) => (
                          <option key={e.name}>{e.name}</option>
                        ))}
                    </optgroup>
                  ))}
                  <option value={OTHER}>Other (type a name)</option>
                </select>
                <button type="button" className="link" aria-label="Remove exercise" onClick={() => {
                  setEdited(true);
                  setEntries(entries.filter((_, i) => i !== index));
                }}>
                  Remove
                </button>
              </div>
              {p && !isCardio(entry) && (
                <div className="hint">
                  <span className="muted small">{loadHint(p)}</span>
                  {canUse && (
                    <button type="button" className="link quiet" onClick={() => applySuggestion(index, p)}>
                      Use {p.suggested_weight_kg} kg
                    </button>
                  )}
                </div>
              )}
              {entry.custom && (
                <input aria-label="Exercise name" placeholder="Exercise name" value={entry.name} maxLength={80} onChange={(e) => update(index, { name: e.target.value })} />
              )}
              {isCardio(entry) && entry.segments.length > 0 ? (
                <Segments entry={entry} onChange={(segments) => update(index, { segments })} />
              ) : isCardio(entry) ? (
                <div className="row even">
                  <input aria-label="Minutes" placeholder="Minutes" {...decimal} value={entry.minutes} onChange={(e) => update(index, { minutes: e.target.value })} />
                  <input aria-label="Distance in km" placeholder="km (optional)" {...decimal} value={entry.km} onChange={(e) => update(index, { km: e.target.value })} />
                </div>
              ) : (
                <>
                  {entry.sets.length > 0 && (
                    <div className="set-row muted small" aria-hidden="true">
                      <span />
                      <span>kg</span>
                      <span>reps</span>
                      <span />
                    </div>
                  )}
                  {entry.sets.map((set, setIndex) => (
                    <div key={setIndex} className="set-row">
                      <span className="muted small">Set {setIndex + 1}</span>
                      <Stepper
                        label={`Set ${setIndex + 1} kg`}
                        unit="kg"
                        step={KG_STEP}
                        decimal
                        value={set.kg}
                        onChange={(kg) => update(index, { sets: entry.sets.map((s, i) => (i === setIndex ? { ...s, kg } : s)) })}
                      />
                      <Stepper
                        label={`Set ${setIndex + 1} reps`}
                        unit="reps"
                        step={1}
                        value={set.reps}
                        onChange={(reps) => update(index, { sets: entry.sets.map((s, i) => (i === setIndex ? { ...s, reps } : s)) })}
                      />
                      <button
                        type="button"
                        className="link"
                        aria-label={`Remove set ${setIndex + 1}`}
                        onClick={() => update(index, { sets: entry.sets.filter((_, i) => i !== setIndex) })}
                      >
                        ×
                      </button>
                    </div>
                  ))}
                  <button
                    type="button"
                    className="link quiet"
                    onClick={() => {
                      const previous = entry.sets[entry.sets.length - 1];
                      update(index, { sets: [...entry.sets, previous ? { ...previous } : { kg: "", reps: "" }] });
                    }}
                  >
                    + Add set
                  </button>
                </>
              )}
            </div>
            );
          })}
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setEdited(true);
              setEntries([...entries, blankEntry()]);
            }}
          >
            Add exercise
          </button>
          <p className="muted small">0 kg is bodyweight. Cardio takes minutes and, if you like, km.</p>
          <div className="row">
            <input aria-label="Date" type="date" value={performedOn} onChange={(e) => setPerformedOn(e.target.value)} required />
            <input aria-label="Notes" placeholder="Notes" value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <button type="submit" disabled={saving}>
            {saving ? "Saving…" : "Log workout"}
          </button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </form>
  );
}
