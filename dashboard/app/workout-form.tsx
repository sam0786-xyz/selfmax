"use client";

import { useEffect, useRef, useState } from "react";

import {
  BODY_PARTS,
  BodyPart,
  CatalogueEntry,
  DayPlan,
  errorOf,
  Exercise,
  exerciseKey,
  ExerciseProgress,
  loadHint,
  Segment,
  Session,
  TrainingProfile,
  WorkoutSet,
  Effort,
  Split,
  splitLabel,
  today,
  Workout,
} from "./workouts";

import { Elapsed, Stepper, RestTimer, ExercisePicker } from "./workout-controls";

// One exercise in the form; numbers stay as typed until saved.
type SegmentEntry = { minutes: string; speed: string; incline: string };
// target is the planned reps ("10", "8–12"), shown until you enter yours.
type SetEntry = { kind?: WorkoutSet["kind"]; kg: string; reps: string; target: string };
type Entry = {
  effort?: Effort | null;
  name: string;
  cardio: boolean;
  carried: boolean; // minutes filled in from last time and not confirmed yet, so not saved by itself
  sets: SetEntry[];
  minutes: string;
  km: string;
  segments: SegmentEntry[];
};
const KG_STEP = 2.5; // matches STEP_KG in app/body/workouts.py
const blankSets = (count: number) => Array.from({ length: count }, () => ({ kg: "", reps: "", target: "" }));
const blankEntry = (): Entry => ({ name: "", cardio: false, carried: false, sets: blankSets(3), minutes: "", km: "", segments: [] });
const blankSegment = (): SegmentEntry => ({ minutes: "", speed: "", incline: "" });
// A treadmill session is logged in segments, as you change the speed and incline.
const segmented = (name: string) => name.toLowerCase().includes("treadmill");
const toSegmentEntry = (s: Segment): SegmentEntry => ({
  minutes: String(s.minutes),
  speed: s.speed_kmh === null ? "" : String(s.speed_kmh),
  incline: s.incline_pct === null ? "" : String(s.incline_pct),
});

// A planned exercise with its planned sets, the weight filled in and the reps left to enter.
function fromPlan(plan: DayPlan): Entry[] {
  return plan.exercises.map((e) => ({
    name: e.name,
    cardio: false,
    carried: false,
    sets: e.sets.map((s) => ({ kg: s.weight_kg === null ? "" : String(s.weight_kg), reps: "", target: s.reps, kind: s.kind })),
    minutes: "",
    km: "",
    segments: [],
  }));
}

// An exercise from last time: its weights with the reps left to enter, or its minutes to confirm.
function fromExercise(exercise: Exercise): Entry {
  return {
    name: exercise.name,
    effort: exercise.effort,
    cardio: exercise.minutes !== null,
    carried: exercise.minutes !== null,
    sets: exercise.sets.map((s) => ({ kg: String(s.weight_kg), reps: "", target: String(s.reps), kind: s.kind })),
    minutes: exercise.minutes === null ? "" : String(exercise.minutes),
    km: exercise.distance_km === null ? "" : String(exercise.distance_km),
    segments: (exercise.segments ?? []).map(toSegmentEntry),
  };
}

// The workout being entered, kept on this phone until it is finished: switching tabs, a reload or a
// dead spot in the gym loses nothing. The finished sets are also saved to the server as you go.
type Draft = {
  id: string;
  session?: Session;
  active?: number | null;
  startedAt?: number;
  pausedAt?: number;
  revision?: number;
  original: string | null; // an earlier workout being edited, as it was, to undo the changes
  parts: BodyPart[];
  other: boolean;
  performedOn: string;
  entries: Entry[];
  planned: DayPlan | null;
  edited: boolean;
  notes: string;
  progress: ExerciseProgress[]; // as it was before this workout, so "Last:" stays last time
  touchedAt: number;
  restUntil: number | null;
  saved: boolean; // the server has everything in it that can be saved
};
const DRAFT = "selfmax.workout-draft";
const AUTOSAVE_MS = 1500;
const RETRY_MS = 15000;
const IDLE_MS = 6 * 3600 * 1000; // a workout left this long is over, so it finishes by itself
const idle = (touchedAt: number) => Date.now() - touchedAt > IDLE_MS;

export function loadDraft(): Draft | null {
  try {
    return JSON.parse(localStorage.getItem(DRAFT) ?? "null");
  } catch {
    return null;
  }
}

function storeDraft(draft: Draft | null): boolean {
  try {
    if (draft) localStorage.setItem(DRAFT, JSON.stringify(draft));
    else localStorage.removeItem(DRAFT);
  } catch {
    return false;
  }
  return true;
}

export const hasDraft = () => loadDraft() !== null;

