"use client";

import { useCallback, useEffect, useState } from "react";

import { Energy } from "./recovery";
import { BarChart } from "./charts";

// Mirror MealItem, MealDraft, Meal and DayTotals in app/body/meals.py.
type MealItem = { name: string; portion: string; calories_kcal: number; protein_g: number; carbs_g: number; fat_g: number };
type MealDraft = { description: string; items: MealItem[]; model: string; questions: string[] };
type Meal = { id: string; model: string | null; eaten_on: string; description: string; items: MealItem[]; provenance: string };
type DayTotals = { eaten_on: string; meals: number; calories_kcal: number; protein_g: number; carbs_g: number; fat_g: number };
type Targets = { goal?: string | null; calories_kcal: number | null; protein_g: number | null; carbs_g: number | null; fat_g: number | null };

const NUMBERS = [
  ["calories_kcal", "kcal"],
  ["protein_g", "Protein g"],
  ["carbs_g", "Carbs g"],
  ["fat_g", "Fat g"],
] as const;
type NumberField = (typeof NUMBERS)[number][0];

// Limits to stay under. Protein is a target to reach, so it is never over.
const LIMITS = [
  ["calories_kcal", "calories", "kcal"],
  ["carbs_g", "carbs", "g"],
  ["fat_g", "fat", "g"],
] as const;

/** How far over a daily limit, in the whole numbers shown; 0 when within it or none is set. */
export const overBy = (value: number, limit: number | null) => (limit ? Math.max(0, Math.round(value) - Math.round(limit)) : 0);

// Item fields are edited as text and converted when saving.
type EditableItem = { name: string; portion: string } & Record<NumberField, string>;
// checked: each item's name and portion when last estimated, to tell which the user has changed since.
type Editing = {
  description: string;
  model: string | null;
  fromPhoto: boolean;
  items: EditableItem[];
  checked: { name: string; portion: string }[];
  questions: string[];
  answers: string[];
};

type Data =
  | { state: "loading" }
  | { state: "ready"; meals: Meal[]; days: DayTotals[]; targets: Targets }
  | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadMeals(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/body/meals", "/v1/body/meals/days?days=14", "/v1/body/targets"].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [meals, days, targets] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", meals, days, targets };
  } catch {
    return { state: "unavailable" };
  }
}

// Shrink on the phone so uploads are quick. The server re-encodes it again and strips metadata either way.
export async function photoAsBase64(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("encode failed"))), "image/jpeg", 0.85),
  );
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
  return dataUrl.slice(dataUrl.indexOf(",") + 1);
}

function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

const round = (value: number) => Math.round(value).toLocaleString("en-IN");

function editable(item: MealItem): EditableItem {
  return {
    name: item.name,
    portion: item.portion,
    calories_kcal: String(item.calories_kcal),
    protein_g: String(item.protein_g),
    carbs_g: String(item.carbs_g),
    fat_g: String(item.fat_g),
  };
}

function fromDraft(draft: MealDraft, fromPhoto: boolean): Editing {
  return {
    description: draft.description,
    model: draft.model,
    fromPhoto,
    items: draft.items.map(editable),
    checked: draft.items.map((item) => ({ name: item.name.trim(), portion: item.portion.trim() })),
    questions: draft.questions ?? [],
    answers: [],
  };
}

const EMPTY_ITEM: EditableItem = { name: "", portion: "", calories_kcal: "", protein_g: "", carbs_g: "", fat_g: "" };

function totalOf(items: EditableItem[], field: NumberField): number {
  return items.reduce((sum, item) => sum + (Number(item[field]) || 0), 0);
}

// The last 14 calendar days, oldest first; a day with no meals logged has no totals.
function lastFourteen(days: DayTotals[]) {
  const byDate = new Map(days.map((d) => [d.eaten_on, d]));
  const now = new Date();
  return Array.from({ length: 14 }, (_, i) => {
    const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (13 - i));
    const iso = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    return { date, totals: byDate.get(iso) };
  });
}

const longDay = (date: Date) => date.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

