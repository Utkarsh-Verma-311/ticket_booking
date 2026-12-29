/* Admin page: reports, event management, venues */
"use strict";

renderHeader("admin");
const $ = (id) => document.getElementById(id);
const gate = $("gate"), app = $("app");

/* ---------------- gate ---------------- */
async function unlock(key) {
  setAdminKey(key);
  await api("/admin/stats", { admin: true });   // throws 401 if wrong
  gate.hidden = true; app.hidden = false;
  showTab("overview");
}
$("gate-form").onsubmit = async (e) => {
  e.preventDefault();
  const err = e.target.querySelector(".form-error"); err.textContent = "";
  try { await unlock($("key").value); } catch (ex) { setAdminKey(""); err.textContent = ex.message; }
};
if (getAdminKey()) unlock(getAdminKey()).catch(() => setAdminKey(""));

/* ---------------- tabs ---------------- */
const loaders = { overview: loadOverview, events: loadEvents, new: prepareNewEvent, venues: loadVenues };
function showTab(name) {
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  ["overview", "events", "new", "venues"].forEach((t) => ($("tab-" + t).hidden = t !== name));
  loaders[name]();
}
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

const table = (heads, rows, rightCols = []) => `
  <table><thead><tr>${heads.map((h, i) => `<th class="${rightCols.includes(i) ? "r" : ""}">${h}</th>`).join("")}</tr></thead>
  <tbody>${rows.join("") || `<tr><td colspan="${heads.length}" class="muted">Nothing here yet.</td></tr>`}</tbody></table>`;
const tr = (cells, rightCols = []) => `<tr>${cells.map((c, i) => `<td class="${rightCols.includes(i) ? "r num" : ""}">${c}</td>`).join("")}</tr>`;

/* ---------------- overview ---------------- */
async function loadOverview() {
  const box = $("tab-overview");
  try {
    const s = await api("/admin/stats", { admin: true });
    const t = s.totals;
    box.innerHTML = `
      <div class="stats">
        <div class="stat"><b class="num">${Number(t.tickets_sold)}</b><span>tickets sold</span></div>
        <div class="stat"><b class="num">${money(t.revenue)}</b><span>revenue</span></div>
        <div class="stat"><b class="num">${Number(t.waiting_bookings)}</b><span>bookings waiting</span></div>
        <div class="stat"><b class="num">${Number(t.cancelled_bookings)}</b><span>cancelled bookings</span></div>
        <div class="stat"><b class="num">${Number(t.active_events)}</b><span>active events</span></div>
        <div class="stat"><b class="num">${Number(t.users)}</b><span>customers</span></div>
      </div>
      <div class="split">
        <div class="panel"><h3>Top events by revenue</h3>${table(["Event", "Sold", "Revenue"],
          s.top_events.map((e) => tr([`${esc(e.title)}<br><span class="muted">${esc(e.city)}</span>`,
            `${Number(e.sold_tickets)} / ${Number(e.total_tickets)}`, money(e.revenue)], [1, 2])), [1, 2])}</div>
        <div class="panel"><h3>Top customers</h3>${table(["Rank", "Customer", "Tickets", "Spent"],
          s.top_spenders.map((u) => tr([Number(u.spender_rank), esc(u.full_name), Number(u.tickets), money(u.spent)], [2, 3])), [2, 3])}</div>
      </div>
      <div class="panel"><h3>Fullest ticket types</h3>${table(["Event", "Type", "Sold", "Filled", "Waiting"],
        s.tier_fill.map((x) => tr([esc(x.title), esc(x.tier_name), `${Number(x.sold_quantity)} / ${Number(x.total_quantity)}`,
          `${Number(x.fill_pct)}%`, Number(x.waiting_bookings)], [2, 3, 4])), [2, 3, 4])}</div>
      <div class="panel"><h3>Recent activity</h3>${table(["When", "Customer", "Booking", "Change"],
        s.recent_activity.map((a) => tr([esc(fmtDateTime(a.changed_at)), esc(a.full_name),
          `${plural(a.quantity, "ticket")}, ${esc(a.tier_name)}, ${esc(a.event_title)}`,
          `${a.old_status ? esc(a.old_status.toLowerCase()) + " &rarr; " : ""}${pill(a.new_status)}`])))}</div>`;
  } catch (e) { box.innerHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`; }
}

/* ---------------- events list ---------------- */
async function loadEvents() {
  const box = $("tab-events");
  try {
    const rows = await api("/admin/events", { admin: true });
    box.innerHTML = `<div class="panel">${table(["Event", "Date", "Status", "Sold", "Revenue", "Waiting", ""],
      rows.map((e) => tr([
        `${esc(e.title)}<br><span class="muted">${esc(e.venue_name)}, ${esc(e.city)}</span>`,
        esc(fmtDateTime(e.event_date)), pill(e.status),
        `${Number(e.sold_tickets)} / ${Number(e.total_tickets)}`, money(e.revenue), Number(e.waiting_bookings),
        `<button class="btn btn-small" data-wl="${e.event_id}" data-title="${esc(e.title)}">Waitlist</button>
         ${e.status === "ACTIVE" ? `<button class="btn btn-small btn-danger" data-cancel="${e.event_id}" data-title="${esc(e.title)}">Cancel event</button>` : ""}`,
      ], [3, 4, 5])), [3, 4, 5])}</div>`;
    box.querySelectorAll("[data-wl]").forEach((b) => (b.onclick = () => showWaitlist(b.dataset.wl, b.dataset.title)));
    box.querySelectorAll("[data-cancel]").forEach((b) => (b.onclick = async () => {
      const ok = await confirmDialog(`Cancel "${b.dataset.title}"?`,
        "Every booking, including people on the waitlist, will be cancelled and the event disappears from the public list. This can't be undone.", "Cancel event");
      if (!ok) return;
      try {
        const r = await api(`/events/${b.dataset.cancel}/cancel`, { method: "POST", admin: true });
        toast(`Event cancelled. ${plural(r.bookings_voided, "booking")} voided.`);
        loadEvents();
      } catch (e) { toast(e.message, "bad"); }
    }));
  } catch (e) { box.innerHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`; }
}

