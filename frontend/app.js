const $ = (id) => document.getElementById(id);
let user = null;
let staffList = [];
let tickets = [];
let articles = [];
let chatHistory = [];
let session = 0; // goes up on every sign in or out, so late replies are dropped
const seen = {}; // last data drawn, so polling does not rebuild (and unfocus) unchanged lists

function changed(key, data) {
  const text = JSON.stringify(data);
  if (seen[key] === text) return false;
  seen[key] = text;
  return true;
}

// textContent only: complaint text is never treated as HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const when = (iso) => new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const empty = (text, tag = "p") => el(tag, text, "empty");

let offline = false;
let switching = null; // the reload in progress when another tab changed the user
async function api(path, options = {}) {
  if (options.json) {
    options = { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(options.json) };
  }
  // Lets the server refuse a tab whose user has been replaced in another tab.
  if (user && path !== "me") {
    options = { ...options, headers: { ...options.headers, "X-Campus-User": user.id } };
  }
  let response;
  try {
    response = await fetch("/api/" + path, options);
  } catch {
    offline = true;
    throw new Error("Cannot reach the CampusConnect server. Check that it is running, then reload this page.");
  }
  if (offline) {
    offline = false;
    say("Connected again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (data.switched) {
      await (switching ??= start().finally(() => { switching = null; }));
      throw new Error(`${user ? user.name : "Someone else"} signed in on another tab, so this page has switched to that account. Anything you were sending was not sent.`);
    }
    if (response.status === 401 && path !== "login" && path !== "me") showLogin();
    throw new Error(data.error || "Something went wrong");
  }
  return data;
}

let toastTimer;
function say(text) {
  $("message").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("message").textContent = ""; }, 7000);
}
const run = (task) => task().catch((e) => say(e.message));

// Runs a form's task, ignoring a second submit until the first has finished.
function submitting(form, task) {
  if (form.getAttribute("aria-busy") === "true") return;
  form.setAttribute("aria-busy", "true");
  run(() => task().finally(() => form.removeAttribute("aria-busy")));
}

// Removes everything belonging to the last user, for shared computers.
function clearSession() {
  session++;
  tickets = [];
  chatHistory = [];
  for (const key in seen) delete seen[key];
  for (const id of ["tickets", "appointments", "notifications", "totals", "departments", "chat-log"]) $(id).replaceChildren();
  for (const id of ["ticket-search", "ticket-status", "faq-search", "chat-input"]) $(id).value = "";
  for (const id of ["ticket-count", "chat-busy", "chat-mode"]) $(id).textContent = "";
  $("complaint").reset();
  $("booking").reset();
  $("chat-form").querySelector("button").disabled = false;
  $("chat").hidden = $("chat-open").hidden = true;
  $("chat-open").setAttribute("aria-expanded", "false");
  coverPage(false);
}

// On a phone the chat fills the screen, so keep focus out of the page behind it.
function coverPage(covered) {
  const inert = covered && matchMedia("(max-width: 500px)").matches;
  document.querySelector("header").inert = $("main").inert = inert;
}

function showAuth(id) {
  for (const form of [$("login"), $("signup")]) {
    form.hidden = form.id !== id;
    form.reset();
    formError(form, "");
    showPasswords(form, false);
  }
}

function showLogin() {
  user = null;
  clearSession();
  document.body.classList.add("signed-out");
  $("auth").hidden = false;
  showAuth("login");
  $("app").hidden = $("who").hidden = true;
}

async function start() {
  let me;
  try { me = await api("me"); } catch { return showLogin(); }
  clearSession();
  user = me.user;
  document.body.classList.remove("signed-out");
  const student = user.role === "student";
  const admin = user.role === "admin";
  $("auth").hidden = $("login").hidden = $("signup").hidden = true;
  $("app").dataset.role = user.role;
  $("app").hidden = $("who").hidden = false;
  $("name").textContent = user.name;
  $("role").textContent = user.department ? `${user.department} staff` : admin ? "Administrator" : "Student";
  $("avatar").textContent = user.name.charAt(0).toUpperCase();
  $("complaint").hidden = !student;
  $("availability").hidden = user.role !== "staff";
  $("dashboard").hidden = !admin;
  $("booking").hidden = !student;
  $("appointment-section").hidden = admin;
  $("available").checked = user.available;
  $("student-top").hidden = $("help").hidden = $("chat-open").hidden = !student;
  $("list-title").textContent = student ? "My complaints" : admin ? "All complaints" : "My queue";
  for (const [field, values] of [["category", me.categories], ["priority", me.priorities]]) {
    $("complaint").elements[field].replaceChildren(...values.map((v) => new Option(v, v)));
  }
  $("complaint").elements.priority.value = "Medium";
  if (student) await loadHelp();
  await refresh();
}

