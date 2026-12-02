"use client";

import { useCallback, useEffect, useState } from "react";

// Mirror BodyPart, Workout, Split and ExerciseProgress in app/body/workouts.py.
const BODY_PARTS = ["chest", "back", "shoulders", "biceps", "triceps", "legs", "core"] as const;
type BodyPart = (typeof BODY_PARTS)[number];
type WorkoutSet = { weight_kg: number; reps: number };
type Workout = {
  id: string;
  performed_on: string;
  body_parts: BodyPart[];
  exercises: { name: string; sets: WorkoutSet[] }[];
  notes: string | null;
};
type Split = { body_parts: BodyPart[]; last_performed_on: string | null; log: string };
type ExerciseProgress = {
  name: string;
  sessions: number;
  last_performed_on: string;
  last_top_weight_kg: number;
  last_volume_kg: number;
  previous_top_weight_kg: number | null;
  best_top_weight_kg: number;
};

type Data =
  | { state: "loading" }
  | { state: "ready"; workouts: Workout[]; splits: Record<string, Split>; progress: ExerciseProgress[] }
  | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadBody(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/body/workouts", "/v1/body/splits", "/v1/body/workouts/progress"].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [workouts, splits, progress] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", workouts, splits, progress };
  } catch {
    return { state: "unavailable" };
  }
}

// Mirrors split_label in app/body/workouts.py.
function splitLabel(parts: BodyPart[]): string {
  return BODY_PARTS.filter((part) => parts.includes(part))
    .map((part) => part[0].toUpperCase() + part.slice(1))
    .join(" + ");
}

// Same format the log is written in, so an entry can be copied back into the form.
function formatSets(sets: WorkoutSet[]): string {
  const groups: { set: WorkoutSet; count: number }[] = [];
  for (const set of sets) {
    const last = groups[groups.length - 1];
    if (last && last.set.weight_kg === set.weight_kg && last.set.reps === set.reps) last.count += 1;
    else groups.push({ set, count: 1 });
  }
  return groups.map(({ set, count }) => `${set.weight_kg}x${set.reps}${count > 1 ? `x${count}` : ""}`).join(", ");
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
          <WorkoutForm splits={data.splits} onSaved={refresh} />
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
                      {exercise.name}: {formatSets(exercise.sets)}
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

function WorkoutForm({ splits, onSaved }: { splits: Record<string, Split>; onSaved: () => void }) {
  const [parts, setParts] = useState<BodyPart[]>([]);
  const [other, setOther] = useState(false);
  const [performedOn, setPerformedOn] = useState(today);
  const [log, setLog] = useState("");
  const [prefilled, setPrefilled] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  // Start from the last workout of the same split, unless the log has been edited.
  function choose(nextParts: BodyPart[]) {
    setParts(nextParts);
    const start = splits[splitLabel(nextParts)]?.log ?? "";
    if (log === prefilled) {
      setLog(start);
      setPrefilled(start);
    }
  }

  function toggle(part: BodyPart) {
    choose(parts.includes(part) ? parts.filter((p) => p !== part) : [...parts, part]);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (parts.length === 0) {
      setError("Choose what you trained.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const response = await fetch("/v1/body/workouts", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ performed_on: performedOn, body_parts: parts, log, notes: notes || null }),
      });
      if (response.ok) {
        setParts([]);
        setOther(false);
        setLog("");
        setPrefilled("");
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
          {prefilled && log === prefilled && (
            <p className="muted small">From your last {selected} workout ({splits[selected]?.last_performed_on}). Edit what changed.</p>
          )}
          <textarea
            aria-label="Workout"
            rows={6}
            placeholder={"Bench press: 60x8x3, 65x6\nDips: 0x12x3"}
            value={log}
            onChange={(e) => setLog(e.target.value)}
            required
          />
          <p className="muted small">One exercise per line: kg x reps, add x sets to repeat; 0 kg is bodyweight.</p>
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
