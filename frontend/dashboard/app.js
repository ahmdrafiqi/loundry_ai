"use strict";

const API = "/api/v1";
const TOKEN_KEY = "laundry-dashboard-token";
const SVG_NS = "http://www.w3.org/2000/svg";

const $ = (selector) => document.querySelector(selector);
const rupiah = new Intl.NumberFormat("id-ID", {
  style: "currency", currency: "IDR", maximumFractionDigits: 0,
});
const compact = new Intl.NumberFormat("id-ID", {
  notation: "compact", maximumFractionDigits: 1,
});
const decimal = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 });

class SessionExpired extends Error {}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function svg(tag, attributes, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

/* --- API ---------------------------------------------------------------- */

async function request(path, options = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const headers = { ...options.headers };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(`${API}${path}`, { ...options, headers });
  } catch {
    throw new Error("Server tidak dapat dihubungi. Pastikan backend berjalan.");
  }
  if (response.status === 401 && token) throw new SessionExpired();
  if (response.status === 401) throw new Error("Email atau password salah.");
  if (response.status === 422) throw new Error("Data yang dikirim tidak valid.");
  if (!response.ok) throw new Error("Server mengalami gangguan. Coba lagi.");
  return response.json();
}

/* --- Session ------------------------------------------------------------ */

function showLogin(message) {
  sessionStorage.removeItem(TOKEN_KEY);
  $("#dashboard-view").hidden = true;
  $("#login-view").hidden = false;
  showError("#login-error", message);
}

function showError(selector, message) {
  $(selector).textContent = message || "";
  $(selector).hidden = !message;
}

async function openDashboard() {
  try {
    const admin = await request("/auth/me");
    $("#admin-name").textContent = admin.name;
  } catch (error) {
    showLogin(error instanceof SessionExpired ? "" : error.message);
    return;
  }
  $("#login-view").hidden = true;
  $("#dashboard-view").hidden = false;
  applyPreset();
  await loadReport();
}

$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector("button");
  button.disabled = true;
  showError("#login-error", "");
  try {
    const result = await request("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: form.email.value, password: form.password.value }),
    });
    sessionStorage.setItem(TOKEN_KEY, result.access_token);
    form.reset();
    await openDashboard();
  } catch (error) {
    showError("#login-error", error.message);
  } finally {
    button.disabled = false;
  }
});

$("#logout").addEventListener("click", () => showLogin(""));

/* --- Filters ------------------------------------------------------------ */

const filters = $("#filters");

function isoDate(value) {
  const month = String(value.getMonth() + 1).padStart(2, "0");
  return `${value.getFullYear()}-${month}-${String(value.getDate()).padStart(2, "0")}`;
}

function applyPreset() {
  const now = new Date();
  const [year, month, day] = [now.getFullYear(), now.getMonth(), now.getDate()];
  const range = {
    today: [now, now],
    last7: [new Date(year, month, day - 6), now],
    month: [new Date(year, month, 1), now],
    lastMonth: [new Date(year, month - 1, 1), new Date(year, month, 0)],
    year: [new Date(year, 0, 1), now],
  }[filters.preset.value];
  if (!range) return false;
  filters.from.value = isoDate(range[0]);
  filters.to.value = isoDate(range[1]);
  return true;
}

filters.preset.addEventListener("change", () => {
  if (applyPreset()) loadReport();
});
for (const input of [filters.from, filters.to]) {
  input.addEventListener("input", () => { filters.preset.value = "custom"; });
}
filters.addEventListener("submit", (event) => {
  event.preventDefault();
  loadReport();
});

let latestRequest = 0;
let currentReport = null;

async function loadReport() {
  if (filters.from.value > filters.to.value) {
    showError("#status", "Tanggal awal harus sebelum tanggal akhir.");
    return;
  }
  const requestId = ++latestRequest;
  $("#content").classList.add("loading");
  showError("#status", "");
  try {
    const query = new URLSearchParams({ date_from: filters.from.value, date_to: filters.to.value });
    const report = await request(`/reports/dashboard?${query}`);
    if (requestId !== latestRequest) return;
    currentReport = report;
    render(report);
  } catch (error) {
    if (requestId !== latestRequest) return;
    if (error instanceof SessionExpired) showLogin("Sesi berakhir. Silakan masuk lagi.");
    else showError("#status", error.message);
  } finally {
    if (requestId === latestRequest) $("#content").classList.remove("loading");
  }
}