function progress(t) {
  const names = ["Open", "Assigned", "In Progress", "Resolved"];
  const current = names.indexOf(t.status);
  const list = el("ol", "", "steps");
  list.setAttribute("aria-label", "Progress");
  list.append(...names.map((name, i) => {
    const step = el("li", name === "Open" ? "Submitted" : name, i <= current ? "done" : "");
    const entry = t.history.find((h) => h.status === name);
    if (entry) step.append(el("small", when(entry.at)));
    if (i === current) step.setAttribute("aria-current", "step");
    else step.append(el("span", i < current ? " (done)" : " (not yet)", "sr-only"));
    return step;
  }));
  return list;
}

function ticketCard(t) {
  const card = el("article", "", "card ticket " + t.status.replace(" ", "-"));
  card.tabIndex = -1;
  card.dataset.id = t.id;
  const top = el("div", "", "row");
  const heading = el("h3");
  heading.append(el("span", t.code, "code"), el("strong", t.category, "title"));
  const badges = el("div", "", "badges");
  if (t.overdue) {
    card.classList.add("overdue");
    badges.append(el("span", "Overdue", "badge late"));
  }
  badges.append(el("span", t.status, "badge " + t.status.replace(" ", "-")));
  top.append(heading, badges);
  const assigned = t.assignee ? "Assigned to " + t.assignee : "Waiting for free staff";
  const person = user.role === "student" ? assigned : user.role === "admin" ? `From ${t.student} · ${assigned}` : "From " + t.student;
  const meta = el("div", "", "meta");
  meta.append(...[`${t.priority} priority`, t.department, person, "Due " + when(t.due_at)].map((v) => el("span", v)));
  card.append(top, el("p", t.description, "description"), meta);
  if (t.image) {
    const img = el("img");
    img.src = t.image;
    img.alt = "Photo attached to " + t.code;
    card.append(img);
  }
  card.append(progress(t));
  const escalation = t.history.find((h) => h.status === "Escalated to admin");
  if (escalation) card.append(el("p", "Escalated to admin on " + when(escalation.at), "escalated"));
  if (user.role === "staff" && t.next_status) {
    const button = el("button", "Mark " + t.next_status);
    button.onclick = () => run(async () => {
      button.disabled = true;
      try {
        await api(`tickets/${t.id}/advance`, { json: { to: t.next_status } });
        say(`${t.code} is now ${t.next_status}`);
        await refresh();
        $("tickets").querySelector(`[data-id="${t.id}"]`)?.focus();
      } finally {
        button.disabled = false;
      }
    });
    card.append(button);
  }
  return card;
}

function renderTickets() {
  const query = $("ticket-search").value.trim().toLowerCase();
  const status = $("ticket-status").value;
  const shown = tickets.filter((t) =>
    (!status || (status === "overdue" ? t.overdue : status === "unresolved" ? t.status !== "Resolved" : t.status === status)) &&
    [t.code, t.category, t.description, t.department, t.status, t.student, t.assignee].join(" ").toLowerCase().includes(query));
  const none = tickets.length ? "No tickets match your search."
    : user.role === "student" ? "No complaints yet. Submit one and track it here." : "No tickets here yet.";
  $("tickets").replaceChildren(...(shown.length ? shown.map(ticketCard) : [empty(none)]));
  const count = query || status ? `Showing ${shown.length} of ${tickets.length}` : "";
  if ($("ticket-count").textContent !== count) $("ticket-count").textContent = count;
}

