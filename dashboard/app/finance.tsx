"use client";

import { useCallback, useEffect, useState } from "react";

import { Skeleton, Waking } from "./ui";

// Mirror IncomeView in app/finance/income.py, and Portfolio and the holding models in app/finance/investments.py.
type Source = { name: string; amount: number };
type IncomeView = { sources: Source[]; total: number };

type ManualPrice = { manual_price: number | null; manual_price_on: string | null };
type StockIn = ManualPrice & { kind: "stock"; symbol: string; name: string; quantity: number; avg_price: number };
type FundIn = ManualPrice & { kind: "fund"; scheme_code: string; name: string; invested: number; units: number | null };
type DepositIn = { kind: "fd"; name: string; principal: number; rate: number; start_date: string; maturity_date: string; interest_paid_out: boolean };
type HoldingIn = StockIn | FundIn | DepositIn;
type Trade = { side: "buy" | "sell" | "snapshot"; price: number; quantity: number; day: string; fees: number; realised: number | null; proceeds: number | null };
type Holding = (StockIn | FundIn) & { id: string; trades: Trade[] } | DepositIn & { id: string; trades?: never };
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
export type Portfolio = {
  closed: Position[]; realised: number;
  holdings: HoldingValue[];
  invested: number;
  value: number;
  gain: number;
  gain_pct: number | null;
  unvalued: number;
  allocation: { kind: Holding["kind"]; share: number }[];
};
type Instrument = { code: string; name: string; price: number; as_of: string };

export const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const exact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const longDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const signed = (n: number) => `${n >= 0 ? "+" : "−"}${inr.format(Math.abs(n))}`;
const pct = (n: number) => `${n >= 0 ? "+" : "−"}${Math.abs(n).toFixed(2)}%`;
// Investments keep paise: share prices and small gains move in fractions of a rupee.
const signedExact = (n: number) => `${n >= 0 ? "+" : "−"}${exact.format(Math.abs(n))}`;
const KIND_NAMES = { stock: "Stocks & ETFs", fund: "Mutual funds", fd: "Fixed deposits" };
const SOURCE_NAMES = { nse: "NSE close", bse: "BSE close", amfi: "NAV", manual: "your price" };

