/* My tickets: list the signed-in user's bookings, cancel, show history */
"use strict";

renderHeader("bookings");
const content = document.getElementById("content");

function bookingHTML(b) {
  const isWait = b.status === "WAITLISTED";
  const canCancel = b.status !== "CANCELLED";
  return `
  <article class="booking" data-id="${b.booking_id}">
    <div class="booking-top">
      <div>
        <h3>${esc(b.event_title)}</h3>
        <p class="booking-meta">${esc(fmtDateTime(b.event_date))} &middot; ${esc(b.venue_name)}, ${esc(b.city)}</p>
      </div>
      ${pill(b.status)}
    </div>
    <p class="num">${plural(b.quantity, "ticket")} &middot; ${esc(b.tier_name)} &middot; ${money(b.total_amount)}</p>
    ${isWait ? `<p class="queue-note">You're number ${b.queue_position} in the queue. We'll book you automatically if seats free up.</p>` : ""}
    ${b.event_status === "CANCELLED" ? `<p class="booking-meta">This event was cancelled by the organiser.</p>` : ""}
    <div class="booking-actions">
      ${canCancel ? `<button class="btn btn-small btn-danger" data-cancel>${isWait ? "Leave waitlist" : "Cancel booking"}</button>` : ""}
      <button class="btn btn-small" data-history aria-expanded="false">History</button>
      <span class="muted num" style="font-size:.85rem">Booking #${b.booking_id}</span>
    </div>
    <ul class="history" hidden></ul>
  </article>`;
}

function group(title, items) {
  if (!items.length) return "";
  return `<section class="group"><h2>${title} <span class="count">${items.length}</span></h2>${items.map(bookingHTML).join("")}</section>`;
}

async function load() {
  const user = getUser();
  if (!user) {
    content.innerHTML = `<div class="empty"><p>Sign in to see your tickets.</p>
      <button class="btn btn-primary" id="go">Sign in</button></div>`;
    document.getElementById("go").onclick = () => openAuth(() => location.reload());
    return;
  }
  try {
    const rows = await api(`/users/${user.user_id}/bookings`);
    if (!rows.length) {
      content.innerHTML = `<div class="empty"><p>You haven't booked anything yet.</p>
        <a class="btn btn-primary" href="/">Browse events</a></div>`;
      return;
    }
    content.innerHTML =
      group("Confirmed", rows.filter((r) => r.status === "CONFIRMED")) +
      group("Waitlisted", rows.filter((r) => r.status === "WAITLISTED")) +
      group("Cancelled", rows.filter((r) => r.status === "CANCELLED"));
    wire(user);
  } catch (e) {
    // The saved account may no longer exist (e.g. the database was reset).
    if (e.status === 404) { clearUser(); location.reload(); return; }
    content.innerHTML = `<div class="banner banner-bad">${esc(e.message)}</div>`;
  }
}

function wire(user) {
  content.querySelectorAll(".booking").forEach((card) => {
    const id = card.dataset.id;
    const cancel = card.querySelector("[data-cancel]");
    if (cancel) cancel.onclick = async () => {
      const ok = await confirmDialog("Cancel this booking?",
        "This can't be undone. If you hold seats, they go to the next person on the waitlist.", "Cancel booking");
      if (!ok) return;
      try {
        const r = await api(`/bookings/${id}/cancel`, { method: "POST", body: { user_id: user.user_id } });
        toast(r.waitlist_promoted ? `Cancelled. ${plural(r.waitlist_promoted, "person", "people")} moved off the waitlist.` : "Cancelled.");
        load();
      } catch (e) { toast(e.message, "bad"); }
    };
    const hbtn = card.querySelector("[data-history]");
    const list = card.querySelector(".history");
    hbtn.onclick = async () => {
      const open = list.hidden;
      if (open) {
        try {
          const rows = await api(`/bookings/${id}/history?user_id=${user.user_id}`);
          list.innerHTML = rows.map((h) =>
            `<li>${esc(fmtDateTime(h.changed_at))}: ${h.old_status ? esc(h.old_status.toLowerCase()) + " &rarr; " : "created as "}<strong>${esc(h.new_status.toLowerCase())}</strong></li>`).join("");
        } catch (e) { list.innerHTML = `<li>${esc(e.message)}</li>`; }
      }
      list.hidden = !open;
      hbtn.setAttribute("aria-expanded", open);
    };
  });
}

load();