// Calories and protein for two weeks as two charts (different units never share an axis).
function Fortnight({ days, targets }: { days: DayTotals[]; targets: Targets }) {
  const rows = lastFourteen(days);
  const logged = rows.filter((r) => r.totals);
  const start = rows[0].date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  const over = targets.calories_kcal ? logged.filter((r) => r.totals!.calories_kcal > targets.calories_kcal!).length : 0;
  const reached = targets.protein_g ? logged.filter((r) => r.totals!.protein_g >= targets.protein_g!).length : 0;
  const readout = (r: (typeof rows)[number], value: (t: DayTotals) => string) =>
    r.totals ? `${longDay(r.date)} · ${value(r.totals)}` : `${longDay(r.date)} · nothing logged`;
  const table = {
    head: ["Day", "kcal", "Protein g"],
    rows: rows.map((r) => [longDay(r.date), r.totals ? round(r.totals.calories_kcal) : "—", r.totals ? round(r.totals.protein_g) : "—"]),
  };
  return (
    <div className="stack">
      <div className="section-head">
        <span className="label">Calories · last 14 days</span>
        {targets.calories_kcal && (
          <span className="legend">
            <i className="key" /> Target {round(targets.calories_kcal)}
          </span>
        )}
      </div>
      <BarChart
        label="Calories per day for 14 days"
        summary={
          targets.calories_kcal
            ? `${over} of ${logged.length} logged days over ${round(targets.calories_kcal)} kcal`
            : `${logged.length} of 14 days logged`
        }
        bars={rows.map((r) => ({ value: r.totals?.calories_kcal ?? 0, readout: readout(r, (t) => `${round(t.calories_kcal)} kcal · ${t.meals} meals`) }))}
        target={targets.calories_kcal}
        start={start}
        end="Today"
        table={table}
      />
      <div className="section-head">
        <span className="label">Protein · last 14 days</span>
        {targets.protein_g && (
          <span className="legend">
            <i className="key" /> Target {round(targets.protein_g)} g
          </span>
        )}
      </div>
      <BarChart
        label="Protein per day for 14 days"
        summary={
          targets.protein_g
            ? `${reached} of ${logged.length} logged days reached ${round(targets.protein_g)} g`
            : `${logged.length} of 14 days logged`
        }
        bars={rows.map((r) => ({ value: r.totals?.protein_g ?? 0, readout: readout(r, (t) => `${round(t.protein_g)} g protein`) }))}
        target={targets.protein_g}
        start={start}
        end="Today"
        table={table}
      />
    </div>
  );
}