/* --- Rendering ---------------------------------------------------------- */

function render(report) {
  const { summary } = report;
  $("#tiles").replaceChildren(
    tile("Laba", rupiah.format(summary.profit), "Pemasukan dikurangi pengeluaran"),
    tile("Pemasukan", rupiah.format(summary.income), "Pembayaran diterima"),
    tile("Pengeluaran", rupiah.format(summary.expense), "Biaya tercatat"),
    tile("Pesanan masuk", decimal.format(summary.order_count), `Nilai ${rupiah.format(summary.order_value)}`),
    tile("Piutang saat ini", rupiah.format(summary.outstanding_balance), `${summary.unpaid_order_count} pesanan belum lunas`),
    tile("Pelanggan baru", decimal.format(summary.new_customers), "Pada periode ini"),
  );
  $("#trend-title").textContent =
    `Pemasukan dan pengeluaran per ${report.trend_interval === "day" ? "hari" : "bulan"}`;
  renderTrend(report.trend);
  renderTrendTable(report.trend);
  renderBars("#statuses", report.order_statuses.map((item) => ({
    label: item.status, value: item.count, text: decimal.format(item.count),
  })), "Belum ada pesanan pada periode ini.");
  renderBars("#services", report.top_services.map((item) => ({
    label: item.service_name,
    value: Number(item.order_value),
    text: rupiah.format(item.order_value),
    hint: `${item.service_name}\n${decimal.format(item.quantity)} ${item.unit}\n${rupiah.format(item.order_value)}`,
  })), "Belum ada layanan terjual pada periode ini.");
  renderBars("#categories", report.expense_categories.map((item) => ({
    label: item.category_name, value: Number(item.total), text: rupiah.format(item.total),
  })), "Belum ada pengeluaran pada periode ini.");
}

function tile(label, value, note) {
  const node = element("div", "tile");
  node.append(element("span", "muted", label), element("strong", "", value), element("span", "muted", note));
  return node;
}

function renderBars(selector, rows, emptyText) {
  const maximum = Math.max(0, ...rows.map((row) => row.value));
  if (!maximum) {
    $(selector).replaceChildren(element("p", "empty", emptyText));
    return;
  }
  $(selector).replaceChildren(...rows.map((row) => {
    const node = element("div", "bar-row");
    const label = element("div", "bar-label");
    label.append(element("span", "", row.label), element("span", "", row.text));
    const track = element("div", "bar-track");
    const fill = element("div", "bar-fill");
    fill.style.width = `${(row.value / maximum) * 100}%`;
    track.append(fill);
    node.append(label, track);
    attachTooltip(node, row.hint || `${row.label}\n${row.text}`);
    return node;
  }));
}

function periodLabel(period, long = false) {
  const [year, month, day] = period.split("-").map(Number);
  const options = day
    ? { day: "numeric", month: "short", ...(long && { year: "numeric" }) }
    : { month: "short", year: "numeric" };
  return new Date(year, month - 1, day || 1).toLocaleDateString("id-ID", options);
}

function niceMaximum(value) {
  if (value <= 0) return 4;
  const step = value / 4;
  const power = 10 ** Math.floor(Math.log10(step));
  const factor = [1, 2, 2.5, 5, 10].find((candidate) => candidate * power >= step);
  return factor * power * 4;
}

