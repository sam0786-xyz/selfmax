import type { Report } from "./recovery";

// Only these destinations and app actions are available to the command bar.
export const destinations: [string, string, RegExp][] = [
  ["Recovery", "body/recovery", /\b(noise|band|wearable|rep score|sleep|recovery|effort|steps)\b/],
  ["Training settings", "body/settings", /\b(training|workout|gym|body) (settings|schedule|preferences|goals?)\b/],
  ["Check-in", "body/measurements", /\b(weight|waist|measurements?|(?<!skin )check[ -]?in)\b/],
  ["Workout history", "body/history", /\b(workout|training|gym) (log|history)\b/],
  ["Progress", "body/progress", /\bprogress\b/],
  [
    "Import holdings",
    "money/portfolio/import",
    /\b(import|upload|scan|screenshot)\b.*\b(portfolio|stocks?|investments?|funds?|holdings)\b|\b(portfolio|funds?|stocks?|icici|holdings)\b.*\b(import|screenshot|upload)\b/,
  ],
  ["Portfolio", "money/portfolio", /\b(portfolio|investments?|stocks?|mutual funds?|holdings|icici direct|shares?)\b/],
  ["Bills", "money/bills", /\b(bills?|cards?|idfc|itfc|emi)\b/],
  ["Family money", "money/activity/family", /\b(family|parents|dad|father|mom|mum|mother)\b/],
  ["Activity", "money/activity", /\b(activity|transactions?|expenses?|reimbursements?|spending)\b/],
  ["Money", "money", /\b(money|finances?|bank|balance|cash|cfo)\b/],
  ["Weekly review", "review", /\b(review|weekly summary|week in review)\b/],
  ["Skin", "skin", /\b(skin|skincare|routine|sunscreen)\b/],
  ["Meals", "meals", /\b(meals?|food|nutrition|calories|macros|protein|breakfast|lunch|dinner|diet)\b/],
  ["Body", "body", /\b(body|workouts?|work out|gym|training|exercise|fitness)\b/],
  ["Growth", "growth", /\b(growth|goals?|priorities|learning|milestones?|focus)\b/],
  ["Settings", "settings", /\b(settings|preferences|gemini|model usage|sign out)\b/],
  ["Today", "today", /\b(today|home|dashboard)\b/],
];
export type Reply = {
  title: string;
  detail?: string;
  section?: string;
  navigate?: boolean;
  cfo?: boolean;
  choices?: Reply[];
  next?: () => Promise<Reply>;
  save?: () => Promise<unknown>;
};
type Meal = {
  description: string;
  model: string | null;
  items: { name: string; portion: string; calories_kcal: number; protein_g: number }[];
  questions?: string[];
};
type Skin = { due: { product_id: string }[]; log: unknown };
type Goal = { id: string; title: string; status: string };
type Holding = { id: string; kind: string; symbol: string; quantity: number; trades: unknown[] };
type Plan = { label: string; minutes: number; done: boolean; rest: boolean };
type Week = { priorities: { title: string; done: boolean }[]; completed: unknown[] };
type Card = {
  card: { name: string; due_day: number | null };
  payments_known: boolean;
  bills: { status: "due" | "partial" | "verify" | "paid"; left_paise: number | null; due_on: string }[];
};
const money = (n: number) => "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });

