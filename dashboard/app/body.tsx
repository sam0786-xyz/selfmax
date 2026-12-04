"use client";

import { useCallback, useEffect, useState } from "react";

// Mirror BodyPart, Exercise, Workout, Split and ExerciseProgress in app/body/workouts.py, and CatalogueEntry in app/body/exercises.py.
const BODY_PARTS = ["chest", "back", "shoulders", "biceps", "triceps", "legs", "core", "cardio"] as const;
type BodyPart = (typeof BODY_PARTS)[number];
type WorkoutSet = { weight_kg: number; reps: number };
type Exercise = { name: string; sets: WorkoutSet[]; minutes: number | null; distance_km: number | null };
type Workout = {
  id: string;
  performed_on: string;
  body_parts: BodyPart[];
  exercises: Exercise[];
  notes: string | null;
};
type Split = { body_parts: BodyPart[]; last_performed_on: string | null; log: string; exercises: Exercise[] };
type CatalogueEntry = { name: string; body_part: BodyPart; kind: "strength" | "cardio" };
type ExerciseProgress = {
  name: string;
  sessions: number;
  last_performed_on: string;
  last_top_weight_kg: number;
  last_volume_kg: number;
  previous_top_weight_kg: number | null;
  best_top_weight_kg: number;
  last_top_reps: number[];
  suggestion: "increase" | "keep" | "decrease" | null;
  suggested_weight_kg: number | null;
};

