const live = document.body.dataset.live === "1";
const $ = (id) => document.getElementById(id);
let password = "", shown = "";

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, method = "GET", body) {
  const headers = { "Content-Type": "application/json" };
  if (live) headers["X-Owner-Password"] = password; else headers["X-Session"] = window.frontDeskToken || "";
  const response = await fetch(path, { method, headers, body: body && JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "That didn't save. Please try again.");
  return data;
}

function gapItem(gap) {
  const item = make("li", gap.answer ? "done" : "");
  item.dataset.id = gap.id;
  item.append(make("p", "q", gap.question));
  if (gap.answer) {
    item.append(make("p", "who", `You answered: ${gap.answer}`));
    return item;
  }
  item.append(make("p", "who", gap.phone ? `Waiting for a reply on ${gap.phone}` : "No number left. Your answer will show in their chat."));
  const form = make("form"), field = make("input"), problem = make("p", "error");
  field.setAttribute("aria-label", `Answer to: ${gap.question}`);
  field.placeholder = "Type the answer";
  field.maxLength = 600;
  problem.hidden = true;
  form.append(field, make("button", "", "Reply"));
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (!field.value.trim()) return field.focus();
    try { await api(`/api/gaps/${gap.id}/answer`, "POST", { answer: field.value }); field.value = ""; await refresh(true); }
    catch (error) { problem.textContent = error.message; problem.hidden = false; }
  };
  item.append(form, problem);
  return item;
}

function visitItem(visit) {
  const item = make("li"), when = make("div", "when", visit.day.replace(/^(\w{3})\w*/, "$1")), who = make("div");
  when.append(make("span", "", visit.time));
  who.append(make("strong", "", visit.name), make("small", "", `${visit.service}, ${visit.phone}`));
  const cancel = make("button", "", "Cancel");
  cancel.type = "button";
  cancel.setAttribute("aria-label", `Cancel ${visit.name}'s visit`);
  cancel.onclick = async () => {
    if (cancel.textContent === "Cancel") { cancel.textContent = "Really cancel?"; setTimeout(() => (cancel.textContent = "Cancel"), 4000); return; }
    await api(`/api/visits/${visit.id}`, "DELETE").catch(() => {});
    refresh(true);
  };
  item.append(when, who, cancel);
  return item;
}

async function refresh(force) {
  const data = await api("/api/desk");
  const key = JSON.stringify(data);
  if (key === shown && !force) return;
  shown = key;
  const plural = (n, one, many) => [make("b", "", n), ` ${n === 1 ? one : many}`];
  const waiting = data.gaps.filter((g) => !g.answer).length;
  if (data.answered || data.gaps.length || data.visits.length) {
    $("tally").replaceChildren(...plural(data.answered, "question answered", "questions answered"), ", ",
      ...plural(data.visits.length, "visit booked", "visits booked"), ", ", ...plural(waiting, "waiting for you", "waiting for you"), ".");
  }
  // Keep a half-typed answer when the list redraws.
  const drafts = {}, active = document.activeElement?.closest?.("#gaps li")?.dataset.id;
  document.querySelectorAll("#gaps li").forEach((li) => { const f = li.querySelector("input"); if (f?.value) drafts[li.dataset.id] = f.value; });
  $("gaps").replaceChildren(...data.gaps.map(gapItem));
  for (const [id, text] of Object.entries(drafts)) { const f = document.querySelector(`#gaps li[data-id="${id}"] input`); if (f) f.value = text; }
  if (active) document.querySelector(`#gaps li[data-id="${active}"] input`)?.focus();
  $("visits").replaceChildren(...data.visits.map(visitItem));
  $("no-gaps").hidden = data.gaps.length > 0;
  $("no-visits").hidden = data.visits.length > 0;
  const dot = document.querySelector(".dot");
  if (dot) dot.hidden = !waiting;
}

async function poll() {
  if (!document.hidden && (live || window.frontDeskToken)) await refresh().catch(() => {});
  setTimeout(poll, 2500);
}

if (live) {
  $("login").hidden = false;
  $("desk").hidden = true;
  $("login").onsubmit = async (event) => {
    event.preventDefault();
    const problem = $("login").querySelector(".error");
    password = $("password").value;
    try { await refresh(true); $("login").hidden = true; $("desk").hidden = false; poll(); }
    catch (error) { problem.textContent = error.message; problem.hidden = false; }
  };
} else {
  window.addEventListener("front-desk-ready", () => refresh(true).catch(() => {}));
  window.addEventListener("front-desk-changed", () => refresh().catch(() => {}));
  poll();
}
