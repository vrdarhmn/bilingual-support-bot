// Support inbox. Text is set with textContent only. The agent token is kept in
// sessionStorage for this tab and sent as a bearer token.
(() => {
  "use strict";
  let token = sessionStorage.getItem("rb-agent-token") || "";
  let current = null;
  let insightsOpen = false;
  const LANG_NAMES = { en: "English", ur: "Urdu", roman_ur: "Roman Urdu" };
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
      li.dataset.conv = t.conv_id;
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
    else if (insightsOpen) await showInsights();
  }

  // Insights: what the assistant has been doing, from /api/agent/stats.
  const tile = (value, label, note) => {
    const t = el("div", "tile");
    t.append(el("b", "", String(value)), el("span", "", label));
    if (note) t.append(el("small", "", note));
    return t;
  };
  const bars = (title, counts, name, unit) => {
    const box = el("section", "bars");
    box.append(el("h3", "", title));
    const entries = Object.entries(counts);
    if (!entries.length) { box.append(el("p", "empty", "Nothing yet.")); return box; }
    const max = Math.max(...entries.map(([, n]) => n));
    const list = el("ul");
    entries.forEach(([key, n]) => {
      const li = el("li");
      const label = name(key);
      li.title = `${label}: ${n} ${unit}${n === 1 ? "" : "s"}`;
      const track = el("span", "track");
      const fill = el("span", "fill");
      fill.style.width = `${Math.max(2, (n / max) * 100)}%`;
      track.append(fill);
      li.append(el("span", "name", label), track, el("span", "count", String(n)));
      list.append(li);
    });
    box.append(list);
    return box;
  };
  const words = (key) => key.replaceAll("_", " ");
  const RETURN_NAMES = {
    draft: "drafted, not confirmed", pending: "waiting for approval",
    approved: "approved", rejected: "rejected", cancelled: "cancelled",
  };
  const money = (usd) => (usd === 0 ? "$0" : usd < 0.01 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(2)}`);
  const pct = (part, whole) => (whole ? `${Math.round((part / whole) * 100)}% of chats` : "");

  async function showInsights() {
    insightsOpen = true;
    current = null;
    markActive();
    $("insights").classList.add("active");
    const s = await api("/api/agent/stats");
    if (!insightsOpen) return;
    const chat = $("chat");
    chat.dataset.conv = "";
    const page = el("div", "insights");
    page.append(el("h2", "", "Insights"));
    if (!s.conversations) {
      page.append(el("p", "empty", "No chats yet. Start one from the shop page, then come back here."));
      chat.replaceChildren(page);
      return;
    }
    const tiles = el("div", "tiles");
    tiles.append(
      tile(s.conversations, "chats", `${s.customer_messages} customer messages`),
      tile(s.chats_with_verified_order, "with a verified order", pct(s.chats_with_verified_order, s.conversations)),
      tile(s.handed_to_person, "handed to a person", pct(s.handed_to_person, s.conversations)),
      tile(s.failed_verifications, "failed order checks", "wrong order number or phone digits"),
      tile(money(s.cost_usd), "model cost", s.cost_usd ? "estimated from token counts" : "Nothing in demo mode"),
    );
    const grid = el("div", "bar-grid");
    grid.append(
      bars("Reply language", s.languages, (k) => LANG_NAMES[k] || k, "chat"),
      bars("Tools the AI used", s.tool_calls, (k) => k, "call"),
      bars("Why chats were handed over", s.handoff_reasons, words, "chat"),
      bars("Returns", s.returns, (k) => RETURN_NAMES[k] || words(k), "return"),
    );
    page.append(tiles, grid);
    chat.replaceChildren(page);
  }

  function markActive() {
    document.querySelectorAll("#tickets li").forEach((li) => {
      li.classList.toggle("active", li.dataset.conv === current);
    });
  }

  // refreshing: the 5-second background refresh of the chat already on screen. It updates
  // the header and the messages in place and leaves the reply box alone, so the agent can
  // keep typing (focus, cursor and draft survive) and keep their scroll position.
  async function openChat(convId, refreshing) {
    if (!refreshing) {
      current = convId;
      insightsOpen = false;
      $("insights").classList.toggle("active", false);
    }
    const c = await api(`/api/agent/conversations/${convId}`);
    if (current !== convId) return; // another chat was opened while this one loaded
    const chat = $("chat");
    const meta = `Status: ${c.status.replaceAll("_", " ")} · Language: ${c.language || "?"} · Verified orders: ${c.verified_orders.join(", ") || "none"} · Model cost: $${c.cost_usd}`;
    const log = el("div", "log");
    // The stylist's product and bag cards, in one line each: what the customer saw.
    const cardLine = (text) => {
      try {
        const card = JSON.parse(text);
        const rs = (n) => "Rs " + Number(n).toLocaleString("en-US");
        if (card.kind === "products") return "Showed: " + card.items.map((p) => `${p.name} (${rs(p.price)})`).join("; ");
        if (card.kind === "bag") return card.items.length
          ? `Bag: ${card.items.map((i) => i.name + (i.size && i.size !== "One size" ? ` (${i.size})` : "")).join("; ")}. Total ${rs(card.total)}`
          : "Bag: empty";
      } catch (e) { /* fall through */ }
      return "Showed product cards";
    };
    c.messages.forEach((m) => {
      if (m.sender === "cards") {
        log.append(el("div", "m cards", cardLine(m.text)));
        return;
      }
      const d = el("div", `m ${m.sender}`);
      d.dir = "auto";
      const urdu = (m.text.match(/[\u0600-\u06FF]/g) || []).length;
      if (urdu && urdu >= (m.text.match(/[A-Za-z]/g) || []).length) d.classList.add("ur");
      d.append(el("small", "", m.sender), document.createTextNode(m.text));
      log.append(d);
    });
    const shown = chat.dataset.conv === convId ? chat.querySelector(".log") : null;
    const hasForm = !!$("reply");
    if (refreshing && shown && hasForm === (c.status !== "closed")) {
      const atBottom = shown.scrollTop + shown.clientHeight >= shown.scrollHeight - 4;
      const top = shown.scrollTop;
      chat.querySelector(".meta").textContent = meta;
      shown.replaceChildren(...log.childNodes);
      shown.scrollTop = atBottom ? shown.scrollHeight : top;
      markActive();
      return;
    }
    chat.dataset.conv = convId;
    chat.replaceChildren(el("div", "meta", meta), log);
    log.scrollTop = log.scrollHeight;
    // Web fonts can finish loading after this and change the heights: scroll again then.
    document.fonts.ready.then(() => { log.scrollTop = log.scrollHeight; });
    if (c.status !== "closed") {
      const form = el("form");
      form.id = "reply";
      const ta = el("textarea");
      ta.id = "draft";
      ta.dir = "auto";
      ta.placeholder = "Reply to the customer";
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
    markActive();
  }

  $("insights").addEventListener("click", () => showInsights().catch(() => {}));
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