async function showWaitlist(id, title) {
  const dlg = $("wl-dialog");
  let rows = [];
  try { rows = await api(`/events/${id}/waitlist`, { admin: true }); } catch (e) { toast(e.message, "bad"); return; }
  dlg.innerHTML = `
    <div class="dlg-head"><h2 id="wl-title">Waitlist: ${esc(title)}</h2>
      <button class="dlg-close" aria-label="Close" id="wl-close">&times;</button></div>
    <div class="dlg-body">${rows.length
      ? table(["Type", "Place", "Customer", "Qty"], rows.map((r) => tr([esc(r.tier_name), "#" + Number(r.queue_position),
          `${esc(r.full_name)}<br><span class="muted">${esc(r.email)}</span>`, Number(r.quantity)], [1, 3])), [1, 3])
      : `<p class="muted">Nobody is waiting for this event.</p>`}</div>`;
  $("wl-close").onclick = () => dlg.close();
  dlg.showModal();
}

/* ---------------- add event ---------------- */
function tierRow(name = "", price = "", qty = "") {
  const row = document.createElement("div");
  row.className = "tier-row";
  row.innerHTML = `
    <div class="field" style="margin:0"><label>Name</label><input type="text" required maxlength="50" value="${esc(name)}" data-f="name" placeholder="General"></div>
    <div class="field" style="margin:0"><label>Price (INR)</label><input type="number" required min="0" step="1" value="${esc(price)}" data-f="price"></div>
    <div class="field" style="margin:0"><label>Seats</label><input type="number" required min="1" value="${esc(qty)}" data-f="qty"></div>
    <button type="button" class="btn btn-small" data-remove aria-label="Remove this ticket type">Remove</button>`;
  row.querySelector("[data-remove]").onclick = () => {
    if ($("tier-rows").children.length > 1) row.remove();
  };
  return row;
}

async function prepareNewEvent() {
  try {
    const venues = await api("/venues");
    $("ev-venue").innerHTML = venues.map((v) =>
      `<option value="${v.venue_id}">${esc(v.name)}, ${esc(v.city)} (capacity ${Number(v.capacity)})</option>`).join("");
  } catch (e) { toast(e.message, "bad"); }
  if (!$("tier-rows").children.length) $("tier-rows").append(tierRow("General", "", ""));
}
$("add-tier").onclick = () => $("tier-rows").append(tierRow());

$("event-form").onsubmit = async (e) => {
  e.preventDefault();
  const err = $("event-error"); err.textContent = "";
  const tiers = [...$("tier-rows").children].map((r) => ({
    tier_name: r.querySelector('[data-f="name"]').value,
    price: Number(r.querySelector('[data-f="price"]').value),
    total_quantity: Number(r.querySelector('[data-f="qty"]').value),
  }));
  try {
    const ev = await api("/events", { method: "POST", admin: true, body: {
      venue_id: Number($("ev-venue").value), title: $("ev-title").value,
      description: $("ev-desc").value || null, event_date: $("ev-date").value, tiers } });
    toast(`Created "${ev.title}".`);
    e.target.reset(); $("tier-rows").innerHTML = "";
    showTab("events");
  } catch (ex) { err.textContent = ex.message; }
};

/* ---------------- venues ---------------- */
async function loadVenues() {
  try {
    const v = await api("/venues");
    $("venue-list").innerHTML = table(["Venue", "City", "Capacity"],
      v.map((x) => tr([esc(x.name), esc(x.city), Number(x.capacity)], [2])), [2]);
  } catch (e) { $("venue-list").innerHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`; }
}
$("venue-form").onsubmit = async (e) => {
  e.preventDefault();
  const err = $("venue-error"); err.textContent = "";
  try {
    await api("/venues", { method: "POST", admin: true, body: {
      name: $("v-name").value, city: $("v-city").value, address: $("v-addr").value || null,
      capacity: Number($("v-cap").value) } });
    toast("Venue added."); e.target.reset(); loadVenues();
  } catch (ex) { err.textContent = ex.message; }
};
