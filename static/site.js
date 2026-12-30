import { api, existing } from "./session.js";
// Tells the visitor when something they did in the chat has reached the clinic's screen.
const now = document.getElementById("now"),
  phones = ["whatsapp", "telegram"];
let rev = "",
  before = null,
  linked = false;

async function prices() {
  const now = await api("/api/prices");
  document.querySelectorAll("[data-price]").forEach((cell) => {
    const [page, n] = cell.dataset.price.split(" "),
      price = now[page]?.[n];
    if (price) cell.textContent = cell.textContent.replace(/₹\d+(,\d+)*/, price);
  });
}

async function look() {
  if (!document.hidden && existing()) {
    try {
      await prices();
      const desk = await api(`/api/desk?rev=${encodeURIComponent(rev)}`);
      if (!desk.same) {
        rev = desk.rev;
        const visits = desk.visits.filter((v) => v.from_chat).length,
          open = desk.gaps.filter((g) => !g.answer && g.asked).length;
        if (before && visits > before.visits) now.replaceChildren("Your booking is in the diary.");
        else if (before && open > before.open) now.replaceChildren("Your question is waiting on it.");
        before = { visits, open };
      }
      if (!linked) {
        const links = await api("/api/phone");
        linked = true;
        for (const name of phones) {
          const link = document.getElementById(name);
          const strangers = name === "whatsapp" && links.listed_only && !location.search.includes("whatsapp");
          if (links[name] && !strangers) {
            link.href = links[name];
            link.hidden = false;
          }
        }
      }
    } catch {
      /* the chat itself reports problems */
    }
  }
  setTimeout(look, 3000);
}
look();
addEventListener("front-desk-toggle", (event) => document.body.classList.toggle("chatting", event.detail));
document.body.classList.toggle(
  "chatting",
  document.querySelector("iframe[data-front-desk]")?.style.display === "block",
);
