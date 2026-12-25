"use client";

import { useCallback, useEffect, useState } from "react";

import { Skeleton } from "./ui";

// Mirror Goal, Milestone, WeekView and SuggestionDraft in app/growth/goals.py.
const KINDS = ["career", "learning", "project", "personal"] as const;
type Kind = (typeof KINDS)[number];
type Milestone = { id: string; title: string; due_on: string | null; done_at: string | null };
type Goal = { sessions: {day:string; minutes:number; note:string; milestone_id:string|null}[]; id: string; title: string; kind: Kind; status: "active" | "done" | "archived"; milestones: Milestone[] };
type PriorityView = { goal_id: string; milestone_id: string; goal_title: string; title: string; done: boolean };
type WeekView = {
  week_start: string;
  week_end: string;
  priorities: PriorityView[];
  completed: { goal_title: string; title: string; done_on: string }[];
};
type Draft = { milestones: string[]; model: string };

type Data = { state: "loading" } | { state: "ready"; goals: Goal[]; week: WeekView } | { state: "unavailable"; requestId?: string };

async function errorOf(response: Response): Promise<{ message?: string; request_id?: string }> {
  return response.json().catch(() => ({}));
}

async function send(url: string, method: string, body?: unknown): Promise<Response | null> {
  return fetch(url, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => null);
}

async function loadGrowth(): Promise<Data> {
  try {
    const responses = await Promise.all(
      ["/v1/growth/goals", "/v1/growth/weeks/current"].map((url) => fetch(url, { credentials: "same-origin" })),
    );
    const failed = responses.find((response) => !response.ok);
    if (failed) return { state: "unavailable", requestId: (await errorOf(failed)).request_id };
    const [goals, week] = await Promise.all(responses.map((response) => response.json()));
    return { state: "ready", goals, week };
  } catch {
    return { state: "unavailable" };
  }
}

const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