async function request<T>(path: string, body?: unknown, method = "POST"): Promise<T> {
  const res = await fetch(
    "/v1/" + path,
    body ? { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : { cache: "no-store" },
  );
  const result = await res.json();
  if (!res.ok) throw Error(result.message || "This section is unavailable.");
  return result;
}

function record(title: string, section: string, path: string, body: unknown, method = "POST", detail?: string): Reply {
  return { title, section, detail, save: () => request(path, body, method) };
}

function mealDraft(meal: Meal, day: string): Reply {
  const { description, items, model } = meal;
  if (!items.length) return { title: "Check portions in Meals before saving.", section: "meals" };
  const kcal = items.reduce((a, i) => a + i.calories_kcal, 0);
  const protein = items.reduce((a, i) => a + i.protein_g, 0);
  return record(
    description + " · " + day,
    "meals",
    "body/meals",
    { description, items, model, eaten_on: day },
    "POST",
    [
      items.map((i) => i.name + " · " + i.portion).join(", "),
      Math.round(kcal) + " kcal · " + Math.round(protein) + " g protein",
      ...(meal.questions || []),
    ].join("\n"),
  );
}

const planText = (p: Plan) => (p.rest ? "Rest day" : p.label + (p.done ? " · Done" : " · " + p.minutes + " min"));
function balanceText(r: Report) {
  const d = r.days[0];
  return [
    d.eaten == null ? "No food logged" : d.eaten + " kcal eaten · " + d.protein + " g protein",
    d.burned == null ? "Total burn missing" : d.burned + " kcal burned",
    d.balance == null ? "" : "Estimated net " + (d.complete ? "" : "so far ") + d.balance + " kcal",
    ...r.reasons,
  ]
    .filter(Boolean)
    .join("\n");
}
async function briefing(weekly: boolean): Promise<Reply> {
  const lines = await Promise.allSettled([
    request<Plan>("body/plan").then((p) => "Training · " + planText(p)),
    request<Report>("body/recovery").then((r) =>
      weekly ? "Energy · " + (r.week_balance ?? "—") + " kcal over " + r.count + " confirmed days" : balanceText(r),
    ),
    request<{ morning: Skin; evening: Skin }>("skin/today").then(
      (s) => "Skin · " + [s.morning, s.evening].filter((i) => !i.log && i.due.length).length + " routines pending",
    ),
    request<Week>("growth/weeks/current").then(
      (w) => "This week · " + w.completed.length + " milestones done · " + w.priorities.filter((p) => !p.done).length + " priorities open",
    ),
    request<{ pending_review_count: number }>("finance/summary").then(
      (s) => "Money · " + s.pending_review_count + " transactions to review",
    ),
  ]);
  return {
    title: weekly ? "Weekly progress and today’s tasks" : "Your day",
    section: weekly ? "review" : "today",
    detail: lines
      .map((r, i) => (r.status === "fulfilled" ? r.value : ["Training", "Energy", "Skin", "Growth", "Money"][i] + " unavailable"))
      .join("\n"),
  };
}

export async function planCommand(input: string, now = new Date()): Promise<Reply> {
  const raw = input
    .trim()
    .replace(/[?!.]+$/, "")
    .replace(/^(?:(?:hey )?self ?max[, ]+|please |(?:can|could|would) you )+/i, "");
  const q = raw
    .toLowerCase()
    .replace(/\s+/g, " ")
    .replace(/(\d),(?=\d)/g, "$1")
    .replace(/\bkilograms?\b/g, "kg")
    .replace(/\bcentimet(?:res?|ers?)\b/g, "cm")
    .replace(/\b(?:rs\.?|₹)\s*(?=\d)/g, "₹")
    .replace(/^(?:i |i've |i’ve )(?:just )?/, "");
  const route = destinations.find(([, , match]) => match.test(q));
  if (/\b(don't|do not|didn't|never|not|cancel|undo|instead of)\b/.test(q)) return { title: "No changes made." };
  const open = (name: string, section: string) => ({ title: name, section, navigate: true });
  if (/\b(and then|then also|tomorrow|last night|last week|days ago)\b|;|\d{1,4}[-/]\d{1,2}[-/]\d{1,4}/.test(q))
    return { title: "Try one request at a time, for today or yesterday.", section: route?.[1] };
  if (/^(start|begin|resume) (my |the |today’s |today's )?(workout|training|session)$/.test(q)) return open("Workout", "body/start");
  if (/^(?:open |launch )?(?:my )?personal cfo$/.test(q))
    return { title: "Personal CFO", section: "money/activity", detail: "Open the linked CFO to review bank transactions.", cfo: true };
  if (route && /^(open|go to|switch to|take me to|navigate to|bring up|show me (my |the )?.* (tab|page)|upload|import)\b/.test(q))
    return open(route[0], route[1]);

  const yesterday = /\byesterday\b/.test(q);
  const day = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Kolkata" }).format(new Date(+now - (yesterday ? 86400000 : 0)));
  const text = q.replace(/\b(today|yesterday)\b/g, "").trim();
  const clean = raw.replace(/\s+(today|yesterday)$/i, "");
  const goal = clean.match(
    /^(?:add|create|start|set)(?: a)?(?: new)?(?: (learning|personal|career|project))? goal(?: called| to)?[: ]+(.+)$/i,
  );
  if (goal) {
    const kind = goal[1]?.toLowerCase() || "personal",
      title = goal[2].trim();
    return record("New " + kind + " goal · " + title, "growth", "growth/goals", { kind, title });
  }
  const focus = clean.match(/^(?:i )?(?:log|spent|studied|add|focused for) (\d+) (?:min(?:ute)?s?) (?:of |on |for )(.+)$/i);
  const cardio = text.match(
    /^(?:log |did |add )?(?:(\d+)[ -]min(?:ute)?s? (?:of )?)?(walk(?:ing|ed)?|run(?:ning)?|ran|cycl(?:ing|ed|e)|jogg(?:ed|ing)|swimming|swam)(?: for)?(?: (\d+) min(?:ute)?s?)?$/,
  );
  if (cardio && !!cardio[1] !== !!cardio[3]) {
    const name = /^(ran|run|jog)/.test(cardio[2])
      ? "Running"
      : cardio[2].startsWith("walk")
        ? "Walking"
        : cardio[2].startsWith("sw")
          ? "Swimming"
          : "Cycling";
    const minutes = Number(cardio[1] || cardio[3]);
    return record(name + " · " + minutes + " min · " + day, "body/history", "body/workouts", {
      performed_on: day,
      body_parts: ["cardio"],
      exercises: [{ name, minutes }],
    });
  }
  const lift = text.match(/^(?:log|record|did) (.+?) (\d+(?:\.\d+)?)\s*kg (?:for )?(\d+) sets? of (\d+)(?: reps)?$/);
  if (lift) {
    const catalogue = await request<{ name: string; body_part: string; kind: string }[]>("body/exercises");
    const matches = catalogue.filter((e) => e.kind === "strength" && e.name.toLowerCase().includes(lift[1]));
    const exact = matches.find((e) => e.name.toLowerCase() === lift[1]);
    const exercise = exact || (matches.length === 1 ? matches[0] : null);
    if (!exercise)
      return {
        title: "Use the full exercise name.",
        detail: matches
          .slice(0, 5)
          .map((e) => e.name)
          .join(", "),
        section: "body",
      };
    const [, , kg, sets, reps] = lift;
    return record(exercise.name + " · " + sets + " × " + reps + " at " + kg + " kg · " + day, "body/history", "body/workouts", {
      performed_on: day,
      body_parts: [exercise.body_part],
      log: exercise.name + ": " + kg + "x" + reps + "x" + sets,
    });
  }
  if (focus) {
    const goals = await request<Goal[]>("growth/goals");
    const query = focus[2].toLowerCase();
    const matches = goals.filter((g) => g.status === "active" && g.title.toLowerCase().includes(query));
    const exact = matches.filter((g) => g.title.toLowerCase() === query);
    const found = exact.length ? exact : matches;
    if (found.length !== 1) return { title: "Use one active goal’s exact name.", section: "growth" };
    const minutes = Number(focus[1]);
    return record(found[0].title + " · " + minutes + " min · " + day, "growth", "growth/goals/" + found[0].id + "/sessions", {
      day,
      minutes,
    });
  }
  const check = text.match(/^(?:log |record |add |my )?(weight|weigh|weighed|waist)(?: is| was| of)?[: ]+(\d+(?:\.\d+)?)\s*(kg|kgs|cm)?$/);
  if (check) {
    const waist = check[1] === "waist";
    if (check[3] && waist !== (check[3] === "cm")) return { title: "Use kg for weight or cm for waist." };
    return record(
      (waist ? "Waist" : "Weight") + " · " + check[2] + (waist ? " cm · " : " kg · ") + day,
      "body/measurements",
      "body/checkins",
      { checked_on: day, [waist ? "waist_cm" : "weight_kg"]: Number(check[2]) },
    );
  }
  const score = text.match(
    /^(?:log |record |add |my )?(sleep score|effort|recovery|steps|total burn|active calories)(?: score)?(?: is| was)?[: ]+(\d+)(?:%| kcal)?$/,
  );
  if (score) {
    const d = (await request<Report>("body/recovery")).days.find((d) => d.day === day);
    if (!d) throw Error("Reload to get the latest reading.");
    const key =
      ({ "sleep score": "sleep_score", "total burn": "total_kcal", "active calories": "active_kcal" } as Record<string, string>)[
        score[1]
      ] || score[1];
    return record(
      score[1] + " · " + score[2] + " · " + day,
      "body/recovery",
      "body/recovery",
      { day, revision: d.revision, metrics: { [key]: Number(score[2]) } },
      "PUT",
      "Replaces this field and leaves the day partial until you confirm the full day.",
    );
  }
  if (/^(repeat|log|add) (my |the )?(last|previous) meal$/.test(text)) {
    const [last] = await request<Meal[]>("body/meals?limit=1");
    return last ? mealDraft(last, day) : { title: "Log a meal first.", section: "meals" };
  }
  const food = clean.match(
    /^(?:i )?(?:just )?(?:ate|had for (?:breakfast|lunch|dinner)|(?:log|add|estimate)(?: a)? (?:meal|breakfast|lunch|dinner|snack))[: ]+(.+)$/i,
  );
  if (food && !/₹|\b(bank|rupees|account|stock|card|cash|money|transfer|salary|password|otp|recovery|debit|credit)\b/.test(text)) {
    const description = food[1].trim();
    return {
      title: "Estimate “" + description + "”?",
      detail: "Only this meal description goes to the configured nutrition model. Review the estimate before saving.",
      section: "meals",
      next: async () => mealDraft(await request<Meal>("body/meals/estimate", { description }), day),
    };
  }
  const setting = text.match(
    /^(?:change|set|update) (?:my )?(protein target|calorie target|workout duration|training time)(?: to)? (\d+)\s*(?:g|grams|kcal|calories|minutes|min)?$/,
  );
  if (setting) {
    const unit = setting[1].includes("protein")
      ? /(?:g|grams)$/
      : setting[1].includes("calorie")
        ? /(?:kcal|calories)$/
        : /(?:min|minutes)$/;
    if (!/\d$/.test(text) && !unit.test(text)) return { title: "Check the unit for " + setting[1] + "." };
    const training = /duration|time/.test(setting[1]);
    const path = training ? "body/training/profile" : "body/targets";
    const key = training ? "minutes" : setting[1].startsWith("protein") ? "protein_g" : "calories_kcal";
    const load = async () =>
      training ? (await request<{ profile: Record<string, unknown> }>("body/training")).profile : request<Record<string, unknown>>(path);
    const old = await load();
    return {
      title: setting[1] + " · " + (old[key] ?? "unset") + " → " + setting[2] + (training ? " min" : key === "protein_g" ? " g" : " kcal"),
      section: training ? "body/settings" : "meals",
      save: async () => {
        if (JSON.stringify(old) !== JSON.stringify(await load())) throw Error("Settings changed. Check the new values first.");
        return request(path, { ...old, [key]: Number(setting[2]) }, "PUT");
      },
    };
  }
  const routine = text.match(
    /^(?:(?:mark|finished|did|completed|log) (?:my )?)?(morning|evening|night) (?:skin ?care|skin|routine)(?: routine)?(?: as)?(?: done| complete| completed)?$/,
  );
  if (routine && !yesterday && /\b(mark|finished|did|completed|log|complete|done)\b/.test(text)) {
    const key = routine[1] === "morning" ? "morning" : "evening";
    const load = () => request<{ date: string; morning: Skin; evening: Skin }>("skin/today");
    const today = await load(),
      r = today[key];
    if (r.log || !r.due.length) return { title: r.log ? "Already logged." : "No steps due.", section: "skin" };
    return {
      title: "Complete " + key + " routine · " + today.date,
      detail: "Mark all " + r.due.length + " scheduled products as used.",
      section: "skin",
      save: async () => {
        const fresh = await load();
        if (today.date !== fresh.date || JSON.stringify(r) !== JSON.stringify(fresh[key]))
          throw Error("Routine changed. Review Skin first.");
        return request("skin/logs/" + today.date + "/" + key, { used: r.due.map((p) => p.product_id), skipped: [] }, "PUT");
      },
    };
  }
  const paid = text.match(/^mark (?:my )?(.+?) bill (?:as )?paid$/);
  if (paid && !yesterday) {
    type Bills = { bills: { name: string; amount: number; paid_month: string }[] };
    const load = () => request<Bills>("finance/plan");
    const plan = await load();
    const matches = plan.bills.filter((b) => b.name.toLowerCase() === paid[1]);
    if (matches.length !== 1) return { title: "Choose the recurring bill under Bills.", section: "money/bills" };
    const bill = matches[0],
      month = day.slice(0, 7);
    if (bill.paid_month === month) return { title: "Already marked paid for " + month, section: "money/bills" };
    return {
      title: "Mark " + bill.name + " paid · " + money(bill.amount) + " · " + month,
      section: "money/bills",
      detail: "Updates the tracker only. No payment is sent.",
      save: async () => {
        if (JSON.stringify(plan) !== JSON.stringify(await load())) throw Error("Bills changed. Review the new amounts first.");
        return request("finance/plan", { ...plan, bills: plan.bills.map((b) => (b === bill ? { ...b, paid_month: month } : b)) }, "PUT");
      },
    };
  }
  const trade = text.match(
    /^(?:record |log )?(bought|sold) (\d+) (?:shares of )?([a-z0-9&-]+)(?: shares)? (?:at|@) ₹?(\d+(?:\.\d+)?)(?: each)?(?: fees ₹?(\d+(?:\.\d+)?))?$/,
  );
  if (trade) {
    const { holdings } = await request<{ holdings: { holding: Holding }[] }>("finance/portfolio");
    const symbol = trade[3].toUpperCase(),
      quantity = +trade[2],
      price = +trade[4],
      fees = +(trade[5] || 0);
    const matches = holdings.filter(({ holding: h }) => h.kind === "stock" && h.symbol === symbol);
    if (matches.length !== 1) return { title: "Choose or add this holding in Portfolio.", section: "money/portfolio" };
    const h = matches[0].holding,
      side = trade[1] === "sold" ? "sell" : "buy";
    return record(
      "Record " + side + " · " + quantity + " " + symbol + " at " + money(price),
      "money/portfolio",
      "finance/holdings/" + h.id + "/trades",
      { day, side, quantity, price, fees, revision: h.trades.length },
      "POST",
      day + " · Fees " + money(fees) + " · Updates Selfmax only. No broker order.",
    );
  }
  const family = text.match(
    /^(?:gave back|gave|returned|paid back|repaid) (?:₹?(\d+) (?:rupees )?(?:back )?(?:to )?)?(?:my )?(mom|mum|mother|dad|father|parents)(?: (?:back )?₹?(\d+)(?: rupees)?)?$/,
  );
  if (family && !!family[1] !== !!family[3]) {
    const person = /mom|mum|mother/.test(family[2]) ? "Mother" : family[2] === "parents" ? "Parents" : "Father",
      amount = Number(family[1] || family[3]);
    const section = "money/activity/family",
      title = person + " · " + money(amount) + " · " + day;
    const choice = (kind: string, label: string) =>
      record(label, section, "finance/parents/entries", { kind, amount, person, happened_on: day }, "POST", title);
    return {
      title: "Where did the repayment come from?",
      detail: title,
      section,
      choices: [choice("gave_back", "Return from family cash"), choice("direct", "Repay from my own money")],
    };
  }
  if (/\b(reimburs\w*|paid me back|paid for|paid back to me)\b/.test(text))
    return {
      title: "Match the credit to the original debit in Personal CFO.",
      detail: "Use Paid for Family and Reimbursement for a household advance.",
      section: "money/activity",
      cfo: true,
    };

  if (
    /\b(briefing|summari[sz]e|how am i doing|what.*(my day|today|week)|my day|daily summary|weekly summary)\b/.test(q) &&
    (!route || ["today", "review"].includes(route[1]))
  )
    return briefing(q.includes("week"));
  if (/\b(what|how|when|show|tell|check|give|any)\b/.test(q) && !yesterday) {
    if (route?.[1] === "body/recovery") {
      const r = await request<Report>("body/recovery"),
        m = r.days[0].metrics;
      return {
        title: "Recovery today",
        detail: [
          "Sleep " + (m.sleep_score ?? "—") + " · Recovery " + (m.recovery ?? "—") + " · Effort " + (m.effort ?? "—"),
          "Steps " + (m.steps ?? "—"),
          ...r.reasons,
        ].join("\n"),
        section: "body/recovery",
      };
    }
    if (route?.[1] === "money/portfolio") {
      const p = await request<{ value: number; realised: number; unvalued: number }>("finance/portfolio");
      return {
        title: "Portfolio · " + money(p.value),
        detail: "Realised " + money(p.realised) + " · " + p.unvalued + " valued at cost",
        section: "money/portfolio",
      };
    }
    if (/\b(kcal|calories|protein|nutrition|energy|burn|deficit|surplus|net|ate)\b/.test(q))
      return { title: "Energy today", detail: balanceText(await request<Report>("body/recovery")), section: "meals" };
    if (route?.[1] === "body") return { title: planText(await request<Plan>("body/plan")), section: "body" };
    if (route?.[1] === "money/bills") {
      const cards = await request<Card[]>("finance/cards");
      return {
        title: "Card payments",
        section: "money/bills",
        detail:
          cards
            .map(
              ({ card: c, bills, payments_known }) =>
                c.name +
                " · " +
                (bills
                  .filter((b) => b.status !== "paid")
                  .map(
                    (b) =>
                      (b.left_paise == null ? "Bill not entered" : money(b.left_paise / 100)) +
                      " due " +
                      b.due_on +
                      (b.status === "verify" ? " · Payment detected, verify balance" : ""),
                  )
                  .join(", ") ||
                  (bills.length ? "Fully paid" : c.due_day ? "Monthly due day " + c.due_day : "Due day unknown")) +
                (payments_known ? "" : " · Newer bank payments unavailable"),
            )
            .join("\n") || "No cards set up.",
      };
    }
    if (route?.[1] === "money") {
      const s = await request<{ current_balance: number; pending_review_count: number }>("finance/summary");
      return {
        title: "CFO balance · " + money(s.current_balance),
        detail: s.pending_review_count + " transactions to review",
        section: "money",
      };
    }
    if (route?.[1] === "growth") {
      const w = await request<Week>("growth/weeks/current");
      return {
        title: "Weekly priorities",
        detail: w.priorities.map((p) => (p.done ? "Done · " : "Open · ") + p.title).join("\n") || "No priorities yet.",
        section: "growth",
      };
    }
  }
  if (route && !/\d|\b(add|log|record|change|edit|delete|remove|set|pay|paid|sold|buy|sell|mark|finish|complete|create)\b/.test(text))
    return open(route[0], route[1]);
  return {
    title: "I couldn’t match that request.",
    detail: "Try one of the examples or open the section to continue. Nothing was saved.",
    section: route?.[1],
  };
}