type Data =
  | { state: "loading" }
  | { state: "ready"; workouts: Workout[]; splits: Record<string, Split>; progress: ExerciseProgress[]; catalogue: CatalogueEntry[] }
  | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadBody(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/body/workouts", "/v1/body/splits", "/v1/body/workouts/progress", "/v1/body/exercises"].map((url) =>
        fetch(url, { credentials: "same-origin" }),
      ),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [workouts, splits, progress, catalogue] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", workouts, splits, progress, catalogue };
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
function formatSets(exercise: Exercise): string {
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

function loadHint(p: ExerciseProgress): string {
  const last = `Last: ${p.last_top_weight_kg} kg × ${p.last_top_reps.join(", ")}`;
  if (p.suggestion === "increase") return `${last}. Every set reached ${TARGET_REPS}: go up to ${p.suggested_weight_kg} kg.`;
  if (p.suggestion === "decrease") return `${last}. Too heavy for now: drop to ${p.suggested_weight_kg} kg and build back up.`;
  if (p.suggestion === "keep") return `${last}. Stay at ${p.suggested_weight_kg} kg until every set reaches ${TARGET_REPS}.`;
  return `${last}. Bodyweight: aim for more reps.`;
}

function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

export function BodyCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const refresh = useCallback(() => loadBody().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function remove(workout: Workout) {
    if (!window.confirm(`Delete the workout from ${workout.performed_on}?`)) return;
    await fetch(`/v1/body/workouts/${workout.id}`, { method: "DELETE", credentials: "same-origin" });
    refresh();
  }

  return (
    <section className="card">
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
          <WorkoutForm splits={data.splits} catalogue={data.catalogue} progress={data.progress} workouts={data.workouts} onSaved={refresh} />
          {data.progress.length > 0 && (
            <details>
              <summary>Progress</summary>
              <ul className="rows">
                {data.progress.map((p) => (
                  <li key={p.name}>
                    <span>{p.name}</span>
                    <span>
                      {p.last_top_weight_kg} kg
                      {p.previous_top_weight_kg !== null && p.last_top_weight_kg !== p.previous_top_weight_kg && (
                        <span className="muted"> (was {p.previous_top_weight_kg})</span>
                      )}
                      <span className="muted small"> · best {p.best_top_weight_kg} · {p.sessions}×</span>
                      {p.suggestion && p.suggestion !== "keep" && (
                        <span className="small accent"> · next {p.suggested_weight_kg} kg</span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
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
  );
}

// One exercise in the form; numbers stay as typed until saved.
type Entry = { name: string; custom: boolean; sets: { kg: string; reps: string }[]; minutes: string; km: string };
const OTHER = "__other";
const blankSets = (count: number) => Array.from({ length: count }, () => ({ kg: "", reps: "" }));
const blankEntry = (): Entry => ({ name: "", custom: false, sets: blankSets(3), minutes: "", km: "" });

function fromExercise(exercise: Exercise, known: Set<string>): Entry {
  return {
    name: exercise.name,
    custom: !known.has(exercise.name),
    sets: exercise.sets.map((s) => ({ kg: String(s.weight_kg), reps: String(s.reps) })),
    minutes: exercise.minutes === null ? "" : String(exercise.minutes),
    km: exercise.distance_km === null ? "" : String(exercise.distance_km),
  };
}

function WorkoutForm({
  splits,
  catalogue,
  progress,
  workouts,
  onSaved,
}: {
  splits: Record<string, Split>;
  catalogue: CatalogueEntry[];
  progress: ExerciseProgress[];
  workouts: Workout[];
  onSaved: () => void;
}) {
  const [parts, setParts] = useState<BodyPart[]>([]);
  const [other, setOther] = useState(false);
  const [performedOn, setPerformedOn] = useState(today);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [edited, setEdited] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const kinds = new Map(catalogue.map((e) => [e.name, e.kind]));
  // Names logged before that are not in the list, so their progress carries on.
  const known = new Set([...catalogue.map((e) => e.name), ...progress.map((p) => p.name)]);
  const isCardio = (entry: Entry) => kinds.get(entry.name) === "cardio" || (entry.sets.length === 0 && entry.minutes !== "");

  // Start from the last workout of the same split, unless the form has been edited.
  function choose(nextParts: BodyPart[]) {
    setParts(nextParts);
    if (edited) return;
    const last = splits[splitLabel(nextParts)]?.exercises ?? [];
    setEntries(last.length > 0 ? last.map((e) => fromExercise(e, known)) : [blankEntry()]);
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
    update(index, {
      name: value,
      custom: false,
      sets: cardio ? [] : entry.sets.length > 0 ? entry.sets : blankSets(3),
      minutes: cardio ? entry.minutes : "",
      km: cardio ? entry.km : "",
    });
  }

  function toExercise(entry: Entry): Exercise | string {
    const name = entry.name.trim();
    if (!name) return "Choose an exercise for each row, or remove the empty ones.";
    if (isCardio(entry)) {
      if (!entry.minutes) return `${name}: enter the minutes.`;
      return { name, sets: [], minutes: Number(entry.minutes), distance_km: entry.km ? Number(entry.km) : null };
    }
    const sets = entry.sets.filter((s) => s.kg !== "" || s.reps !== "");
    if (sets.length === 0 || sets.some((s) => s.kg === "" || s.reps === "")) return `${name}: enter kg and reps for each set (0 kg for bodyweight).`;
    return { name, sets: sets.map((s) => ({ weight_kg: Number(s.kg), reps: Number(s.reps) })), minutes: null, distance_km: null };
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
        .filter((name) => !kinds.has(name)),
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
          {!edited && last?.last_performed_on && entries.length > 0 && (
            <p className="muted small">From your last {selected} workout ({last.last_performed_on}). Change what&apos;s different.</p>
          )}
          {entries.map((entry, index) => {
            const p = entry.name ? progressByKey.get(exerciseKey(entry.name)) : undefined;
            const canUse =
              p?.suggestion === "increase" || p?.suggestion === "decrease"
                ? entry.sets.some((s) => Number(s.kg) === p.last_top_weight_kg)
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
              {isCardio(entry) ? (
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
                      <input
                        aria-label={`Set ${setIndex + 1} kg`}
                        placeholder="kg"
                        {...decimal}
                        value={set.kg}
                        onChange={(e) => update(index, { sets: entry.sets.map((s, i) => (i === setIndex ? { ...s, kg: e.target.value } : s)) })}
                      />
                      <input
                        aria-label={`Set ${setIndex + 1} reps`}
                        placeholder="reps"
                        inputMode="numeric"
                        value={set.reps}
                        onChange={(e) => update(index, { sets: entry.sets.map((s, i) => (i === setIndex ? { ...s, reps: e.target.value } : s)) })}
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
