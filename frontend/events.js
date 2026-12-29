/* Events page: browse, filter, open an event, book or join the waitlist */
"use strict";

const listEl = document.getElementById("events");
const dlg = document.getElementById("event-dialog");
const qEl = document.getElementById("q");
const cityEl = document.getElementById("city");

renderHeader("events");

/* ---------------- list ---------------- */
function ticketHTML(ev) {
  const d = parseDate(ev.event_date);
  const left = Number(ev.available_tickets), total = Number(ev.total_tickets), sold = Number(ev.sold_tickets);
  const waiting = Number(ev.waiting_bookings);
  let statusClass = "", statusText = `${left} left`;
  if (left === 0) { statusClass = "out"; statusText = "Sold out"; }
  else if (left / total <= 0.15) { statusClass = "low"; statusText = `Only ${left} left`; }
  return `
  <article class="ticket">
    <div class="ticket-main">
      <div class="date-block" aria-hidden="true">
        <span class="d num">${d.getDate()}</span>
        <span class="m">${d.toLocaleDateString("en-IN", { month: "short" })}</span>
      </div>
      <div class="ticket-body">
        <h2 class="ticket-title"><button class="ticket-open" data-id="${ev.event_id}">${esc(ev.title)}</button></h2>
        <p class="ticket-meta">${esc(fmtDay(ev.event_date))}, ${esc(fmtTime(ev.event_date))} &middot; ${esc(ev.venue_name)}, ${esc(ev.city)}</p>
        ${ev.description ? `<p class="ticket-desc">${esc(ev.description)}</p>` : ""}
      </div>
    </div>
    <div class="ticket-stub">
      <div class="price num">${ev.min_price != null ? `<small>from</small> ${money(ev.min_price)}` : ""}</div>
      ${meter(sold, total)}
      <div class="stub-status ${statusClass}">${statusText}</div>
      ${waiting > 0 ? `<div class="stub-queue">${plural(waiting, "booking")} on the waitlist</div>` : ""}
    </div>
  </article>`;
}

