"use client";

import { useEffect, useState } from "react";
import { LineChart } from "./charts";
import {
  CardAlerts, CardView, CreditCards, Income, InvestmentsCard, ParentsMoneyCard, ParentsView,
  Portfolio, inr, send, shortDate,
} from "./finance";
import { Skeleton, Waking } from "./ui";

export type FinanceSummary = {
  current_balance: number; days_left: number; month: string;
  spending_by_category: Record<string, number>;
  personal_spending_by_category: Record<string, number> | null;
  spending_complete: boolean; pending_review_count: number; data_updated_at: string | null;
  income_received: number | null; reimbursements_due: number | null;
  card?: CardAlerts | null; cards?: CardAlerts[];
  balance_history: { date: string; balance: number }[];
};
type Goal = { name: string; amount: number; target: number };
type Bill = { name: string; amount: number; day: number; paid_month: string };
type Plan = { goals: Goal[]; bills: Bill[] };
const paths = ["Overview", "Activity", "Bills", "Portfolio"];
const total = (items: number[]) => items.reduce((a,b) => a + b, 0);
const cash = (value: number | null | undefined) => value == null ? "—" : inr.format(value);
const month = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }).slice(0,7);

function useFinance<T>(path: string) {
  const [data, setData] = useState<T | null | "error">(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/v1/finance/" + path, { signal: controller.signal, cache: "no-store" })
      .then(r => r.ok ? r.json() : "error").then(setData).catch(() => { if (!controller.signal.aborted) setData("error"); });
    return () => controller.abort();
  }, [path]);
  return [data, setData] as const;
}

function Planner({ goals = false, source }: { goals?: boolean; source: ReturnType<typeof useFinance<Plan>> }) {
  const [data, set] = source;
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  if (!data || data === "error") return data ? <p>Plan unavailable</p> : <Skeleton />;
  async function save(plan: Plan) {
    setSaving(true);
    const failed = await send("/v1/finance/plan", "PUT", plan);
    if (!failed) set(plan);
    setSaving(false);
    setError(failed || "");
    return !failed;
  }
  return <section className="card">
    <h2>{goals ? "Savings goals" : "Monthly bills"}</h2>
    <p className="small muted">{goals ? "Only reserve savings held in your bank balance." : "Add expenses paid from your bank. Skip anything included on a card."}</p>
    {goals ? data.goals.map((g,i) => <details key={g.name+i}>
      <summary>{g.name} · {cash(g.amount)} of {cash(g.target)}</summary>
      <form className="stack" onSubmit={e => {
        e.preventDefault();
        const amount = Number(new FormData(e.currentTarget).get("amount"));
        save({ ...data, goals: data.goals.map((v,j) => i === j ? { ...v, amount } : v) });
      }}>
        <label>Reserved ₹<input type="number" min="0" name="amount" defaultValue={g.amount} required /></label>
        <button disabled={saving}>Update savings</button>
        <button type="button" className="link" disabled={saving} onClick={() => confirm("Remove goal?") && save({...data, goals: data.goals.filter((_,j) => i !== j)})}>Remove</button>
      </form>
    </details>) : data.bills.map((b,i) => <div key={i} className="section-head">
      <span>{b.name} · {cash(b.amount)}<br/><small>Day {b.day} each month</small></span>
      <button className="link" disabled={saving} onClick={() => save({ ...data, bills: data.bills.map((v,j) => i === j ?
        { ...v, paid_month: b.paid_month === month() ? "" : month() } : v) })}>{b.paid_month === month() ? "Paid · Undo" : "Mark paid"}</button>
      <button className="link" disabled={saving} aria-label={"Remove " + b.name} onClick={() => confirm("Remove monthly bill?") && save({ ...data, bills: data.bills.filter((_,j) => i !== j) })}>×</button>
    </div>)}
    <details><summary>{goals ? "Add a goal" : "Add monthly bill"}</summary>
      <form className="stack money-form" onSubmit={async e => {
        e.preventDefault();
        const form = e.currentTarget, values = new FormData(form);
        const name = String(values.get("name")).trim(), amount = Number(values.get("amount")), n = Number(values.get("n"));
        const ok = await save(goals ? {...data, goals: [...data.goals, {name, amount, target:n}]} :
          {...data, bills: [...data.bills, {name, amount, day:n, paid_month:""}]});
        if (ok) { form.reset(); form.closest("details")!.open = false; }
      }}>
        <label>Name<input name="name" required maxLength={40} /></label>
        <div className="row even">
          <label>{goals ? "Reserved ₹" : "Amount ₹"}<input type="number" min={goals ? 0 : 1} name="amount" required /></label>
          <label>{goals ? "Target ₹" : "Due day"}<input type="number" min="1" max={goals ? 100000000 : 31} name="n" required /></label>
        </div>
        <button disabled={saving}>Save</button>
      </form>
    </details>
    {error && <p className="error">{error}</p>}
  </section>;
}

