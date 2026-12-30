import { api, begin, make, ready } from "./session.js";
const log = document.getElementById("log");
const input = document.getElementById("text");
const errorBox = document.getElementById("error");
const WORDS = {
  en: {
    placeholder: "Type a question",
    source: "From our page: ",
    team: "From our staff: ",
    send: "Send",
    greeting:
      "Hello, this is the clinic's chat. Ask me anything about your visit, or tell me when you'd like to come, for example “cleaning tomorrow at 5”.",
    start: ["How much is cleaning?", "Kal shaam ko time milega?", "Book a visit"],
  },
  hi: {
    placeholder: "सवाल लिखें",
    source: "हमारी जानकारी से: ",
    team: "हमारे स्टाफ़ से: ",
    send: "भेजें",
    greeting: "नमस्ते, यह क्लिनिक की चैट है। कुछ भी पूछिए, या बताइए कि कब आना है, जैसे “कल 5 बजे सफ़ाई”।",
    start: ["सफ़ाई का खर्च कितना है?", "क्या रविवार को खुला है?", "विज़िट बुक करें"],
  },
};
let lang = "en",
  last = 0,
  busy = false,
  polling = false;

function chips(items) {
  return make(
    "div",
    "chips",
    ...items.map((item) => {
      const button = make("button", "", item.label);
      button.type = "button";
      button.onclick = () => send(item.send, item.label);
      return button;
    }),
  );
}

function show(message, animate) {
  log.querySelectorAll(".chips").forEach((row) => row.remove()); // old buttons no longer apply
  const mine = message.role === "patient";
  log.append(make("div", `msg ${mine ? "me" : message.kind || ""}${animate && !mine ? " new" : ""}`, message.text));
  if (message.source) {
    const ours = message.source.file.endsWith(".md");
    log.append(
      make(
        "details",
        "source",
        make("summary", "", (ours ? WORDS[lang].source : WORDS[lang].team) + message.source.title),
        make("p", "", message.source.text),
      ),
    );
  }
  if (message.chips?.length) log.append(chips(message.chips));
}

function greet() {
  if (last) return;
  log.replaceChildren(
    make("div", "msg", WORDS[lang].greeting),
    chips(WORDS[lang].start.map((label, i) => ({ label, send: i === 2 ? "/book" : label }))),
  );
}

async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const first = !last,
      { messages } = await api(`/api/messages?after=${last}`);
    if (first && messages.length) log.replaceChildren();
    for (const message of messages) {
      if (message.id <= last) continue;
      last = message.id;
      show(message, !first);
    }
    if (messages.length) log.scrollTop = log.scrollHeight;
  } finally {
    polling = false;
  }
}

async function send(text, label, again) {
  if (busy || !text.trim()) return;
  busy = true;
  errorBox.hidden = true;
  const typing = make("div", "msg typing", make("i"), make("i"), make("i")),
    mine = make("div", "msg me new", label || text);
  const rows = log.querySelectorAll(".chips");
  rows.forEach((row) => (row.hidden = true));
  log.append(mine, typing);
  log.scrollTop = log.scrollHeight;
  const tidy = () => {
    mine.remove();
    typing.remove();
  };
  if (input.value.trim() === text) input.value = "";
  try {
    await api("/api/messages", "POST", { text, label, lang });
    while (polling) await new Promise((done) => setTimeout(done, 30));
    tidy();
    await refresh();
  } catch (error) {
    tidy();
    rows.forEach((row) => (row.hidden = false));
    if (error.status === 401 && !again) {
      // the demo was reset: start afresh and send it again
      try {
        last = 0;
        await begin(true);
        greet();
        busy = false;
        return send(text.startsWith("/") ? "/book" : text, label, true);
      } catch {
        /* shown below */
      }
    }
    if (!label) input.value = text;
    errorBox.textContent = error.status
      ? error.message
      : "Can't reach the clinic. Check your connection and try again.";
    errorBox.hidden = false;
  }
  busy = false;
  if (matchMedia("(hover:hover)").matches) input.focus();
}

document.getElementById("ask").onsubmit = (event) => {
  event.preventDefault();
  send(input.value.trim());
};
document.querySelectorAll("[data-lang]").forEach(
  (button) =>
    (button.onclick = () => {
      lang = button.dataset.lang;
      document.querySelectorAll("[data-lang]").forEach((b) => b.setAttribute("aria-pressed", b === button));
      input.placeholder = WORDS[lang].placeholder;
      document.querySelector("#ask button").textContent = WORDS[lang].send;
      log.lang = lang;
      greet();
    }),
);
if (parent !== window) {
  const close = document.getElementById("close");
  close.hidden = false;
  close.onclick = () => parent.postMessage("front-desk:close", "*"); // carries no data
}

async function poll() {
  if (!busy && !document.hidden && ready()) await refresh().catch(() => {});
  setTimeout(poll, 2500);
}
(async () => {
  try {
    await begin();
    await refresh().catch(async (error) => {
      if (error.status !== 401) throw error;
      await begin(true);
    });
    greet();
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
  poll();
})();
