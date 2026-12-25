"use client";

import { useCallback, useEffect, useState } from "react";

import { Skeleton } from "./ui";

// Mirror IncomeView in app/finance/income.py, and Portfolio and the holding models in app/finance/investments.py.
type Source = { name: string; amount: number };
type IncomeView = { sources: Source[]; total: number };

type ManualPrice = { manual_price: number | null; manual_price_on: string | null };
type StockIn = ManualPrice & { kind: "stock"; symbol: string; name: string; quantity: number; avg_price: number };
type FundIn = ManualPrice & { kind: "fund"; scheme_code: string; name: string; invested: number; units: number | null };
type DepositIn = { kind: "fd"; name: string; principal: number; rate: number; start_date: string; maturity_date: string; interest_paid_out: boolean };
type HoldingIn = StockIn | FundIn | DepositIn;
type Holding = HoldingIn & { id: string };
type Price = { price: number; as_of: string; source: "nse" | "bse" | "amfi" | "manual" };
type HoldingValue = {
  holding: Holding;
  invested: number;
  price: Price | null;
  value: number | null;
  gain: number | null;
  gain_pct: number | null;
  maturity_value: number | null;
};
type Portfolio = {
  holdings: HoldingValue[];
  invested: number;
  value: number;
  gain: number;
  gain_pct: number | null;
  unvalued: number;
  allocation: { kind: Holding["kind"]; share: number }[];
};
type Instrument = { code: string; name: string; price: number; as_of: string };

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const exact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const longDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const signed = (n: number) => `${n >= 0 ? "+" : "−"}${inr.format(Math.abs(n))}`;
const pct = (n: number) => `${n >= 0 ? "+" : "−"}${Math.abs(n).toFixed(2)}%`;
// Investments keep paise: share prices and small gains move in fractions of a rupee.
const signedExact = (n: number) => `${n >= 0 ? "+" : "−"}${exact.format(Math.abs(n))}`;
const KIND_NAMES = { stock: "Stocks & ETFs", fund: "Mutual funds", fd: "Fixed deposits" };
const SOURCE_NAMES = { nse: "NSE close", bse: "BSE close", amfi: "NAV", manual: "your price" };

async function send(url: string, method: string, body?: unknown): Promise<string | null> {
  const response = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => null);
  if (response?.ok) return null;
  const error = response ? await response.json().catch(() => ({})) : {};
  return error.message || "Could not save that. Try again.";
}

// --- Income, inside the Finance card ---

export function Income({ spent }: { spent: number | null }) {
  const [income, setIncome] = useState<IncomeView | null | "error">(null);
  const [draft, setDraft] = useState<{ name: string; amount: string }[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const response = await fetch("/v1/finance/income", { credentials: "same-origin" }).catch(() => null);
    if (!response?.ok) return setIncome("error");
    const view: IncomeView = await response.json();
    setIncome(view);
    setDraft(view.sources.map((s) => ({ name: s.name, amount: String(s.amount) })));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (income === null) return null;
  if (income === "error") return <p className="muted small">Income is unavailable right now.</p>;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const sources = draft.filter((s) => s.name.trim()).map((s) => ({ name: s.name.trim(), amount: Math.round(Number(s.amount) || 0) }));
    setError((await send("/v1/finance/income", "PUT", { sources })) ?? "");
    await load();
  }

  const update = (index: number, field: "name" | "amount", value: string) =>
    setDraft(draft.map((s, i) => (i === index ? { ...s, [field]: value } : s)));
  const saved = spent === null ? null : income.total - spent;

  return (
    <>
      {income.total > 0 && saved !== null && (
        <div className="stats">
          <div>
            <span className="label">Income</span>
            <span className="value">{inr.format(income.total)}</span>
          </div>
          <div>
            <span className="label">Left this month</span>
            <span className={`value${saved < 0 ? " down" : ""}`}>{inr.format(saved)}</span>
          </div>
          <div>
            <span className="label">Savings rate</span>
            <span className={`value${saved < 0 ? " down" : ""}`}>{Math.round((saved / income.total) * 100)}%</span>
          </div>
        </div>
      )}
      <details>
        <summary>
          {income.total > 0 ? `Income: ${inr.format(income.total)} a month` : "Add your monthly income"}
        </summary>
        <form className="stack" onSubmit={save}>
          {draft.map((s, i) => (
            <div key={i} className="row even">
              <input aria-label="Source" placeholder="Source, e.g. Salary" value={s.name} maxLength={40} onChange={(e) => update(i, "name", e.target.value)} />
              <input
                aria-label="Amount a month"
                placeholder="₹ a month"
                inputMode="numeric"
                value={s.amount}
                onChange={(e) => update(i, "amount", e.target.value.replace(/[^\d]/g, ""))}
              />
            </div>
          ))}
          <button type="button" className="link quiet" onClick={() => setDraft([...draft, { name: "", amount: "" }])}>
            + Add a source
          </button>
          <button type="submit">Save income</button>
          <p className="muted small">Left this month is income minus the bank debits the CFO has seen this month.</p>
        </form>
      </details>
      {error && <p className="error">{error}</p>}
    </>
  );
}

