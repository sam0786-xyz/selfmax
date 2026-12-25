"use client";

import { useCallback, useEffect, useState } from "react";

import { photoAsBase64 } from "./meals";
import { Ingredients } from "./skin-ingredients";
import { Skeleton } from "./ui";

// Mirror ProductView, Routines, RoutineToday and SkinToday in app/skin/routines.py, and Conflict and CheckDraft in app/skin/conflicts.py.
type Routine = "morning" | "evening";
type Product = {
  id: string;
  name: string;
  brand: string | null;
  ingredients: string[];
  status: "active" | "retired";
  last_used_on: string | null;
  uses_30d: number;
};
type Step = { product_id: string; days: number[] };
type Routines = Record<Routine, Step[]>;
type Logged = { product_id: string; name: string };
type RoutineToday = {
  routine: Routine;
  due: { product_id: string; name: string; brand: string | null }[];
  log: { used: Logged[]; skipped: Logged[] } | null;
  streak: number;
  scheduled: boolean[];
  last_7: boolean[]; // oldest first, the day shown last
};
type SkinToday = { date: string; morning: RoutineToday; evening: RoutineToday };
type Evidence = "moderate" | "limited";
type Conflict = { rule: string; title: string; why: string; advice: string; evidence: Evidence; routine: Routine; products: string[]; days: number[] };
type Check = { findings: { products: string[]; issue: string; suggestion: string; evidence: Evidence }[]; model: string };

type Data =
  | { state: "loading" }
  | { state: "ready"; today: SkinToday; day: SkinToday; products: Product[]; routines: Routines; conflicts: Conflict[] }
  | { state: "unavailable"; requestId?: string };

const DAYS = ["M", "T", "W", "T", "F", "S", "S"]; // 0 = Monday, as the API counts
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const daysText = (days: number[]) => (days.length === 0 ? "every day" : days.map((d) => DAY_NAMES[d]).join(", "));
const title = (routine: Routine) => (routine === "morning" ? "Morning" : "Evening");
const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const BACKFILL_DAYS = 7; // mirrors BACKFILL_DAYS in app/skin/routines.py

// Today and the days a missed routine can still be logged, newest first, each named with what is missing.
function dayOptions(today: SkinToday): { date: string; label: string }[] {
  return Array.from({ length: BACKFILL_DAYS + 1 }, (_, back) => {
    const d = new Date(`${today.date}T00:00:00`);
    d.setDate(d.getDate() - back);
    const iso = d.toLocaleDateString("en-CA");
    const name = back === 0 ? "Today" : back === 1 ? "Yesterday" : d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
    const index = 6 - back; // position in last_7, which ends today
    const due = (["morning", "evening"] as Routine[]).filter((r) => today[r].scheduled[index]);
    const missing = due.filter((r) => !today[r].last_7[index]);
    const note = index < 0 ? "" : !due.length ? " · nothing due" : !missing.length ? " · logged"
      : missing.length === 2 ? " · AM and PM due" : ` · ${title(missing[0]).toLowerCase()} due`;
    return { date: iso, label: `${name}${note}` };
  });
}

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadSkin(day: string | null): Promise<Data> {
  try {
    const urls = ["/v1/skin/today", "/v1/skin/products", "/v1/skin/routines", "/v1/skin/conflicts", ...(day ? [`/v1/skin/today?on=${day}`] : [])];
    const responses = await Promise.all(urls.map((url) => fetch(url, { credentials: "same-origin" })));
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [today, products, routines, conflicts, earlier] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", today, day: earlier ?? today, products, routines, conflicts };
  } catch {
    return { state: "unavailable" };
  }
}

type Change = (url: string, method: string, body?: unknown) => Promise<boolean>;