async function refreshDashboard() {
  const current = session;
  const summary = await api("admin/summary");
  if (current !== session || !changed("summary", summary)) return;
  const { totals, departments } = summary;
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

// Keeps the current choice when the list is reloaded. False if that choice has gone.
function fill(select, options) {
  const chosen = select.value;
  select.replaceChildren(...options.map(([label, value]) => new Option(label, value)));
  const kept = options.some(([, value]) => String(value) === chosen);
  if (kept) select.value = chosen;
  return kept || !chosen;
}

function fillSlots() {
  const form = $("booking").elements;
  const person = staffList.find((s) => String(s.id) === form.staff.value);
  const slots = person ? person.slots.map((s) => [s.label, s.value]) : [];
  return fill(form.slot, [[slots.length ? "Choose a time" : "No free slots", ""], ...slots]);
}

function appointmentCard(a) {
  const card = el("article", "", "card");
  const other = user.role === "student" ? "With " + a.staff : "With " + a.student;
  card.append(el("strong", a.when), el("p", `${other} · ${a.purpose}`));
  const button = el("button", "Cancel appointment", "secondary");
  button.onclick = () => run(async () => {
    button.disabled = true;
    try {
      await api(`appointments/${a.id}/cancel`, { json: {} });
      say("Appointment cancelled.");
      await refresh();
    } finally {
      button.disabled = false;
    }
  });
  card.append(button);
  return card;
}

async function refreshAppointments() {
  if (user.role === "admin") return;
  const current = session;
  if (user.role === "student") {
    const staff = await api("staff");
    if (current !== session) return;
    if (changed("staff", staff)) {
      staffList = staff;
      fill($("booking").elements.staff, staffList.map((s) =>
        [`${s.name} · ${s.department} (${s.available ? "available" : "unavailable"})`, s.id]));
      if (!fillSlots()) say("The time you chose is no longer free. Please choose another.");
    }
  }
  const list = await api("appointments");
  if (current !== session || !changed("appointments", list)) return;
  $("appointments").replaceChildren(...(list.length ? list.map(appointmentCard) : [empty("No upcoming appointments.")]));
}

async function refresh() {
  const current = session;
  await refreshAppointments();
  if (current !== session) return;
  if (user.role === "admin") await refreshDashboard();
  const [list, notes] = await Promise.all([api("tickets"), api("notifications")]);
  if (current !== session) return;
  // Overdue first for the admin; newest first otherwise.
  if (user.role === "admin") list.sort((a, b) => b.overdue - a.overdue);
  if (changed("tickets", list)) {
    tickets = list;
    renderTickets();
  }
  if (!changed("notifications", notes)) return;
  $("notifications").replaceChildren(...(notes.length ? notes.map((n) => {
    const item = el("li", n.message);
    item.append(el("small", when(n.at)));
    return item;
  }) : [empty("You're all caught up.", "li")]));
}

/* Student help: quick actions, FAQ */

const QUICK = [
  ["Wi-Fi not working", "Wi-Fi / Network", "Wi-Fi is not working. Building and room: "],
  ["Lab computer problem", "Computer / Lab equipment", "A computer is not working. Lab and machine number: "],
  ["Fan or light broken", "Electrical / Fan / Light", "A fan or light is not working. Building and room: "],
  ["Water or plumbing", "Plumbing / Water", "There is a water problem. Exact place: "],
  ["Hostel or mess", "Hostel room / Mess", "I have a hostel problem. Block and room: "],
  ["ID card or certificate", "Certificates / Academics", "I need help with a document. Details: "],
];

// Never overwrites words the student has typed.
function startTicket(category, text) {
  const form = $("complaint").elements;
  if (category) form.category.value = category;
  const draft = form.description.value;
  if (!draft.trim() || QUICK.some((q) => q[2] === draft)) form.description.value = text;
  $("complaint").scrollIntoView({ block: "start" });
  form.description.focus({ preventScroll: true });
}

$("quick-actions").replaceChildren(...QUICK.map(([label, category, text]) => {
  const button = el("button", label, "chip");
  button.type = "button";
  button.onclick = () => startTicket(category, text);
  return button;
}));

async function loadHelp() {
  try {
    articles = await api("faq");
  } catch {
    articles = [];
  }
  renderHelp();
}

function renderHelp() {
  const words = $("faq-search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = articles.filter((a) => {
    const text = `${a.topic} ${a.question} ${a.answer}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
  $("faq").replaceChildren(...shown.map((a) => {
    const item = el("details", "", "card");
    const title = el("summary");
    title.append(el("span", a.topic, "code"), el("span", a.question, "title"));
    item.append(title, el("p", a.answer));
    if (a.category) {
      const button = el("button", "Still stuck? Raise a ticket", "secondary");
      button.type = "button";
      button.onclick = () => startTicket(a.category, a.question + ". Details: ");
      item.append(button);
    }
    return item;
  }));
  $("faq-count").textContent = !articles.length ? "Help articles are unavailable right now."
    : !shown.length ? "No article matches. Raise a ticket and staff will help."
    : words.length ? `${shown.length} found` : "";
}

$("faq-search").oninput = renderHelp;
$("ticket-search").oninput = $("ticket-status").onchange = renderTickets;

/* Chat */

function setChatMode(mode) {
  const ai = mode === "ai";
  $("chat-mode").className = ai ? "ai" : "basic";
  const text = ai ? "AI assistant is on" : "Basic mode: answers come from built-in help, not AI";
  if ($("chat-mode").textContent !== text) $("chat-mode").textContent = text;
}

function addMessage(who, text) {
  const bubble = el("div", "", "bubble " + who);
  bubble.append(el("span", who === "user" ? "You: " : "Assistant: ", "sr-only"), el("p", text));
  $("chat-log").append(bubble);
  $("chat-log").scrollTop = $("chat-log").scrollHeight;
  return bubble;
}

function closeChat() {
  coverPage(false);
  $("chat").hidden = true;
  $("chat-open").hidden = false;
  $("chat-open").setAttribute("aria-expanded", "false");
}

$("chat-open").onclick = () => run(async () => {
  $("chat").hidden = false;
  $("chat-open").hidden = true;
  $("chat-open").setAttribute("aria-expanded", "true");
  coverPage(true);
  if (!$("chat-log").childElementCount) addMessage("assistant", "Hello. Ask me about a campus problem or something you are studying.");
  $("chat-input").focus();
  const current = session;
  let mode = "basic";
  try { ({ mode } = await api("chat/status")); } catch { /* stays basic */ }
  if (current === session) setChatMode(mode);
});

$("chat-close").onclick = () => {
  closeChat();
  $("chat-open").focus();
};

$("chat").onkeydown = (event) => {
  if (event.key === "Escape") $("chat-close").click();
};

$("chat-input").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("chat-form").requestSubmit();
  }
};

$("chat-form").onsubmit = (event) => {
  event.preventDefault();
  const send = event.target.querySelector("button");
  const message = $("chat-input").value.trim();
  if (!message || send.disabled) return;
  const current = session;
  addMessage("user", message);
  $("chat-input").value = "";
  send.disabled = true;
  $("chat-busy").textContent = "Writing a reply. This can take up to a minute.";
  run(async () => {
    let result;
    try {
      result = await api("chat", { json: { message, history: chatHistory } });
    } catch (e) {
      if (current === session) addMessage("assistant", `Sorry, that did not work (${e.message}). You can raise a ticket instead.`);
      return;
    } finally {
      if (current === session) {
        send.disabled = false;
        $("chat-busy").textContent = "";
      }
    }
    if (current !== session) return;
    setChatMode(result.mode);
    const bubble = addMessage("assistant", result.reply);
    chatHistory = [...chatHistory, { role: "user", content: message }, { role: "assistant", content: result.reply }].slice(-8);
    if (result.mode === "basic") {
      const button = el("button", "Raise a ticket", "secondary");
      button.type = "button";
      button.onclick = () => {
        closeChat();
        startTicket(result.category, message);
      };
      bubble.append(button);
      $("chat-log").scrollTop = $("chat-log").scrollHeight;
    }
  });
};

/* Sign in, sign up and forms */

function formError(form, text) {
  form.querySelector(".form-error").textContent = text;
}

function showPasswords(form, show) {
  for (const name of ["password", "confirm"]) {
    if (form.elements[name]) form.elements[name].type = show ? "text" : "password";
  }
}

for (const box of document.querySelectorAll(".reveal")) {
  box.onchange = () => showPasswords(box.form, box.checked);
}

$("login").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  submitting(form, async () => {
    formError(form, "");
    try {
      await api("login", { json: Object.fromEntries(new FormData(form)) });
    } catch (e) {
      return formError(form, e.message);
    }
    form.reset();
    say("");
    await start();
    $("main").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  });
};

$("show-signup").onclick = () => {
  say("");
  showAuth("signup");
  $("signup").elements.name.focus();
};

$("show-login").onclick = () => {
  say("");
  showAuth("login");
  $("login").elements.username.focus();
};

$("signup").onsubmit = (event) => {
  event.preventDefault();
  const form = event.target;
  submitting(form, async () => {
    const { confirm, ...account } = Object.fromEntries(new FormData(form));
    const mismatch = confirm !== account.password;
    form.elements.confirm.setAttribute("aria-invalid", mismatch);
    formError(form, mismatch ? "The passwords do not match." : "");
    if (mismatch) return form.elements.confirm.focus();
    try {
      await api("signup", { json: account });
    } catch (e) {
      return formError(form, e.message);
    }
    form.reset();
    await start();
    say("Account created.");
    $("main").focus({ preventScroll: true });
    window.scrollTo(0, 0);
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
  submitting(form, async () => {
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
  submitting(form, async () => {
    try {
      await api("appointments", { json: Object.fromEntries(new FormData(form)) });
      form.elements.purpose.value = form.elements.slot.value = "";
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
