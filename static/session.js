// One demo per visitor, shared by the website, the chat and the clinic's screen.
const KEY = "front-desk";
let token = "";
// A request that gets no answer ends after 30 seconds, so nobody is left watching the dots.
const giveUp = () => AbortSignal.timeout?.(30000);

const stored = () => {
  try {
    return localStorage.getItem(KEY) || "";
  } catch {
    return "";
  }
};

export async function begin(fresh) {
  const known = stored();
  token = known && !(fresh && known === token) ? known : "";
  if (token) return;
  const response = await fetch("/api/session", { method: "POST", signal: giveUp() });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Can't start the chat. Reload the page.");
  token = data.token;
  try {
    localStorage.setItem(KEY, token);
  } catch {
    /* storage is blocked: this page keeps its own */
  }
}

export const ready = () => Boolean(token);
export const existing = () => {
  token = token || stored();
  return Boolean(token);
};

export async function api(path, method = "GET", body, headers = { "X-Session": token }) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", ...headers },
    body: body && JSON.stringify(body),
    signal: giveUp(),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Object.assign(new Error(data.error || "Something went wrong. Please try again."), {
      status: response.status,
    });
  return data;
}

// Text always goes in through textContent, so nothing a visitor types can run as code.
export function make(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}
