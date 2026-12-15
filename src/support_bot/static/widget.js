// Rang Bazaar chat widget. Plain JavaScript, no build step.
// All text is set with textContent, never innerHTML, so nothing a customer, the model or
// an agent writes can run as code in the page.
(() => {
  "use strict";
  const API = (window.RB_CHAT_API || "").replace(/\/$/, "");
  const KEY = "rb-chat-id";
  const QUICK = [
    "Where is my order?",
    "Return policy",
    "Mera order kahan hai?",
    "واپسی کیسے کریں؟",
    "Talk to a person",
  ];

  let convId = localStorage.getItem(KEY);
  let lastId = 0;
  let status = "bot";
  let busy = false;
  let pollTimer = null;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };

  const launch = el("button", "rb-launch", "💬");
  launch.setAttribute("aria-label", "Open chat");
  const panel = el("section", "rb-panel");
  panel.setAttribute("aria-label", "Rang Bazaar support chat");
  const head = el("div", "rb-head");
  const title = el("div");
  title.append(el("b", "", "Rang Bazaar help"), el("small", "", "English · اردو · Roman Urdu"));
  const closeBtn = el("button", "", "×");
  closeBtn.setAttribute("aria-label", "Close chat");
  head.append(title, closeBtn);
  const log = el("div", "rb-log");
  log.setAttribute("aria-live", "polite");
  const statusLine = el("div", "rb-status");
  const quick = el("div", "rb-quick");
  QUICK.forEach((q) => {
    const b = el("button", "", q);
    b.dir = "auto";
    b.addEventListener("click", () => send(q));
    quick.append(b);
  });
  const form = el("form", "rb-form");
  const input = el("textarea");
  input.dir = "auto";
  input.placeholder = "Type a message… / پیغام لکھیں";
  input.maxLength = 1000;
  const sendBtn = el("button", "", "Send");
  sendBtn.type = "submit";
  form.append(input, sendBtn);
  panel.append(head, log, statusLine, quick, form);
  document.body.append(launch, panel);

  const bubble = (sender, text) => {
    const b = el("div", `rb-msg rb-${sender}`, text);
    b.dir = "auto";
    log.append(b);
    log.scrollTop = log.scrollHeight;
    return b;
  };

  const render = (messages, only) => {
    for (const m of messages) {
      if (!only || only.includes(m.sender)) bubble(m.sender, m.text);
      lastId = Math.max(lastId, m.id);
    }
  };

  async function start() {
    if (convId) {
      const r = await fetch(`${API}/api/conversations/${convId}/messages`);
      if (r.ok) {
        const data = await r.json();
        status = data.status;
        render(data.messages);
        maybePoll();
        return;
      }
      localStorage.removeItem(KEY);
    }
    const r = await fetch(`${API}/api/conversations`, { method: "POST" });
    if (!r.ok) {
      bubble("system", "Chat is unavailable right now. Please try again later.");
      return;
    }
    const data = await r.json();
    convId = data.id;
    localStorage.setItem(KEY, convId);
    render(data.messages);
  }

  async function sync() {
    const r = await fetch(`${API}/api/conversations/${convId}/messages?after=${lastId}`);
    if (!r.ok) return;
    const data = await r.json();
    status = data.status;
    render(data.messages, ["agent", "system"]);
  }

  function maybePoll() {
    const live = status === "waiting_agent" || status === "with_agent";
    if (live && !pollTimer) pollTimer = setInterval(sync, 3000);
    if (!live && pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    statusLine.textContent =
      status === "waiting_agent" ? "Waiting for a person from our team…" :
      status === "with_agent" ? "You're chatting with our support team." :
      status === "closed" ? "This chat is closed." : "";
  }

  async function send(text) {
    text = (text || "").trim();
    if (!text || busy || !convId) return;
    busy = true;
    sendBtn.disabled = true;
    input.value = "";
    bubble("customer", text);
    let reply = null;
    try {
      const r = await fetch(`${API}/api/conversations/${convId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (r.status === 429) { bubble("system", "Too many messages. Please wait a minute."); return; }
      if (!r.ok || !r.body) { bubble("system", "Something went wrong. Please try again."); return; }
      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let cut;
        while ((cut = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, cut).trim();
          buf = buf.slice(cut + 2);
          if (!line.startsWith("data:")) continue;
          const ev = JSON.parse(line.slice(5));
          if (ev.type === "text") {
            if (!reply) reply = bubble("bot", "");
            reply.textContent += ev.text;
            log.scrollTop = log.scrollHeight;
          } else if (ev.type === "reset") {
            if (reply) reply.textContent = "";
          } else if (ev.type === "tool") {
            statusLine.textContent = ev.label + "…";
          } else if (ev.type === "done") {
            status = ev.status;
          } else if (ev.type === "error") {
            bubble("system", "Something went wrong. Please try again.");
          }
        }
      }
      await sync();
    } catch (e) {
      bubble("system", "Connection lost. Please try again.");
    } finally {
      busy = false;
      sendBtn.disabled = false;
      maybePoll();
    }
  }

  launch.addEventListener("click", async () => {
    const opening = !panel.classList.contains("open");
    panel.classList.toggle("open");
    if (opening && !log.childElementCount) await start();
    if (opening) input.focus();
  });
  closeBtn.addEventListener("click", () => panel.classList.remove("open"));
  form.addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); }
  });
})();