function renderTrend(points) {
  const container = $("#trend");
  hideTooltip();
  const rows = points.map((point) => ({
    period: point.period, income: Number(point.income), expense: Number(point.expense),
  }));
  if (!rows.some((row) => row.income || row.expense)) {
    container.replaceChildren(element("p", "empty", "Belum ada pemasukan atau pengeluaran pada periode ini."));
    return;
  }

  const width = Math.max(300, container.clientWidth);
  const height = 260;
  const margin = { top: 12, right: 16, bottom: 28, left: 64 };
  const maximum = niceMaximum(Math.max(...rows.flatMap((row) => [row.income, row.expense])));
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const x = (index) => margin.left + (rows.length === 1 ? plotWidth / 2 : (index / (rows.length - 1)) * plotWidth);
  const y = (value) => margin.top + plotHeight * (1 - value / maximum);
  const root = svg("svg", {
    viewBox: `0 0 ${width} ${height}`, role: "img", tabindex: "0",
    "aria-label": "Grafik pemasukan dan pengeluaran. Gunakan panah kiri dan kanan untuk membaca nilai.",
  });

  for (let tick = 0; tick <= 4; tick += 1) {
    const value = (maximum / 4) * tick;
    root.append(
      svg("line", { class: "grid", x1: margin.left, x2: width - margin.right, y1: y(value), y2: y(value) }),
      svg("text", { x: margin.left - 8, y: y(value) + 4, "text-anchor": "end" }, compact.format(value)),
    );
  }
  const labelStep = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(plotWidth / 80))));
  rows.forEach((row, index) => {
    if (index % labelStep) return;
    root.append(svg("text", { x: x(index), y: height - 8, "text-anchor": "middle" }, periodLabel(row.period)));
  });

  for (const series of ["expense", "income"]) {
    root.append(svg("polyline", {
      class: `series ${series}`,
      points: rows.map((row, index) => `${x(index)},${y(row[series])}`).join(" "),
    }));
  }

  const marker = svg("g", {});
  root.append(marker);
  let active = rows.length - 1;

  function mark(index) {
    active = index;
    const row = rows[index];
    marker.replaceChildren(
      svg("line", { class: "crosshair", x1: x(index), x2: x(index), y1: margin.top, y2: height - margin.bottom }),
      svg("circle", { class: "dot expense", r: 5, cx: x(index), cy: y(row.expense) }),
      svg("circle", { class: "dot income", r: 5, cx: x(index), cy: y(row.income) }),
    );
    const box = root.getBoundingClientRect();
    showTooltip(
      `${periodLabel(row.period, true)}\nPemasukan ${rupiah.format(row.income)}\nPengeluaran ${rupiah.format(row.expense)}`,
      box.left + (x(index) / width) * box.width,
      box.top + margin.top,
    );
  }
  function clear() {
    hideTooltip();
    // A single period has no line to draw, so its points stay visible.
    if (rows.length > 1) marker.replaceChildren();
    else marker.querySelector(".crosshair")?.remove();
  }

  root.addEventListener("pointermove", (event) => {
    const box = root.getBoundingClientRect();
    const position = ((event.clientX - box.left) / box.width) * width - margin.left;
    const index = Math.round((position / plotWidth) * (rows.length - 1));
    mark(Math.min(rows.length - 1, Math.max(0, index)));
  });
  root.addEventListener("pointerleave", clear);
  root.addEventListener("blur", clear);
  root.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    mark(Math.min(rows.length - 1, Math.max(0, active + step)));
  });

  container.replaceChildren(root);
  if (rows.length === 1) {
    mark(0);
    clear();
  }
}

function renderTrendTable(points) {
  const table = element("table");
  const head = element("tr");
  for (const title of ["Periode", "Pemasukan", "Pengeluaran", "Laba"]) head.append(element("th", "", title));
  table.append(head);
  for (const point of points) {
    const row = element("tr");
    row.append(
      element("td", "", periodLabel(point.period, true)),
      element("td", "", rupiah.format(point.income)),
      element("td", "", rupiah.format(point.expense)),
      element("td", "", rupiah.format(Number(point.income) - Number(point.expense))),
    );
    table.append(row);
  }
  $("#trend-table").replaceChildren(table);
}

/* --- Tooltip ------------------------------------------------------------ */

function showTooltip(text, left, top) {
  const tooltip = $("#tooltip");
  tooltip.textContent = text;
  tooltip.hidden = false;
  const overflow = left + 14 + tooltip.offsetWidth > window.innerWidth - 8;
  tooltip.style.left = `${Math.max(8, overflow ? left - tooltip.offsetWidth - 14 : left + 14)}px`;
  tooltip.style.top = `${Math.max(8, top)}px`;
}

function hideTooltip() {
  $("#tooltip").hidden = true;
}

function attachTooltip(node, text) {
  node.addEventListener("pointermove", (event) => showTooltip(text, event.clientX, event.clientY + 12));
  node.addEventListener("pointerleave", hideTooltip);
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => currentReport && renderTrend(currentReport.trend), 150);
});

if (sessionStorage.getItem(TOKEN_KEY)) openDashboard();
else showLogin("");