export function GrowthCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [error, setError] = useState("");
  const refresh = useCallback(() => loadGrowth().then(setData), []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Runs a change, then reloads; shows the server's message if it is refused.
  async function change(url: string, method: string, body?: unknown): Promise<Response | null> {
    setError("");
    const response = await send(url, method, body);
    if (!response?.ok) setError((response && (await errorOf(response)).message) || "Could not save that. Try again.");
    await refresh();
    return response;
  }

  if (data.state === "loading") return <Skeleton lines={4} />;
  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Growth</h2>
        <p className="muted">Growth is unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { goals, week } = data;
  const active = goals.filter((goal) => goal.status === "active");
  const finished = goals.filter((goal) => goal.status !== "active");

  return (
    <section className="card">
      <h2>Goals & priorities</h2>
      <Week week={week} goals={active} change={change} />
      {active.map((goal) => (
        <GoalItem key={goal.id} goal={goal} change={change} />
      ))}
      <NewGoal change={change} />
      {finished.length > 0 && (
        <details>
          <summary>Finished and archived</summary>
          {finished.map((goal) => (
            <div key={goal.id} className="workout-head">
              <span className="small">
                {goal.title} <span className="muted">· {goal.status}</span>
              </span>
              <button type="button" className="link quiet" onClick={() => change(`/v1/growth/goals/${goal.id}`, "PATCH", { status: "active" })}>
                Reopen
              </button>
            </div>
          ))}
        </details>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

type Change = (url: string, method: string, body?: unknown) => Promise<Response | null>;

function Week({ week, goals, change }: { week: WeekView; goals: Goal[]; change: Change }) {
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const done = week.priorities.filter((p) => p.done).length;

  function startPicking() {
    setPicked(week.priorities.map((p) => p.milestone_id));
    setPicking(true);
  }

  function toggle(id: string) {
    setPicked(picked.includes(id) ? picked.filter((p) => p !== id) : picked.length < 3 ? [...picked, id] : picked);
  }

  async function save() {
    const priorities = picked.flatMap((milestoneId) => {
      const goal = goals.find((g) => g.milestones.some((m) => m.id === milestoneId));
      return goal ? [{ goal_id: goal.id, milestone_id: milestoneId }] : [];
    });
    const response = await change(`/v1/growth/weeks/${week.week_start}/priorities`, "PUT", { priorities });
    if (response?.ok) setPicking(false);
  }

  return (
    <div className="stack">
      <div className="workout-head">
        <span className="label">
          This week · {shortDate(week.week_start)} – {shortDate(week.week_end)}
          {week.priorities.length > 0 && ` · ${done} / ${week.priorities.length} done`}
        </span>
        {!picking && (
          <button type="button" className="link quiet" onClick={startPicking}>
            {week.priorities.length ? "Change" : "Pick priorities"}
          </button>
        )}
      </div>
      {!picking && week.priorities.length === 0 && <p className="muted small">Pick up to 3 milestones to focus on this week.</p>}
      {!picking &&
        week.priorities.map((p) => (
          <label key={p.milestone_id} className="check">
            <input
              type="checkbox"
              checked={p.done}
              onChange={() => change(`/v1/growth/goals/${p.goal_id}/milestones/${p.milestone_id}`, "PATCH", { done: !p.done })}
            />
            <span>
              {p.title} <span className="muted small">· {p.goal_title}</span>
            </span>
          </label>
        ))}
      {picking && (
        <>
          <p className="muted small">Choose up to 3 ({picked.length} chosen).</p>
          {goals.map((goal) => {
            const open = goal.milestones.filter((m) => !m.done_at);
            if (open.length === 0) return null;
            return (
              <div key={goal.id} className="stack">
                <span className="label">{goal.title}</span>
                {open.map((m) => (
                  <label key={m.id} className="check">
                    <input type="checkbox" checked={picked.includes(m.id)} onChange={() => toggle(m.id)} />
                    <span>{m.title}</span>
                  </label>
                ))}
              </div>
            );
          })}
          <div className="row even">
            <button type="button" onClick={save}>
              Save priorities
            </button>
            <button type="button" className="secondary" onClick={() => setPicking(false)}>
              Cancel
            </button>
          </div>
        </>
      )}
      {week.completed.length > 0 && (
        <details>
          <summary className="small">Finished this week: {week.completed.length}</summary>
          <ul className="muted small">
            {week.completed.map((c, index) => (
              <li key={index}>
                {c.title} · {c.goal_title} · {shortDate(c.done_on)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function GoalItem({ goal, change }: { goal: Goal; change: Change }) {
  const [newTitle, setNewTitle] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [suggesting, setSuggesting] = useState(false);
  const [message, setMessage] = useState("");
  const [minutes,setMinutes] = useState("25");
  const [note,setNote] = useState("");
  const [focus,setFocus] = useState("");
  const done = goal.milestones.filter((m) => m.done_at).length;
  const url = `/v1/growth/goals/${goal.id}`;

  async function add(event: React.FormEvent) {
    event.preventDefault();
    if (!newTitle.trim()) return;
    const response = await change(`${url}/milestones`, "POST", { milestones: [{ title: newTitle.trim() }] });
    if (response?.ok) setNewTitle("");
  }

  async function suggest() {
    setSuggesting(true);
    setMessage("");
    const response = await send(`${url}/suggest`, "POST");
    if (response?.ok) {
      const next: Draft = await response.json();
      setDraft(next);
      setChosen(next.milestones);
    } else {
      setMessage((response && (await errorOf(response)).message) || "Suggestions are unavailable.");
    }
    setSuggesting(false);
  }

  async function accept() {
    if (!draft || chosen.length === 0) return;
    const response = await change(`${url}/milestones`, "POST", { milestones: chosen.map((title) => ({ title })), model: draft.model });
    if (response?.ok) setDraft(null);
  }

  return (
    <details className="goal">
      <summary>
        {goal.title}{" "}
        <span className="muted small">
          · {goal.kind} · {done}/{goal.milestones.length}
        </span>
      </summary>
      <div className="stack">
        {goal.milestones.map((m) => (
          <div key={m.id} className="workout-head">
            <label className="check">
              <input type="checkbox" checked={Boolean(m.done_at)} onChange={() => change(`${url}/milestones/${m.id}`, "PATCH", { done: !m.done_at })} />
              <span className={m.done_at ? "muted" : undefined}>
                {m.title}
                {m.due_on && <span className="muted small"> · due {shortDate(m.due_on)}</span>}
              </span>
            </label>
            <button
              type="button"
              className="link"
              onClick={() => window.confirm(`Remove "${m.title}"?`) && change(`${url}/milestones/${m.id}`, "DELETE")}
            >
              Remove
            </button>
          </div>
        ))}
        <details>
          <summary>Focus sessions · {goal.sessions.reduce((n,s) => n+s.minutes,0)} min</summary>
          <form className="stack" onSubmit={async (e) => {
            e.preventDefault();
            const day = new Date().toLocaleDateString("sv-SE");
            const res = await change(url + "/sessions","POST",{ day, minutes:Number(minutes), note, milestone_id:focus || null });
            if (res?.ok) setNote("");
          }}>
            <label>Minutes<input type="number" min={1} max={1440} required value={minutes} onChange={(e) => setMinutes(e.target.value)}/></label>
            <select aria-label="Milestone advanced" value={focus} onChange={(e) => setFocus(e.target.value)}>
              <option value="">Whole goal</option>{goal.milestones.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}
            </select>
            <input aria-label="Focus session note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="What did you work on?" />
            <button>Log focus session</button>
            {goal.sessions.slice(-10).reverse().map((s,i) => <p className="small" key={i}>{s.day} · {s.minutes} min · {goal.milestones.find((m) => m.id === s.milestone_id)?.title} {s.note}</p>)}
          </form>
        </details>
        <form className="row" onSubmit={add}>
          <input aria-label="New milestone" placeholder="Add a milestone" value={newTitle} maxLength={120} onChange={(e) => setNewTitle(e.target.value)} />
          <button type="submit">Add</button>
        </form>

        {!draft && (
          <button type="button" className="link quiet" disabled={suggesting} onClick={suggest}>
            {suggesting ? "Thinking…" : "Suggest next steps"}
          </button>
        )}
        {message && <p className="muted small">{message}</p>}
        {draft && (
          <div className="stack">
            <p className="muted small">Suggested by {draft.model}. Untick any you don't want.</p>
            {draft.milestones.map((title) => (
              <label key={title} className="check">
                <input
                  type="checkbox"
                  checked={chosen.includes(title)}
                  onChange={() => setChosen(chosen.includes(title) ? chosen.filter((t) => t !== title) : [...chosen, title])}
                />
                <span>{title}</span>
              </label>
            ))}
            <div className="row even">
              <button type="button" disabled={chosen.length === 0} onClick={accept}>
                Add {chosen.length}
              </button>
              <button type="button" className="secondary" onClick={() => setDraft(null)}>
                Cancel
              </button>
            </div>
          </div>
        )}

        <div className="row even">
          <button type="button" className="secondary" onClick={() => change(url, "PATCH", { status: "done" })}>
            Goal done
          </button>
          <button type="button" className="secondary" onClick={() => change(url, "PATCH", { status: "archived" })}>
            Archive
          </button>
        </div>
      </div>
    </details>
  );
}

function NewGoal({ change }: { change: Change }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<Kind>("career");
  const [milestones, setMilestones] = useState("");

  async function create(event: React.FormEvent) {
    event.preventDefault();
    const response = await change("/v1/growth/goals", "POST", { title, kind, milestones: milestones.split("\n") });
    if (response?.ok) {
      setTitle("");
      setMilestones("");
      setOpen(false);
    }
  }

  if (!open) {
    return (
      <button type="button" className="link quiet" onClick={() => setOpen(true)}>
        + New goal
      </button>
    );
  }

  return (
    <form className="stack" onSubmit={create}>
      <input aria-label="Goal" placeholder="Goal, e.g. Crack backend interviews" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} required />
      <div className="chips">
        {KINDS.map((k) => (
          <button type="button" key={k} className={`chip${kind === k ? " on" : ""}`} onClick={() => setKind(k)}>
            {k[0].toUpperCase() + k.slice(1)}
          </button>
        ))}
      </div>
      <textarea
        aria-label="First milestones"
        rows={3}
        placeholder={"First milestones, one per line (optional)\nRevise arrays and hashing\nSolve 20 graph problems"}
        value={milestones}
        onChange={(e) => setMilestones(e.target.value)}
      />
      <div className="row even">
        <button type="submit">Create goal</button>
        <button type="button" className="secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}