function Overview({ summary: s, alerts, spent }: { summary: FinanceSummary | null; alerts: CardAlerts[]; spent: number }) {
  const [family] = useFinance<ParentsView>("parents");
  const [cards] = useFinance<CardView[]>("cards");
  const source = useFinance<Plan>("plan");
  const [plan] = source;
  const [portfolio] = useFinance<Portfolio>("portfolio");
  const [hidden, hide] = useState(false);
  if (!s || !family || !cards || !plan) return <Waking lines={5} />;
  if (family === "error" || cards === "error" || plan === "error")
    return <p className="notice">Some commitments could not load. Refresh to calculate your balance.</p>;
  const open = cards.flatMap(view => view.bills.filter(b => b.status !== "paid").map(b => ({ ...b, name: view.card.name })));
  const bills = open.map(b => ({ name: b.name, date: b.due_on, amount: b.left_paise == null ? null : b.left_paise / 100, verify: b.status === "verify" }));
  const cardDue = total(bills.map(b => b.amount || 0));
  const last = new Date(Number(month().slice(0,4)), Number(month().slice(5)), 0).getDate();
  const recurring = plan.bills.filter(b => b.paid_month !== month());
  for (const b of recurring) bills.push({ name: b.name, date: month() + "-" + String(Math.min(last,b.day)).padStart(2,"0"), amount:b.amount, verify: false });
  bills.sort((a,b) => a.date.localeCompare(b.date));
  const saved = total(plan.goals.map(g => g.amount));
  const committed = cardDue + total(recurring.map(b => b.amount));
  const available = s.current_balance - family.held - committed - saved;
  const unknown = bills.some(b => b.amount == null || b.verify) || cards.some(v => !v.payments_known) || cards.some(v => !v.latest_due) || alerts.some(a => !cards.some(v => v.card.key === a.key));
  const history = s.balance_history;
  const format = (n: number | null | undefined) => hidden ? "••••" : cash(n);
  const funds = [Math.max(available,0), family.held, committed, saved];
  const assets = portfolio && portfolio !== "error" ? portfolio.value : null;
  const outstanding = total(cards.map(v => {
    const a = alerts.find(a => a.key === v.card.key);
    return Math.max(a ? v.card.limit - a.available_limit : 0, total(v.bills.map(b => (b.left_paise ?? 0) / 100)));
  }));
  const worth = assets == null ? null : s.current_balance + assets + (s.reimbursements_due ?? 0) - family.held - outstanding;
  return <div className="money-grid money-overview">
    <div className="stack">
      <section className="card cash-book">
        <div className="section-head"><h2>{unknown ? "After known reserves" : "Available to spend"}</h2>
          <button className="link" onClick={() => hide(!hidden)}>{hidden ? "Show" : "Hide"} amounts</button></div>
        <strong className={available < 0 ? "cash-amount down" : "cash-amount"}>{format(available)}</strong>
        {!hidden && <div className="cash-strip" aria-hidden="true">{funds.map((n,i) => <i key={i} style={{ flexGrow: n }} />)}</div>}
        {["Family money", "Unpaid bills", "Savings reserved"].map((label,i) =>
          <div className="cash-line" key={i}><span>{label}</span><strong>{format(funds[i+1])}</strong></div>)}
        <div className="section-head item-total"><span>CFO balance</span><strong>{format(s.current_balance)}</strong></div>
        {unknown ? <p className="small down">Some card bills or payments are not confirmed. <a href="#money/bills">Check bills</a></p> :
          <p className="small muted">{available < 0 ? "Reserves exceed the balance." : s.days_left > 0 ? format(Math.floor(available/s.days_left)) + " per day for " + s.days_left + " days" : "Check your next income date."}</p>}
      </section>
      <section className="card">
        <div className="section-head"><h2>This month</h2><a className="text-link" href="#money/activity">Activity</a></div>
        <div className="stats wide">{[["Income received",s.income_received],["Spending",spent],["Difference",s.income_received == null ? null : s.income_received-spent]].map(([label,n]) =>
          <div key={label}><span className="label">{label}</span><span className="value">{format(n as number|null)}</span></div>)}</div>
        {(!s.spending_complete || s.pending_review_count > 0) && <small className="muted">Provisional · pending reviews or incomplete records</small>}
        {!hidden && history.length > 1 && <LineChart points={history.map(d => ({value:d.balance,readout:shortDate(d.date)+" · "+cash(d.balance)}))}
          label="CFO balance" summary={"Balance over " + history.length + " days"} start={shortDate(history[0].date)} end={shortDate(history[history.length-1].date)}
          table={{ head:["Date","Balance"],rows:history.map(d=>[shortDate(d.date),cash(d.balance)]) }} />}
      </section>
    </div>
    <div className="stack">
      <section className="card money-next">
        <div className="section-head"><h2>Up next</h2><a href="#money/bills" className="text-link">All bills</a></div>
        {bills.slice(0,4).map((b,i) => <a key={i} href="#money/bills"><time>{shortDate(b.date)}</time><span>{b.name}</span><strong>{b.verify || b.amount == null ? "Verify" : format(b.amount)}</strong></a>)}
        {!bills.length && <p className="muted small">No open bills recorded.</p>}
        {!!family.owed && <a href="#money/activity"><span>Put back for family</span><strong>{format(family.owed)}</strong></a>}
        {!!s.reimbursements_due && <a href="/v1/finance/cfo" target="_blank" rel="noreferrer"><span>Family owes you</span><strong>{format(s.reimbursements_due)}</strong></a>}
        {!!s.pending_review_count && <a href="/v1/finance/cfo" target="_blank" rel="noreferrer"><span>Review in Personal CFO</span><strong>{s.pending_review_count} entries</strong></a>}
      </section>
      <section className="card">
        <h2>Estimated net worth</h2><strong className="value">{format(worth)}</strong>
        <a className="cash-line" href="#money/portfolio"><span>Investments</span><strong>{portfolio === "error" ? "Unavailable" : format(assets)}</strong></a>
        <div className="cash-line"><span>Card balances</span><strong>{format(outstanding)}</strong></div>
        <p className="small muted">CFO balance plus investments and family reimbursements, less family funds and tracked card balances. Card alerts may lag payments.</p>
      </section>
      {!hidden && <Planner goals source={source} />}
    </div>
  </div>;
}

