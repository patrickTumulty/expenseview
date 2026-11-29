"use strict";

const state = {
  today: null,
  viewYear: null,
  viewMonth: null, // 0-based, like Date
  items: [],
};

const FREQUENCY_LABELS = {
  monthly: "Monthly",
  biweekly: "Every 2 weeks",
  weekly: "Weekly",
  yearly: "Yearly",
  once: "One time",
};

// --- Helpers ---------------------------------------------------------------

const $ = (selector) => document.querySelector(selector);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null && value !== false) node[key] = value;
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const moneyFormat = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });

function formatCents(cents) {
  return moneyFormat.format(cents / 100);
}

function parseMoneyToCents(text) {
  const cleaned = String(text).replace(/[$,\s]/g, "");
  if (cleaned === "" || !/^-?\d*(\.\d{0,2})?$/.test(cleaned) || cleaned === "-" || cleaned === ".") {
    return null;
  }
  return Math.round(parseFloat(cleaned) * 100);
}

function centsToInputValue(cents) {
  return (cents / 100).toFixed(2);
}

function parseIsoDate(iso) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day);
}

function toIsoDate(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function formatShortDate(iso) {
  return parseIsoDate(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function formatLongDate(iso) {
  return parseIsoDate(iso).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
}

function ordinal(n) {
  const suffixes = { one: "st", two: "nd", few: "rd", other: "th" };
  return n + suffixes[new Intl.PluralRules("en-US", { type: "ordinal" }).select(n)];
}

function signClass(cents) {
  return cents < 0 ? "negative" : "positive";
}

async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = data.detail.map((d) => d.msg.replace(/^Value error, /, "")).join(" ");
    } catch { /* non-JSON error body */ }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

// --- Summary cards ---------------------------------------------------------

async function loadSummary() {
  const summary = await api("GET", "/api/summary");
  state.today = summary.today;
  $("#today-label").textContent = formatLongDate(summary.today);

  const balanceInput = $("#balance-input");
  if (document.activeElement !== balanceInput) {
    balanceInput.value = centsToInputValue(summary.balance_cents);
  }
  $("#balance-updated").textContent = summary.balance_updated_at
    ? `Last updated ${formatShortDate(summary.balance_updated_at)}`
    : "Enter what your bank account shows right now.";

  const available = $("#available-amount");
  available.textContent = formatCents(summary.available_until_payday_cents);
  available.className = `big-number ${signClass(summary.available_until_payday_cents)}`;
  if (summary.next_payday) {
    $("#payday-heading").textContent = "Left until payday";
    $("#payday-detail").textContent =
      `After unpaid bills due before ${summary.next_payday_name} on ${formatShortDate(summary.next_payday)}`;
  } else {
    $("#payday-heading").textContent = "Left after this month's bills";
    $("#payday-detail").textContent = `No paycheck in the next ${summary.horizon_days} days. Add one below.`;
  }

  const lowPoint = $("#low-point-amount");
  lowPoint.textContent = formatCents(summary.low_point_cents);
  lowPoint.className = `big-number ${signClass(summary.low_point_cents)}`;
  $("#low-point-heading").textContent = `Lowest point (next ${summary.horizon_days} days)`;
  $("#low-point-detail").textContent = summary.low_point_date
    ? `On ${formatShortDate(summary.low_point_date)}`
    : "Your balance never dips below today's.";

  $("#sinking-total").textContent = formatCents(summary.sinking_fund_monthly_total_cents);
  $("#monthly-totals").textContent =
    `Monthly average: ${formatCents(summary.monthly_income_cents)} in, ${formatCents(summary.monthly_bills_cents)} out`;

  renderSinkingFunds(summary.sinking_funds);
}

function renderSinkingFunds(funds) {
  const body = $("#sinking-body");
  body.replaceChildren(
    ...funds.map((fund) =>
      el("tr", {},
        el("td", {}, fund.name),
        el("td", {},
          formatShortDate(fund.next_due),
          el("div", { class: "muted small" },
            fund.months_until_due === 0 ? "this month" : `in ${fund.months_until_due} mo`)),
        el("td", { class: "num" }, formatCents(fund.amount_cents)),
        el("td", { class: "num" }, formatCents(fund.monthly_set_aside_cents)),
      ),
    ),
  );
  $("#sinking-empty").hidden = funds.length > 0;
}

$("#balance-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("#balance-input");
  const cents = parseMoneyToCents(input.value);
  if (cents === null) {
    input.setCustomValidity("Enter an amount like 1234.56");
    input.reportValidity();
    return;
  }
  input.setCustomValidity("");
  await api("PUT", "/api/balance", { balance_cents: cents });
  input.blur();
  await refresh();
});

// --- Month ledger ----------------------------------------------------------

function viewRange() {
  const first = new Date(state.viewYear, state.viewMonth, 1);
  const last = new Date(state.viewYear, state.viewMonth + 1, 0);
  return { start: toIsoDate(first), end: toIsoDate(last) };
}

async function loadTimeline() {
  const { start, end } = viewRange();
  $("#month-label").textContent = new Date(state.viewYear, state.viewMonth, 1)
    .toLocaleDateString(undefined, { month: "long", year: "numeric" });

  const data = await api("GET", `/api/timeline?start=${start}&end=${end}`);
  const rows = [];
  let todayMarkerPlaced = !(data.today >= start && data.today <= end);

  for (const entry of data.entries) {
    if (!todayMarkerPlaced && entry.due_date >= data.today) {
      rows.push(todayMarkerRow());
      todayMarkerPlaced = true;
    }
    rows.push(ledgerRow(entry));
  }
  if (!todayMarkerPlaced) rows.push(todayMarkerRow());

  $("#ledger-body").replaceChildren(...rows);
  $("#ledger-empty").hidden = data.entries.length > 0;
}

function todayMarkerRow() {
  return el("tr", { class: "today-marker", title: "Today" }, el("td", { colSpan: 5 }));
}

function ledgerRow(entry) {
  const isIncome = entry.kind === "income";
  const item = state.items.find((i) => i.id === entry.item_id);
  const overridden = item && item.amount_cents !== entry.amount_cents;

  const checkbox = el("input", {
    type: "checkbox",
    checked: entry.cleared,
    title: isIncome ? "Received" : "Paid",
    onchange: async (event) => {
      await api("PUT", `/api/occurrences/${entry.item_id}/${entry.due_date}`, { cleared: event.target.checked });
      await refresh();
    },
  });

  const amountButton = el("button", {
    class: `amount-button ${isIncome ? "income-amount" : ""} ${overridden ? "overridden" : ""}`,
    title: overridden
      ? `Usually ${formatCents(item.amount_cents)}. Click to change this one; clear it to reset.`
      : "Click to change the amount for just this date",
    onclick: (event) => editOccurrenceAmount(event.currentTarget, entry, item),
  }, `${isIncome ? "+" : "−"}${formatCents(entry.amount_cents)}`);

  const running = entry.running_balance_cents;
  const classes = [entry.cleared && "done", entry.overdue && "overdue"].filter(Boolean).join(" ");

  return el("tr", { class: classes },
    el("td", { class: "col-check" }, checkbox),
    el("td", {}, formatShortDate(entry.due_date)),
    el("td", {},
      el("span", { class: "item-name" }, entry.name),
      entry.overdue ? el("span", { class: "tag negative" }, isIncome ? "not received" : "past due") : null,
    ),
    el("td", { class: "num" }, amountButton),
    el("td", { class: `num ${running !== null && running < 0 ? "negative" : ""}` },
      running === null || entry.cleared ? "" : formatCents(running)),
  );
}

function editOccurrenceAmount(button, entry, item) {
  const input = el("input", {
    class: "amount-input",
    inputmode: "decimal",
    value: centsToInputValue(entry.amount_cents),
    placeholder: item ? centsToInputValue(item.amount_cents) : "",
  });
  let finished = false;

  const finish = async (save) => {
    if (finished) return;
    finished = true;
    if (!save) {
      input.replaceWith(button);
      return;
    }
    const trimmed = input.value.trim();
    const body = trimmed === "" ? { reset_amount: true } : { amount_cents: parseMoneyToCents(trimmed) };
    if (body.amount_cents === null || body.amount_cents < 0) {
      input.replaceWith(button);
      return;
    }
    await api("PUT", `/api/occurrences/${entry.item_id}/${entry.due_date}`, body);
    await refresh();
  };

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") finish(true);
    if (event.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
  button.replaceWith(input);
  input.focus();
  input.select();
}

function shiftMonth(delta) {
  const shifted = new Date(state.viewYear, state.viewMonth + delta, 1);
  state.viewYear = shifted.getFullYear();
  state.viewMonth = shifted.getMonth();
  loadTimeline();
}

function goToCurrentMonth() {
  const today = parseIsoDate(state.today);
  state.viewYear = today.getFullYear();
  state.viewMonth = today.getMonth();
}

$("#prev-month").addEventListener("click", () => shiftMonth(-1));
$("#next-month").addEventListener("click", () => shiftMonth(1));
$("#this-month").addEventListener("click", () => { goToCurrentMonth(); loadTimeline(); });

// --- Items -----------------------------------------------------------------

function describeSchedule(item) {
  switch (item.frequency) {
    case "monthly": return `Monthly on the ${ordinal(item.due_day)}`;
    case "yearly": return `Yearly on ${parseIsoDate(item.anchor_date).toLocaleDateString(undefined, { month: "long", day: "numeric" })}`;
    case "once": return `Once on ${formatShortDate(item.anchor_date)}`;
    default: return `${FREQUENCY_LABELS[item.frequency]}, starting ${formatShortDate(item.anchor_date)}`;
  }
}

async function loadItems() {
  state.items = await api("GET", "/api/items");
  const groups = [
    ["Income", state.items.filter((i) => i.kind === "income")],
    ["Bills", state.items.filter((i) => i.kind === "bill")],
  ];
  const rows = [];
  for (const [label, items] of groups) {
    if (items.length === 0) continue;
    rows.push(el("li", { class: "group-label" }, label));
    for (const item of items) {
      rows.push(
        el("li", { onclick: () => openItemDialog(item) },
          el("div", { class: "item-main" },
            el("div", { class: "item-name" }, item.name),
            el("div", { class: "muted small" }, describeSchedule(item), item.notes ? ` · ${item.notes}` : ""),
          ),
          el("span", { class: `item-amount ${item.kind === "income" ? "positive" : ""}` }, formatCents(item.amount_cents)),
        ),
      );
    }
  }
  $("#item-list").replaceChildren(...rows);
  $("#items-empty").hidden = state.items.length > 0;
}

const dialog = $("#item-dialog");
const form = $("#item-form");
let editingItemId = null;

function syncScheduleFields() {
  const frequency = form.elements.frequency.value;
  const isMonthly = frequency === "monthly";
  form.querySelector('[data-for="monthly"]').hidden = !isMonthly;
  form.querySelector('[data-for="dated"]').hidden = isMonthly;
  form.elements.due_day.required = isMonthly;
  form.elements.anchor_date.required = !isMonthly;
  $("#anchor-label").textContent = {
    biweekly: "First (or any past) date it lands on",
    weekly: "First (or any past) date it lands on",
    yearly: "Next due date",
    once: "Date",
  }[frequency] ?? "Date";
}

function openItemDialog(item = null) {
  editingItemId = item ? item.id : null;
  form.reset();
  $("#item-error").hidden = true;
  $("#item-dialog-title").textContent = item ? "Edit item" : "Add item";
  $("#delete-item").hidden = !item;

  if (item) {
    form.elements.kind.value = item.kind;
    form.elements.name.value = item.name;
    form.elements.amount.value = centsToInputValue(item.amount_cents);
    form.elements.frequency.value = item.frequency;
    form.elements.due_day.value = item.due_day ?? "";
    form.elements.anchor_date.value = item.anchor_date ?? "";
    form.elements.notes.value = item.notes;
  }
  syncScheduleFields();
  dialog.showModal();
  form.elements.name.focus();
}

form.elements.frequency.addEventListener("change", syncScheduleFields);
$("#add-item").addEventListener("click", () => openItemDialog());
$("#cancel-item").addEventListener("click", () => dialog.close());

$("#delete-item").addEventListener("click", async () => {
  const item = state.items.find((i) => i.id === editingItemId);
  if (!item || !confirm(`Delete "${item.name}"? Its paid/received history will be removed too.`)) return;
  await api("DELETE", `/api/items/${editingItemId}`);
  dialog.close();
  await refresh();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorBox = $("#item-error");
  const amountCents = parseMoneyToCents(form.elements.amount.value);
  if (amountCents === null || amountCents < 0) {
    errorBox.textContent = "Enter a positive amount like 89.99";
    errorBox.hidden = false;
    return;
  }
  const frequency = form.elements.frequency.value;
  const payload = {
    kind: form.elements.kind.value,
    name: form.elements.name.value.trim(),
    amount_cents: amountCents,
    frequency,
    due_day: frequency === "monthly" ? Number(form.elements.due_day.value) : null,
    anchor_date: frequency === "monthly" ? null : form.elements.anchor_date.value,
    notes: form.elements.notes.value.trim(),
  };
  try {
    if (editingItemId === null) await api("POST", "/api/items", payload);
    else await api("PUT", `/api/items/${editingItemId}`, payload);
    dialog.close();
    await refresh();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
});

// --- Startup ---------------------------------------------------------------

async function refresh() {
  await Promise.all([loadSummary(), loadItems()]);
  await loadTimeline();
}

(async function init() {
  await loadSummary();
  goToCurrentMonth();
  await refresh();
})();

// Picks up the date rollover if the tab is left open overnight.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
});
