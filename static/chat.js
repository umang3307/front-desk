const log = document.getElementById("log");
const input = document.getElementById("text");
const errorBox = document.getElementById("error");
const WORDS = {
  en: { placeholder: "Ask a question or book a visit", source: "From the clinic's page: ", team: "Answered by the clinic: ", send: "Send",
        start: ["How much is teeth cleaning?", "Are you open on Sunday?", "Do you have parking?", "Book a visit"] },
  hi: { placeholder: "सवाल पूछें या विज़िट बुक करें", source: "क्लिनिक की जानकारी से: ", team: "क्लिनिक ने जवाब दिया: ", send: "भेजें",
        start: ["सफ़ाई का खर्च कितना है?", "क्या रविवार को खुला है?", "क्या पार्किंग है?", "विज़िट बुक करें"] },
};
let lang = "en", last = 0, busy = false, polling = false, token = "";

// All text goes in through textContent, so nothing a visitor types can run as code.
function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { "Content-Type": "application/json", "X-Session": token } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(data.error || "Something went wrong. Please try again."), { status: response.status });
  return data;
}

async function start(fresh) {
  try { token = (!fresh && sessionStorage.getItem("front-desk")) || ""; } catch { token = ""; }
  if (!token) {
    token = (await api("/api/session", { method: "POST" })).token;
    try { sessionStorage.setItem("front-desk", token); } catch { /* private mode: keep it in memory */ }
  }
  window.frontDeskToken = token;
  window.dispatchEvent(new Event("front-desk-ready"));
}

function chips(items) {
  const row = make("div", "chips");
  for (const item of items) {
    const button = make("button", "", item.label);
    button.type = "button";
    button.onclick = () => send(item.send, item.label);
    row.append(button);
  }
  return row;
}

function show(message) {
  log.querySelectorAll(".chips").forEach((row) => row.remove()); // old buttons no longer apply
  log.append(make("div", `msg ${message.role === "patient" ? "me" : message.kind || ""}`, message.text));
  if (message.source) {
    const box = make("details", "source"), line = make("summary", "", message.source.file.endsWith(".md") ? WORDS[lang].source : WORDS[lang].team);
    line.append(make("b", "", message.source.title));
    box.append(line, make("p", "", message.source.text));
    log.append(box);
  }
  if (message.chips?.length) log.append(chips(message.chips));
}

function greet() {
  if (last) return;
  log.replaceChildren(make("div", "msg", lang === "hi"
    ? "नमस्ते! सवाल पूछें या विज़िट बुक करें। जो मुझे नहीं पता, वह मैं साफ़ बता दूँगा।"
    : "Hello! Ask me anything about the clinic, or book a visit. If I don't know something, I'll say so."));
  log.append(chips(WORDS[lang].start.map((text, i) => ({ label: text, send: i === 3 ? "/book" : text }))));
}

async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const { messages } = await api(`/api/messages?after=${last}`);
    for (const message of messages) {
      if (message.id <= last) continue;
      last = message.id;
      show(message);
    }
    if (messages.length) log.scrollTop = log.scrollHeight;
  } finally { polling = false; }
}

async function send(text, label) {
  if (busy || !text.trim()) return;
  busy = true;
  errorBox.hidden = true;
  const typing = make("div", "msg typing");
  typing.append(make("i"), make("i"), make("i"));
  const mine = make("div", "msg me", label || text);
  log.querySelectorAll(".chips").forEach((row) => (row.style.display = "none"));
  log.append(mine, typing);
  log.scrollTop = log.scrollHeight;
  try {
    await api("/api/messages", { method: "POST", body: JSON.stringify({ text, label, lang }) });
    if (input.value === text) input.value = "";
    await new Promise((done) => setTimeout(done, 350));
    while (polling) await new Promise((done) => setTimeout(done, 30));
    mine.remove(); typing.remove();
    await refresh();
    window.dispatchEvent(new Event("front-desk-changed"));
  } catch (error) {
    mine.remove(); typing.remove();
    log.querySelectorAll(".chips").forEach((row) => (row.style.display = ""));
    if (error.status === 401) {
      last = 0;
      await start(true).then(greet, () => {});
    }
    errorBox.textContent = error.status ? error.message : "Can't reach the clinic. Check your connection and try again.";
    errorBox.hidden = false;
  }
  busy = false;
  if (matchMedia("(hover:hover)").matches) input.focus();
}

document.getElementById("ask").onsubmit = (event) => { event.preventDefault(); send(input.value.trim()); };
document.querySelectorAll("[data-lang]").forEach((button) => (button.onclick = () => {
  lang = button.dataset.lang;
  document.querySelectorAll("[data-lang]").forEach((b) => b.setAttribute("aria-pressed", b === button));
  input.placeholder = WORDS[lang].placeholder;
  document.querySelector("#ask button").textContent = WORDS[lang].send;
  log.lang = lang;
  greet();
}));
document.querySelectorAll("[data-tab]").forEach((button) => (button.onclick = () => {
  document.body.dataset.show = button.dataset.tab;
  document.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", b === button));
}));

async function poll() {
  if (!busy && !document.hidden && token) await refresh().catch(() => {});
  setTimeout(poll, 2000);
}
start().then(refresh).catch((error) => error.status === 401 ? start(true) : Promise.reject(error))
  .then(greet, (error) => { errorBox.textContent = error.message; errorBox.hidden = false; }).then(poll);