function MonthlyBills() {
  return <Planner source={useFinance<Plan>("plan")} />;
}

export function Money({ route, summary, loading, refresh }: {
  route: string; summary: FinanceSummary | null; loading: boolean; refresh: () => Promise<void>;
}) {
  const [page, action] = route.split("/");
  const [round, setRound] = useState(0); // Refresh loads the cards and the plan again too
  const active = paths.find(p => p.toLowerCase() === page) || paths[0];
  const alerts = summary?.cards?.length ? summary.cards : summary?.card ? [summary.card] : [];
  const categories = Object.entries(summary?.personal_spending_by_category ?? summary?.spending_by_category ?? {});
  if (summary?.personal_spending_by_category) for (const alert of alerts) if (alert.spent_this_month)
    categories.push([(alert.key || "idfc").toUpperCase() + " purchases", alert.spent_this_month]);
  const spent = total(categories.map(([,n]) => n));
  return <div className="wide stack money">
    <div className="money-nav">{paths.map(p => <a key={p} href={"#money/" + p.toLowerCase()} aria-current={p === active ? "page" : undefined}>{p}</a>)}</div>
    <div className="section-head">
      <span className="small muted">{summary?.data_updated_at ? "CFO · " + new Date(summary.data_updated_at).toLocaleString("en-IN", { day:"numeric", month:"short", hour:"numeric",minute:"2-digit" }) : "CFO · No update time"}</span>
      <div className="money-tools">
        <button className="link" disabled={loading} onClick={() => { setRound(round + 1); refresh(); }}>Refresh</button>
        <button className="link quiet" onClick={e => e.currentTarget.parentElement!.querySelector("dialog")!.showModal()}>+ Add</button>
        <dialog className="money-actions" onClick={e => { if ((e.target as Element).closest("a,button")) e.currentTarget.close(); }}>
          <div className="section-head"><h2>Record activity</h2><button type="button" className="link">Close</button></div>
          <a href="#money/portfolio/import">Import a portfolio screenshot</a>
          <a href="#money/portfolio">Buy or sell an investment</a>
          <a href="#money/activity/family">Family money</a>
          <a href="#money/bills">Bill or card payment</a>
          <a href="/v1/finance/cfo" target="_blank" rel="noreferrer">Match a reimbursement ↗</a>
        </dialog>
      </div>
    </div>
    {!loading && !summary && <p className="notice">Personal CFO is unavailable. Bank figures are hidden.</p>}
    {active === "Overview" && (loading || summary) && <Overview key={round} summary={summary} spent={spent} alerts={alerts} />}
    {active === "Activity" && <div className="money-grid money-activity">
      <div className="stack">
        <section className="card"><h2>Personal spending · {cash(summary ? spent : null)}</h2>
          {summary && <p className="muted small">{summary.month}{!summary.spending_complete ? " · Partial" : ""} · {summary.pending_review_count} to review</p>}
          {categories.sort((a,b) => b[1]-a[1]).map(([label,n]) => <div className="cash-line" key={label}><span>{label}</span><strong>{cash(n)}</strong></div>)}
          <a className="text-link" href="/v1/finance/cfo" target="_blank" rel="noreferrer">Open transactions in Personal CFO ↗</a>
          <Income spent={summary ? spent : null}/>
        </section>
        <section className="card"><h2>Family reimbursements</h2><strong className="value">{cash(summary?.reimbursements_due)}</strong>
          <p className="small muted">In Personal CFO, choose Paid for Family on the original debit. Open the incoming credit and choose Reimbursement to match it.</p></section>
      </div>
      <ParentsMoneyCard adding={action === "family"} />
    </div>}
    {active === "Bills" && <div key={round} className="money-grid"><section className="card"><CreditCards alerts={alerts} /></section><MonthlyBills /></div>}
    {active === "Portfolio" && <InvestmentsCard importing={action === "import"} />}
  </div>;
}
