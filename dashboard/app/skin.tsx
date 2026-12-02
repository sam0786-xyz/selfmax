"use client";

import { useCallback, useEffect, useState } from "react";

// Mirror ProductView, Routines, RoutineToday and SkinToday in app/skin/routines.py.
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
};
type SkinToday = { date: string; morning: RoutineToday; evening: RoutineToday };

type Data =
  | { state: "loading" }
  | { state: "ready"; today: SkinToday; products: Product[]; routines: Routines }
  | { state: "unavailable"; requestId?: string };

const DAYS = ["M", "T", "W", "T", "F", "S", "S"]; // 0 = Monday, as the API counts
const title = (routine: Routine) => (routine === "morning" ? "Morning" : "Evening");
const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function loadSkin(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/skin/today", "/v1/skin/products", "/v1/skin/routines"].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [today, products, routines] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", today, products, routines };
  } catch {
    return { state: "unavailable" };
  }
}

type Change = (url: string, method: string, body?: unknown) => Promise<boolean>;

export function SkinCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [error, setError] = useState("");
  const refresh = useCallback(() => loadSkin().then(setData), []);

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

  if (data.state === "loading") return null;
  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Skin</h2>
        <p className="muted">Skin is unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { today, products, routines } = data;
  // Show the routine that is due next first: morning before 3 pm, evening after.
  const order: Routine[] = new Date().getHours() < 15 ? ["morning", "evening"] : ["evening", "morning"];

  return (
    <section className="card">
      <h2>Skin</h2>
      {order.map((routine) => (
        <RoutineLog key={routine} date={today.date} today={today[routine]} hasSteps={routines[routine].length > 0} change={change} />
      ))}
      <RoutineEditor products={products} routines={routines} change={change} />
      <Products products={products} change={change} />
      {error && <p className="error">{error}</p>}
    </section>
  );
}

function RoutineLog({ date, today, hasSteps, change }: { date: string; today: RoutineToday; hasSteps: boolean; change: Change }) {
  const [skipped, setSkipped] = useState<string[]>([]);
  const url = `/v1/skin/logs/${date}/${today.routine}`;
  const streak = today.streak > 0 ? ` · ${today.streak}-day streak` : "";

  async function done() {
    const used = today.due.map((step) => step.product_id).filter((id) => !skipped.includes(id));
    if (await change(url, "PUT", { used, skipped })) setSkipped([]);
  }

  return (
    <div className="stack routine">
      <span className="label">
        {title(today.routine)}
        {streak}
      </span>
      {today.log ? (
        <div className="workout-head">
          <span className="small">
            ✓ Done · {today.log.used.map((p) => p.name).join(", ")}
            {today.log.skipped.length > 0 && <span className="muted"> · skipped {today.log.skipped.map((p) => p.name).join(", ")}</span>}
          </span>
          <button type="button" className="link quiet" onClick={() => change(url, "DELETE")}>
            Undo
          </button>
        </div>
      ) : today.due.length === 0 ? (
        <p className="muted small">{hasSteps ? "Nothing due today." : "No routine yet: add steps under Routines."}</p>
      ) : (
        <>
          {today.due.map((step) => (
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
          <button type="button" disabled={skipped.length === today.due.length} onClick={done}>
            Done{skipped.length > 0 ? ` (skipping ${skipped.length})` : ""}
          </button>
        </>
      )}
    </div>
  );
}

function RoutineEditor({ products, routines, change }: { products: Product[]; routines: Routines; change: Change }) {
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
      <summary>Routines</summary>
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

function Products({ products, change }: { products: Product[]; change: Change }) {
  const [name, setName] = useState("");
  const [brand, setBrand] = useState("");
  const [ingredients, setIngredients] = useState("");

  async function add(event: React.FormEvent) {
    event.preventDefault();
    const ok = await change("/v1/skin/products", "POST", { name, brand: brand || null, ingredients: ingredients.split(",") });
    if (ok) {
      setName("");
      setBrand("");
      setIngredients("");
    }
  }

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
      <form className="stack" onSubmit={add}>
        <div className="row even">
          <input aria-label="Product" placeholder="Product" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} required />
          <input aria-label="Brand" placeholder="Brand (optional)" value={brand} maxLength={60} onChange={(e) => setBrand(e.target.value)} />
        </div>
        <input
          aria-label="Key ingredients"
          placeholder="Key ingredients, comma separated"
          value={ingredients}
          onChange={(e) => setIngredients(e.target.value)}
        />
        <button type="submit">Add product</button>
      </form>
    </details>
  );
}
