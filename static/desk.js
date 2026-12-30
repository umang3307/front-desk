import { api as call, begin, make } from "./session.js";
const live = document.body.dataset.live === "1";
const $ = (id) => document.getElementById(id);
const hour = (h) => `${h > 12 ? h - 12 : h} ${h < 12 ? "am" : "pm"}`;
let span = matchMedia("(max-width: 760px)").matches ? 1 : 7,
  from = 0,
  password = "",
  rev = "",
  data = null,
  picked = null,
  chat = null,
  lang = "en",
  known = null;

const api = (path, method, body) =>
  call(path, method, body, live ? { "X-Owner-Password": encodeURIComponent(password) } : undefined);
const fail = (error) => {
  $("error").textContent = error.message;
};

function button(label, className, action) {
  const node = make("button", className, label);
  node.type = "button";
  node.onclick = action;
  return node;
}

function drawDiary() {
  from = Math.max(0, Math.min(from, data.days.length - 1));
  const days = data.days.slice(from, from + span),
    open = data.days.filter((d) => d.open[1]),
    staff = data.dentists;
  const first = Math.min(...open.map((d) => d.open[0])),
    last = Math.max(...open.map((d) => d.open[1]));
  const at = Object.fromEntries(data.visits.map((v) => [`${v.day} ${v.hour} ${v.dentist}`, v])),
    rows = [];
  const short = (name) => name.replace(/^Dr\. (\w+).*/, "$1");
  for (let h = first; h < last; h++) {
    const row = make("tr", "", make("th", "", hour(h)));
    row.firstChild.scope = "row";
    for (const d of days)
      for (const who of staff) {
        const visit = at[`${d.day} ${h} ${who.id}`],
          here = h >= d.open[0] && h < d.open[1] && d.in.includes(who.id),
          past = d === data.days[0] && h < data.now; // somebody who just walked in goes under this hour
        const cell = make("td", `${here ? "" : "shut"}${who === staff[0] ? " first" : ""}`);
        if (visit) {
          const fresh = known && !known.has(visit.id) ? " fresh" : "";
          const block = button(
            make("b", "", visit.blocked || span === 1 ? visit.name : visit.name.split(" ")[0]),
            `${visit.blocked ? "blocked" : visit.source}${fresh}`,
            () => {
              picked = visit.id;
              drawVisit();
            },
          );
          block.append(
            visit.blocked
              ? ""
              : span === 1
                ? `${visit.service}${visit.phone && visit.source !== "sample" ? `, ${visit.phone}` : ""}${visit.confirmed ? ". Confirmed" : visit.reminded ? ". Reminded" : ""}`
                : `${visit.service.replace("Teeth c", "C")}${visit.confirmed ? " ✓" : ""}`,
          );
          block.dataset.id = visit.id;
          block.setAttribute("aria-label", `${visit.name}, ${visit.service || "blocked"}, ${visit.label}, ${who.name}`);
          cell.append(block);
        } else if (here && !past) {
          const free = button("+", "free", () => edit(null, { day: d.day, hour: h, dentist: who.id }));
          free.setAttribute("aria-label", `Add a visit, ${d.label} at ${hour(h)}, ${who.name}`);
          free.tabIndex = -1;
          cell.append(free);
        }
        row.append(cell);
      }
    rows.push(row);
  }
  const names = days.map((d, i) => {
    const th = make(
      "th",
      d === data.days[0] ? "today" : "",
      d === data.days[0]
        ? `Today, ${d.label.split(", ")[1]}`
        : d.label.replace(/^(\w{3})\w*/, span === 1 ? "$&" : "$1"),
    );
    th.scope = "colgroup";
    th.colSpan = staff.length;
    return th;
  });
  const columns = days.flatMap(() =>
    staff.map((who, i) => {
      const th = make("th", i ? "" : "first", span === 1 ? who.name : short(who.name));
      th.scope = "col";
      return th;
    }),
  );
  $("diary").className = span === 1 ? "day" : "";
  $("diary").replaceChildren(
    make("thead", "", make("tr", "", make("th", ""), ...names), make("tr", "who", make("th", ""), ...columns)),
    make("tbody", "", ...rows),
  );
  $("shown").textContent =
    span === 1 ? days[0].label : `${days[0].label.split(", ")[1]} to ${days.at(-1).label.split(", ")[1]}`;
  $("back").disabled = from === 0;
  $("now").hidden = from === 0;
  $("on").disabled = from + span >= data.days.length;
  document
    .querySelectorAll("[data-view]")
    .forEach((b) => b.setAttribute("aria-pressed", Number(b.dataset.view) === span));
  const arrived = known && data.visits.find((v) => !known.has(v.id) && v.source === "chat");
  known = known && arrived ? known : new Set(data.visits.map((v) => v.id));
  if (arrived) {
    picked = arrived.id;
    const day = data.days.findIndex((d) => d.day === arrived.day);
    known = new Set(data.visits.map((v) => v.id));
    if (day >= 0 && (day < from || day >= from + span)) {
      from = span === 1 ? day : day < 7 ? 0 : 7;
      drawDiary();
      $("diary").querySelector(`[data-id="${arrived.id}"]`)?.scrollIntoView({ block: "center" });
      return;
    } // turn to where it landed
  }
  if (arrived) $("diary").querySelector(`[data-id="${arrived.id}"]`)?.scrollIntoView({ block: "center" });
  drawVisit();
}