// Put a logged workout in the draft, for the form to open.
export function openForEditing(workout: Workout) {
  const { performed_on, body_parts, exercises, notes } = workout;
  storeDraft({
    id: workout.id,
    original: workout.status === "finished" ? JSON.stringify({ performed_on, body_parts, exercises, notes }) : null,
    session: workout.session,
    revision: workout.revision,
    startedAt: Date.now() - workout.session.duration_seconds * 1000,
    parts: body_parts,
    other: false,
    performedOn: performed_on,
    entries: exercises.map((e) => {
      const entry = fromExercise(e);
      return { ...entry, carried: false, sets: entry.sets.map((s) => ({ ...s, reps: s.target })) };
    }),
    planned: null,
    edited: true,
    notes: notes ?? "",
    progress: [], // "last time" would be the workouts after it
    touchedAt: Date.now(),
    restUntil: null,
    saved: true,
  });
}

const newId = () => crypto.randomUUID().replaceAll("-", "");
const typed = (value: string) => value !== "" && value !== "0";
const amount = (value: string) => value !== "" && Number(value) >= 0;
const setDone = (s: SetEntry) => amount(s.kg) && Number.isInteger(Number(s.reps)) && Number(s.reps) > 0;
const entryDone = (e: Entry) => (e.cardio ? !e.carried && toExercise(e).exercise !== null : e.sets.length > 0 && e.sets.every(setDone));

// What can be saved of an entry now (null if nothing is finished), and what is wrong with the rest.
// A planned set without reps is not done yet, not a mistake.
function toExercise(entry: Entry): { exercise: Exercise | null; problem: string } {
  const name = entry.name.trim();
  const blank = { name, effort: entry.effort ?? null, sets: [], minutes: null, distance_km: null, segments: [] };
  if (!name) {
    const filled = typed(entry.minutes) || entry.sets.some((s) => typed(s.reps)) || entry.segments.some((g) => typed(g.minutes));
    return { exercise: null, problem: filled ? "Choose the exercise." : "" };
  }
  if (entry.cardio && entry.segments.length > 0) {
    const started = entry.segments.filter((g) => typed(g.minutes) || typed(g.speed));
    const done = started.filter((g) => Number(g.minutes) > 0 && (!g.speed || Number(g.speed) > 0) && (!g.incline || amount(g.incline)));
    const segments = done.map((g) => ({
      minutes: Number(g.minutes),
      speed_kmh: g.speed ? Number(g.speed) : null,
      incline_pct: g.incline ? Number(g.incline) : null,
    }));
    return {
      // The server works out the distance from the segments' speeds.
      exercise: segments.length > 0 ? { ...blank, minutes: segments.reduce((sum, g) => sum + g.minutes, 0), segments } : null,
      problem: done.length < started.length ? `${name}: each segment needs minutes, and numbers only.` : "",
    };
  }
  if (entry.cardio) {
    const ok = Number(entry.minutes) > 0 && (!entry.km || Number(entry.km) > 0);
    return {
      exercise: ok ? { ...blank, minutes: Number(entry.minutes), distance_km: entry.km ? Number(entry.km) : null } : null,
      problem: !ok && (typed(entry.minutes) || typed(entry.km)) ? `${name}: enter the minutes, and numbers only.` : "",
    };
  }
  const wrong = entry.sets.findIndex((s) => !setDone(s) && (typed(s.reps) || (s.kg !== "" && !amount(s.kg))));
  const sets = entry.sets.filter(setDone).map((s) => ({ weight_kg: Number(s.kg), reps: Number(s.reps), kind: s.kind }));
  return {
    exercise: sets.length > 0 ? { ...blank, sets } : null,
    problem: wrong >= 0 ? `${name}, set ${wrong + 1}: enter kg (0 for bodyweight) and whole reps.` : "",
  };
}

type SaveStatus =
  { kind: "idle" } | { kind: "saving" } | { kind: "saved"; at: number } | { kind: "failed"; body: string; message: string; retry: boolean };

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
          <input
            aria-label={`Segment ${i + 1} minutes`}
            placeholder="min"
            {...decimal}
            value={g.minutes}
            onChange={(e) => set(i, { minutes: e.target.value })}
          />
          <input
            aria-label={`Segment ${i + 1} speed in km/h`}
            placeholder="km/h"
            {...decimal}
            value={g.speed}
            onChange={(e) => set(i, { speed: e.target.value })}
          />
          <input
            aria-label={`Segment ${i + 1} incline in %`}
            placeholder="%"
            {...decimal}
            value={g.incline}
            onChange={(e) => set(i, { incline: e.target.value })}
          />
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

const DEFAULT_REST = 120; // seconds, for names not in the list
const RECENT = 8;

