"use client";

import { useCallback, useEffect, useState } from "react";

// Mirror MealItem, MealDraft, Meal and DayTotals in app/body/meals.py.
type MealItem = { name: string; portion: string; calories_kcal: number; protein_g: number; carbs_g: number; fat_g: number };
type MealDraft = { description: string; items: MealItem[]; model: string };
type Meal = { id: string; eaten_on: string; description: string; items: MealItem[]; provenance: string };
type DayTotals = { eaten_on: string; meals: number; calories_kcal: number; protein_g: number; carbs_g: number; fat_g: number };
type Targets = { calories_kcal: number | null; protein_g: number | null };

const NUMBERS = [
  ["calories_kcal", "kcal"],
  ["protein_g", "Protein g"],
  ["carbs_g", "Carbs g"],
  ["fat_g", "Fat g"],
] as const;
type NumberField = (typeof NUMBERS)[number][0];

// Item fields are edited as text and converted when saving.
type EditableItem = { name: string; portion: string } & Record<NumberField, string>;
type Editing = { description: string; model: string | null; fromPhoto: boolean; items: EditableItem[] };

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
      ["/v1/body/meals", "/v1/body/meals/days", "/v1/body/targets"].map((url) => fetch(url, { credentials: "same-origin" })),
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

const EMPTY_ITEM: EditableItem = { name: "", portion: "", calories_kcal: "", protein_g: "", carbs_g: "", fat_g: "" };

function totalOf(items: EditableItem[], field: NumberField): number {
  return items.reduce((sum, item) => sum + (Number(item[field]) || 0), 0);
}

export function MealsCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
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
  const targets = data.state === "ready" ? data.targets : { calories_kcal: null, protein_g: null };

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
          {todayTotals ? (
            <div className="stats four">
              <div>
                <span className="label">Today kcal</span>
                <span className="value">
                  {round(todayTotals.calories_kcal)}
                  {targets.calories_kcal && <span className="muted small"> / {round(targets.calories_kcal)}</span>}
                </span>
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
                <span className="value">{round(todayTotals.carbs_g)} g</span>
              </div>
              <div>
                <span className="label">Fat</span>
                <span className="value">{round(todayTotals.fat_g)} g</span>
              </div>
            </div>
          ) : (
            <p className="muted">Nothing logged today.</p>
          )}
          <MealForm onSaved={refresh} />
          {data.days.length > 1 && (
            <details>
              <summary>Last {data.days.length} days</summary>
              <ul className="rows">
                {data.days.map((day) => (
                  <li key={day.eaten_on}>
                    <span>{day.eaten_on}</span>
                    <span>
                      {round(day.calories_kcal)} kcal <span className="muted small">· P {round(day.protein_g)} g</span>
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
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

function MealForm({ onSaved }: { onSaved: () => void }) {
  const [description, setDescription] = useState("");
  const [editing, setEditing] = useState<Editing | null>(null);
  const [eatenOn, setEatenOn] = useState(today);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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
        setEditing({ description: draft.description, model: draft.model, fromPhoto: Boolean(photo), items: draft.items.map(editable) });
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
    setEditing({ description, model: null, fromPhoto: false, items: [{ ...EMPTY_ITEM }] });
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
      const response = await fetch("/v1/body/meals", {
        method: "POST",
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
          {editing.items.length > 1 && (
            <button
              type="button"
              className="link"
              onClick={() => setEditing({ ...editing, items: editing.items.filter((_, i) => i !== index) })}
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
      <input aria-label="Date" type="date" value={eatenOn} onChange={(e) => setEatenOn(e.target.value)} required />
      <button type="submit" disabled={busy}>
        {busy ? "Saving…" : "Save meal"}
      </button>
      <button type="button" className="link quiet" onClick={() => setEditing(null)}>
        Discard
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function TargetsForm({ targets, onSaved }: { targets: Targets; onSaved: () => void }) {
  const [calories, setCalories] = useState(targets.calories_kcal?.toString() ?? "");
  const [protein, setProtein] = useState(targets.protein_g?.toString() ?? "");
  const [message, setMessage] = useState("");

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const response = await fetch("/v1/body/targets", {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ calories_kcal: calories ? Number(calories) : null, protein_g: protein ? Number(protein) : null }),
    }).catch(() => null);
    if (response?.ok) {
      setMessage("Saved.");
      onSaved();
    } else {
      setMessage(response?.status === 422 ? "Calories must be 500-10,000 and protein 10-500 g." : "Could not save the targets.");
    }
  }

  return (
    <details>
      <summary>Daily targets</summary>
      <form className="stack" onSubmit={save}>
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
        <p className="muted small">Today flags 3 logged days in a row under the protein target, or more than 10% over the calorie target.</p>
        <button type="submit">Save targets</button>
        {message && <p className="muted small">{message}</p>}
      </form>
    </details>
  );
}