export function MealsCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [source, setSource] = useState<{meal: Meal; edit: boolean} | null>(null);
  const [favourites, setFavourites] = useState<Meal[]>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    try { setFavourites(JSON.parse(localStorage.getItem("selfmax.foods") || "[]")); }
    catch { setMessage("Saved foods are unavailable on this device."); }
  }, []);
  function star(meal: Meal) {
    const next = favourites.some((f) => f.id === meal.id) ? favourites.filter((f) => f.id !== meal.id) : [meal,...favourites];
    try { localStorage.setItem("selfmax.foods", JSON.stringify(next)); setFavourites(next); }
    catch { setMessage("Could not save this favourite on your device."); }
  }
  function open(meal: Meal, edit: boolean) {
    setSource({meal, edit});
    requestAnimationFrame(() => document.getElementById("meal-editor")?.scrollIntoView({block:"start"}));
  }
  const refresh = useCallback(() => loadMeals().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function remove(meal: Meal) {
    if (!window.confirm(`Delete "${meal.description}"?`)) return;
    await fetch(`/v1/body/meals/${meal.id}`, { method: "DELETE", credentials: "same-origin" });
    refresh();
  }

  const todayTotals = data.state === "ready" ? data.days.find((day) => day.eaten_on === today()) : undefined;
  const targets: Targets = data.state === "ready" ? data.targets : { calories_kcal: null, protein_g: null, carbs_g: null, fat_g: null };

  return (
    <section className="card">
      <h2>Food log</h2>
      {data.state === "loading" && <p className="muted">Loading…</p>}
      {data.state === "unavailable" && (
        <>
          <p className="muted">Meals are unavailable right now.</p>
          {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
        </>
      )}
      {data.state === "ready" && (
        <>
          <Energy update={data} />
          {todayTotals ? (
            <div className="stats wide">
              <div>
                <span className="label">Today kcal</span>
                <span className={overBy(todayTotals.calories_kcal, targets.calories_kcal) ? "value over" : "value"}>
                  {round(todayTotals.calories_kcal)}
                  {targets.calories_kcal && <span className="muted small"> / {round(targets.calories_kcal)}</span>}
                </span>
                <Over by={overBy(todayTotals.calories_kcal, targets.calories_kcal)} unit="kcal" />
              </div>
              <div>
                <span className="label">Protein</span>
                <span className="value">
                  {round(todayTotals.protein_g)}
                  {targets.protein_g ? <span className="muted small"> / {round(targets.protein_g)}</span> : null} g
                </span>
              </div>
              <div>
                <span className="label">Carbs</span>
                <span className={overBy(todayTotals.carbs_g, targets.carbs_g) ? "value over" : "value"}>
                  {round(todayTotals.carbs_g)}
                  {targets.carbs_g ? <span className="muted small"> / {round(targets.carbs_g)}</span> : null} g
                </span>
                <Over by={overBy(todayTotals.carbs_g, targets.carbs_g)} unit="g" />
              </div>
              <div>
                <span className="label">Fat</span>
                <span className={overBy(todayTotals.fat_g, targets.fat_g) ? "value over" : "value"}>
                  {round(todayTotals.fat_g)}
                  {targets.fat_g ? <span className="muted small"> / {round(targets.fat_g)}</span> : null} g
                </span>
                <Over by={overBy(todayTotals.fat_g, targets.fat_g)} unit="g" />
              </div>
            </div>
          ) : (
            <p className="muted">Nothing logged today.</p>
          )}
          {!source && <details open={favourites.length > 0}>
            <summary>My foods · {favourites.length} favourites</summary>
            <p className="muted small">Favourites are copies kept on this device. Reuse a portion without another estimate.</p>
            {favourites.map((f) => <div className="section-head" key={f.id}>
              <button className="link" onClick={() => open(f,false)}>{f.description}</button>
              <button className="link quiet" onClick={() => star(f)}>Unpin</button></div>)}
            <div className="chips">{data.meals.slice(0,4).map((m) => <button key={m.id} className="chip" onClick={() => open(m,false)}>Repeat {m.description}</button>)}</div>
          </details>}
          {message && <p className="error">{message}</p>}
          <div id="meal-editor"><MealForm key={source ? source.meal.id + source.edit : "new"} source={source} days={data.days} targets={data.targets}
            cancel={() => setSource(null)} onSaved={() => {setSource(null); refresh();}} /></div>
          {data.days.length > 1 && <Fortnight days={data.days} targets={data.targets} />}
          <TargetsForm targets={data.targets} onSaved={refresh} />
          {data.meals.length > 0 && (
            <details>
              <summary>History</summary>
              {data.meals.map((meal) => (
                <div key={meal.id} className="workout">
                  <div className="workout-head">
                    <strong>
                      {meal.eaten_on} · {round(meal.items.reduce((sum, item) => sum + item.calories_kcal, 0))} kcal
                    </strong>
                    <button type="button" className="link" onClick={() => remove(meal)}>
                      Delete
                    </button>
                  </div>
                  <div className="small">{meal.description}</div>
                  <div className="links">
                    <button className="link" onClick={() => open(meal,true)}>Edit</button>
                    <button className="link" onClick={() => open(meal,false)}>Repeat</button>
                    <button className="link" onClick={() => star(meal)}>{favourites.some((f) => f.id === meal.id) ? "Unpin" : "Favourite"}</button>
                  </div>
                  <div className="muted small">{meal.items.map((item) => `${item.name}: ${item.portion}`).join(" · ")}</div>
                </div>
              ))}
            </details>
          )}
        </>
      )}
    </section>
  );
}

function Over({ by, unit }: { by: number; unit: string }) {
  return by > 0 && <span className="small over">{round(by)} {unit} over</span>;
}

function MealForm({ onSaved, source, cancel, days, targets }: {
  onSaved: () => void; cancel: () => void; source: {meal: Meal; edit: boolean} | null; days: DayTotals[]; targets: Targets;
}) {
  const [description, setDescription] = useState("");
  const [editing, setEditing] = useState<Editing | null>(() => source ? {
    description: source.meal.description, model: source.meal.model, items: source.meal.items.map(editable),
    checked: source.meal.items, fromPhoto:false, questions:[], answers:[],
  } : null);
  const [eatenOn, setEatenOn] = useState(source?.edit ? source.meal.eaten_on : today());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Where the chosen day would end up with this meal. An edited meal is already in its day's total.
  const over = !editing ? [] : LIMITS.flatMap(([field, name, unit]) => {
    const logged = days.find((d) => d.eaten_on === eatenOn)?.[field] ?? 0;
    const replaced = source?.edit && source.meal.eaten_on === eatenOn ? source.meal.items.reduce((sum, item) => sum + item[field], 0) : 0;
    const by = overBy(logged - replaced + totalOf(editing.items, field), targets[field]);
    return by ? [`${name} by ${round(by)} ${unit}`] : [];
  });

  async function estimate(photo?: File) {
    setBusy(true);
    setError("");
    try {
      const body = photo
        ? { image_base64: await photoAsBase64(photo), note: description.trim() || null }
        : { description };
      const response = await fetch(photo ? "/v1/body/meals/estimate-photo" : "/v1/body/meals/estimate", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (response.ok) {
        const draft: MealDraft = await response.json();
        setEditing(fromDraft(draft, Boolean(photo)));
      } else {
        setError((await errorOf(response)).message ?? "Could not estimate the meal.");
      }
    } catch {
      setError("Could not estimate the meal.");
    } finally {
      setBusy(false);
    }
  }

  function byHand() {
    setError("");
    setEditing({ description, model: null, fromPhoto: false, items: [{ ...EMPTY_ITEM }], checked: [], questions: [], answers: [] });
  }

  // An item needs checking again once its name or portion differs from what was last estimated.
  const changed = (index: number) => {
    const before = editing?.checked[index];
    const item = editing?.items[index];
    return !before || !item || before.name !== item.name.trim() || before.portion !== item.portion.trim();
  };
  const changedCount = editing ? editing.items.filter((_, i) => changed(i)).length : 0;
  const answered = editing ? editing.answers.filter((a) => a.trim()).length : 0;

  // Send the corrected draft back, with any answers, for new values and possibly new questions.
  async function recheck() {
    if (!editing) return;
    setBusy(true);
    setError("");
    const number = (v: string) => (v.trim() === "" ? null : Number(v));
    try {
      const response = await fetch("/v1/body/meals/recheck", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          description: editing.description.trim() || "Meal",
          items: editing.items.map((item, i) => ({
            name: item.name.trim(),
            portion: item.portion.trim(),
            calories_kcal: number(item.calories_kcal),
            protein_g: number(item.protein_g),
            carbs_g: number(item.carbs_g),
            fat_g: number(item.fat_g),
            changed: changed(i),
          })),
          answers: editing.questions.map((question, i) => ({ question, answer: (editing.answers[i] ?? "").trim() })).filter((a) => a.answer),
        }),
      });
      if (response.ok) setEditing(fromDraft(await response.json(), editing.fromPhoto));
      else setError((await errorOf(response)).message ?? "Could not check the meal again.");
    } catch {
      setError("Could not check the meal again.");
    } finally {
      setBusy(false);
    }
  }

  function update(index: number, field: keyof EditableItem, value: string) {
    if (!editing) return;
    setEditing({ ...editing, items: editing.items.map((item, i) => (i === index ? { ...item, [field]: value } : item)) });
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!editing) return;
    setBusy(true);
    setError("");
    try {
      const items = editing.items.map((item) => ({
        name: item.name.trim(),
        portion: item.portion.trim(),
        calories_kcal: Number(item.calories_kcal),
        protein_g: Number(item.protein_g),
        carbs_g: Number(item.carbs_g),
        fat_g: Number(item.fat_g),
      }));
      const response = await fetch(source?.edit ? "/v1/body/meals/" + source.meal.id : "/v1/body/meals", {
        method: source?.edit ? "PUT" : "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ eaten_on: eatenOn, description: editing.description.trim(), items, model: editing.model }),
      });
      if (response.ok) {
        setEditing(null);
        setDescription("");
        onSaved();
      } else {
        setError((await errorOf(response)).message ?? "Could not save the meal.");
      }
    } catch {
      setError("Could not save the meal.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing) {
    return (
      <div className="stack">
        <textarea
          aria-label="What did you eat?"
          rows={2}
          maxLength={500}
          placeholder="What did you eat? e.g. 2 rotis, dal and a bowl of curd"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <div className="row even">
          <button type="button" disabled={busy || !description.trim()} onClick={() => estimate()}>
            {busy ? "Estimating…" : "Estimate"}
          </button>
          <label className={`button${busy ? " disabled" : ""}`}>
            Photo
            <input
              type="file"
              accept="image/*"
              hidden
              disabled={busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) estimate(file);
              }}
            />
          </label>
        </div>
        <p className="muted small">With a photo, anything typed above is sent as a note, e.g. &quot;ate half&quot;. Photos are not saved.</p>
        <button type="button" className="link quiet" onClick={byHand}>
          Enter by hand
        </button>
        {error && <p className="error">{error}</p>}
      </div>
    );
  }

  return (
    <form className="stack" onSubmit={save}>
      {source && <h3>{source.edit ? "Edit meal" : "Repeat meal"}</h3>}
      <input
        aria-label="Meal"
        placeholder="Meal"
        value={editing.description}
        maxLength={500}
        onChange={(e) => setEditing({ ...editing, description: e.target.value })}
        required
      />
      {editing.model && (
        <p className="muted small">
          Estimated {editing.fromPhoto ? "from your photo " : ""}by {editing.model}
          {editing.fromPhoto ? " (the photo was not saved)" : ""}. Check the portions and correct anything that is off.
        </p>
      )}
      {editing.items.map((item, index) => (
        <div key={index} className="item">
          <div className="row even">
            <input aria-label="Food" placeholder="Food" value={item.name} maxLength={80} onChange={(e) => update(index, "name", e.target.value)} required />
            <input aria-label="Portion" placeholder="Portion" value={item.portion} maxLength={80} onChange={(e) => update(index, "portion", e.target.value)} required />
          </div>
          <div className="numbers">
            {NUMBERS.map(([field, label]) => (
              <label key={field}>
                <span className="label">{label}</span>
                <input inputMode="decimal" value={item[field]} onChange={(e) => update(index, field, e.target.value)} required />
              </label>
            ))}
          </div>
          {editing.model && changed(index) && <span className="muted small">Changed: recheck to update its values.</span>}
          {editing.items.length > 1 && (
            <button
              type="button"
              className="link"
              onClick={() =>
                setEditing({
                  ...editing,
                  items: editing.items.filter((_, i) => i !== index),
                  checked: editing.checked.filter((_, i) => i !== index),
                })
              }
            >
              Remove
            </button>
          )}
        </div>
      ))}
      <button type="button" className="link quiet" onClick={() => setEditing({ ...editing, items: [...editing.items, { ...EMPTY_ITEM }] })}>
        + Add item
      </button>
      <p className="small">
        Total: {round(totalOf(editing.items, "calories_kcal"))} kcal · P {round(totalOf(editing.items, "protein_g"))} g · C{" "}
        {round(totalOf(editing.items, "carbs_g"))} g · F {round(totalOf(editing.items, "fat_g"))} g
      </p>
      {over.length > 0 && (
        <p className="over-limit" role="status">
          <strong>Over your daily limit</strong> With this meal, the day goes over on {over.join(", ")}.
        </p>
      )}
      {editing.questions.length > 0 && (
        <div className="stack">
          <span className="label">{editing.model} asks · answer what you can, then recheck</span>
          {editing.questions.map((question, i) => (
            <label key={question} className="stack">
              <span className="small">{question}</span>
              <input
                aria-label={question}
                maxLength={200}
                value={editing.answers[i] ?? ""}
                onChange={(e) => setEditing({ ...editing, answers: editing.questions.map((_, j) => (j === i ? e.target.value : editing.answers[j] ?? "")) })}
              />
            </label>
          ))}
        </div>
      )}
      {(changedCount > 0 || answered > 0) && (
        <button type="button" disabled={busy || editing.items.some((item) => !item.name.trim() || !item.portion.trim())} onClick={recheck}>
          {busy ? "Checking…" : editing.model ? `Recheck with Gemini${changedCount ? ` (${changedCount} changed)` : ""}` : "Estimate with Gemini"}
        </button>
      )}
      <input aria-label="Date" type="date" value={eatenOn} onChange={(e) => setEatenOn(e.target.value)} required />
      <button type="submit" className={changedCount > 0 || answered > 0 ? "secondary" : undefined} disabled={busy}>
        {busy ? "Saving…" : changedCount > 0 && editing.model ? "Save without rechecking" : "Save meal"}
      </button>
      <button type="button" className="link quiet" onClick={() => { setEditing(null); cancel(); }}>
        Discard
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function TargetsForm({ targets, onSaved }: { targets: Targets; onSaved: () => void }) {
  const [goal,setGoal] = useState(targets.goal ?? "");
  const [calories, setCalories] = useState(targets.calories_kcal?.toString() ?? "");
  const [protein, setProtein] = useState(targets.protein_g?.toString() ?? "");
  const [carbs, setCarbs] = useState(targets.carbs_g?.toString() ?? "");
  const [fat, setFat] = useState(targets.fat_g?.toString() ?? "");
  const [message, setMessage] = useState("");

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const response = await fetch("/v1/body/targets", {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        goal: goal || null,
        calories_kcal: calories ? Number(calories) : null,
        protein_g: protein ? Number(protein) : null,
        carbs_g: carbs ? Number(carbs) : null,
        fat_g: fat ? Number(fat) : null,
      }),
    }).catch(() => null);
    if (response?.ok) {
      setMessage("Saved.");
      onSaved();
    } else {
      setMessage(response?.status === 422 ? "Calories must be 500-10,000, protein 10-500 g, carbs 20-1,000 g and fat 10-500 g." : "Could not save the targets.");
    }
  }

  return (
    <details>
      <summary>Goal and daily targets</summary>
      <form className="stack" onSubmit={save}>
        <label><span className="label">Training goal</span>
          <select value={goal} onChange={e => setGoal(e.target.value)}>
            <option value="">Not set</option>
            {["Fat loss","Muscle gain","Recomposition","Maintenance","Performance"].map(g => <option key={g}>{g}</option>)}
          </select>
        </label>
        <div className="row even">
          <label>
            <span className="label">Calories (kcal)</span>
            <input inputMode="numeric" value={calories} placeholder="Not set" onChange={(e) => setCalories(e.target.value)} />
          </label>
          <label>
            <span className="label">Protein (g)</span>
            <input inputMode="numeric" value={protein} placeholder="Not set" onChange={(e) => setProtein(e.target.value)} />
          </label>
        </div>
        <div className="row even">
          <label>
            <span className="label">Carbs limit (g)</span>
            <input inputMode="numeric" value={carbs} placeholder="Not set" onChange={(e) => setCarbs(e.target.value)} />
          </label>
          <label>
            <span className="label">Fat limit (g)</span>
            <input inputMode="numeric" value={fat} placeholder="Not set" onChange={(e) => setFat(e.target.value)} />
          </label>
        </div>
        <p className="muted small">
          Today flags 3 logged days in a row under the protein target, or more than 10% over the calorie, carbs or fat limit.
        </p>
        <button type="submit">Save targets</button>
        {message && <p className="muted small">{message}</p>}
      </form>
    </details>
  );
}