const short = (text, most) => (text.length > most ? `${text.slice(0, most).replace(/\s+\S*$/, "")}…` : text);

// A website visitor only sees a change if their chat is still open, so reception is told to ring.
const phone = (done, visit, r) =>
  r.web
    ? `${done}. ${visit.name} booked on the website and sees this only if the chat is still open. Please also call ${visit.phone}.`
    : `${done}, but the message didn't reach them. Please call ${visit.phone}.`;

function drawVisit() {
  const visit = data.visits.find((v) => v.id === picked),
    box = $("visit");
  if (!visit)
    return box.replaceChildren(
      make("span", "empty", "Click a free time to add a visit or block it. Click a visit to move, remind or cancel."),
    );
  const send = (path, method, after) =>
    api(path, method)
      .then((r) => {
        after(r);
        return refresh(true);
      })
      .catch(fail);
  const drop = button(visit.blocked ? "Open this time again" : "Cancel visit", "plain danger", () => {
    if (!visit.blocked && drop.textContent !== "Really cancel?") {
      drop.textContent = "Really cancel?";
      return;
    }
    send(`/api/visits/${visit.id}`, "DELETE", (r) => {
      picked = null;
      $("error").textContent = visit.source === "chat" && (!r.told || r.web) ? phone("Cancelled", visit, r) : "";
    });
  });
  if (visit.blocked)
    return box.replaceChildren(
      make("b", "", visit.name),
      make("span", "", visit.label),
      drop,
      button("Open the whole day", "plain", () =>
        send(`/api/visits/${visit.id}?all=1`, "DELETE", () => {
          picked = null;
        }),
      ),
    );
  const who = data.dentists.find((d) => d.id === visit.dentist),
    from_chat = visit.source === "chat";
  box.replaceChildren(
    ...[
      make("b", "", visit.name),
      make(
        "span",
        "",
        `${visit.service}${visit.reason ? ` (${visit.reason.toLowerCase()})` : ""}${who ? ` with ${who.name}` : ""}`,
      ),
      make("span", "", visit.label),
      make("span", "", visit.phone),
      make(
        "span",
        "empty",
        visit.confirmed
          ? "Said they're coming"
          : visit.reminded
            ? "Reminder sent"
            : { chat: "Booked by the chat", desk: "Added by reception", sample: "Sample visit" }[visit.source],
      ),
      button("Move", "plain", () => edit(visit)),
      from_chat &&
        !visit.reminded &&
        button("Send reminder", "plain", () => send(`/api/visits/${visit.id}/remind`, "POST", () => {})),
      drop,
    ].filter(Boolean),
  );
}

