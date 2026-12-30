// Adds the chat to any website: <script src="https://YOUR-APP/static/widget.js" defer></script>
(() => {
  const script = document.currentScript,
    home = new URL(script.src).origin;
  const small = () => innerWidth < 700;
  const button = document.createElement("button"),
    frame = document.createElement("iframe");
  const base = "position:fixed;z-index:2147483000;border:0;";
  let open = false;
  button.type = "button";
  button.textContent = "Ask or book";
  button.style.cssText =
    base +
    "right:20px;bottom:20px;background:#3A1B49;color:#fff;border-radius:999px;padding:15px 24px;font:600 17px system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 24px rgba(58,27,73,.3)";
  frame.title = "Chat";
  frame.dataset.frontDesk = "";
  const place = () => {
    frame.style.cssText =
      base +
      (small()
        ? "inset:0;width:100%;height:100%;"
        : "right:20px;bottom:20px;width:398px;height:min(700px,calc(100vh - 40px));border-radius:18px;box-shadow:0 14px 44px rgba(58,27,73,.34);") +
      `display:${open ? "block" : "none"}`;
    button.style.display = open ? "none" : "block";
  };
  const toggle = (next, focus = true) => {
    open = next;
    if (open && !frame.src) frame.src = home + "/chat";
    place();
    dispatchEvent(new CustomEvent("front-desk-toggle", { detail: open }));
    if (focus) (open ? frame : button).focus();
  };
  button.onclick = () => toggle(true);
  addEventListener("message", (event) => {
    if (event.origin === home && event.source === frame.contentWindow && event.data === "front-desk:close")
      toggle(false);
  });
  addEventListener("resize", place);
  document.body.append(frame, button);
  toggle(script.dataset.open === "wide" && innerWidth >= 1100, false);
})();
