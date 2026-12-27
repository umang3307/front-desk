// Adds the chat to any website: <script src="https://YOUR-APP/static/widget.js" defer></script>
(() => {
  const home = new URL(document.currentScript.src).origin;
  const button = document.createElement("button"), frame = document.createElement("iframe");
  const place = "position:fixed;right:20px;z-index:2147483000;border:0;";
  button.textContent = "Chat with us";
  button.setAttribute("aria-expanded", "false");
  button.style.cssText = place + "bottom:20px;background:#3A1B49;color:#fff;border-radius:999px;padding:14px 22px;font:600 16px system-ui;cursor:pointer";
  frame.title = "Chat";
  frame.style.cssText = place + "bottom:82px;width:min(400px,calc(100vw - 40px));height:min(620px,calc(100vh - 110px));border-radius:20px;box-shadow:0 18px 50px rgba(58,27,73,.35);display:none";
  button.onclick = () => {
    const open = frame.style.display === "none";
    if (open && !frame.src) frame.src = home + "/chat";
    frame.style.display = open ? "block" : "none";
    button.textContent = open ? "Close chat" : "Chat with us";
    button.setAttribute("aria-expanded", open);
  };
  document.body.append(frame, button);
})();