async function loadEvents() {
  try {
    const params = new URLSearchParams();
    if (qEl.value.trim()) params.set("q", qEl.value.trim());
    if (cityEl.value) params.set("city", cityEl.value);
    const events = await api("/events?" + params);
    if (!events.length) {
      listEl.innerHTML = `<div class="empty"><p>No events match your search.</p>
        <button class="btn" id="clear">Clear filters</button></div>`;
      document.getElementById("clear").onclick = () => { qEl.value = ""; cityEl.value = ""; loadEvents(); };
      return;
    }
    listEl.innerHTML = events.map(ticketHTML).join("");
    listEl.querySelectorAll(".ticket-open").forEach((b) => (b.onclick = () => openEvent(b.dataset.id)));
  } catch (e) {
    listEl.innerHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`;
  }
}

async function loadCities() {
  try {
    const cities = await api("/cities");
    cityEl.insertAdjacentHTML("beforeend", cities.map((c) => `<option>${esc(c)}</option>`).join(""));
  } catch (e) { /* the list itself shows connection errors */ }
}

let timer;
qEl.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(loadEvents, 250); });
cityEl.addEventListener("change", loadEvents);

/* ---------------- event dialog ---------------- */
let current = null;       // the event currently open
let resultHTML = "";      // banner shown after the last booking attempt

async function openEvent(id) {
  resultHTML = "";
  try {
    current = await api("/events/" + id);
  } catch (e) { toast(e.message, "bad"); return; }
  renderDialog();
  if (!dlg.open) dlg.showModal();
}

function renderDialog() {
  const ev = current;
  dlg.innerHTML = `
    <div class="dlg-head">
      <div>
        <h2 id="ev-title">${esc(ev.title)}</h2>
        <p class="muted" style="margin-top:6px">${esc(fmtDateTime(ev.event_date))}<br>${esc(ev.venue_name)}, ${esc(ev.city)}</p>
      </div>
      <button class="dlg-close" aria-label="Close" id="ev-close">&times;</button>
    </div>
    <div class="dlg-body">
      ${ev.description ? `<p>${esc(ev.description)}</p>` : ""}
      <div id="tiers">${ev.tiers.map(tierHTML).join("")}</div>
      <div id="result" aria-live="polite">${resultHTML}</div>
      <p class="muted" style="margin-top:14px;font-size:.88rem">You can book up to 6 tickets at a time. You can cancel from <a href="/bookings.html">My tickets</a>.</p>
    </div>`;
  dlg.querySelector("#ev-close").onclick = () => dlg.close();
  ev.tiers.forEach((t) => wireTier(t));
}

function tierHTML(t) {
  return `
  <div class="tier" id="tier-${t.tier_id}">
    <div class="tier-top">
      <span class="tier-name">${esc(t.tier_name)}</span>
      <span class="price num">${money(t.price)} <small>each</small></span>
    </div>
    <div class="tier-note num">${Number(t.available_quantity)} of ${Number(t.total_quantity)} left${
      Number(t.waiting_bookings) ? ` &middot; ${plural(Number(t.waiting_bookings), "booking")} waiting` : ""}</div>
    <div class="tier-controls">
      <label class="visually-hidden" for="qty-${t.tier_id}">Quantity for ${esc(t.tier_name)}</label>
      <select id="qty-${t.tier_id}">${[1, 2, 3, 4, 5, 6].map((n) => `<option>${n}</option>`).join("")}</select>
      <button class="btn btn-primary" data-act></button>
      <strong class="num" data-total></strong>
    </div>
    <p class="tier-note" data-hint></p>
  </div>`;
}

function wireTier(t) {
  const box = dlg.querySelector("#tier-" + t.tier_id);
  const sel = box.querySelector("select");
  const btn = box.querySelector("[data-act]");
  const hint = box.querySelector("[data-hint]");
  const total = box.querySelector("[data-total]");
  const avail = Number(t.available_quantity), waiting = Number(t.waiting_bookings);

  function refresh() {
    const qty = Number(sel.value);
    // Same rule as the database: queue if anyone is waiting OR not enough seats.
    const queue = waiting > 0 || avail < qty;
    btn.textContent = queue ? "Join waitlist" : "Book now";
    btn.className = "btn " + (queue ? "btn-wait" : "btn-primary");
    total.textContent = money(Number(t.price) * qty);
    if (waiting > 0) {
      hint.textContent = avail > 0
        ? `${plural(waiting, "booking")} ahead of you. The waitlist is served in order, so new requests join the back of the queue.`
        : "Sold out. You'll be booked automatically if seats free up.";
    } else if (avail === 0) {
      hint.textContent = "Sold out. You'll be booked automatically if seats free up.";
    } else if (avail < qty) {
      hint.textContent = `Only ${avail} left, so ${qty} won't fit. Choose ${avail} or fewer, or join the waitlist.`;
    } else {
      hint.textContent = "";
    }
  }
  sel.onchange = refresh;
  refresh();

  btn.onclick = () => {
    const user = getUser();
    if (!user) { openAuth(() => { renderHeader("events"); btn.click(); }); return; }
    book(user, t, Number(sel.value), btn);
  };
}

async function book(user, tier, quantity, btn) {
  btn.disabled = true;
  try {
    const b = await api("/bookings", { method: "POST", body: { user_id: user.user_id, tier_id: tier.tier_id, quantity } });
    resultHTML = b.status === "CONFIRMED"
      ? `<div class="banner banner-ok">Booked: ${plural(b.quantity, "ticket")} for ${esc(tier.tier_name)}, ${money(b.total_amount)}. See it in <a href="/bookings.html">My tickets</a>.</div>`
      : `<div class="banner banner-wait">You're number ${b.queue_position} on the waitlist for ${esc(tier.tier_name)}. We'll book ${plural(b.quantity, "ticket")} for you automatically if seats free up.</div>`;
    toast(b.status === "CONFIRMED" ? "Booking confirmed." : `Added to the waitlist (#${b.queue_position}).`);
  } catch (e) {
    resultHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`;
  }
  try { current = await api("/events/" + current.event_id); } catch (e) { /* keep the old view */ }
  renderDialog();
}

dlg.addEventListener("close", loadEvents);

loadCities();
loadEvents();
