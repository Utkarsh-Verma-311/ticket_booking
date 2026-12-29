/* Headout - shared helpers (loaded on every page) */
"use strict";

/* ---------- formatting ---------- */
// Everything that comes from a user (names, titles...) goes through esc()
// before it is put into the page, so nobody can inject HTML/JS.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const rupee = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const money = (n) => rupee.format(Number(n || 0));
const parseDate = (s) => new Date(String(s).replace(" ", "T"));
const fmtDay = (s) => parseDate(s).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const fmtTime = (s) => parseDate(s).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const fmtDateTime = (s) => `${fmtDay(s)}, ${fmtTime(s)}`;
const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;

/* ---------- API ---------- */
async function api(path, { method = "GET", body, admin = false } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (admin) headers["X-Admin-Key"] = getAdminKey();
  let res;
  try {
    res = await fetch("/api" + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch (e) {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) {        // FastAPI validation errors
      msg = msg.map((d) => `${(d.loc || []).slice(1).join(" ")}: ${d.msg}`.replace(/^: /, "")).join("; ");
    }
    const err = new Error(msg || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

/* ---------- session (browser storage may be blocked, so always try/catch) ---------- */
function getUser() {
  try { return JSON.parse(localStorage.getItem("headout_user") || "null"); } catch (e) { return null; }
}
function setUser(u) { try { localStorage.setItem("headout_user", JSON.stringify(u)); } catch (e) { /* ignore */ } }
function clearUser() { try { localStorage.removeItem("headout_user"); } catch (e) { /* ignore */ } }
function getAdminKey() { try { return sessionStorage.getItem("headout_admin") || ""; } catch (e) { return ""; } }
function setAdminKey(k) { try { sessionStorage.setItem("headout_admin", k); } catch (e) { /* ignore */ } }

/* ---------- toasts ---------- */
function toast(message, kind = "") {
  let box = document.getElementById("toasts");
  if (!box) { box = document.createElement("div"); box.id = "toasts"; box.setAttribute("aria-live", "polite"); document.body.append(box); }
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.textContent = message;
  box.append(el);
  setTimeout(() => el.remove(), 4500);
}

/* ---------- small UI parts ---------- */
function pill(status) { return `<span class="pill pill-${esc(status)}">${esc(status.charAt(0) + status.slice(1).toLowerCase())}</span>`; }

// 20-segment seat meter: filled segments = sold share
function meter(sold, total) {
  const pct = total ? sold / total : 0;
  const on = Math.round(pct * 20);
  const cls = pct >= 1 ? "full" : pct >= 0.8 ? "low" : "";
  let cells = "";
  for (let i = 0; i < 20; i++) cells += `<i class="${i < on ? "on" : ""}"></i>`;
  return `<div class="meter ${cls}" role="img" aria-label="${Math.round(pct * 100)} percent sold">${cells}</div>`;
}

/* ---------- header ---------- */
function renderHeader(active) {
  const user = getUser();
  const el = document.querySelector(".site-header");
  if (!el) return;
  const link = (href, label, key) =>
    `<a href="${href}" ${active === key ? 'aria-current="page"' : ""}>${label}</a>`;
  el.innerHTML = `
    <div class="wrap">
      <a class="brand" href="/" aria-label="Headout home"><svg class="brand-logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path fill="#F0A202" d="M4 7H28a1 1 0 0 1 1 1V12.2a3.8 3.8 0 0 0 0 7.6V24a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V19.8a3.8 3.8 0 0 0 0-7.6V8a1 1 0 0 1 1-1z"/><path fill="none" stroke="#151B33" stroke-width="2.4" stroke-linecap="round" d="M13 11.5v9M13 16h6M19 11.5v9"/></svg><span>Headout</span></a>
      <nav class="nav" aria-label="Main">
        ${link("/", "Events", "events")}
        ${link("/bookings.html", "My tickets", "bookings")}
        ${link("/admin.html", "Admin", "admin")}
      </nav>
      <div class="who">
        ${user
          ? `<span>Signed in as <strong>${esc(user.full_name)}</strong></span><button class="btn btn-small" id="signout">Sign out</button>`
          : `<button class="btn btn-primary btn-small" id="signin">Sign in</button>`}
      </div>
    </div>`;
  const out = document.getElementById("signout");
  if (out) out.onclick = () => { clearUser(); location.reload(); };
  const inn = document.getElementById("signin");
  if (inn) inn.onclick = () => openAuth(() => location.reload());
}

/* ---------- sign-in / register dialog ---------- */
function openAuth(onDone) {
  let dlg = document.getElementById("auth-dialog");
  if (dlg) dlg.remove();
  dlg = document.createElement("dialog");
  dlg.id = "auth-dialog";
  dlg.setAttribute("aria-labelledby", "auth-title");
  dlg.innerHTML = `
    <div class="dlg-head"><h2 id="auth-title">Sign in to book</h2>
      <button class="dlg-close" aria-label="Close" data-close>&times;</button></div>
    <div class="dlg-body">
      <div class="tabs" role="tablist">
        <button role="tab" id="tab-in" aria-selected="true">I have an account</button>
        <button role="tab" id="tab-up" aria-selected="false">Create account</button>
      </div>
      <form id="form-in">
        <div class="field"><label for="in-email">Email</label>
          <input id="in-email" type="email" required autocomplete="email" placeholder="you@example.com"></div>
        <p class="form-error" role="alert"></p>
        <div class="dlg-actions"><button class="btn btn-primary" type="submit">Sign in</button></div>
      </form>
      <form id="form-up" hidden>
        <div class="field"><label for="up-name">Full name</label>
          <input id="up-name" type="text" required minlength="2" maxlength="100" autocomplete="name"></div>
        <div class="field"><label for="up-email">Email</label>
          <input id="up-email" type="email" required autocomplete="email"></div>
        <div class="field"><label for="up-phone">Phone <span class="muted">(optional)</span></label>
          <input id="up-phone" type="tel" autocomplete="tel" placeholder="9876543210">
          <span class="hint">7 to 15 digits, with an optional leading +.</span></div>
        <p class="form-error" role="alert"></p>
        <div class="dlg-actions"><button class="btn btn-primary" type="submit">Create account</button></div>
      </form>
      <p class="muted" style="margin-top:14px;font-size:.88rem">This is a course project, so there are no passwords. Your email identifies you.</p>
    </div>`;
  document.body.append(dlg);

  const tabIn = dlg.querySelector("#tab-in"), tabUp = dlg.querySelector("#tab-up");
  const formIn = dlg.querySelector("#form-in"), formUp = dlg.querySelector("#form-up");
  const show = (signIn) => {
    tabIn.setAttribute("aria-selected", signIn); tabUp.setAttribute("aria-selected", !signIn);
    formIn.hidden = !signIn; formUp.hidden = signIn;
  };
  tabIn.onclick = () => show(true);
  tabUp.onclick = () => show(false);
  dlg.querySelector("[data-close]").onclick = () => dlg.close();

  const finish = (user) => { setUser(user); dlg.close(); toast(`Welcome, ${user.full_name}.`); onDone && onDone(user); };

  formIn.onsubmit = async (e) => {
    e.preventDefault();
    const err = formIn.querySelector(".form-error"); err.textContent = "";
    try {
      finish(await api("/users/lookup?email=" + encodeURIComponent(dlg.querySelector("#in-email").value)));
    } catch (ex) {
      err.textContent = ex.message;
      if (ex.status === 404) { dlg.querySelector("#up-email").value = dlg.querySelector("#in-email").value; }
    }
  };
  formUp.onsubmit = async (e) => {
    e.preventDefault();
    const err = formUp.querySelector(".form-error"); err.textContent = "";
    try {
      finish(await api("/users", { method: "POST", body: {
        full_name: dlg.querySelector("#up-name").value,
        email: dlg.querySelector("#up-email").value,
        phone: dlg.querySelector("#up-phone").value || null } }));
    } catch (ex) { err.textContent = ex.message; }
  };
  dlg.addEventListener("close", () => dlg.remove());
  dlg.showModal();
  dlg.querySelector("#in-email").focus();
}

/* ---------- confirm dialog (promise based) ---------- */
function confirmDialog(title, message, confirmLabel = "Confirm", danger = true) {
  return new Promise((resolve) => {
    const dlg = document.createElement("dialog");
    dlg.setAttribute("aria-labelledby", "cd-title");
    dlg.innerHTML = `
      <div class="dlg-head"><h2 id="cd-title">${esc(title)}</h2></div>
      <div class="dlg-body"><p>${esc(message)}</p>
        <div class="dlg-actions">
          <button class="btn" data-no>Keep it</button>
          <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-yes>${esc(confirmLabel)}</button>
        </div></div>`;
    document.body.append(dlg);
    let answer = false;
    dlg.querySelector("[data-yes]").onclick = () => { answer = true; dlg.close(); };
    dlg.querySelector("[data-no]").onclick = () => dlg.close();
    dlg.addEventListener("close", () => { dlg.remove(); resolve(answer); });
    dlg.showModal();
    dlg.querySelector("[data-no]").focus();
  });
}

/* close any <dialog> when the backdrop is clicked */
document.addEventListener("click", (e) => {
  if (e.target instanceof HTMLDialogElement) e.target.close();
});