// --- Credit cards, inside the Finance card ---

// Mirror CardSummary in app/finance/client.py, and CardIn and CardView in app/finance/card.py.
export type CardAlerts = {
  key?: string;
  available_limit: number;
  available_limit_at: string;
  spent_this_month: number;
  tracking_since: string;
  total_limit?: number | null;
  last_payment_on?: string | null;
};
type CardKey = "idfc" | "icici";
type Emi = { name: string; amount: number; months: number; booked_on: string };
type CardSettings = { key: CardKey; name: string; limit: number; statement_day: number; due_day: number | null; emis: Emi[] };
type EmiStatus = { name: string; months: number; billed: number; installment: number };
type CardView = { statement_on: string; due_on: string | null; collection: number; card: CardSettings; emis: EmiStatus[]; emis_monthly: number; emis_unbilled: number };
type EmiDraft = { name: string; amount: string; months: string; booked_on: string };

const CARD_KEYS: { key: CardKey; label: string }[] = [
  { key: "idfc", label: "IDFC FIRST card" },
  { key: "icici", label: "ICICI card" },
];

export function CreditCards({ alerts }: { alerts: CardAlerts[] }) {
  const [views, setViews] = useState<CardView[] | null | "error">(null);

  const load = useCallback(async () => {
    const response = await fetch("/v1/finance/cards", { credentials: "same-origin" }).catch(() => null);
    setViews(response?.ok ? await response.json() : "error");
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (views === null) return null;
  if (views === "error") return <p className="muted small">Card settings are unavailable right now.</p>;
  return (
    <>
      {views.length > 0 && <div className="stack">
        <h3>Payment calendar</h3>
        {[...views].sort((a,b) => (a.due_on || "z").localeCompare(b.due_on || "z")).map((v) => {
          const payment = alerts.find((a) => a.key === v.card.key)?.last_payment_on;
          return <div className="workout" key={v.card.key}>
            <div className="section-head"><strong>{v.card.name}</strong><span>{v.due_on ? "Due " + shortDate(v.due_on) : "No due date"}</span></div>
            <p className="small muted">Statement {shortDate(v.statement_on)}{v.collection > 0 ? " · EMI collection ₹" + v.collection.toLocaleString("en-IN") : ""}</p>
            {payment && <p className="small muted">Last payment alert {shortDate(payment)}</p>}
          </div>;
        })}
      </div>}
      {CARD_KEYS.map(({ key, label }) => (
        <CreditCard
          key={key}
          cardKey={key}
          label={label}
          view={views.find((v) => v.card.key === key) ?? null}
          alerts={alerts.find((a) => (a.key ?? "idfc") === key) ?? null}
          reload={load}
        />
      ))}
    </>
  );
}

type CardProps = { cardKey: CardKey; label: string; view: CardView | null; alerts: CardAlerts | null; reload: () => Promise<void> };

function CreditCard({ cardKey, label, view, alerts, reload }: CardProps) {
  const card = view?.card ?? null;
  const [draft, setDraft] = useState({
    name: card?.name ?? "",
    limit: card ? String(card.limit) : text(alerts?.total_limit),
    statement_day: card ? String(card.statement_day) : "",
    due_day: text(card?.due_day),
  });
  const [emis, setEmis] = useState<EmiDraft[]>(() =>
    (card?.emis ?? []).map((e) => ({ ...e, amount: String(e.amount), months: String(e.months) })),
  );
  const [error, setError] = useState("");

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const body = {
      name: draft.name.trim(),
      limit: Number(draft.limit),
      statement_day: Number(draft.statement_day),
      due_day: num(draft.due_day),
      emis: emis
        .filter((e) => e.name.trim())
        .map((e) => ({ name: e.name.trim(), amount: Number(e.amount), months: Number(e.months), booked_on: e.booked_on })),
    };
    setError((await send(`/v1/finance/cards/${cardKey}`, "PUT", body)) ?? "");
    await reload();
  }

  const digits = (field: keyof typeof draft) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setDraft({ ...draft, [field]: e.target.value.replace(/[^\d]/g, "") });
  const setEmi = (index: number, field: keyof EmiDraft, value: string) =>
    setEmis(emis.map((e, i) => (i === index ? { ...e, [field]: value } : e)));
  const used = card && alerts ? card.limit - alerts.available_limit : null;
  const unbilled = view?.emis_unbilled ?? 0;
  const asOf = alerts
    ? new Date(alerts.available_limit_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
    : null;

  return (
    <>
      {card && used !== null && (
        <div className="stats">
          <div>
            <span className="label">{card.name} used</span>
            <span className={`value${used > card.limit * 0.3 ? " down" : ""}`}>{inr.format(used)}</span>
          </div>
          <div>
            <span className="label">Of limit</span>
            <span className="value">{Math.round((used / card.limit) * 100)}%</span>
          </div>
          {unbilled > 0 ? (
            <div>
              <span className="label">Your own use</span>
              <span className="value">{inr.format(Math.max(used - unbilled, 0))}</span>
            </div>
          ) : (
            <div>
              <span className="label">Spent this month</span>
              <span className="value">{inr.format(alerts!.spent_this_month)}</span>
            </div>
          )}
        </div>
      )}
      {view && view.emis.length > 0 && (
        <p className="small">
          EMIs others pay you for: {inr.format(view.emis_monthly)} a month, {inr.format(unbilled)} still to be billed (
          {view.emis.map((e) => `${e.name} ${e.billed} of ${e.months}`).join(", ")}).
        </p>
      )}
      <details>
        <summary>{card ? `Card: ${card.name}` : `Add your ${label}`}</summary>
        <form className="stack" onSubmit={save}>
          <div className="row even">
            <label className="small">
              Card name
              <input value={draft.name} maxLength={40} onChange={(e) => setDraft({ ...draft, name: e.target.value })} required />
            </label>
            <label className="small">
              Credit limit ₹
              <input inputMode="numeric" value={draft.limit} onChange={digits("limit")} required />
            </label>
          </div>
          <div className="row even">
            <label className="small">
              Statement day (1–31)
              <input inputMode="numeric" value={draft.statement_day} onChange={digits("statement_day")} required />
            </label>
            <label className="small">
              Due day (1–31)
              <input inputMode="numeric" value={draft.due_day} onChange={digits("due_day")} />
            </label>
          </div>
          <p className="small">EMIs someone else pays you for</p>
          {emis.map((e, i) => (
            <div key={i} className="stack exercise">
              <div className="row even">
                <label className="small">
                  Name
                  <input placeholder="e.g. Phone" maxLength={40} value={e.name} onChange={(x) => setEmi(i, "name", x.target.value)} />
                </label>
                <label className="small">
                  Amount ₹
                  <input inputMode="numeric" value={e.amount} onChange={(x) => setEmi(i, "amount", x.target.value.replace(/[^\d]/g, ""))} />
                </label>
              </div>
              <div className="row even">
                <label className="small">
                  Months
                  <input inputMode="numeric" value={e.months} onChange={(x) => setEmi(i, "months", x.target.value.replace(/[^\d]/g, ""))} />
                </label>
                <label className="small">
                  Booked on
                  <input type="date" value={e.booked_on} onChange={(x) => setEmi(i, "booked_on", x.target.value)} />
                </label>
              </div>
              <button type="button" className="link" onClick={() => setEmis(emis.filter((_, j) => j !== i))}>
                Remove EMI
              </button>
            </div>
          ))}
          <button type="button" className="link quiet" onClick={() => setEmis([...emis, { name: "", amount: "", months: "", booked_on: "" }])}>
            + Add an EMI
          </button>
          <button type="submit">Save card</button>
          <p className="muted small">
            {asOf ? `Used is your limit minus the available limit in the latest card alert (${asOf}). ` : "No alerts read for this card yet. "}
            {alerts?.last_payment_on ? `Last bill payment seen ${shortDate(alerts.last_payment_on)}. ` : ""}
            {card && !card.due_day ? "Add the due day (from your statement) to get bill reminders. " : "Bill reminders start 5 days before the due day. "}
            For EMIs, enter the amount, months, and booking date from the card app&apos;s EMI section.
          </p>
        </form>
      </details>
      {error && <p className="error">{error}</p>}
    </>
  );
}

// --- Investments ---

type Data = { state: "loading" } | { state: "ready"; portfolio: Portfolio } | { state: "unavailable"; requestId?: string };

export function InvestmentsCard() {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [editing, setEditing] = useState<Holding | "new" | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/v1/finance/portfolio", { credentials: "same-origin" });
      if (response.ok) return setData({ state: "ready", portfolio: await response.json() });
      const body = await response.json().catch(() => ({}));
      setData({ state: "unavailable", requestId: body.request_id });
    } catch {
      setData({ state: "unavailable" });
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function remove(holding: Holding) {
    if (!window.confirm(`Remove ${holding.name}?`)) return;
    setError((await send(`/v1/finance/holdings/${holding.id}`, "DELETE")) ?? "");
    await refresh();
  }

  if (data.state === "loading") return <Skeleton lines={4} />;
  if (data.state === "unavailable") {
    return (
      <section className="card">
        <h2>Investments</h2>
        <p className="muted">Investments are unavailable right now.</p>
        {data.requestId && <p className="muted small">Request ID: {data.requestId}</p>}
      </section>
    );
  }

  const { portfolio } = data;
  return (
    <section className="card">
      <h2>Investments</h2>
      {portfolio.holdings.length > 0 && (
        <>
          <div className="stats wide">
            <div>
              <span className="label">Value</span>
              <span className="value">{exact.format(portfolio.value)}</span>
            </div>
            <div>
              <span className="label">Invested</span>
              <span className="value">{exact.format(portfolio.invested)}</span>
            </div>
            <div>
              <span className="label">Gain</span>
              <span className={`value${portfolio.gain < 0 ? " down" : ""}`}>
                {portfolio.gain_pct === null ? "—" : pct(portfolio.gain_pct)}
              </span>
            </div>
          </div>
          <Allocation allocation={portfolio.allocation} />
          {portfolio.unvalued > 0 && <p className="muted small">{portfolio.unvalued} counted at cost until priced</p>}
          <Gains holdings={portfolio.holdings} />
        </>
      )}
      {portfolio.holdings.map((v) =>
        editing !== "new" && editing?.id === v.holding.id ? (
          <HoldingForm key={v.holding.id} initial={v.holding} done={() => setEditing(null)} refresh={refresh} />
        ) : (
          <HoldingRow key={v.holding.id} value={v} edit={() => setEditing(v.holding)} remove={() => remove(v.holding)} />
        ),
      )}
      {editing === "new" ? (
        <HoldingForm done={() => setEditing(null)} refresh={refresh} />
      ) : (
        <button type="button" className="secondary" onClick={() => setEditing("new")}>
          Add a holding
        </button>
      )}
      {error && <p className="error">{error}</p>}
      <p className="muted small">Official end-of-day prices: NSE (or BSE) closing prices and AMFI NAVs. FD values are estimates from the rate.</p>
    </section>
  );
}

// One whole split by kind: a thin bar, with the legend carrying each share.
function Allocation({ allocation }: { allocation: Portfolio["allocation"] }) {
  const parts = allocation.filter((a) => a.share > 0);
  return (
    <div className="stack">
      <div className="split" role="img" aria-label={`Allocation: ${parts.map((a) => `${KIND_NAMES[a.kind]} ${Math.round(a.share * 100)}%`).join(", ")}`}>
        {parts.map((a) => (
          <span key={a.kind} className={`split-part ${a.kind}`} style={{ flexGrow: a.share }} />
        ))}
      </div>
      <span className="legend split-legend">
        {parts.map((a) => (
          <span key={a.kind}>
            <i className={`swatch ${a.kind}`} /> {KIND_NAMES[a.kind]} {Math.round(a.share * 100)}%
          </span>
        ))}
      </span>
    </div>
  );
}

// Return per holding from a zero line: gains to the right, losses to the left, figure printed.
function Gains({ holdings }: { holdings: HoldingValue[] }) {
  const rows = holdings.filter((v) => v.gain !== null && v.gain_pct !== null).sort((a, b) => (b.gain_pct as number) - (a.gain_pct as number));
  if (rows.length < 2) return null;
  const most = Math.max(...rows.map((v) => Math.abs(v.gain_pct as number)), 0.1);
  return (
    <div className="stack">
      <span className="label">Return by holding</span>
      <ul className="diverge">
        {rows.map((v) => {
          const share = Math.abs(v.gain_pct as number) / most;
          const loss = (v.gain as number) < 0;
          return (
            <li key={v.holding.id}>
              <span className="diverge-name">{v.holding.name}</span>
              <span className="diverge-track" aria-hidden="true">
                <i className={loss ? "loss" : "gain"} style={{ width: `${share * 50}%` }} />
              </span>
              <span className={`diverge-figure${loss ? " down" : ""}`}>
                {pct(v.gain_pct as number)} · {signedExact(v.gain as number)}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function HoldingRow({ value: v, edit, remove }: { value: HoldingValue; edit: () => void; remove: () => void }) {
  const h = v.holding;
  let detail: string;
  if (h.kind === "fd") {
    detail = `${h.rate}% · matures ${longDate(h.maturity_date)}${v.maturity_value ? ` · ${exact.format(v.maturity_value)} then` : ""} · estimated`;
  } else {
    const price = v.price ? `${exact.format(v.price.price)} ${SOURCE_NAMES[v.price.source]}, ${shortDate(v.price.as_of)}` : "No price yet";
    const amount = h.kind === "stock" ? `${h.quantity} × avg ${exact.format(h.avg_price)}` : h.units ? `${h.units} units` : "Units not entered yet";
    detail = `${h.kind === "stock" ? `${h.symbol} · ` : ""}${amount} · ${price}`;
  }
  return (
    <div className="item">
      <div className="workout-head">
        <strong>{h.name}</strong>
        <span className="tabular">{exact.format(v.value === null ? v.invested : v.value)}</span>
      </div>
      <div className="muted small">{detail}</div>
      <div className="workout-head">
        <span className={`small${v.gain !== null && v.gain < 0 ? " down" : ""}`}>
          {v.gain === null || v.gain_pct === null ? `Invested ${exact.format(v.invested)}` : `${signedExact(v.gain)} (${pct(v.gain_pct)}) on ${exact.format(v.invested)}`}
        </span>
        <span>
          <button type="button" className="link" onClick={edit}>
            Edit
          </button>{" "}
          <button type="button" className="link" onClick={remove}>
            Remove
          </button>
        </span>
      </div>
    </div>
  );
}

const KINDS: { kind: Holding["kind"]; label: string }[] = [
  { kind: "stock", label: "Stock / ETF" },
  { kind: "fund", label: "Mutual fund" },
  { kind: "fd", label: "FD" },
];

const text = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));
const num = (s: string) => (s.trim() === "" ? null : Number(s));

function HoldingForm({ initial, done, refresh }: { initial?: Holding; done: () => void; refresh: () => Promise<void> }) {
  const [kind, setKind] = useState<Holding["kind"]>(initial?.kind ?? "stock");
  const [picked, setPicked] = useState<{ code: string; name: string } | null>(
    initial?.kind === "stock" ? { code: initial.symbol, name: initial.name } : initial?.kind === "fund" ? { code: initial.scheme_code, name: initial.name } : null,
  );
  const [f, setF] = useState<Record<string, string>>(() => {
    const i = initial as Partial<Omit<StockIn, "kind"> & Omit<FundIn, "kind"> & Omit<DepositIn, "kind">> | undefined;
    return {
      name: initial?.kind === "fd" ? initial.name : "",
      quantity: text(i?.quantity),
      avg_price: text(i?.avg_price),
      invested: text(i?.invested),
      units: text(i?.units),
      manual_price: text(i?.manual_price),
      manual_price_on: i?.manual_price_on ?? "",
      principal: text(i?.principal),
      rate: text(i?.rate),
      start_date: i?.start_date ?? "",
      maturity_date: i?.maturity_date ?? "",
    };
  });
  const [paidOut, setPaidOut] = useState(initial?.kind === "fd" ? initial.interest_paid_out : false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (field: string) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [field]: e.target.value });

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const manual = { manual_price: num(f.manual_price), manual_price_on: f.manual_price_on || null };
    let body: HoldingIn;
    if (kind === "fd") {
      body = {
        kind,
        name: f.name.trim(),
        principal: Number(f.principal),
        rate: Number(f.rate),
        start_date: f.start_date,
        maturity_date: f.maturity_date,
        interest_paid_out: paidOut,
      };
    } else if (!picked) {
      return setError(kind === "stock" ? "Find and pick the stock or ETF first." : "Find and pick the fund first.");
    } else if (kind === "stock") {
      body = { kind, symbol: picked.code, name: picked.name, quantity: Number(f.quantity), avg_price: Number(f.avg_price), ...manual };
    } else {
      body = { kind, scheme_code: picked.code, name: picked.name, invested: Number(f.invested), units: num(f.units), ...manual };
    }
    setSaving(true);
    const failed = await send(initial ? `/v1/finance/holdings/${initial.id}` : "/v1/finance/holdings", initial ? "PUT" : "POST", body);
    setSaving(false);
    if (failed) return setError(failed);
    await refresh();
    done();
  }

  const decimal = { inputMode: "decimal" as const, pattern: "[0-9]*[.]?[0-9]*" };
  return (
    <form className="stack item" onSubmit={save}>
      {!initial && (
        <div className="chips">
          {KINDS.map((k) => (
            <button
              key={k.kind}
              type="button"
              className={`chip${kind === k.kind ? " on" : ""}`}
              onClick={() => {
                setKind(k.kind);
                setPicked(null);
              }}
            >
              {k.label}
            </button>
          ))}
        </div>
      )}
      {kind !== "fd" && <Picker kind={kind} picked={picked} pick={setPicked} />}
      {kind === "stock" && (
        <div className="row even">
          <input aria-label="Quantity" placeholder="Quantity" {...decimal} value={f.quantity} onChange={set("quantity")} required />
          <input aria-label="Average price" placeholder="Avg buy price ₹" {...decimal} value={f.avg_price} onChange={set("avg_price")} required />
        </div>
      )}
      {kind === "fund" && (
        <div className="row even">
          <input aria-label="Amount invested" placeholder="Invested ₹" {...decimal} value={f.invested} onChange={set("invested")} required />
          <input aria-label="Units" placeholder="Units (once allotted)" {...decimal} value={f.units} onChange={set("units")} />
        </div>
      )}
      {kind !== "fd" && (
        <details open={Boolean(f.manual_price)}>
          <summary className="small">Price missing or late? Enter it</summary>
          <div className="row even">
            <input aria-label="Your price" placeholder={kind === "stock" ? "Price ₹" : "NAV ₹"} {...decimal} value={f.manual_price} onChange={set("manual_price")} />
            <input aria-label="Price date" type="date" value={f.manual_price_on} onChange={set("manual_price_on")} required={Boolean(f.manual_price)} />
          </div>
          <p className="muted small">Used until an official price with a later date is available.</p>
        </details>
      )}
      {kind === "fd" && (
        <>
          <input aria-label="Bank" placeholder="Bank or label" value={f.name} maxLength={80} onChange={set("name")} required />
          <div className="row even">
            <input aria-label="Principal" placeholder="Principal ₹" {...decimal} value={f.principal} onChange={set("principal")} required />
            <input aria-label="Interest rate" placeholder="Rate % a year" {...decimal} value={f.rate} onChange={set("rate")} required />
          </div>
          <div className="row even">
            <label className="small">
              Start
              <input type="date" value={f.start_date} onChange={set("start_date")} required />
            </label>
            <label className="small">
              Matures
              <input type="date" value={f.maturity_date} onChange={set("maturity_date")} required />
            </label>
          </div>
          <label className="check small">
            <input type="checkbox" checked={paidOut} onChange={(e) => setPaidOut(e.target.checked)} />
            Interest is paid out (not added to the deposit)
          </label>
        </>
      )}
      <div className="actions">
        <button type="submit" disabled={saving}>
          {saving ? "Saving…" : initial ? "Save" : "Add"}
        </button>
        <button type="button" className="text" onClick={done}>
          Cancel
        </button>
      </div>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function Picker({ kind, picked, pick }: { kind: "stock" | "fund"; picked: { code: string; name: string } | null; pick: (p: { code: string; name: string } | null) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Instrument[] | null>(null);
  const [error, setError] = useState("");
  const [finding, setFinding] = useState(false);

  async function find() {
    if (!query.trim()) return;
    setFinding(true);
    setError("");
    const url = `/v1/finance/${kind === "stock" ? "stocks" : "funds"}?q=${encodeURIComponent(query.trim())}`;
    const response = await fetch(url, { credentials: "same-origin" }).catch(() => null);
    if (response?.ok) setResults(await response.json());
    else setError((response && (await response.json().catch(() => ({}))).message) || "Search is unavailable right now.");
    setFinding(false);
  }

  if (picked) {
    return (
      <div className="workout-head">
        <span className="small">
          <strong>{picked.name}</strong> <span className="muted">· {kind === "stock" ? `NSE ${picked.code}` : `AMFI ${picked.code}`}</span>
        </span>
        <button type="button" className="link quiet" onClick={() => pick(null)}>
          Change
        </button>
      </div>
    );
  }
  return (
    <div className="stack">
      <div className="row search">
        <input
          aria-label={kind === "stock" ? "NSE symbol or name" : "Fund name"}
          placeholder={kind === "stock" ? "NSE symbol or name" : "Fund name, e.g. flexi cap direct growth"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              find();
            }
          }}
        />
        <button type="button" className="secondary" disabled={finding} onClick={find}>
          {finding ? "…" : "Find"}
        </button>
      </div>
      {results?.length === 0 && <p className="muted small">Nothing found. Try fewer words.</p>}
      {results?.map((r) => (
        <button key={r.code} type="button" className="pick" onClick={() => pick({ code: r.code, name: r.name })}>
          <span>{r.name}</span>
          <span className="muted small">
            {kind === "stock" ? r.code : `Code ${r.code}`} · {exact.format(r.price)} on {shortDate(r.as_of)}
          </span>
        </button>
      ))}
      {error && <p className="error">{error}</p>}
    </div>
  );
}

// --- Money held for parents ---

// Mirror ParentsView, EntryIn and OnHandIn in app/finance/parents.py.
type ParentsKind = "received" | "household" | "gave_back" | "used" | "repaid";
type ParentsEntry = { id: string; kind: ParentsKind; amount: number; happened_on: string; note: string };
type ParentsView = { held: number; on_hand: number | null; on_hand_on: string | null; owed: number | null; entries: ParentsEntry[] };

const PARENTS_KINDS: { kind: ParentsKind; label: string; sign: 1 | -1; hint: string }[] = [
  { kind: "received", label: "They gave", sign: 1, hint: "e.g. Kept for them" },
  { kind: "household", label: "Household", sign: -1, hint: "What and where, e.g. Groceries at the market" },
  { kind: "gave_back", label: "Gave back", sign: -1, hint: "e.g. Sent to mother" },
];
// Kinds from before "You have" replaced them: still listed, no longer counted.
const OLD_KINDS: Record<string, string> = { used: "I used (old, not counted)", repaid: "I put back (old, not counted)" };
const localToday = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD

// Theirs and what you have on one scale; the gap between them is what to put back.
function Compare({ view }: { view: ParentsView & { on_hand: number; owed: number } }) {
  const top = Math.max(view.held, view.on_hand, 1);
  const at = (v: number) => (Math.max(v, 0) / top) * 100;
  const rows = [
    { label: "Theirs", from: 0, to: view.held, figure: inr.format(view.held), total: true },
    { label: "You have", from: 0, to: view.on_hand, figure: inr.format(view.on_hand), total: true },
    ...(view.owed > 0 ? [{ label: "To put back", from: view.on_hand, to: view.held, figure: inr.format(view.owed), total: false }] : []),
  ];
  return (
    <ul className="steps" aria-label={`Theirs ${inr.format(view.held)}, you have ${inr.format(view.on_hand)}`}>
      {rows.map((r) => (
        <li key={r.label} className={r.total ? "total" : undefined}>
          <span className="steps-name">{r.label}</span>
          <span className="steps-track" aria-hidden="true">
            <i style={{ left: `${at(r.from)}%`, width: `${Math.max(at(r.to) - at(r.from), 0.5)}%` }} />
          </span>
          <span className={`steps-figure${r.total ? "" : " down"}`}>{r.figure}</span>
        </li>
      ))}
    </ul>
  );
}

export function ParentsMoneyCard() {
  const [view, setView] = useState<ParentsView | null | "error">(null);
  const [kind, setKind] = useState<ParentsKind>("received");
  const [amount, setAmount] = useState("");
  const [on, setOn] = useState(localToday);
  const [note, setNote] = useState("");
  const [have, setHave] = useState("");
  const [error, setError] = useState("");
  const [show, setShow] = useState<ParentsKind | "all">("all");

  const load = useCallback(async () => {
    const response = await fetch("/v1/finance/parents", { credentials: "same-origin" }).catch(() => null);
    setView(response?.ok ? await response.json() : "error");
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (view === null) return <Skeleton lines={3} />;
  if (view === "error") {
    return (
      <section className="card">
        <h2>Parents&apos; money</h2>
        <p className="muted">Parents&apos; money is unavailable right now.</p>
      </section>
    );
  }

  async function add(event: React.FormEvent) {
    event.preventDefault();
    const failed = await send("/v1/finance/parents/entries", "POST", { kind, amount: Number(amount), happened_on: on, note: note.trim() });
    setError(failed ?? "");
    if (!failed) {
      setAmount("");
      setNote("");
    }
    await load();
  }

  async function updateHave(event: React.FormEvent) {
    event.preventDefault();
    const failed = await send("/v1/finance/parents/on-hand", "PUT", { amount: Number(have) });
    setError(failed ?? "");
    if (!failed) setHave("");
    await load();
  }

  async function remove(entry: ParentsEntry) {
    if (!window.confirm(`Remove ${inr.format(entry.amount)} from ${shortDate(entry.happened_on)}?`)) return;
    setError((await send(`/v1/finance/parents/entries/${entry.id}`, "DELETE")) ?? "");
    await load();
  }

  const chosen = PARENTS_KINDS.find((k) => k.kind === kind)!;
  const shown = show === "all" ? view.entries : view.entries.filter((e) => e.kind === show);
  const known = view.on_hand !== null && view.owed !== null;
  return (
    <section className="card">
      <h2>Parents&apos; money</h2>
      {view.entries.length > 0 && (
        <div className="stats">
          <div>
            <span className="label">Theirs</span>
            <span className="value">{inr.format(view.held)}</span>
          </div>
          <div>
            <span className="label">You have</span>
            <span className="value">{view.on_hand === null ? "—" : inr.format(view.on_hand)}</span>
          </div>
          <div>
            <span className="label">To put back</span>
            <span className={`value${view.owed ? " down" : ""}`}>{view.owed === null ? "—" : inr.format(view.owed)}</span>
          </div>
        </div>
      )}
      {known && view.entries.length > 0 && <Compare view={view as ParentsView & { on_hand: number; owed: number }} />}
      {known && (view.owed as number) > 0 && (
        <p className="small">Put {inr.format(view.owed as number)} back from your next income, before spending or investing more, then update what you have.</p>
      )}
      {known && view.on_hand! > view.held && (
        <p className="muted small">You have {inr.format(view.on_hand! - view.held)} more than is theirs: that part is yours.</p>
      )}
      {view.entries.length > 0 && (
        <form className="stack" onSubmit={updateHave}>
          <span className="label">
            {view.on_hand === null ? "How much of their money do you have right now?" : `You have · updated ${shortDate(view.on_hand_on as string)}`}
          </span>
          <div className="row">
            <input
              aria-label="Amount of their money you have"
              placeholder={view.on_hand === null ? "₹ amount" : `₹${view.on_hand.toLocaleString("en-IN")}`}
              inputMode="numeric"
              value={have}
              onChange={(e) => setHave(e.target.value.replace(/[^\d]/g, ""))}
              required
            />
            <button type="submit" className="secondary" disabled={have === ""}>
              Update
            </button>
          </div>
        </form>
      )}
      <details open={view.entries.length === 0}>
        <summary>Add an entry</summary>
        <form className="stack" onSubmit={add}>
          <div className="chips">
            {PARENTS_KINDS.map((k) => (
              <button key={k.kind} type="button" className={`chip${kind === k.kind ? " on" : ""}`} onClick={() => setKind(k.kind)}>
                {k.label}
              </button>
            ))}
          </div>
          <div className="row even">
            <input
              aria-label="Amount"
              placeholder="₹ amount"
              inputMode="numeric"
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^\d]/g, ""))}
              required
            />
            <input aria-label="Date" type="date" value={on} max={localToday()} onChange={(e) => setOn(e.target.value)} required />
          </div>
          <input aria-label="Note" placeholder={chosen.hint} maxLength={80} value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="submit" disabled={!amount || Number(amount) <= 0}>
            Add
          </button>
          <p className="muted small">
            Theirs is what they gave, less household costs and what you gave back. Update You have whenever it changes; whatever is
            short of theirs is what to put back.
          </p>
        </form>
      </details>
      {error && <p className="error">{error}</p>}
      {view.entries.length > 0 && (
        <details>
          <summary>Entries ({view.entries.length})</summary>
          <div className="chips">
            {[{ kind: "all" as const, label: "All" }, ...PARENTS_KINDS].map((k) => (
              <button key={k.kind} type="button" className={`chip${show === k.kind ? " on" : ""}`} onClick={() => setShow(k.kind)}>
                {k.label}
              </button>
            ))}
          </div>
          {show !== "all" && (
            <p className="small">
              {PARENTS_KINDS.find((k) => k.kind === show)!.label}: {inr.format(shown.reduce((sum, e) => sum + e.amount, 0))} in {shown.length}{" "}
              {shown.length === 1 ? "entry" : "entries"}.
            </p>
          )}
          <ul className="rows">
            {shown.map((e) => {
              const k = PARENTS_KINDS.find((x) => x.kind === e.kind);
              const label = k?.label ?? OLD_KINDS[e.kind] ?? e.kind;
              return (
                <li key={e.id}>
                  <span>
                    {shortDate(e.happened_on)} · {label}
                    {e.note && <span className="muted"> · {e.note}</span>}
                  </span>
                  <span style={{ whiteSpace: "nowrap" }}>
                    <span className={`tabular${k ? (k.sign < 0 ? " down" : "") : " muted"}`}>{k ? signed(k.sign * e.amount) : inr.format(e.amount)}</span>{" "}
                    <button type="button" className="link" aria-label={`Remove ${label} ${inr.format(e.amount)}`} onClick={() => remove(e)}>
                      ×
                    </button>
                  </span>
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </section>
  );
}