// One small form for adding a visit, blocking a time and moving a visit.
function edit(visit, spot = {}) {
  const form = $("editor").querySelector("form"),
    f = form.elements,
    options = (field, list) => {
      const was = field.value;
      field.replaceChildren(
        ...list.map(([value, label]) => {
          const o = make("option", "", label);
          o.value = value;
          return o;
        }),
      );
      if (list.some(([v]) => String(v) === was)) field.value = was;
    };
  const place = { ...(visit || {}), ...spot },
    problem = form.querySelector(".error");
  const free = (d, who) => {
    const taken = new Set(
      data.visits.filter((v) => v.day === d.day && v.dentist === who && v.id !== visit?.id).map((v) => v.hour),
    );
    return Array.from({ length: d.open[1] - d.open[0] }, (_, i) => d.open[0] + i).filter(
      (h) => !taken.has(h) && !(d === data.days[0] && h < data.now),
    );
  };
  const redo = () => {
    options(
      f.day,
      data.days
        .filter((d) => d.in.includes(f.dentist.value) && free(d, f.dentist.value).length)
        .map((d) => [d.day, d.label]),
    );
    const d = data.days.find((x) => x.day === f.day.value);
    options(f.hour, d ? free(d, f.dentist.value).map((h) => [h, hour(h)]) : []);
  };
  options(
    f.dentist,
    data.dentists.map((d) => [d.id, d.name]),
  );
  options(
    f.service,
    data.services.map((s) => [s.id, s.name]),
  );
  f.dentist.value = place.dentist || data.dentists[0].id;
  redo();
  if (place.day) f.day.value = place.day;
  redo();
  if (place.hour) f.hour.value = place.hour;
  f.dentist.onchange = f.day.onchange = redo;
  $("editor-title").textContent = visit ? "Move this visit" : "Add a visit";
  $("who").textContent = visit
    ? `${visit.name}, ${visit.service}${visit.source === "chat" ? ". They'll be told in their chat." : ""}`
    : "";
  $("person").hidden = $("block").hidden = $("away").hidden = Boolean(visit);
  form.querySelector("[type=submit]").textContent = visit ? "Move visit" : "Save visit";
  f.name.value = f.phone.value = problem.textContent = "";
  const send = (extra) => {
    const body = { day: f.day.value, hour: Number(f.hour.value), dentist: f.dentist.value, ...extra };
    return api(visit ? `/api/visits/${visit.id}` : "/api/visits", visit ? "PUT" : "POST", body)
      .then((r) => {
        $("editor").close();
        if (r.left)
          $("error").textContent =
            `The free hours are blocked. ${r.left} visit${r.left > 1 ? "s are" : " is"} still booked that day, so move or cancel ${r.left > 1 ? "them" : "it"}.`;
        if (visit?.source === "chat" && (!r.told || r.web)) $("error").textContent = phone("Moved", visit, r);
        return refresh(true);
      })
      .catch((error) => {
        problem.textContent = error.message;
      });
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    send(visit ? {} : { name: f.name.value, phone: f.phone.value, service: f.service.value });
  };
  $("block").onclick = () => send({ block: true, name: f.name.value });
  $("away").onclick = () => send({ block: true, all_day: true, name: f.name.value || "Away" });
  $("shut").onclick = () => $("editor").close();
  $("editor").showModal();
  if (!visit) f.name.focus();
}

