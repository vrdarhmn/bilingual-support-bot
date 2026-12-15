// Support inbox. Text is set with textContent only. The agent token is kept in
// sessionStorage for this tab and sent as a bearer token.
(() => {
  "use strict";
  let token = sessionStorage.getItem("rb-agent-token") || "";
  let current = null;
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };

  async function api(path, opts = {}) {
    const r = await fetch(path, {
      ...opts,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(opts.headers || {}) },
    });
    if (r.status === 401) { $("chat").replaceChildren(el("p", "empty", "Wrong agent token.")); throw new Error("auth"); }
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  }

  async function refresh() {
    if (!token) return;
    const tickets = await api("/api/agent/tickets");
    const list = $("tickets");
    list.replaceChildren();
    tickets.filter((t) => t.status !== "closed").forEach((t) => {
      const li = el("li", t.conv_id === current ? "active" : "");
      li.append(el("b", "", `#${t.id} · ${t.reason.replaceAll("_", " ")}`));
      li.append(el("small", "", `${t.language || "?"} · ${t.conversation_status.replaceAll("_", " ")}`));
      li.append(el("div", "", t.summary));
      li.addEventListener("click", () => openChat(t.conv_id));
      list.append(li);
    });
    if (!list.childElementCount) list.append(el("li", "empty", "Nothing waiting."));

    const returns = await api("/api/agent/returns?status=pending");
    const rl = $("returns");
    rl.replaceChildren();
    returns.forEach((r) => {
      const li = el("li");
      li.append(el("b", "", `${r.id} · ${r.order_id}`), el("small", "", `${r.sku} · ${r.reason}`));
      const row = el("div", "row");
      const ok = el("button", "approve", "Approve");
      const no = el("button", "reject", "Reject");
      ok.addEventListener("click", async (e) => { e.stopPropagation(); await api(`/api/agent/returns/${r.id}/approve`, { method: "POST" }); refresh(); });
      no.addEventListener("click", async (e) => { e.stopPropagation(); await api(`/api/agent/returns/${r.id}/reject`, { method: "POST" }); refresh(); });
      row.append(ok, no);
      li.append(row);
      li.addEventListener("click", () => openChat(r.conv_id));
      rl.append(li);
    });
    if (!rl.childElementCount) rl.append(el("li", "empty", "No returns waiting."));
    if (current) await openChat(current, true);
  }

  async function openChat(convId, keepDraft) {
    const draft = keepDraft && $("draft") ? $("draft").value : "";
    current = convId;
    const c = await api(`/api/agent/conversations/${convId}`);
    const chat = $("chat");
    chat.replaceChildren();
    chat.append(el("div", "meta",
      `Status: ${c.status.replaceAll("_", " ")} · Language: ${c.language || "?"} · Verified orders: ${c.verified_orders.join(", ") || "none"} · Model cost: $${c.cost_usd}`));
    const log = el("div", "log");
    c.messages.forEach((m) => {
      const d = el("div", `m ${m.sender}`);
      d.dir = "auto";
      d.append(el("small", "", m.sender), document.createTextNode(m.text));
      log.append(d);
    });
    chat.append(log);
    log.scrollTop = log.scrollHeight;
    if (c.status !== "closed") {
      const form = el("form");
      form.id = "reply";
      const ta = el("textarea");
      ta.id = "draft";
      ta.dir = "auto";
      ta.placeholder = "Reply to the customer";
      ta.value = draft;
      form.append(ta, el("button", "", "Send"));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!ta.value.trim()) return;
        await api(`/api/agent/conversations/${convId}/reply`, { method: "POST", body: JSON.stringify({ text: ta.value }) });
        ta.value = "";
        openChat(convId);
      });
      const actions = el("div", "actions");
      const back = el("button", "secondary", "Hand back to the assistant");
      const close = el("button", "secondary", "Close chat");
      back.addEventListener("click", async () => { await api(`/api/agent/conversations/${convId}/return-to-bot`, { method: "POST" }); refresh(); });
      close.addEventListener("click", async () => { await api(`/api/agent/conversations/${convId}/close`, { method: "POST" }); refresh(); });
      actions.append(back, close);
      chat.append(form, actions);
    }
    document.querySelectorAll("#tickets li").forEach((li) => li.classList.remove("active"));
  }

  $("login").addEventListener("submit", (e) => {
    e.preventDefault();
    token = $("token").value.trim();
    sessionStorage.setItem("rb-agent-token", token);
    $("token").value = "";
    refresh().catch(() => {});
  });
  setInterval(() => refresh().catch(() => {}), 5000);
  refresh().catch(() => {});
})();