export async function send(url: string, method: string, body?: unknown): Promise<string | null> {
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
            <span className="label">Planned</span>
            <span className="value">{inr.format(income.total)}</span>
          </div>
          <div>
            <span className="label">Plan remaining</span>
            <span className={`value${saved < 0 ? " down" : ""}`}>{inr.format(saved)}</span>
          </div>
          <div>
            <span className="label">Plan left</span>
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
type CardSettings = { revision: number; key: CardKey; name: string; limit: number; statement_day: number; due_day: number | null; emis: Emi[] };
type EmiStatus = { name: string; months: number; billed: number; installment: number };
// Mirrors Bill in app/finance/card.py, which alone works out what is owed.
type BillPayment = { id: string; paid_on: string; amount_paise: number; use: "counted" | "included" | "ignored" | "ask" };
export type Bill = {
  statement_on: string; due_on: string; amount: number | null; other: number; left_paise: number | null; excess_paise: number;
  status: "due" | "partial" | "verify" | "paid"; payments: BillPayment[];
};
export type CardView = { bills: Bill[]; payments_known: boolean; latest_due: string | null; statement_on: string; due_on: string | null; collection: number; card: CardSettings; emis: EmiStatus[]; emis_monthly: number; emis_unbilled: number };
type EmiDraft = { name: string; amount: string; months: string; booked_on: string };

const CARD_KEYS: { key: CardKey; label: string }[] = [
  { key: "idfc", label: "IDFC FIRST card" },
  { key: "icici", label: "ICICI card" },
];

const BILL_STATUS = { due: "Payment due", partial: "Partially paid", verify: "Payment detected, verify balance", paid: "Fully paid" };
/** An amount in paise, as rupees. */
export const paise = (n: number) => exact.format(n / 100);

function BillEditor({ bill, view, reload }: { bill: Bill; view: CardView; reload: () => Promise<void> }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const url = `/v1/finance/cards/${view.card.key}`;
  const overdue = bill.due_on < localToday() && bill.status !== "paid";
  const others = view.bills.filter((b) => b.amount !== null && b.statement_on !== bill.statement_on);
  async function save(path: string, body: object) {
    setBusy(true);
    const failed = await send(url + path, "PUT", { ...body, revision: view.card.revision });
    setError(failed ?? "");
    if (!failed) await reload();
    setBusy(false);
  }
  const answer = (payment: BillPayment, statement_on: string | null, included = false) => save(`/payments/${payment.id}`, { statement_on, included });
  return (
    <details open={bill.status === "verify" || undefined}>
      <summary>
        <span className={overdue ? "down" : ""}>
          {BILL_STATUS[bill.status]} · {overdue ? "was due" : "due"} {shortDate(bill.due_on)}
          {bill.left_paise === null ? " · Enter bill" : bill.left_paise > 0 ? ` · ${paise(bill.left_paise)} left` : ""}
          {!view.payments_known && bill.status !== "paid" && " · Newer bank payments unavailable"}
        </span>
      </summary>
      <form
        key={view.card.revision}
        className="stack money-form"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          save("/statement", {
            statement_on: bill.statement_on, due_on: bill.due_on, amount: Number(data.get("amount")), other: Number(data.get("other") || 0),
          });
        }}
      >
        <span>Statement · {longDate(bill.statement_on)}</span>
        {bill.payments.map((p) => (
          <div key={p.id} className="stack">
            <span className="small">
              {paise(p.amount_paise)} paid {shortDate(p.paid_on)} ·{" "}
              {{ counted: "from a bank email", included: "already in other payments", ignored: "not counted", ask: "from a bank email" }[p.use]}
            </span>
            {p.use === "ask" && bill.amount === null && <span className="small muted">Enter the bill to check this payment against it.</span>}
            {p.use === "ask" && bill.amount !== null && <strong className="small">Which bill was this payment for?</strong>}
            {bill.amount !== null && (
              <div className="chips">
                {p.use !== "counted" && (
                  <button type="button" className="chip" disabled={busy} onClick={() => answer(p, bill.statement_on)}>
                    {bill.other > 0 ? "This bill, a separate payment" : "This bill"}
                  </button>
                )}
                {bill.other > 0 && p.use !== "included" && (
                  <button type="button" className="chip" disabled={busy} onClick={() => answer(p, bill.statement_on, true)}>
                    Already in other payments
                  </button>
                )}
                {others.map((b) => (
                  <button key={b.statement_on} type="button" className="chip" disabled={busy} onClick={() => answer(p, b.statement_on)}>
                    {shortDate(b.statement_on)} statement
                  </button>
                ))}
                {p.use !== "ignored" && (
                  <button type="button" className="chip" disabled={busy} onClick={() => answer(p, null)}>
                    Not for a bill
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
        {bill.excess_paise > 0 && <p className="small muted">{paise(bill.excess_paise)} more than this bill was paid.</p>}
        {!view.payments_known && bill.status !== "paid" && <p className="small muted">This may already be paid.</p>}
        <div className="row even">
          <label>Total due ₹<input type="number" name="amount" step="0.01" min="0" defaultValue={bill.amount ?? ""} required /></label>
          <label>Other payments ₹<input type="number" name="other" step="0.01" min="0" defaultValue={bill.other || ""} placeholder="0" /></label>
        </div>
        <p className="small muted">Payments the bank emails appear here by themselves. Add only the others.</p>
        <button disabled={busy}>Save bill</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>
    </details>
  );
}

export function CreditCards({ alerts }: { alerts: CardAlerts[] }) {
  const [views, setViews] = useState<CardView[] | null | "error">(null);

  const load = useCallback(async () => {
    const response = await fetch("/v1/finance/cards", { credentials: "same-origin" }).catch(() => null);
    setViews(response?.ok ? await response.json() : "error");
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (views === null) return <Waking />;
  if (views === "error") return <p className="muted small">Card settings are unavailable right now.</p>;
  return (
    <>
      <h2>Payment calendar</h2>
      {!views.length && <p className="muted small">Set up your cards below.</p>}
      {views.map(view => <div key={view.card.key} className="stack item">
        <strong>{view.card.name}</strong>
        {!view.latest_due && <p className="small muted">Add the payment due day in card settings.</p>}
        {view.due_on && view.latest_due !== view.due_on && <p className="small muted">Next due date · {shortDate(view.due_on)}</p>}
        {view.bills.map(bill => <BillEditor key={bill.statement_on} bill={bill} view={view} reload={load} />)}
        {view.collection > 0 && <p>EMIs to collect · {inr.format(view.collection)}</p>}
      </div>)}
      <h2>Limits &amp; settings</h2>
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
    name: card?.name ?? label,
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
      revision: card?.revision ?? 0,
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

export function InvestmentsCard({ importing = false }: { importing?: boolean }) {
  const [data, setData] = useState<Data>({ state: "loading" });
  const [trading, setTrading] = useState<string | null>(null);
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
  const positions = [...portfolio.holdings.map(v => v.holding).filter((h): h is Position => h.kind !== "fd"), ...portfolio.closed];
  const history = positions.flatMap(h => h.trades.map((t,i) => ({ ...t, name: h.name, id: h.id, revision: i + 1 === h.trades.length ? i + 1 : 0 }))).sort((a,b) => b.day.localeCompare(a.day));
  async function undo(id: string, revision: number) {
    if (!confirm("Undo the last update and restore the previous position?")) return;
    setError((await send(`/v1/finance/holdings/${id}/trades/latest?revision=${revision}`, "DELETE")) ?? "");
    await refresh();
  }
  return (
    <section className="card">
      <h2>Investments</h2>
      <PortfolioImport importing={importing} positions={positions} refresh={refresh} />
      {history.length > 0 && <details><summary>History · {signedExact(portfolio.realised)} realised</summary>
        <p className="small muted">Average cost, after entered charges. Bank proceeds are tracked separately in Personal CFO.</p>
        {history.map((t,i) => <div className="item small" key={i}><strong>{t.name} · {shortDate(t.day)}</strong>
          <p>{t.side === "snapshot" ? "Updated totals" : t.side} · {t.quantity} units · {exact.format(t.price)}{t.fees ? " · fees " + exact.format(t.fees) : ""}</p>
          {t.realised != null && <p>{signedExact(t.realised)} realised · {exact.format(t.proceeds!)} proceeds</p>}
          {!!t.revision && <button type="button" className="link" onClick={() => undo(t.id, t.revision)}>Undo latest update</button>}</div>)}
      </details>}
      {portfolio.closed.length > 0 && <details><summary>Closed positions ({portfolio.closed.length})</summary>
        {portfolio.closed.map(h => trading === h.id ? <TradeEditor key={h.id} holding={h} refresh={refresh} done={() => setTrading(null)} /> :
          <button key={h.id} className="link" onClick={() => setTrading(h.id)}>{h.name} · Buy again</button>)}</details>}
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
        trading === v.holding.id && v.holding.kind !== "fd" ? (
          <TradeEditor key={v.holding.id} holding={v.holding} refresh={refresh} done={() => setTrading(null)} />
        ) : editing !== "new" && editing?.id === v.holding.id ? (
          <HoldingForm key={v.holding.id} initial={v.holding} done={() => setEditing(null)} refresh={refresh} />
        ) : (
          <HoldingRow trade={() => setTrading(v.holding.id)} key={v.holding.id} value={v} edit={() => setEditing(v.holding)} remove={() => remove(v.holding)} />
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

function HoldingRow({ value: v, edit, remove, trade }: { trade: () => void; value: HoldingValue; edit: () => void; remove: () => void }) {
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
          {h.kind !== "fd" && <button type="button" className="link" onClick={trade}>Buy / {h.kind === "fund" ? "Redeem" : "Sell"}</button>}{" "}
          <button type="button" className="link" onClick={edit}>
            Edit
          </button>{" "}
          {!h.trades?.length && <button type="button" className="link" onClick={remove}>Remove</button>}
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

type Position = Exclude<Holding, DepositIn>;
type Preview = { name: string; quantity?: number; cost?: number; side?: "buy" | "sell"; day?: string };

function position(h: Position) {
  return h.kind === "stock" ? { qty: h.quantity, cost: h.avg_price, code: h.symbol } : { qty: h.units, cost: h.invested, code: h.scheme_code };
}

function TradeEditor({ holding, row, done, refresh }: {
  holding: Position; row?: Preview; done: () => void; refresh: () => Promise<void>;
}) {
  const current = position(holding);
  const [side, setSide] = useState<string>(row?.side || (row ? "snapshot" : current.qty ? "sell" : "buy"));
  const [qty, setQty] = useState(text(row?.quantity));
  const [price, setPrice] = useState(text(row?.cost));
  const [day, setDay] = useState(row?.day || localToday);
  const [fees, setFees] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const snapshot = side === "snapshot";
  const old = current.qty ?? 0;
  const next = snapshot ? Number(qty) : old + Number(qty) * (side === "sell" ? -1 : 1);
  const duplicate = holding.trades.some(t => t.side === side && t.day === day && t.price === Number(price) && t.quantity === Number(qty));
  const unchanged = snapshot && next === current.qty && Number(price) === current.cost;
  function changeSide(value: string) {
    setSide(value);
    setQty(row && !row.side && row.quantity != null ? text(value === "snapshot" ? row.quantity : Math.abs(row.quantity - old)) : "");
    setPrice(value === "snapshot" ? text(row?.cost ?? current.cost) : "");
    setFees("");
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (duplicate && !confirm("An identical trade is in the history. Record another?")) return;
    if (snapshot && next < old && !confirm("Update the position without calculating profit from the missing sale?")) return;
    setBusy(true);
    const failed = await send(`/v1/finance/holdings/${holding.id}/trades`, "POST", {
      side, quantity: Number(qty), price: Number(price), day, fees: Number(fees), revision: holding.trades.length,
    });
    if (failed) { setError(failed); setBusy(false); return; }
    await refresh();
    done();
  }
  return <form className="stack money-form" onSubmit={save}>
    <strong>{holding.name}</strong>
    <span className="small muted">{current.code} · {current.qty ?? "Unknown"} units · {exact.format(current.cost)} {holding.kind === "stock" ? "average" : "invested"}</span>
    <div className="chips">
      {["buy", "sell", "snapshot"].map(s => <button key={s} type="button" className={`chip${s === side ? " on" : ""}`} onClick={() => changeSide(s)}>
        {s === "buy" ? "Buy" : s === "sell" ? holding.kind === "stock" ? "Sell" : "Redeem" : "Set totals"}
      </button>)}
    </div>
    <div className="row even">
      <label>{snapshot ? "Total units" : "Units traded"}<input type="number" min="0.00000001" step="any" value={qty} required onChange={e => setQty(e.target.value)} /></label>
      <label>{snapshot ? holding.kind === "stock" ? "Avg cost ₹" : "Invested ₹" : "Unit price ₹"}<input type="number" min="0.00000001" step="any" value={price} required onChange={e => setPrice(e.target.value)} /></label>
      <label>Date<input type="date" value={day} max={localToday()} required onChange={e => setDay(e.target.value)} /></label>
      {!snapshot && <label>Charges ₹<input type="number" min="0" step="0.01" value={fees} placeholder="0" onChange={e => setFees(e.target.value)} /></label>}
    </div>
    {qty && <p className="small">Units after saving · {Number(next.toFixed(8))}</p>}
    {snapshot && <p className="small muted">Set totals replaces the position. For realised returns, choose Sell or Redeem and enter the execution price.</p>}
    {duplicate && <p className="error">A matching trade already exists.</p>}
    {error && <p className="error">{error}</p>}
    <div className="actions"><button disabled={busy || unchanged || next < 0}>{unchanged ? "Up to date" : "Confirm update"}</button>
      <button type="button" className="text" disabled={busy} onClick={done}>{row ? "Skip" : "Cancel"}</button></div>
  </form>;
}

function matchesRow(h: Position, row: Preview) {
  return [position(h).code, h.name].some(s => s.toLowerCase() === row.name.toLowerCase());
}

function ImportRow({ row, kind, positions, done, refresh }: {
  row: Preview; kind: "stock" | "fund"; positions: Position[]; done: () => void; refresh: () => Promise<void>;
}) {
  const matches = positions.filter(h => matchesRow(h, row));
  const [id, setId] = useState(matches.length === 1 ? matches[0].id : "");
  const holding = positions.find(h => h.id === id);
  return <div className="stack item">
    <p><strong>{row.name}</strong> · {row.side || "Total"} {row.quantity ?? "?"} · {row.cost ? exact.format(row.cost) : "Cost missing"}</p>
    <select aria-label="Match holding" value={id} onChange={e => setId(e.target.value)}>
      <option value="">Match a holding…</option>
      {positions.map(h => <option key={h.id} value={h.id}>{h.name} · {position(h).code}</option>)}
      {row.side !== "sell" && <option value="new">Add new {kind}</option>}
    </select>
    {holding ? <TradeEditor key={holding.id} holding={holding} row={row} done={done} refresh={refresh} />
      : id === "new" ? <HoldingForm draft={{ ...row, kind }} refresh={refresh} done={done} />
      : <button type="button" className="link" onClick={done}>Skip row</button>}
  </div>;
}

function PortfolioImport({ importing, positions, refresh }: { importing: boolean; positions: Position[]; refresh: () => Promise<void> }) {
  const [kind, setKind] = useState<"stock" | "fund" | "trades">("stock");
  const [rows, setRows] = useState<Preview[]>([]);
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function preview(file: File) {
    setBusy(true);
    setError("");
    setRows([]);
    setResult("");
    try {
      if (file.size > 8_000_000) throw new Error("Choose a file under 8 MB.");
      const data = kind === "trades" ? await file.text() : await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",")[1]);
        reader.onerror = () => reject(new Error("Could not read this screenshot."));
        reader.readAsDataURL(file);
      });
      const response = await fetch("/v1/finance/portfolio/preview", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, data }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.message);
      const pending = (body as Preview[]).filter(row => {
        if (row.side) return true;
        const matches = positions.filter(h => h.kind === kind && matchesRow(h, row));
        return matches.length !== 1 || position(matches[0]).qty !== row.quantity || position(matches[0]).cost !== row.cost;
      });
      setResult(`${body.length} rows read · ${body.length - pending.length} unchanged`);
      setRows(pending);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not read file."); }
    finally { setBusy(false); }
  }
  const asset = kind === "fund" ? "fund" : "stock";
  return <details className="money-import" open={importing}>
    <summary>Import screenshot or ICICI Direct CSV</summary>
    <div className="stack">
      <div className="chips">{(["stock", "fund", "trades"] as const).map(k =>
        <button type="button" disabled={busy} className={`chip${k === kind ? " on" : ""}`} key={k} onClick={() => { setRows([]); setResult(""); setError(""); setKind(k); }}>
          {k === "stock" ? "Stocks" : k === "fund" ? "Mutual funds" : "Trades CSV"}
        </button>)}</div>
      <p className="small muted">{kind === "trades" ? "Select an equity Trade Book CSV. Verify the NSE symbol, fills and charges." :
        "Include names, units and cost labels. Crop out account details. SelfMax reads the image privately and discards it. Missing holdings stay unchanged."}</p>
      <input type="file" aria-label="Portfolio file" accept={kind === "trades" ? ".csv" : "image/png,image/jpeg,image/webp"} disabled={busy} onChange={e => {
        const file = e.target.files?.[0];
        if (file && (!rows.length || confirm("Discard the remaining preview rows?"))) preview(file);
        e.target.value = "";
      }} />
      {busy && <p role="status">Reading your file…</p>}
      {result && <p className="small" role="status">{result}{!rows.length && " · Review complete"}</p>}
      {error && <p className="error">{error}</p>}
      {rows.length > 0 && <>
        <p className="small" role="status">{rows.length} to review · Check each figure against your broker before saving.</p>
        <ImportRow key={rows.length} row={rows[0]} kind={asset} positions={positions.filter(h => h.kind === asset)} done={() => setRows(rows.slice(1))} refresh={refresh} />
        {rows.slice(1).map((r,i) => <span key={i} className="small muted">{r.name} · {r.quantity ?? "?"} units</span>)}
        <button type="button" className="link" onClick={() => { setRows([]); setResult(""); }}>Discard remaining rows</button>
      </>}
    </div>
  </details>;
}

function HoldingForm({ initial, done, refresh, draft }: { draft?: Preview & { kind: "stock" | "fund" }; initial?: Holding; done: () => void; refresh: () => Promise<void> }) {
  const [kind, setKind] = useState<Holding["kind"]>(initial?.kind ?? draft?.kind ?? "stock");
  const [picked, setPicked] = useState<{ code: string; name: string } | null>(
    initial?.kind === "stock" ? { code: initial.symbol, name: initial.name } : initial?.kind === "fund" ? { code: initial.scheme_code, name: initial.name } : null,
  );
  const [f, setF] = useState<Record<string, string>>(() => {
    const i = initial as Partial<Omit<StockIn, "kind"> & Omit<FundIn, "kind"> & Omit<DepositIn, "kind">> | undefined;
    return {
      name: initial?.kind === "fd" ? initial.name : "",
      quantity: text(i?.quantity ?? draft?.quantity),
      avg_price: text(i?.avg_price ?? draft?.cost),
      invested: text(i?.invested ?? draft?.cost),
      units: text(i?.units ?? draft?.quantity),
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
      {!initial && !draft && (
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
      {kind !== "fd" && (initial ? <strong>{initial.name}</strong> : <Picker kind={kind} picked={picked} pick={setPicked} />)}
      {!!initial?.trades?.length && <p className="small muted">Use Buy / Sell or Set totals to update the position.</p>}
      {kind === "stock" && (
        <div className="row even">
          <input readOnly={!!initial?.trades?.length} aria-label="Quantity" placeholder="Quantity" {...decimal} value={f.quantity} onChange={set("quantity")} required />
          <input readOnly={!!initial?.trades?.length} aria-label="Average price" placeholder="Avg buy price ₹" {...decimal} value={f.avg_price} onChange={set("avg_price")} required />
        </div>
      )}
      {kind === "fund" && (
        <div className="row even">
          <input readOnly={!!initial?.trades?.length} aria-label="Amount invested" placeholder="Invested ₹" {...decimal} value={f.invested} onChange={set("invested")} required />
          <input readOnly={!!initial?.trades?.length} aria-label="Units" placeholder="Units (once allotted)" {...decimal} value={f.units} onChange={set("units")} />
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
type ParentsKind = "draw" | "restore" | "direct" | "received" | "household" | "gave_back" | "used" | "repaid";
type ParentsEntry = { person: string; id: string; kind: ParentsKind; amount: number; happened_on: string; note: string };
export type ParentsView = { balances: Record<string,number>; held: number; on_hand: number | null; on_hand_on: string | null; owed: number | null; entries: ParentsEntry[] };

const PARENTS_KINDS: { kind: ParentsKind; label: string; sign: 1 | -1; hint: string }[] = [
  { kind: "received", label: "They gave", sign: 1, hint: "e.g. Kept for them" },
  { kind: "household", label: "Household", sign: -1, hint: "What and where, e.g. Groceries at the market" },
  { kind: "gave_back", label: "Returned from family cash", sign: -1, hint: "From the money you are holding" },
  { kind: "draw", label: "Used personally", sign: -1, hint: "Cash you need to put back" },
  { kind: "restore", label: "Put back", sign: 1, hint: "Restored to the family cash balance" },
  { kind: "direct", label: "Repaid directly", sign: -1, hint: "From your own money" },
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

export function ParentsMoneyCard({ adding = false }: { adding?: boolean }) {
  const [view, setView] = useState<ParentsView | null | "error">(null);
  const [person, setPerson] = useState("Father");
  const [saving, setSaving] = useState(false);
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
        <h2>Family money</h2>
        <p className="muted">Parents&apos; money is unavailable right now.</p>
      </section>
    );
  }

  async function add(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    const failed = await send("/v1/finance/parents/entries", "POST", { person: kind === "draw" || kind === "restore" ? "Parents" : person, kind, amount: Number(amount), happened_on: on, note: note.trim() });
    setError(failed ?? "");
    if (!failed) {
      setAmount("");
      setNote("");
    }
    await load();
    setSaving(false);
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
    <section className="card family-book">
      <h2>Family money</h2>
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
      {Object.entries(view.balances).filter(([,v]) => v > 0).map(([name,v]) =>
        <div key={name} className="section-head small"><span>{name === "Parents" ? "Shared / earlier entries" : name}</span><strong>{inr.format(v)}</strong></div>)}
      {known && view.entries.length > 0 && <details><summary>Balance breakdown</summary><Compare view={view as ParentsView & { on_hand: number; owed: number }} /></details>}
      {known && (view.owed as number) > 0 && (
        <p className="small">Put {inr.format(view.owed as number)} back from your next income, before spending or investing more, then record the repayment.</p>
      )}
      {known && view.on_hand! > view.held && (
        <p className="muted small">You have {inr.format(view.on_hand! - view.held)} more than is theirs: that part is yours.</p>
      )}
      {view.entries.length > 0 && (
        <details open={!known}><summary>Reconcile family cash</summary>
        <form className="stack" onSubmit={updateHave}>
          <span className="label">
            {view.on_hand === null ? "How much of their money do you have right now?" : `Cash count · ${shortDate(view.on_hand_on as string)}`}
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
        </form></details>
      )}
      <details open={adding || view.entries.length === 0}>
        <summary>Add an entry</summary>
        <form className="stack" onSubmit={add}>
          <div className="chips">
            {kind !== "draw" && kind !== "restore" && <select aria-label="Whose money" value={person} onChange={e => setPerson(e.target.value)}>
              <option>Father</option><option>Mother</option><option value="Parents">Shared / earlier entries</option>
            </select>}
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
          <button type="submit" disabled={saving || !amount || Number(amount) <= 0}>
            Add
          </button>
          <p className="muted small">
            Cash is shared. Choose Shared for money logged before the update. If you paid from your own account and expect it back, choose Paid for Family in Personal CFO.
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
                    {shortDate(e.happened_on)} · {e.person} · {label}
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
