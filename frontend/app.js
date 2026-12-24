const $ = (id) => document.getElementById(id);
let user = null;
let staffList = [];

// textContent only: complaint text is never treated as HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const when = (iso) => new Date(iso).toLocaleString();

async function api(path, options = {}) {
  if (options.json) {
    options = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(options.json) };
  }
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "login" && path !== "me") showLogin();
    throw new Error(data.error || "Something went wrong");
  }
  return data;
}

const say = (text) => { $("message").textContent = text; };
const run = (task) => task().catch((e) => say(e.message));

function showLogin() {
  user = null;
  $("login").hidden = false;
  $("signup").hidden = true;
  $("app").hidden = $("who").hidden = true;
}

async function start() {
  let me;
  try { me = await api("me"); } catch { return showLogin(); }
  user = me.user;
  const student = user.role === "student";
  const admin = user.role === "admin";
  $("login").hidden = $("signup").hidden = true;
  $("app").hidden = $("who").hidden = false;
  $("name").textContent = user.department ? `${user.name} · ${user.department}` : user.name;
  $("complaint").hidden = !student;
  $("availability").hidden = user.role !== "staff";
  $("dashboard").hidden = !admin;
  $("booking").hidden = !student;
  $("appointment-section").hidden = admin;
  $("available").checked = user.available;
  $("list-title").textContent = student ? "My complaints" : admin ? "All complaints" : "My queue";
  for (const [field, values] of [["category", me.categories], ["priority", me.priorities]]) {
    $("complaint").elements[field].replaceChildren(...values.map((v) => new Option(v, v)));
  }
  $("complaint").elements.priority.value = "Medium";
  await refresh();
}

function ticketCard(t) {
  const card = el("article", "", "card");
  const top = el("div", "", "row");
  top.append(el("strong", `${t.code} · ${t.category}`), el("span", t.status, "badge " + t.status.replace(" ", "-")));
  const assigned = t.assignee ? "Assigned to " + t.assignee : "Waiting for free staff";
  const person = user.role === "student" ? assigned : user.role === "admin" ? `From ${t.student} · ${assigned}` : "From " + t.student;
  if (t.overdue) {
    card.classList.add("overdue");
    top.lastChild.before(el("span", "Overdue", "badge late"));
  }
  card.append(top, el("p", t.description), el("small", `${t.priority} priority · ${t.department} · ${person} · due ${when(t.due_at)}`));
  if (t.image) {
    const img = el("img");
    img.src = t.image;
    img.alt = "Photo attached to " + t.code;
    card.append(img);
  }
  const timeline = el("ol", "", "timeline");
  timeline.append(...t.history.map((h) => el("li", `${h.status} — ${when(h.at)}`)));
  card.append(timeline);
  if (user.role === "staff" && t.next_status) {
    const button = el("button", "Mark " + t.next_status);
    button.onclick = () => run(async () => {
      button.disabled = true;
      await api(`tickets/${t.id}/advance`, { json: { to: t.next_status } });
      say(`${t.code} is now ${t.next_status}`);
      await refresh();
    });
    card.append(button);
  }
  return card;
}

async function refreshDashboard() {
  const { totals, departments } = await api("admin/summary");
  $("totals").replaceChildren(...["Open", "Assigned", "In Progress", "Resolved", "Overdue"].map((label) => {
    const count = totals[label];
    const box = el("div", "", label === "Overdue" && count ? "card stat overdue" : "card stat");
    box.append(el("strong", String(count)), el("span", label));
    return box;
  }));
  $("departments").replaceChildren(...departments.map((d) => {
    const row = el("tr");
    row.append(...[d.department, d.open, d.resolved, d.overdue].map((v) => el("td", String(v))));
    return row;
  }));
}

// Keeps the current choice when the list is reloaded.
function fill(select, options) {
  const chosen = select.value;
  select.replaceChildren(...options.map(([label, value]) => new Option(label, value)));
  if (options.some(([, value]) => String(value) === chosen)) select.value = chosen;
}

function fillSlots() {
  const form = $("booking").elements;
  const person = staffList.find((s) => String(s.id) === form.staff.value);
  const slots = person ? person.slots.map((s) => [s.label, s.value]) : [];
  fill(form.slot, slots.length ? slots : [["No free slots", ""]]);
}

function appointmentCard(a) {
  const card = el("article", "", "card");
  const other = user.role === "student" ? "With " + a.staff : "With " + a.student;
  card.append(el("strong", a.when), el("p", `${other} · ${a.purpose}`));
  const button = el("button", "Cancel appointment", "secondary");
  button.onclick = () => run(async () => {
    button.disabled = true;
    await api(`appointments/${a.id}/cancel`, { json: {} });
    say("Appointment cancelled.");
    await refresh();
  });
  card.append(button);
  return card;
}

async function refreshAppointments() {
  if (user.role === "admin") return;
  if (user.role === "student") {
    staffList = await api("staff");
    fill($("booking").elements.staff, staffList.map((s) =>
      [`${s.name} · ${s.department} (${s.available ? "available" : "unavailable"})`, s.id]));
    fillSlots();
  }
  const list = await api("appointments");
  $("appointments").replaceChildren(...(list.length ? list.map(appointmentCard) : [el("p", "No upcoming appointments.")]));
}

async function refresh() {
  await refreshAppointments();
  if (user.role === "admin") await refreshDashboard();
  const [tickets, notes] = await Promise.all([api("tickets"), api("notifications")]);
  // Overdue first for the admin; newest first otherwise.
  if (user.role === "admin") tickets.sort((a, b) => b.overdue - a.overdue);
  $("tickets").replaceChildren(...(tickets.length ? tickets.map(ticketCard) : [el("p", "Nothing here yet.")]));
  $("notifications").replaceChildren(...notes.map((n) => el("li", `${n.message} — ${when(n.at)}`)));
}

$("login").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  run(async () => {
    await api("login", { json: Object.fromEntries(new FormData(form)) });
    form.reset();
    say("");
    await start();
  });
};

$("show-signup").onclick = () => {
  say("");
  $("login").hidden = true;
  $("signup").hidden = false;
};

$("show-login").onclick = () => {
  say("");
  showLogin();
};

$("signup").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  run(async () => {
    const { confirm, ...account } = Object.fromEntries(new FormData(form));
    if (confirm !== account.password) return say("The passwords do not match.");
    await api("signup", { json: account });
    form.reset();
    await start();
    say("Account created.");
  });
};

$("logout").onclick = () => run(async () => {
  await api("logout", { method: "POST" });
  say("");
  showLogin();
});

$("complaint").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  run(async () => {
    const { code } = await api("tickets", { method: "POST", body: new FormData(form) });
    form.elements.description.value = form.elements.image.value = "";
    say(`Submitted. Your ticket ID is ${code}.`);
    await refresh();
  });
};

$("booking").elements.staff.onchange = fillSlots;

$("booking").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  run(async () => {
    try {
      await api("appointments", { json: Object.fromEntries(new FormData(form)) });
      form.elements.purpose.value = "";
      say("Appointment booked.");
    } finally {
      await refresh();
    }
  });
};

$("available").onchange = (event) => run(async () => {
  await api("availability", { json: { available: event.target.checked } });
  say(event.target.checked ? "You are available." : "New tickets will go to your backup, if you have one.");
  await refresh();
});

// Pick up changes made by other users.
setInterval(() => { if (user) run(refresh); }, 5000);
start();