export function SkinCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [error, setError] = useState("");
  const [day, setDay] = useState<string | null>(null); // null: today
  const refresh = useCallback(() => loadSkin(day).then(setData), [day]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const change: Change = async (url, method, body) => {
    setError("");
    const response = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).catch(() => null);
    if (!response?.ok) setError((response && (await errorOf(response)).message) || "Could not save that. Try again.");
    await refresh();
    return Boolean(response?.ok);
  };

  if (data.state === "loading") return <Skeleton lines={4} />;
  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Routines</h2>
        <p className="muted">Skin is unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { today, products, routines, conflicts } = data;
  const shown = data.day;
  // Show the routine that is due next first: morning before 3 pm, evening after; an earlier day in order.
  const order: Routine[] = day === null && new Date().getHours() >= 15 ? ["evening", "morning"] : ["morning", "evening"];

  return (
    <section className="card">
      <h2>Routines</h2>
      <label className="stack">
        <span className="label">Day</span>
        <select value={day ?? today.date} onChange={(e) => setDay(e.target.value === today.date ? null : e.target.value)}>
          {dayOptions(today).map((o) => (
            <option key={o.date} value={o.date}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
      {order.map((routine) => (
        <RoutineLog
          key={`${shown.date}-${routine}`}
          date={shown.date}
          today={shown[routine]}
          earlier={day !== null}
          hasSteps={routines[routine].length > 0}
          change={change}
        />
      ))}
      <RoutineEditor products={products} routines={routines} conflicts={conflicts} change={change} />
      <Products products={products} routines={routines} change={change} />
      <Ingredients />
      {error && <p className="error">{error}</p>}
    </section>
  );
}

function RoutineLog({
  date,
  today,
  earlier,
  hasSteps,
  change,
}: {
  date: string;
  today: RoutineToday;
  earlier: boolean;
  hasSteps: boolean;
  change: Change;
}) {
  const [skipped, setSkipped] = useState<string[]>([]);
  const [editing, setEditing] = useState(false);
  const url = `/v1/skin/logs/${date}/${today.routine}`;
  const streak = !earlier && today.streak > 0 ? ` · ${today.streak}-day streak` : "";
  // When editing a log, offer what was due that day plus anything logged that is no longer in the routine.
  const steps = [
    ...today.due,
    ...(editing && today.log
      ? [...today.log.used, ...today.log.skipped].filter((p) => !today.due.some((d) => d.product_id === p.product_id)).map((p) => ({ ...p, brand: null }))
      : []),
  ];

  function edit() {
    setSkipped(today.log ? steps.map((s) => s.product_id).filter((id) => !today.log!.used.some((p) => p.product_id === id)) : []);
    setEditing(true);
  }

  async function done() {
    const used = steps.map((step) => step.product_id).filter((id) => !skipped.includes(id));
    if (await change(url, "PUT", { used, skipped: skipped.filter((id) => steps.some((s) => s.product_id === id)) })) {
      setSkipped([]);
      setEditing(false);
    }
  }

  return (
    <div className="stack routine">
      <span className="label">
        {title(today.routine)}
        {streak}
      </span>
      {today.log && !editing ? (
        <div className="workout-head">
          <span className="small">
            ✓ Done · {today.log.used.map((p) => p.name).join(", ")}
            {today.log.skipped.length > 0 && <span className="muted"> · skipped {today.log.skipped.map((p) => p.name).join(", ")}</span>}
          </span>
          <span style={{ whiteSpace: "nowrap" }}>
            <button type="button" className="link quiet" onClick={edit}>
              Edit
            </button>{" "}
            <button type="button" className="link quiet" onClick={() => change(url, "DELETE")}>
              Undo
            </button>
          </span>
        </div>
      ) : steps.length === 0 ? (
        <p className="muted small">{hasSteps ? `Nothing due ${earlier ? "that day" : "today"}.` : "Add steps under Edit routines to get started."}</p>
      ) : (
        <>
          {steps.map((step) => (
            <label key={step.product_id} className="check">
              <input
                type="checkbox"
                checked={!skipped.includes(step.product_id)}
                onChange={() =>
                  setSkipped(skipped.includes(step.product_id) ? skipped.filter((id) => id !== step.product_id) : [...skipped, step.product_id])
                }
              />
              <span>
                {step.name}
                {step.brand && <span className="muted small"> · {step.brand}</span>}
              </span>
            </label>
          ))}
          {editing ? (
            <div className="row even">
              <button type="button" disabled={skipped.length >= steps.length} onClick={done}>
                Save
              </button>
              <button type="button" className="secondary" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </div>
          ) : (
            <button type="button" disabled={skipped.length === steps.length} onClick={done}>
              {earlier ? `Log for ${shortDate(date)}` : "Done"}
              {skipped.length > 0 ? ` (skipping ${skipped.length})` : ""}
            </button>
          )}
        </>
      )}
    </div>
  );
}

function RoutineEditor({
  products,
  routines,
  conflicts,
  change,
}: {
  products: Product[];
  routines: Routines;
  conflicts: Conflict[];
  change: Change;
}) {
  const [draft, setDraft] = useState<Routines>(routines);
  const saved = JSON.stringify(routines);
  useEffect(() => setDraft(JSON.parse(saved)), [saved]);
  const names = Object.fromEntries(products.map((p) => [p.id, p.name]));
  const active = products.filter((p) => p.status === "active");

  function update(routine: Routine, steps: Step[]) {
    setDraft({ ...draft, [routine]: steps });
  }

  function move(routine: Routine, index: number, by: number) {
    const steps = [...draft[routine]];
    const [step] = steps.splice(index, 1);
    steps.splice(index + by, 0, step);
    update(routine, steps);
  }

  function toggleDay(routine: Routine, index: number, day: number) {
    update(
      routine,
      draft[routine].map((step, i) =>
        i === index ? { ...step, days: step.days.includes(day) ? step.days.filter((d) => d !== day) : [...step.days, day].sort() } : step,
      ),
    );
  }

  const changed = JSON.stringify(draft) !== saved;

  return (
    <details>
      <summary>
        Edit routines
        {conflicts.length > 0 && <span className="muted small"> · {conflicts.length} possible conflict{conflicts.length > 1 ? "s" : ""}</span>}
      </summary>
      <Conflicts conflicts={conflicts} hasSteps={routines.morning.length + routines.evening.length > 0} />
      {(["morning", "evening"] as Routine[]).map((routine) => {
        const unused = active.filter((p) => !draft[routine].some((s) => s.product_id === p.id));
        return (
          <div key={routine} className="stack routine">
            <span className="label">{title(routine)}</span>
            {draft[routine].length === 0 && <p className="muted small">No steps yet.</p>}
            {draft[routine].map((step, index) => (
              <div key={step.product_id} className="item">
                <div className="workout-head">
                  <strong className="small">
                    {index + 1}. {names[step.product_id] ?? "Removed product"}
                  </strong>
                  <span>
                    <button type="button" className="link quiet" disabled={index === 0} onClick={() => move(routine, index, -1)}>
                      ↑
                    </button>{" "}
                    <button
                      type="button"
                      className="link quiet"
                      disabled={index === draft[routine].length - 1}
                      onClick={() => move(routine, index, 1)}
                    >
                      ↓
                    </button>{" "}
                    <button type="button" className="link" onClick={() => update(routine, draft[routine].filter((_, i) => i !== index))}>
                      Remove
                    </button>
                  </span>
                </div>
                <div className="chips days">
                  {DAYS.map((label, day) => (
                    <button
                      type="button"
                      key={day}
                      className={`chip${step.days.includes(day) ? " on" : ""}`}
                      onClick={() => toggleDay(routine, index, day)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <span className="muted small">{step.days.length === 0 ? "Every day" : "Only on the days selected"}</span>
              </div>
            ))}
            {unused.length > 0 && (
              <select
                aria-label={`Add a ${routine} step`}
                value=""
                onChange={(e) => e.target.value && update(routine, [...draft[routine], { product_id: e.target.value, days: [] }])}
              >
                <option value="">+ Add a product…</option>
                {unused.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}
          </div>
        );
      })}
      {active.length === 0 && <p className="muted small">Add your products first, under Products.</p>}
      {changed && (
        <div className="row even">
          <button type="button" onClick={() => change("/v1/skin/routines", "PUT", draft)}>
            Save routines
          </button>
          <button type="button" className="secondary" onClick={() => setDraft(routines)}>
            Discard
          </button>
        </div>
      )}
    </details>
  );
}

type Lookup = { draft: { name: string; brand: string; ingredients: string[] }; sources: string[]; model: string; fromPhoto: boolean };

function Products({ products, routines, change }: { products: Product[]; routines: Routines; change: Change }) {
  const [name, setName] = useState("");
  const [brand, setBrand] = useState("");
  const [ingredients, setIngredients] = useState("");
  const [addTo, setAddTo] = useState<Routine[]>([]);
  const [lookup, setLookup] = useState<Lookup | null>(null);
  const [finding, setFinding] = useState(false);
  const [error, setError] = useState("");

  async function find(photo?: File) {
    setFinding(true);
    setError("");
    const body = photo ? { image_base64: await photoAsBase64(photo).catch(() => "") } : { name: name.trim(), brand: brand.trim() || null };
    const response = await fetch(photo ? "/v1/skin/products/photo" : "/v1/skin/products/lookup", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).catch(() => null);
    if (response?.ok) {
      const result = await response.json();
      setLookup({ ...result, fromPhoto: Boolean(photo) });
      if (result.draft.name) setName(result.draft.name);
      if (result.draft.brand) setBrand(result.draft.brand);
      setIngredients(result.draft.ingredients.join(", "));
    } else {
      setError((response && (await errorOf(response)).message) || "Gemini is unavailable right now. Enter the ingredients by hand.");
    }
    setFinding(false);
  }

  function reset() {
    setName("");
    setBrand("");
    setIngredients("");
    setAddTo([]);
    setLookup(null);
  }

  async function add(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    const body = { name, brand: brand || null, ingredients: ingredients.split(",") };
    if (addTo.length === 0) {
      if (await change("/v1/skin/products", "POST", body)) reset();
      return;
    }
    const response = await fetch("/v1/skin/products", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).catch(() => null);
    if (!response?.ok) {
      setError((response && (await errorOf(response)).message) || "Could not save that. Try again.");
      return;
    }
    const product: Product = await response.json();
    // Added to the chosen routines every day; days can be changed under Edit routines.
    const step = { product_id: product.id, days: [] };
    const next = {
      morning: addTo.includes("morning") ? [...routines.morning, step] : routines.morning,
      evening: addTo.includes("evening") ? [...routines.evening, step] : routines.evening,
    };
    if (await change("/v1/skin/routines", "PUT", next)) reset();
  }

  const toggle = (routine: Routine) => setAddTo(addTo.includes(routine) ? addTo.filter((r) => r !== routine) : [...addTo, routine]);

  return (
    <details>
      <summary>Products ({products.filter((p) => p.status === "active").length})</summary>
      {products.map((p) => (
        <div key={p.id} className="workout">
          <div className="workout-head">
            <strong className={p.status === "retired" ? "muted" : undefined}>
              {p.name}
              {p.brand && <span className="muted small"> · {p.brand}</span>}
            </strong>
            <span>
              <button
                type="button"
                className="link quiet"
                onClick={() => change(`/v1/skin/products/${p.id}`, "PATCH", { status: p.status === "active" ? "retired" : "active" })}
              >
                {p.status === "active" ? "Retire" : "Use again"}
              </button>{" "}
              <button
                type="button"
                className="link"
                onClick={() => window.confirm(`Delete ${p.name}? It is also removed from your routines.`) && change(`/v1/skin/products/${p.id}`, "DELETE")}
              >
                Delete
              </button>
            </span>
          </div>
          {p.ingredients.length > 0 && <div className="muted small">{p.ingredients.join(", ")}</div>}
          <div className="muted small">
            {p.last_used_on ? `Used ${p.uses_30d}× in 30 days · last ${shortDate(p.last_used_on)}` : "Not used yet"}
          </div>
        </div>
      ))}
      <form className="stack routine" onSubmit={add}>
        <span className="label">Add a product</span>
        <div className="row even">
          <input aria-label="Product" placeholder="Product" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} required />
          <input aria-label="Brand" placeholder="Brand (optional)" value={brand} maxLength={60} onChange={(e) => setBrand(e.target.value)} />
        </div>
        <div className="row even">
          <button type="button" className="secondary" disabled={finding || name.trim().length < 2} onClick={() => find()}>
            {finding ? "Finding…" : "Find ingredients"}
          </button>
          <label className={`button secondary${finding ? " disabled" : ""}`}>
            From a photo
            <input
              type="file"
              accept="image/*"
              hidden
              disabled={finding}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) find(file);
              }}
            />
          </label>
        </div>
        <p className="muted small">
          Find searches the web for the product by name. A photo should show the packaging or ingredient list, never your skin; it is not saved.
        </p>
        <textarea
          aria-label="Key ingredients"
          placeholder="Key ingredients, comma separated"
          rows={2}
          value={ingredients}
          onChange={(e) => setIngredients(e.target.value)}
        />
        {lookup && (
          <p className="muted small">
            {lookup.fromPhoto
              ? `Read from your photo by ${lookup.model}.`
              : lookup.sources.length > 0
                ? `Found by ${lookup.model} on ${lookup.sources.join(", ")}.`
                : `From ${lookup.model}'s own knowledge, without a web search.`}{" "}
            Check them against the packaging before saving.
          </p>
        )}
        <span className="label">Add to routine</span>
        <div className="chips">
          {(["morning", "evening"] as Routine[]).map((routine) => (
            <button key={routine} type="button" className={`chip${addTo.includes(routine) ? " on" : ""}`} onClick={() => toggle(routine)}>
              {title(routine)}
            </button>
          ))}
        </div>
        <button type="submit">{addTo.length > 0 ? "Add product to routine" : "Add product"}</button>
        {error && <p className="error">{error}</p>}
      </form>
    </details>
  );
}

function Conflicts({ conflicts, hasSteps }: { conflicts: Conflict[]; hasSteps: boolean }) {
  const [check, setCheck] = useState<Check | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  async function runCheck() {
    setChecking(true);
    setError("");
    const response = await fetch("/v1/skin/routines/check", { method: "POST", credentials: "same-origin" }).catch(() => null);
    if (response?.ok) setCheck(await response.json());
    else setError((response && (await errorOf(response)).message) || "The check is unavailable right now.");
    setChecking(false);
  }

  if (!hasSteps) return null;
  return (
    <div className="stack routine">
      <span className="label">Possible conflicts</span>
      {conflicts.length === 0 && <p className="muted small">None found by the fixed rules.</p>}
      {conflicts.map((c) => (
        <div key={`${c.rule}-${c.routine}-${c.products.join()}`} className="item">
          <strong className="small">
            {c.products.join(" + ")} · {c.routine}, {daysText(c.days)}
          </strong>
          <div className="small">
            {c.title}: {c.why}
          </div>
          <div className="small">{c.advice}</div>
          <div className="muted small">Evidence: {c.evidence}</div>
        </div>
      ))}
      {check ? (
        <>
          <span className="label">Gemini check · {check.model}</span>
          {check.findings.length === 0 && <p className="muted small">Nothing else stood out.</p>}
          {check.findings.map((f, index) => (
            <div key={index} className="item">
              <strong className="small">{f.products.join(" + ")}</strong>
              <div className="small">{f.issue}</div>
              <div className="small">{f.suggestion}</div>
              <div className="muted small">Evidence: {f.evidence}</div>
            </div>
          ))}
        </>
      ) : (
        <>
          <button type="button" className="secondary" disabled={checking} onClick={runCheck}>
            {checking ? "Checking…" : "Check with Gemini"}
          </button>
          <span className="muted small">Sends your saved routines' product names, key ingredients and days to Gemini.</span>
        </>
      )}
      {error && <p className="error">{error}</p>}
      <p className="muted small">General cautions, not medical advice. If a dermatologist prescribed a combination, follow their advice.</p>
    </div>
  );
}