// While a workout is open: one exercise unfolded at a time, the others one line each.
export function WorkoutForm({
  preset,
  profile,
  splits,
  catalogue,
  progress,
  workouts,
  onFocus,
  onClosed,
}: {
  preset: DayPlan | null;
  profile: TrainingProfile;
  splits: Record<string, Split>;
  catalogue: CatalogueEntry[];
  progress: ExerciseProgress[];
  workouts: Workout[]; // newest first
  onFocus: (focus: boolean) => void;
  onClosed: (finished: string | null) => void; // remounts the form
}) {
  const [draft] = useState(loadDraft); // a workout still open from before
  const [startedAt, setStartedAt] = useState(() => {
    const now = Date.now();
    return (draft?.startedAt ?? now) + (draft?.pausedAt && !idle(draft.touchedAt) ? Math.max(0, now - draft.pausedAt) : 0);
  });
  const rev = useRef(draft?.revision ?? 0);
  const [local, setLocal] = useState(true);
  const [closing, setClosing] = useState(false);
  const [session, setSession] = useState<Session>(
    () =>
      draft?.session ?? {
        short: preset?.short ?? false,
        planned_sets: 0,
        duration_seconds: 0,
        energy: null,
        sleep_hours: null,
        sore: false,
      },
  );
  const [id] = useState(() => draft?.id ?? newId());
  const original = draft?.original ?? null;
  const [parts, setParts] = useState<BodyPart[]>(draft?.parts ?? preset?.body_parts ?? []);
  const [other, setOther] = useState(draft?.other ?? false);
  const [choosing, setChoosing] = useState(parts.length === 0); // the group chips are shown
  const [performedOn, setPerformedOn] = useState(() => draft?.performedOn ?? today());
  const [entries, setEntries] = useState<Entry[]>(() => draft?.entries ?? (preset ? fromPlan(preset) : []));
  const [active, setActive] = useState<number | null>(() => (draft?.active !== undefined ? draft.active : original ? 0 : firstOpen(entries))); // the unfolded exercise
  const [swapping, setSwapping] = useState(false); // the active exercise is being replaced
  const [planned, setPlanned] = useState<DayPlan | null>(draft ? draft.planned : preset); // the plan the entries came from
  const request = useRef(0); // only the latest group's plan is used
  const [edited, setEdited] = useState(draft?.edited ?? false); // the exercises, so a plan no longer replaces them
  const [notes, setNotes] = useState(draft?.notes ?? "");
  const [touchedAt, setTouchedAt] = useState<number | null>(draft?.touchedAt ?? (preset ? Date.now() : null)); // anything entered: null means nothing to keep
  const [before, setBefore] = useState<ExerciseProgress[] | null>(draft?.progress ?? null);
  const [restUntil, setRestUntil] = useState<number | null>(draft?.restUntil ?? null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState<SaveStatus>({ kind: "idle" });
  const focus = parts.length > 0 || other || touchedAt !== null;

  useEffect(() => onFocus(focus), [focus, onFocus]);

  // Clearing the last set also clears the remote draft, without finishing it.
  function collect(list: Entry[]) {
    const results = list.filter((e) => !e.carried).map(toExercise);
    const exercises = results.flatMap((r) => (r.exercise ? [r.exercise] : []));
    const body =
      parts.length > 0 && (exercises.length > 0 || rev.current > 0)
        ? JSON.stringify({
            performed_on: performedOn,
            body_parts: parts,
            exercises,
            notes: notes || null,
            session: { ...session, planned_sets: session.planned_sets || planned?.exercises.reduce((n, e) => n + e.sets.length, 0) || 0 },
          })
        : null;
    return { exercises, body, problem: results.find((r) => r.problem)?.problem ?? "" };
  }
  const { exercises: finished, body, problem } = collect(entries);
  const synced = useRef(draft?.saved ? body : null); // what the server has
  const queue = useRef<Promise<unknown>>(Promise.resolve()); // one request at a time, so an older save never lands last
  const saved = body === null || body === synced.current;

  function enqueue(work: () => Promise<boolean>): Promise<boolean> {
    const result = queue.current.then(work);
    queue.current = result;
    return result;
  }

  function send(next: string, finish = false): Promise<boolean> {
    return enqueue(async () => {
      if (!finish && next === synced.current) {
        setStatus({ kind: "saved", at: Date.now() });
        return true;
      }
      const payload = JSON.parse(next);
      const end = touchedAt !== null && idle(touchedAt) ? touchedAt : Date.now(); // not the hours since you left
      if (!original) payload.session.duration_seconds = Math.max(0, Math.floor((end - startedAt) / 1000));
      payload.status = finish ? "finished" : "draft";
      rev.current = Math.max(Date.now(), rev.current + 1);
      payload.revision = rev.current;
      setStatus({ kind: "saving" });
      try {
        const response = await fetch(`/v1/body/workouts/${id}`, {
          method: "PUT",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          keepalive: true, // finishes even if the app is closed
          signal: AbortSignal.timeout(30000),
        });
        if (response.ok) {
          synced.current = next;
          setStatus({ kind: "saved", at: Date.now() });
          return true;
        }
        const message = (await errorOf(response)).message ?? "Could not save the workout.";
        setStatus({ kind: "failed", body: next, message, retry: response.status >= 500 });
      } catch {
        setStatus({ kind: "failed", body: next, message: "No connection.", retry: true });
      }
      return false;
    });
  }

  function touch() {
    if (touchedAt === null) setStartedAt(Date.now());
    setTouchedAt(Date.now());
    setBefore((current) => current ?? progress);
    setError("");
  }

  function close(finishedId: string | null = null) {
    leave.current = () => {};
    storeDraft(null);
    onClosed(finishedId);
  }

  // Keep the draft on every change, and save it shortly after the last one.
  useEffect(() => {
    if (touchedAt === null) return;
    const kept = {
      id,
      session,
      active,
      startedAt,
      revision: rev.current,
      original,
      parts,
      other,
      performedOn,
      entries,
      planned,
      edited,
      notes,
      touchedAt,
      restUntil,
      saved,
    };
    setLocal(storeDraft({ ...kept, progress: before ?? progress }));
    if (closing || original) return;
    if (body === null || saved || status.kind === "saving") return;
    if (status.kind === "failed" && !status.retry && status.body === body) return; // refused: wait for a change
    const timer = setTimeout(() => send(body), status.kind === "failed" ? RETRY_MS : AUTOSAVE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [parts, other, performedOn, entries, planned, edited, notes, touchedAt, restUntil, status, session, active, closing]);

  // Flush pending draft changes before navigating. A workout you forgot to finish is finished here.
  const leave = useRef(() => {});
  leave.current = () => {
    if (touchedAt === null) {
      if (performedOn !== today()) setPerformedOn(today());
    } else if (idle(touchedAt) && !original && !closing && !problem && (finished.length > 0 || body === null)) {
      if (finished.length > 0 && body !== null) complete(body);
      else close();
    } else if (body !== null && !saved && !original && !closing) send(body);
  };
  useEffect(() => {
    const run = () => leave.current();
    document.addEventListener("visibilitychange", run);
    window.addEventListener("pagehide", run);
    window.addEventListener("online", run);
    run();
    return () => {
      document.removeEventListener("visibilitychange", run);
      window.removeEventListener("pagehide", run);
      window.removeEventListener("online", run);
      run();
    };
  }, []);

  // Fill in the plan for the chosen group, unless the form has been edited. Without a plan
  // (cardio only, or offline) start from the last workout of the same split.
  async function choose(nextParts: BodyPart[]) {
    setParts(nextParts);
    if (edited) return;
    touch();
    const id = ++request.current;
    const last = splits[splitLabel(nextParts)]?.exercises ?? [];
    let plan: DayPlan | null = null;
    if (nextParts.length > 0) {
      try {
        const response = await fetch(`/v1/body/training?${nextParts.map((p) => `parts=${p}`).join("&")}`, { credentials: "same-origin" });
        if (response.ok) plan = await response.json();
      } catch {
        // offline: the last workout below
      }
    }
    if (id !== request.current) return;
    const usable = plan && !plan.rest && plan.exercises.length > 0 ? plan : null;
    setPlanned(usable);
    setEntries(usable ? fromPlan(usable) : last.length > 0 ? last.map(fromExercise) : [blankEntry()]);
    setActive(0);
  }

  function toggle(part: BodyPart) {
    choose(parts.includes(part) ? parts.filter((p) => p !== part) : [...parts, part]);
  }

  function change(next: Entry[]) {
    request.current++;
    touch();
    setEdited(true);
    setEntries(next);
  }

  function update(index: number, changes: Partial<Entry>) {
    change(entries.map((entry, i) => (i === index ? { ...entry, carried: false, ...changes } : entry)));
  }

  const listed = new Map(catalogue.map((e) => [e.name, e]));

  // Finishing a set today starts the rest before the next one.
  function updateSets(index: number, sets: SetEntry[]) {
    const old = entries[index].sets;
    if (sets.length === old.length && sets.some((s, i) => setDone(s) && !setDone(old[i]))) startRest(index, sets);
    update(index, { sets });
  }

  function startRest(index: number, sets: SetEntry[]) {
    const more = !sets.every(setDone) || entries.some((e, i) => i !== index && !entryDone(e));
    if (more && performedOn === today()) {
      setRestUntil(
        Date.now() + (profile.lifts[exerciseKey(entries[index].name)]?.rest || listed.get(entries[index].name)?.rest_seconds || DEFAULT_REST) * 1000,
      );
    }
  }

  const changeSet = (index: number, i: number, changes: Partial<SetEntry>) =>
    updateSets(
      index,
      entries[index].sets.map((s, j) => (j === i ? { ...s, ...changes } : s)),
    );

  // One tap logs a set as planned. For a range that is last time's reps at the same weight, or the
  // low end. Reps already entered are never changed: the tap then only restarts the rest.
  function tick(index: number, i: number, p: ExerciseProgress | undefined) {
    const set = entries[index].sets[i];
    if (setDone(set)) return startRest(index, entries[index].sets);
    const repeat =
      set.target.includes("–") &&
      p &&
      Number(set.kg) === p.last_top_weight_kg &&
      p.last_top_reps[0] >= parseInt(set.target, 10) &&
      p.last_top_reps[0] <= Number(set.target.split("–")[1]);
    changeSet(index, i, { reps: repeat ? String(p.last_top_reps[0]) : String(parseInt(set.target, 10)) });
  }

  function unfold(index: number | null) {
    setActive(index);
    setSwapping(false);
    if (index !== null)
      requestAnimationFrame(() =>
        document
          .querySelector(".exercise")
          ?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "start" }),
      );
  }

  function pick(index: number, name: string) {
    // Names you logged as minutes before (an old treadmill name, a sport) are cardio too.
    const known = listed.get(name)?.kind ?? (workouts.some((w) => w.exercises.some((e) => e.name === name && e.minutes !== null)) ? "cardio" : null);
    const cardio = known === null ? parts.every((part) => part === "cardio") : known === "cardio";
    const entry = entries[index];
    // A treadmill starts from your last treadmill session's segments, to change what differs.
    const lastSegments = workouts.flatMap((w) => w.exercises).find((e) => segmented(e.name) && e.segments?.length)?.segments ?? [];
    const p = progressByKey.get(exerciseKey(name));
    const kg = p ? String(p.suggested_weight_kg ?? p.last_top_weight_kg) : "";
    const done = entry.sets.filter(setDone);
    const remaining = entry.sets.filter((set) => !setDone(set));
    const preserve = done.length > 0 || (entry.cardio && !entry.carried && !!toExercise(entry).exercise);
    const replacement: Entry = {
      ...blankEntry(),
      name,
      cardio,
      carried: cardio && segmented(name) && lastSegments.length > 0,
      sets: cardio
        ? []
        : (remaining.length ? remaining : blankSets(3)).map((s) => ({
            ...s,
            kg,
            reps: "",
            target: p?.target_reps ?? "8–12",
            kind: "working",
          })),
      minutes: "",
      km: "",
      segments: cardio && segmented(name) ? (lastSegments.length > 0 ? lastSegments.map(toSegmentEntry) : [blankSegment()]) : [],
    };
    const next = [...entries];
    next.splice(index, 1, ...(preserve ? [{ ...entry, sets: done }] : []), replacement);
    change(next);
    unfold(index + Number(preserve));
  }

  async function complete(next: string) {
    setClosing(true);
    if (await send(next, true)) close(original ? null : id);
    else {
      setClosing(false);
      setError("Could not finish. Your workout is still open. Retry when connected.");
    }
  }

  function finish() {
    if (closing) return;
    if (problem) return setError(problem);
    if (!body || !finished.length) return setError("Enter a set or cardio minutes first.");
    const remaining = entries.reduce((n, e) => n + (e.cardio ? Number(!entryDone(e)) : e.sets.filter((s) => !setDone(s)).length), 0);
    const left = Math.max(remaining, JSON.parse(body).session.planned_sets - setCount);
    if (left && !window.confirm(`Finish without the ${left} unconfirmed sets or cardio entries?`)) return;
    complete(body);
  }

  async function discard() {
    if (!window.confirm(original ? "Put this workout back as it was?" : "Discard this workout? The sets saved so far are deleted too.")) return;
    if (original) return close();
    setClosing(true);
    setStatus({ kind: "saving" });
    const gone = await enqueue(async () => {
      const response = await fetch(`/v1/body/workouts/${id}`, { method: "DELETE", credentials: "same-origin" }).catch(() => null);
      return response !== null && (response.ok || response.status === 404); // 404: nothing was saved yet
    });
    if (gone) return close();
    setClosing(false);
    setStatus({ kind: "idle" });
    setError("That did not work. Try again when you are online.");
  }

  const setCount = finished.reduce((sum, e) => sum + e.sets.length, 0);
  const totalSets = entries.reduce((n, e) => n + e.sets.length, 0);
  const summary = `${finished.length} exercise${finished.length === 1 ? "" : "s"}${setCount > 0 ? `, ${setCount} set${setCount === 1 ? "" : "s"}` : ""}`;
  const time = (at: number) => new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  const waiting = entries.filter((e) => e.carried).map((e) => e.name);
  const statusText =
    status.kind === "failed" && !saved
      ? status.retry
        ? `${status.message} Kept on this phone; trying again soon.`
        : `Not saved: ${status.message}`
      : saved && waiting.length > 0
        ? `${waiting.join(", ")}: filled in from last time. Confirm to log it.`
        : body === null
          ? "Saves by itself as you go."
          : saved
            ? `Saved${status.kind === "saved" ? ` ${time(status.at)}` : ""} · ${summary}`
            : "Saving…";

  const selected = splitLabel(parts);
  const last = splits[selected];
  const progressByKey = new Map((before ?? progress).map((p) => [exerciseKey(p.name), p]));
  const decimal = { inputMode: "decimal" as const };

  // For the picker: names from this group's workouts first, then the chosen parts, then everything on a search.
  const used = new Set(entries.map((e) => e.name));
  const recent = [
    ...new Set(
      workouts
        .flatMap((w) => w.exercises.filter((e) => splitLabel(w.body_parts) === selected || parts.includes(listed.get(e.name)?.body_part as BodyPart)))
        .map((e) => e.name),
    ),
  ]
    .filter((name) => !used.has(name))
    .slice(0, RECENT);
  const groups = BODY_PARTS.filter((part) => parts.includes(part)).map((part) => ({
    label: splitLabel([part]),
    names: catalogue.filter((e) => e.body_part === part && !used.has(e.name) && !recent.includes(e.name)).map((e) => e.name),
  }));
  const own = [...new Set(workouts.flatMap((w) => w.exercises.map((e) => e.name)))].filter((name) => !listed.has(name));
  const all = [...own.map((name) => ({ name, part: "" })), ...catalogue.map((e) => ({ name: e.name, part: e.body_part }))];

  // Sets at last time's top weight move to the suggested weight; lighter warm-up sets stay.
  function applySuggestion(index: number, p: ExerciseProgress) {
    update(index, {
      sets: entries[index].sets.map((s) => (!setDone(s) && Number(s.kg) === p.last_top_weight_kg ? { ...s, kg: String(p.suggested_weight_kg) } : s)),
    });
  }

  function progressText(entry: Entry): string {
    if (entryDone(entry)) return "✓";
    if (entry.cardio) return "";
    return `${entry.sets.filter(setDone).length}/${entry.sets.length}`;
  }

  // The exercise to go to next: the first unfinished one after this, or before it.
  const following =
    active === null
      ? null
      : [...entries.keys()]
          .slice(active + 1)
          .concat([...entries.keys()].slice(0, active))
          .find((i) => !entryDone(entries[i]));

  const current = active !== null ? entries[active] : undefined;
  const nextEntry = current && !entryDone(current) ? current : following != null ? entries[following] : undefined;
  const nextSet = nextEntry?.sets.find((s) => !setDone(s));
  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        if (original || closing) return;
        if (problem) return setError(problem);
        if (!body || !finished.length) return setError("Enter a set or cardio minutes first.");
        send(body);
      }}
    >
      {focus && (
        <div className="section-head">
          <h2>{original ? `Edit ${selected}` : selected || "Choose what you train"}</h2>
          {parts.length > 0 && (
            <button type="button" className="link" onClick={() => setChoosing(!choosing)}>
              {choosing ? "Done" : "Change group"}
            </button>
          )}
        </div>
      )}
      {focus && !original && (
        <div className="section-head small">
          <span>{totalSets ? `${setCount} of ${totalSets} sets logged` : "Elapsed time"}</span>
          <Elapsed start={startedAt} />
        </div>
      )}
      {focus && !original && totalSets > 0 && (
        <div className="session-track" aria-hidden="true">
          {Array.from({ length: totalSets }, (_, i) => (
            <i key={i} className={i < setCount ? "logged" : ""} />
          ))}
        </div>
      )}
      {(choosing || parts.length === 0) && (
        <>
          {!focus && <span className="label">What did you train?</span>}
          <div className="chips">
            {Object.entries(splits).map(([label, split]) => (
              <button
                type="button"
                key={label}
                className={`chip${!other && selected === label ? " on" : ""}`}
                onClick={() => {
                  setOther(false);
                  setChoosing(false);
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
        </>
      )}

      {parts.length > 0 && (
        <>
          {planned && planned.label === selected ? (
            <details className="small muted">
              <summary>Session notes & logging tips</summary>
              <p>Tap ✓ to log the target or enter your actual reps. Use 0 kg for bodyweight. Tap a set type to mark a warm-up.</p>
              {planned.notes.map((note) => (
                <p key={note}>{note}</p>
              ))}
            </details>
          ) : (
            !edited &&
            last?.last_performed_on &&
            entries.length > 0 && (
              <p className="muted small">
                From your last {selected} workout ({last.last_performed_on}). Change what&apos;s different.
              </p>
            )
          )}
          {entries.map((entry, index) => {
            if (index !== active) {
              return (
                <button
                  type="button"
                  key={index}
                  className={`folded${entryDone(entry) ? " done" : ""}`}
                  aria-expanded={false}
                  onClick={() => unfold(index)}
                >
                  <span>{entry.name || "New exercise"}</span>
                  <span className="tabular">{progressText(entry)}</span>
                </button>
              );
            }
            const p = entry.name ? progressByKey.get(exerciseKey(entry.name)) : undefined;
            const canUse =
              p?.suggestion === "increase" || p?.suggestion === "decrease"
                ? entry.sets.some((s) => Number(s.kg) === p.last_top_weight_kg) && !entry.sets.some((s) => Number(s.kg) === p.suggested_weight_kg) // already planned at the new weight
                : false;
            const advice = planned?.exercises.find((e) => e.name === entry.name)?.note ?? (p && loadHint(p));
            const setting = profile.lifts[exerciseKey(entry.name)];
            const alternatives = planned?.exercises.find((e) => e.name === entry.name)?.alternatives?.filter((n) => !used.has(n)) ?? [];
            const picking = swapping || !entry.name;
            return (
              <div key={index} className="stack exercise">
                <div className="section-head">
                  <button type="button" className="fold" aria-expanded onClick={() => unfold(null)}>
                    {entry.name || "New exercise"}
                  </button>
                  <span className="links">
                    {entry.name && !swapping && (
                      <button type="button" className="link" onClick={() => setSwapping(true)}>
                        Swap
                      </button>
                    )}
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        if (toExercise(entry).exercise && !window.confirm("Remove this exercise and all its logged sets?")) return;
                        const rest = entries.filter((_, i) => i !== index);
                        change(rest);
                        unfold(firstOpen(rest));
                      }}
                    >
                      Remove
                    </button>
                  </span>
                </div>
                {picking ? (
                  <ExercisePicker
                    recent={recent}
                    groups={alternatives.length ? [{ label: "Same movement", names: alternatives }, ...groups] : groups}
                    all={all}
                    onPick={(name) => pick(index, name)}
                    onCancel={entry.name ? () => setSwapping(false) : null}
                  />
                ) : (
                  <>
                    {p && (
                      <p className="last-performance small">
                        Last time · {p.last_top_weight_kg} kg{p.assisted ? " assistance" : ""} × {p.last_top_reps.join(", ")}
                        {p.last_effort ? " · " + p.last_effort : ""}
                      </p>
                    )}
                    {setting?.setup && <p className="small">{setting.setup}</p>}
                    {entry.carried && (
                      <button type="button" className="secondary" onClick={() => update(index, {})}>
                        Confirm copied cardio
                      </button>
                    )}
                    {advice && !entry.cardio && (
                      <div className="hint">
                        <details className="small muted">
                          <summary>Why this target?</summary>
                          {advice}
                        </details>
                        {p && canUse && (
                          <button type="button" className="link quiet" onClick={() => applySuggestion(index, p)}>
                            Use {p.suggested_weight_kg} kg
                          </button>
                        )}
                      </div>
                    )}
                    {entry.cardio && entry.segments.length > 0 ? (
                      <Segments entry={entry} onChange={(segments) => update(index, { segments })} />
                    ) : entry.cardio ? (
                      <div className="row even">
                        <input
                          aria-label="Minutes"
                          placeholder="Minutes"
                          {...decimal}
                          value={entry.minutes}
                          onChange={(e) => update(index, { minutes: e.target.value })}
                        />
                        <input
                          aria-label="Distance in km"
                          placeholder="km (optional)"
                          {...decimal}
                          value={entry.km}
                          onChange={(e) => update(index, { km: e.target.value })}
                        />
                      </div>
                    ) : (
                      <>
                        <div className="set-row muted small" aria-hidden="true">
                          <span />
                          <span>{setting?.per_hand ? "kg each" : p?.assisted ? "Assist kg" : "kg"}</span>
                          <span>reps</span>
                          <span />
                        </div>
                        {entry.sets.map((set, i) => (
                          <div key={i} className="set-row">
                            <button
                              type="button"
                              className="link role-label"
                              title="Change set type"
                              aria-label={`Set ${i + 1} type, ${set.kind || "working"}`}
                              onClick={() => changeSet(index, i, { kind: set.kind === "warm-up" ? "working" : "warm-up" })}
                            >
                              {set.kind === "warm-up"
                                ? "Warm"
                                : set.kind === "top"
                                  ? "Top"
                                  : set.kind === "back-off"
                                    ? "Back-off"
                                    : set.kind === "build-up"
                                      ? "Build"
                                      : "Set " + (i + 1)}
                            </button>
                            <Stepper
                              label={`Set ${i + 1} kg`}
                              unit="kg"
                              step={setting?.step ?? (p?.assisted ? 5 : KG_STEP)}
                              decimal
                              value={set.kg}
                              onChange={(kg) => changeSet(index, i, { kg })}
                            />
                            <Stepper
                              label={`Set ${i + 1} reps`}
                              unit={set.target || "reps"}
                              step={1}
                              value={set.reps}
                              onChange={(reps) => changeSet(index, i, { reps })}
                            />
                            <button
                              type="button"
                              className={`tick-set${setDone(set) ? " on" : ""}`}
                              aria-label={`Set ${i + 1} done`}
                              aria-pressed={setDone(set)}
                              disabled={!setDone(set) && (!amount(set.kg) || !set.target)}
                              onClick={() => tick(index, i, p)}
                            >
                              ✓
                            </button>
                          </div>
                        ))}
                        <div className="chips">
                          {entry.sets.some(setDone) && (
                            <button
                              type="button"
                              className="link"
                              onClick={() => {
                                const i = entry.sets.map(setDone).lastIndexOf(true);
                                changeSet(index, i, { reps: "" });
                                setRestUntil(null);
                              }}
                            >
                              Undo set {entry.sets.map(setDone).lastIndexOf(true) + 1}
                            </button>
                          )}
                          {(["Easy", "Hard", "Max"] as const).map((level) => (
                            <button
                              key={level}
                              type="button"
                              className={`chip ${entry.effort === level ? "on" : ""}`}
                              aria-pressed={entry.effort === level}
                              onClick={() => update(index, { effort: level === entry.effort ? null : level })}
                            >
                              {level}
                            </button>
                          ))}
                        </div>
                        <div className="workout-head">
                          <button
                            type="button"
                            className="link quiet"
                            onClick={() => {
                              const previous = entry.sets[entry.sets.length - 1];
                              update(index, { sets: [...entry.sets, { kg: previous?.kg ?? "", reps: "", target: previous?.target ?? "" }] });
                            }}
                          >
                            + Add set
                          </button>
                          {entry.sets.length > 1 && (
                            <button
                              type="button"
                              className="link"
                              onClick={() => {
                                if (!setDone(entry.sets[entry.sets.length - 1]) || window.confirm("Remove this logged set?"))
                                  update(index, { sets: entry.sets.slice(0, -1) });
                              }}
                            >
                              Remove last set
                            </button>
                          )}
                        </div>
                      </>
                    )}
                    {entryDone(entry) && following !== undefined && following !== null && (
                      <button type="button" className="secondary" onClick={() => unfold(following)}>
                        Next: {entries[following].name || "new exercise"}
                      </button>
                    )}
                  </>
                )}
              </div>
            );
          })}
          <button
            type="button"
            className="link quiet"
            onClick={() => {
              change([...entries, blankEntry()]);
              unfold(entries.length);
            }}
          >
            + Add exercise
          </button>
          <div className="row">
            <input
              aria-label="Date"
              type="date"
              max={today()}
              value={performedOn}
              onChange={(e) => {
                touch();
                setPerformedOn(e.target.value);
              }}
              required
            />
            <input
              aria-label="Notes"
              placeholder="Notes"
              value={notes}
              maxLength={500}
              onChange={(e) => {
                touch();
                setNotes(e.target.value);
              }}
            />
          </div>
          <details>
            <summary>Recovery & session notes</summary>
            <div className="stack">
              <label>
                Energy
                <select
                  value={session.energy ?? ""}
                  onChange={(e) => {
                    touch();
                    setSession({ ...session, energy: (e.target.value || null) as Session["energy"] });
                  }}
                >
                  <option value="">Unspecified</option>
                  <option>Low</option>
                  <option>Normal</option>
                  <option>High</option>
                </select>
              </label>
              <label>
                Sleep in hours
                <input
                  type="number"
                  min={0}
                  max={24}
                  step={0.5}
                  value={session.sleep_hours ?? ""}
                  onChange={(e) => {
                    touch();
                    setSession({ ...session, sleep_hours: e.target.value ? Number(e.target.value) : null });
                  }}
                />
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={session.sore}
                  onChange={() => {
                    touch();
                    setSession({ ...session, sore: !session.sore });
                  }}
                />
                Feeling sore
              </label>
            </div>
          </details>
          <div className="save-bar">
            {restUntil !== null && (
              <>
                <RestTimer until={restUntil} onChange={setRestUntil} />
                {nextEntry && nextSet && (
                  <span className="next-target small">
                    Next · {nextEntry.name} {nextSet.kg && `· ${nextSet.kg} kg`}
                    {nextSet.target && ` × ${nextSet.target}`}
                  </span>
                )}
              </>
            )}
            <span className={`small ${error || problem || !local ? "error" : "muted tabular"}`} role="status">
              {error || problem || (!local ? "Local storage unavailable. Keep this page open." : original ? "Edits saved on Finish" : statusText)}
            </span>
            {!original && (
              <button type="submit" className="secondary">
                Save
              </button>
            )}
            {local && touchedAt !== null && (
              <a
                className="text-link"
                href="#today"
                onClick={(event) => {
                  const current = loadDraft();
                  if (!current || current.id !== id || !storeDraft({ ...current, pausedAt: Date.now() })) {
                    event.preventDefault();
                    setLocal(false);
                  }
                }}
              >
                Pause
              </a>
            )}
            {following != null && following !== active && (
              <button className="secondary" type="button" onClick={() => unfold(following)}>
                Next
              </button>
            )}
            <button type="button" disabled={closing} onClick={finish}>
              {original ? "Finish editing" : "Finish workout"}
            </button>
          </div>
        </>
      )}
      {focus && (
        <button type="button" className="link" onClick={touchedAt === null ? () => close() : discard}>
          {touchedAt === null ? "Cancel" : original ? "Undo changes" : "Discard workout"}
        </button>
      )}
    </form>
  );
}

function firstOpen(entries: Entry[]): number | null {
  const index = entries.findIndex((e) => !entryDone(e));
  return index >= 0 ? index : null;
}