function drawGaps() {
  const drafts = {},
    active = document.activeElement?.closest?.("#gaps li")?.dataset.id;
  document.querySelectorAll("#gaps li").forEach((li) => {
    const f = li.querySelector("form input");
    if (f?.value) drafts[li.dataset.id] = f.value;
  });
  $("gaps").replaceChildren(
    ...data.gaps.map((gap) => {
      const item = make(
        "li",
        gap.urgent && gap.answer === null ? "urgent" : "",
        Boolean(gap.urgent) &&
          gap.answer === null &&
          make("p", "flag", "Possible emergency. The chat gave them your number."),
        make("p", "q", gap.question),
        make("p", "from", gap.who ? `From ${gap.who}` : "From a new visitor"),
      );
      item.dataset.id = gap.id;
      if (gap.answer !== null) {
        item.append(make("p", "done", gap.answer ? `You replied: ${gap.answer}` : "Dealt with"));
        return item;
      }
      const field = make("input"),
        form = make("form", "", field, make("button", "main", "Reply")),
        problem = make("p", "error");
      field.placeholder = "Type your reply";
      field.maxLength = 600;
      field.setAttribute("aria-label", `Reply to: ${gap.question}`);
      field.value = drafts[gap.id] || "";
      const share = make("input"),
        tick = make("label", "tick", share, "Also give this answer to the next person who asks");
      share.type = "checkbox";
      share.checked = false;
      form.onsubmit = (event) => {
        event.preventDefault();
        if (!field.value.trim()) return field.focus();
        api(`/api/gaps/${gap.id}/answer`, "POST", { answer: field.value, share: !gap.private && share.checked })
          .then((sent) => {
            field.value = "";
            if (!sent.arrived) $("error").textContent = "Saved, but it didn't reach their phone. Please call them.";
            return refresh(true);
          })
          .catch((error) => {
            problem.textContent = error.message;
          });
      };
      item.append(
        make(
          "p",
          "who",
          gap.phone
            ? gap.urgent
              ? `Call them now on ${gap.phone}`
              : `Wants a call on ${gap.phone}`
            : gap.asked
              ? "Waiting for your reply in their chat."
              : gap.private
                ? "Didn't ask for a reply."
                : "Didn't ask for a reply. Answer it and the chat knows next time.",
        ),
        form,
        gap.private ? make("p", "who", "Only they will see your reply.") : tick,
        button("Done, no reply needed", "plain", () =>
          api(`/api/gaps/${gap.id}/done`, "POST")
            .then(() => refresh(true))
            .catch(fail),
        ),
        problem,
      );
      return item;
    }),
  );
  if (!data.gaps.length) $("gaps").append(make("li", "empty", "Nothing waiting."));
  if (active) document.querySelector(`#gaps li[data-id="${active}"] form input`)?.focus();
}

function drawChats() {
  $("chats").replaceChildren(
    ...data.chats.map((c) => {
      const row = button(make("b", "", c.who || c.first), "", () => {
        chat = c.id;
        drawChats();
        drawLog();
      });
      row.append(
        make(
          "span",
          "",
          `${c.who ? `“${c.first.slice(0, 60)}”, ` : ""}${new Date(c.at * 1000).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}, ${c.size} messages${c.via ? `, ${c.via}` : ""}`,
        ),
      );
      row.setAttribute("aria-current", c.id === chat);
      return make("li", "", row);
    }),
  );
  if (!data.chats.length) $("chats").append(make("li", "empty", "No chats yet."));
}

async function drawLog() {
  if (chat === null) return;
  const { messages } = await api(`/api/chats/${chat}`).catch((error) => {
    fail(error);
    return { messages: [] };
  });
  $("log").replaceChildren(
    ...messages.map((m) =>
      make(
        "div",
        m.role,
        make("b", "", m.role === "patient" ? "Patient" : "Chat"),
        m.text,
        m.source && make("small", "", `Used: ${m.source}`),
      ),
    ),
  );
}

