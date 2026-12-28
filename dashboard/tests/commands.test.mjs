// Run with node --experimental-strip-types --test tests/commands.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { destinations, planCommand } from "../app/commands.ts";

const ask = (text) => planCommand(text, new Date("2026-12-28T19:00Z"));
function server(t, data = {}) {
  const writes = [];
  t.mock.method(globalThis, "fetch", async (path, opts) => {
    if (!opts.method) {
      if (!(path in data)) throw Error("unavailable");
      return Response.json(data[path]);
    }
    writes.push({ path, method: opts.method, body: JSON.parse(opts.body) });
    return Response.json(data[path] || {});
  });
  return writes;
}

test("all dashboard destinations are reachable by name", async () => {
  for (const [label, path] of destinations) {
    const r = await ask("Please open " + label);
    assert.equal(r.section, path, label);
    assert.ok(r.navigate, label);
  }
  assert.equal((await ask("Take me to my mutual funds")).section, "money/portfolio");
  assert.equal((await ask("Upload my Noise REP screenshot")).section, "body/recovery");
  assert.equal((await ask("Upload an ICICI Direct portfolio screenshot")).section, "money/portfolio/import");
});

test("repayment source is explicit and reimbursements stay separate", async (t) => {
  const writes = server(t);
  const r = await ask("I gave back ₹1,000 to my father yesterday.");
  assert.equal(r.save, undefined);
  assert.equal(writes.length, 0);
  await r.choices[1].save();
  assert.deepEqual(writes[0].body, { person: "Father", kind: "direct", amount: 1000, happened_on: "2026-12-28" });
  const credit = await ask("My mom paid me back for groceries");
  assert.equal(credit.cfo, true);
  assert.equal(credit.save, undefined);
  assert.equal(writes.length, 1);
});

test("unclear, negated and compound requests cannot commit", async (t) => {
  const writes = server(t);
  for (const q of [
    "I sold some shares",
    "Don't log weight 71 kg",
    "log weight 74 cm",
    "I walked for 30 minutes and then log steps 5000",
    "delete my meals",
  ]) {
    const result = await ask(q);
    assert.ok(!result.save && !result.next);
  }
  assert.equal(writes.length, 0);
});

test("workouts and readings preview before logging in India time", async (t) => {
  const writes = server(t, {
    "/v1/body/exercises": [{ name: "Barbell bench press", kind: "strength", body_part: "chest" }],
    "/v1/body/recovery": { days: [{ day: "2026-12-29", revision: 3 }] },
  });
  const previews = await Promise.all(
    ["I walked for 30 minutes", "Log barbell bench press 40 kg 3 sets of 10", "I weigh 70.5 kilograms", "Log recovery 65"].map(ask),
  );
  assert.equal(writes.length, 0);
  for (const r of previews) await r.save();
  assert.deepEqual(writes[0].body.exercises, [{ name: "Walking", minutes: 30 }]);
  assert.equal(writes[1].body.log, "Barbell bench press: 40x10x3");
  assert.deepEqual(writes[2].body, { weight_kg: 70.5, checked_on: "2026-12-29" });
  assert.deepEqual(writes[3].body, { day: "2026-12-29", revision: 3, metrics: { recovery: 65 } });
});

test("explicit estimate and save are separate actions", async (t) => {
  const meal = { description: "dal", model: "test", items: [{ name: "Dal", portion: "1 cup", protein_g: 8, calories_kcal: 120 }] };
  const writes = server(t, { "/v1/body/meals/estimate": meal });
  const estimate = await ask("I ate dal");
  assert.equal(writes.length, 0);
  const draft = await estimate.next();
  assert.deepEqual(writes[0].body, { description: "dal" });
  assert.equal(writes.length, 1);
  await draft.save();
  assert.deepEqual(writes[1].body, { ...meal, eaten_on: "2026-12-29" });
});

test("settings preserve other fields and stale previews are refused", async (t) => {
  const targets = { goal: "Performance", protein_g: 80 };
  const writes = server(t, { "/v1/body/targets": targets });
  const r = await ask("Set protein target to 120 g");
  await r.save();
  assert.equal(writes[0].body.goal, "Performance");
  targets.protein_g = 140;
  await assert.rejects(r.save, /changed/);
  assert.equal(writes.length, 1);
});

test("growth, bills and skin commands use domain records", async (t) => {
  const data = {
    "/v1/growth/goals": [{ title: "Spanish", status: "active", id: "s" }],
    "/v1/finance/plan": { goals: [], bills: [{ name: "Rent", amount: 3000, paid_month: "" }] },
    "/v1/skin/today": { date: "2026-12-29", morning: { due: [{ product_id: "m" }], log: null } },
    "/v1/finance/portfolio": { holdings: [{ holding: { symbol: "TCS", kind: "stock", id: "a", trades: [] } }] },
  };
  const writes = server(t, data);
  for (const q of [
    "Create a learning goal Spanish",
    "Log 25 minutes on Spanish",
    "Mark rent bill paid",
    "I finished my morning skincare",
    "I sold 2 TCS at 3500",
  ]) {
    await (await ask(q)).save();
  }
  assert.deepEqual(writes[0].body, { kind: "learning", title: "Spanish" });
  assert.equal(writes[1].path, "/v1/growth/goals/s/sessions");
  assert.equal(writes[2].body.bills[0].paid_month, "2026-12");
  assert.deepEqual(writes[3].body, { used: ["m"], skipped: [] });
  assert.equal(writes[4].path, "/v1/finance/holdings/a/trades");
  assert.equal(writes[4].body.side, "sell");
  const stale = await ask("morning skincare done");
  data["/v1/skin/today"].morning.log = {};
  await assert.rejects(stale.save, /changed/);
});

test("card answer repeats the shared bill status", async (t) => {
  const bill = (status, left_paise) => ({ status, left_paise, due_on: "2027-01-10" });
  const card = (name, bills, payments_known = true) => ({ card: { name, due_day: 10 }, bills, payments_known });
  server(t, {
    "/v1/finance/cards": [
      card("One", [bill("paid", 0)]),
      card("Two", [bill("partial", 23456)]),
      card("Three", [bill("verify", 500000)]),
      card("Four", [bill("due", null)], false),
    ],
  });
  const { detail } = await ask("When is my card due?");
  assert.deepEqual(detail.split("\n"), [
    "One · Fully paid",
    "Two · ₹234.56 due 2027-01-10",
    "Three · ₹5,000 due 2027-01-10 · Payment detected, verify balance",
    "Four · Bill not entered due 2027-01-10 · Newer bank payments unavailable",
  ]);
});

test("daily briefing survives an unavailable domain", async (t) => {
  server(t, { "/v1/body/plan": { rest: true } });
  const r = await ask("Summarize my day");
  assert.match(r.detail, /Rest day/);
  assert.match(r.detail, /Money unavailable/);
});
