"use client";

import { useCallback, useEffect, useState } from "react";

// Mirror Workout and ExerciseProgress in app/body/workouts.py.
type WorkoutSet = { weight_kg: number; reps: number };
type Workout = {
  id: string;
  performed_on: string;
  exercises: { name: string; sets: WorkoutSet[] }[];
  notes: string | null;
};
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
  | { state: "ready"; workouts: Workout[]; progress: ExerciseProgress[] }
  | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadBody(): Promise<Data> {
  try {
    const [workouts, progress] = await Promise.all([
      fetch("/v1/body/workouts", { credentials: "same-origin" }),
      fetch("/v1/body/workouts/progress", { credentials: "same-origin" }),
    ]);
    if (workouts.ok && progress.ok) return { state: "ready", workouts: await workouts.json(), progress: await progress.json() };
    return { state: "unavailable", requestId: (await errorOf(workouts.ok ? progress : workouts)).request_id };
  } catch {
    return { state: "unavailable" };
  }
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
      <h2>Body</h2>
      <WorkoutForm onSaved={refresh} />
      {data.state === "loading" && <p className="muted">Loading…</p>}
      {data.state === "unavailable" && (
        <>
          <p className="muted">Workouts are unavailable right now.</p>
          {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
        </>
      )}
      {data.state === "ready" && (
        <>
          <h3>Progress</h3>
          {data.progress.length === 0 ? (
            <p className="muted">No workouts logged yet.</p>
          ) : (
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
          )}
          {data.workouts.length > 0 && <h3>History</h3>}
          {data.workouts.map((workout) => (
            <div key={workout.id} className="workout">
              <div className="workout-head">
                <strong>{workout.performed_on}</strong>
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
        </>
      )}
    </section>
  );
}

function WorkoutForm({ onSaved }: { onSaved: () => void }) {
  const [performedOn, setPerformedOn] = useState(today);
  const [log, setLog] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const response = await fetch("/v1/body/workouts", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ performed_on: performedOn, log, notes: notes || null }),
      });
      if (response.ok) {
        setLog("");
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

  return (
    <form className="stack" onSubmit={submit}>
      <label htmlFor="performed-on">Date</label>
      <input id="performed-on" type="date" value={performedOn} onChange={(e) => setPerformedOn(e.target.value)} required />
      <label htmlFor="log">Workout</label>
      <textarea
        id="log"
        rows={4}
        placeholder={"Bench press: 60x8x3, 65x6\nPull-up: 0x10x3"}
        value={log}
        onChange={(e) => setLog(e.target.value)}
        required
      />
      <p className="muted small">One exercise per line. Sets as kg x reps, add x sets to repeat; 0 kg is bodyweight.</p>
      <label htmlFor="notes">Notes</label>
      <input id="notes" value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} />
      <button type="submit" disabled={saving}>
        {saving ? "Saving…" : "Log workout"}
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