async function drawInfo() {
  const { sections, taught } = await api("/api/knowledge");
  $("info").replaceChildren(
    ...sections
      .filter((s) => s.lang === lang)
      .map((s) => {
        const text = make("p", "was", s.text),
          item = make("li", "", make("p", "t", s.title), text);
        if (s.locked) {
          item.append(
            make(
              "span",
              "empty",
              "Follows the booking hours, so the chat and the diary can never disagree. Set up with you at the start.",
            ),
          );
          return item;
        }
        const edit = button(s.changed ? "Changed. Edit" : "Edit", "plain", () => {
          const field = make("textarea"),
            problem = make("p", "error"),
            form = make(
              "form",
              "",
              field,
              make(
                "div",
                "",
                make("button", "main", "Save"),
                " ",
                button("Cancel", "plain", () => drawInfo()),
              ),
              problem,
            );
          field.rows = 3;
          field.maxLength = 600;
          field.value = s.text;
          field.setAttribute("aria-label", s.title);
          form.onsubmit = (event) => {
            event.preventDefault();
            api(`/api/knowledge/${s.lang}/${s.id}`, "PUT", { text: field.value })
              .then(async (saved) => {
                await drawInfo();
                $("also").textContent = saved.also.length
                  ? `Price also changed in: ${saved.also.join(", ")}, and on the website.`
                  : "";
              })
              .catch((error) => {
                problem.textContent = error.message;
              });
          };
          text.remove();
          edit.remove();
          item.append(form);
          field.focus();
        });
        item.append(edit);
        return item;
      }),
    ...taught
      .filter((t) => t.lang === lang)
      .map((t) =>
        make(
          "li",
          "",
          make("p", "t", t.question),
          make("p", "was", t.answer),
          button("Remove", "plain danger", () => api(`/api/taught/${t.id}`, "DELETE").then(drawInfo).catch(fail)),
        ),
      ),
  );
}

async function refresh(keep) {
  const next = await api(`/api/desk?rev=${encodeURIComponent(rev)}`);
  if (!keep && !next.same) $("error").textContent = "";
  if (next.same) return;
  data = next;
  rev = next.rev;
  const waiting = data.gaps.filter((g) => g.answer === null && g.asked).length;
  $("waiting").textContent = waiting;
  $("waiting").hidden = !waiting;
  document.title = `${waiting ? `(${waiting}) ` : ""}Reception, Marigold Dental`;
  const alarm = data.gaps.find((g) => g.urgent && g.answer === null);
  $("alarm").hidden = !alarm;
  if (alarm)
    $("alarm").replaceChildren(
      make("b", "", "Possible emergency"),
      make(
        "span",
        "",
        `“${short(alarm.question.split("\n")[0], 90)}” ${alarm.who ? `from ${alarm.who}. ` : ""}${alarm.phone ? `Call ${alarm.phone} now.` : "No number yet."}`,
      ),
      button("See it", "plain", () => tab("questions")),
    );
  drawDiary();
  drawGaps();
  drawChats();
  drawLog();
}

function tab(name) {
  $("error").textContent = "";
  document.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.tab === name));
  document.querySelectorAll("[data-screen]").forEach((s) => (s.hidden = s.dataset.screen !== name));
  if (name === "info") drawInfo().catch(fail);
}
document.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => tab(b.dataset.tab)));
document.querySelectorAll("[data-show]").forEach(
  (b) =>
    (b.onclick = () => {
      lang = b.dataset.show;
      document.querySelectorAll("[data-show]").forEach((x) => x.setAttribute("aria-pressed", x === b));
      drawInfo().catch(fail);
    }),
);

document.querySelectorAll("[data-view]").forEach(
  (b) =>
    (b.onclick = () => {
      span = Number(b.dataset.view);
      from = span === 7 ? from - (from % 7) : from;
      drawDiary();
    }),
);
$("back").onclick = () => {
  from -= span;
  drawDiary();
};
$("on").onclick = () => {
  from += span;
  drawDiary();
};
$("now").onclick = () => {
  from = 0;
  drawDiary();
};
$("add").onclick = () => edit(null);

async function poll() {
  if (!document.hidden) {
    await refresh().catch(async (error) => {
      if (error.status === 401 && !live) {
        rev = "";
        known = null;
        await begin(true).catch(fail);
      } else fail(error);
    });
  }
  setTimeout(poll, 2500);
}

if (live) {
  $("login").onsubmit = async (event) => {
    event.preventDefault();
    password = $("password").value;
    try {
      await refresh();
      $("login").hidden = true;
      $("screens").hidden = $("tabs").hidden = false;
      poll();
    } catch (error) {
      $("login").querySelector(".error").textContent = error.message;
    }
  };
} else begin().then(poll, fail);
