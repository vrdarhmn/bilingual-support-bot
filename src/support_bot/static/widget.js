// Rang Bazaar chat widget. Plain JavaScript, no build step.
// All text is set with textContent, never innerHTML, so nothing a customer, the model or
// an agent writes can run as code in the page.
(() => {
  "use strict";
  const API = (window.RB_CHAT_API || "").replace(/\/$/, "");
  const KEY = "rb-chat-id";
  const STEPS_KEY = "rb-show-steps";
  const LANG_NAMES = { en: "English", ur: "Urdu", roman_ur: "Roman Urdu" };
  const QUICK = [
    "Mehndi outfit under Rs 6,000",
    "Eid gift for my mother",
    "Something warm for Murree",
    "Mera order kahan hai?",
    "واپسی کیسے کریں؟",
    "Talk to a person",
  ];
  const VOICE_LANGS = [["en-US", "EN"], ["ur-PK", "اردو"]];
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const URDU = /[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]/g;
  const LATIN = /[A-Za-z]/g;

  let convId = localStorage.getItem(KEY);
  let lastId = 0;
  let status = "bot";
  let busy = false;
  let pollTimer = null;
  let started = null;
  // "Show AI steps": the host page can turn it on by default; the customer's choice wins.
  let showSteps = localStorage.getItem(STEPS_KEY) !== null
    ? localStorage.getItem(STEPS_KEY) === "1"
    : !!window.RB_SHOW_STEPS;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const svg = (cls, d) => {
    const ns = "http://www.w3.org/2000/svg";
    const s = document.createElementNS(ns, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("fill", "none");
    s.setAttribute("stroke", "currentColor");
    s.setAttribute("stroke-width", "2");
    s.setAttribute("stroke-linecap", "round");
    s.setAttribute("stroke-linejoin", "round");
    s.setAttribute("aria-hidden", "true");
    s.classList.add(cls);
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", d);
    s.append(p);
    return s;
  };
  // Mostly Urdu script: use the Nastaliq face and its taller line height.
  const isUrdu = (text) => {
    const u = (text.match(URDU) || []).length;
    return u > 0 && u >= (text.match(LATIN) || []).length;
  };

  const launch = el("button", "rb-launch");
  launch.type = "button";
  launch.setAttribute("aria-label", "Chat with Rang Bazaar support");
  launch.setAttribute("aria-expanded", "false");
  launch.append(
    svg("rb-bubble-icon", "M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12Z"),
    svg("rb-x", "M6 6l12 12M18 6L6 18"),
  );

  const panel = el("section", "rb-panel");
  panel.setAttribute("aria-label", "Rang Bazaar support chat");
  const head = el("div", "rb-head");
  const avatar = el("span", "rb-avatar", "رنگ");
  avatar.setAttribute("aria-hidden", "true");
  const title = el("div", "rb-title");
  title.append(el("b", "", "Rang Bazaar stylist"), el("small", "", "Finds outfits, tracks orders. English, اردو, Roman Urdu"));
  const closeBtn = el("button", "", "×");
  closeBtn.type = "button";
  closeBtn.setAttribute("aria-label", "Close chat");
  head.append(avatar, title, closeBtn);
  const band = el("div", "rb-band rb-ajrak");
  const bar = el("div", "rb-bar");
  const stepsToggle = el("button", "rb-switch");
  stepsToggle.type = "button";
  stepsToggle.setAttribute("role", "switch");
  stepsToggle.append(el("span", "rb-track"), el("span", "", "Show AI steps"));
  const newChat = el("button", "rb-new", "New chat");
  newChat.type = "button";
  bar.append(stepsToggle, newChat);
  const log = el("div", "rb-log");
  log.setAttribute("aria-live", "polite");
  const statusLine = el("div", "rb-status");
  const quick = el("div", "rb-quick");
  QUICK.forEach((q) => {
    const b = el("button", "", q);
    b.type = "button";
    b.dir = "auto";
    b.addEventListener("click", () => send(q));
    quick.append(b);
  });
  const form = el("form", "rb-form");
  const input = el("textarea");
  input.dir = "auto";
  input.rows = 1;
  input.placeholder = "Message… / پیغام";
  input.setAttribute("aria-label", "Message");
  input.maxLength = 1000;
  const sendBtn = el("button", "rb-send", "Send");
  sendBtn.type = "submit";
  form.append(input);
  // Voice input, where the browser has speech recognition (Chrome and Edge do).
  let voiceLang = localStorage.getItem("rb-voice-lang") || "en-US";
  let listening = null;
  if (Recognition) {
    const voice = el("div", "rb-voice");
    const langBtn = el("button", "rb-voice-lang");
    langBtn.type = "button";
    const micBtn = el("button", "rb-mic");
    micBtn.type = "button";
    micBtn.append(svg("rb-mic-icon", "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3"));
    const showLang = () => {
      const pair = VOICE_LANGS.find(([code]) => code === voiceLang) || VOICE_LANGS[0];
      langBtn.textContent = pair[1];
      langBtn.setAttribute("aria-label", `Voice language: ${pair[0] === "ur-PK" ? "Urdu" : "English"}. Switch`);
      micBtn.setAttribute("aria-label", listening ? "Stop listening" : "Speak your message");
    };
    langBtn.addEventListener("click", () => {
      voiceLang = voiceLang === "ur-PK" ? "en-US" : "ur-PK";
      localStorage.setItem("rb-voice-lang", voiceLang);
      showLang();
    });
    micBtn.addEventListener("click", () => {
      if (listening) { listening.stop(); return; }
      const rec = new Recognition();
      rec.lang = voiceLang;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      const before = input.value ? input.value.trim() + " " : "";
      rec.onresult = (e) => {
        let heard = "";
        for (const r of e.results) heard += r[0].transcript;
        input.value = before + heard;
        fitInput();
      };
      rec.onerror = (e) => {
        if (e.error === "not-allowed" || e.error === "service-not-allowed") {
          bubble("system", "The microphone is blocked. Allow it in the browser's site settings, or type instead.");
        } else if (e.error === "no-speech") {
          bubble("system", "I didn't hear anything. Tap the microphone and speak again.");
        }
      };
      rec.onend = () => {
        listening = null;
        micBtn.classList.remove("rb-on");
        showLang();
        input.focus();
      };
      listening = rec;
      micBtn.classList.add("rb-on");
      showLang();
      rec.start();
    });
    showLang();
    voice.append(langBtn, micBtn);
    form.append(voice);
  }
  form.append(sendBtn);
  panel.append(head, band, bar, log, statusLine, quick, form);
  document.body.append(launch, panel);

  const scrollDown = () => { log.scrollTop = log.scrollHeight; };
  const setText = (node, text) => {
    node.textContent = text;
    node.classList.toggle("rb-ur", isUrdu(text));
  };
  const bubble = (sender, text) => {
    const b = el("div", `rb-msg rb-${sender}`);
    b.dir = "auto";
    // The suggestions are for starting a chat; once the customer writes, give the room back.
    if (sender === "customer") quick.hidden = true;
    setText(b, text);
    log.append(b);
    scrollDown();
    return b;
  };

  // "The bot is working" row: three dots, plus what it is doing once a tool runs.
  let typing = null;
  const showTyping = (label) => {
    if (!typing) {
      typing = el("div", "rb-typing");
      const dots = el("span", "rb-dots");
      dots.append(el("i"), el("i"), el("i"));
      typing.append(dots, el("span"));
      typing.setAttribute("aria-label", "The assistant is replying");
    }
    typing.lastChild.textContent = label || "";
    log.append(typing);
    scrollDown();
  };
  const hideTyping = () => { if (typing) typing.remove(); };

  // The AI steps card for one customer message: language, redactions, tool calls.
  const trace = () => {
    const card = el("div", "rb-trace");
    card.setAttribute("aria-label", "What the assistant did");
    card.append(el("b", "", "AI steps"));
    log.append(card);
    return card;
  };
  const traceRow = (card, label, text, state) => {
    const row = el("div", "rb-step" + (state ? ` rb-${state}` : ""));
    row.append(el("span", "rb-step-label", label), el("span", "", text));
    card.append(row);
    if (typing && typing.isConnected) log.append(typing);
    scrollDown();
  };
  const languageLine = (a) => {
    const name = LANG_NAMES[a.language] || a.language;
    if (a.kept_previous) return `${name}, kept from earlier in the chat because this message has no clear signal`;
    if (a.language === "ur") return "Urdu, from the Urdu script";
    const words = (n, what) => `${n} ${what} word${n === 1 ? "" : "s"}`;
    return `${name}, ${Math.round(a.confidence * 100)}% sure (${words(a.roman_urdu_words, "Roman Urdu")}, ${words(a.english_words, "English")})`;
  };
  const applySteps = () => {
    stepsToggle.setAttribute("aria-checked", String(showSteps));
    panel.classList.toggle("rb-steps-on", showSteps);
  };
  applySteps();

  // --- stylist cards: products the assistant suggests, and the bag ---------------------
  const rs = (n) => "Rs " + Number(n).toLocaleString("en-US");
  const tellBag = (count) => window.dispatchEvent(new CustomEvent("rb:bag", { detail: { count } }));
  const actionBtn = (cls, text, label, message) => {
    const b = el("button", cls, text);
    b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    b.addEventListener("click", () => send(message));
    return b;
  };
  const productCard = (p) => {
    const card = el("article", "rb-pc");
    const cloth = el("div", `rb-pc-cloth fabric-${p.swatch}`);
    cloth.setAttribute("role", "img");
    cloth.setAttribute("aria-label", p.name);
    const sale = p.was && p.was > p.price;
    if (p.final_sale) cloth.append(el("span", "rb-badge rb-badge-sale", "Final sale"));
    else if (sale) cloth.append(el("span", "rb-badge rb-badge-sale", "Sale"));
    else if (p.bestseller) cloth.append(el("span", "rb-badge", "Best seller"));
    const name = el("b", "rb-pc-name", p.name);
    const meta = el("span", "rb-pc-meta", p.fabric);
    const price = el("span", "rb-pc-price" + (sale ? " rb-on-sale" : ""));
    if (sale) price.append(el("s", "", rs(p.was)), " ");
    price.append(rs(p.price));
    const rating = el("span", "rb-pc-rating", `★ ${p.rating.toFixed(1)}`);
    rating.append(el("small", "", ` (${p.reviews})`));
    rating.setAttribute("aria-label", `Rated ${p.rating} out of 5 by ${p.reviews} customers`);
    const row = el("div", "rb-pc-row");
    row.append(price, rating);
    const sizes = el("div", "rb-pc-sizes");
    const one = p.sizes.length === 1;
    for (const s of p.sizes) {
      const label = one ? "Add to bag" : s.size;
      const message = one ? `Add ${p.name} to my bag` : `Add ${p.name} in size ${s.size} to my bag`;
      const b = actionBtn(one ? "rb-size rb-size-one" : "rb-size", label,
        s.in_stock ? (one ? `Add ${p.name} to bag` : `Add ${p.name} in size ${s.size} to bag`) : `${s.size}, sold out`, message);
      if (!s.in_stock) { b.disabled = true; b.title = "Sold out"; if (one) b.textContent = "Sold out"; }
      sizes.append(b);
    }
    card.append(cloth, name, meta, row, sizes);
    return card;
  };
  const bagCard = (bag) => {
    const card = el("section", "rb-bagcard");
    card.setAttribute("aria-label", "Your bag");
    const head = el("div", "rb-bag-head");
    head.append(el("b", "", "Your bag"), el("span", "", `${bag.count} item${bag.count === 1 ? "" : "s"}`));
    card.append(head);
    if (!bag.items.length) {
      card.append(el("p", "rb-bag-empty", "Nothing here yet. Tell me what you're shopping for."));
      tellBag(0);
      return card;
    }
    const list = el("ul", "rb-bag-lines");
    for (const item of bag.items) {
      const li = el("li");
      const dot = el("span", `rb-bag-dot fabric-${item.swatch}`);
      dot.setAttribute("aria-hidden", "true");
      const what = el("span", "rb-bag-what", item.name);
      const detail = [item.size && item.size !== "One size" ? `Size ${item.size}` : "", item.qty > 1 ? `${item.qty} × ${rs(item.price)}` : ""].filter(Boolean).join(", ");
      if (detail) what.append(el("small", "", detail));
      li.append(dot, what, el("span", "rb-bag-amount", rs(item.line)),
        actionBtn("rb-bag-remove", "×", `Remove ${item.name} from the bag`, `Remove ${item.name} from my bag`));
      list.append(li);
    }
    card.append(list);
    const sums = el("dl", "rb-bag-sums");
    const line = (k, v, cls) => { const d = el("div", cls || ""); d.append(el("dt", "", k), el("dd", "", v)); sums.append(d); };
    line("Subtotal", rs(bag.subtotal));
    line("Delivery", bag.delivery ? rs(bag.delivery) : "Free");
    line("Total", rs(bag.total), "rb-bag-total");
    card.append(sums);
    const meter = el("div", "rb-bag-meter");
    const free = 3000;
    const fill = el("i");
    fill.style.width = Math.min(100, Math.round((bag.subtotal / free) * 100)) + "%";
    const track = el("span", "rb-bag-track");
    track.append(fill);
    meter.append(track, el("small", "", bag.free_delivery_gap
      ? `${rs(bag.free_delivery_gap)} more for free delivery`
      : "Free delivery unlocked"));
    card.append(meter);
    if (!bag.cash_on_delivery_ok) card.append(el("p", "rb-bag-note", "Cash on delivery is up to Rs 25,000. Pay by card, JazzCash or Easypaisa for this bag."));
    const checkout = el("button", "rb-checkout", "Checkout");
    checkout.type = "button";
    checkout.addEventListener("click", () => bubble("system", "Checkout is switched off in this demo shop."));
    card.append(checkout);
    tellBag(bag.count);
    return card;
  };
  const drawCards = (card) => {
    if (!card || !card.kind) return;
    if (card.kind === "products" && card.items && card.items.length) {
      const strip = el("div", "rb-cards");
      strip.setAttribute("role", "list");
      strip.setAttribute("aria-label", "Suggested products");
      for (const p of card.items) {
        const c = productCard(p);
        c.setAttribute("role", "listitem");
        strip.append(c);
      }
      log.append(strip);
    } else if (card.kind === "bag") {
      log.append(bagCard(card));
    }
    scrollDown();
  };

  const render = (messages, only) => {
    for (const m of messages) {
      if (!only || only.includes(m.sender)) {
        if (m.sender === "cards") {
          try { drawCards(JSON.parse(m.text)); } catch (e) { /* an unreadable card is skipped */ }
        } else {
          bubble(m.sender, m.text);
        }
      }
      lastId = Math.max(lastId, m.id);
    }
  };
  const syncBag = async () => {
    if (!convId) return;
    try {
      const r = await fetch(`${API}/api/conversations/${convId}/bag`);
      if (r.ok) tellBag((await r.json()).count);
    } catch (e) { /* the count just stays as it was */ }
  };

  async function start() {
    if (convId) {
      const r = await fetch(`${API}/api/conversations/${convId}/messages`);
      if (r.ok) {
        const data = await r.json();
        status = data.status;
        render(data.messages);
        if (data.messages.length > 1) quick.hidden = true;
        maybePoll();
        syncBag();
        return;
      }
      localStorage.removeItem(KEY);
    }
    const r = await fetch(`${API}/api/conversations`, { method: "POST" });
    if (!r.ok) {
      bubble("system", "Chat isn't available right now. Try again in a few minutes.");
      return;
    }
    const data = await r.json();
    convId = data.id;
    localStorage.setItem(KEY, convId);
    render(data.messages);
  }
  const ensureStarted = () => {
    if (!started) started = start().catch(() => { started = null; });
    return started;
  };

  async function sync() {
    const r = await fetch(`${API}/api/conversations/${convId}/messages?after=${lastId}`);
    if (!r.ok) return;
    const data = await r.json();
    status = data.status;
    render(data.messages, ["agent", "system"]);
    // An agent may have replied, handed the chat back or closed it since the last check:
    // update the status line, and stop polling once no person is in the chat.
    if (!busy) maybePoll();
  }

  function maybePoll() {
    const live = status === "waiting_agent" || status === "with_agent";
    if (live && !pollTimer) pollTimer = setInterval(sync, 3000);
    if (!live && pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    statusLine.textContent =
      status === "waiting_agent" ? "Waiting for a person from our team. They'll reply in this chat." :
      status === "with_agent" ? "You're chatting with our support team." :
      status === "closed" ? "This chat is closed. Reload the page to start a new one." : "";
  }

  const fitInput = () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight + 2, 120) + "px";
    input.style.overflowY = input.scrollHeight > 118 ? "auto" : "hidden";
  };

  async function send(text) {
    text = (text || "").trim();
    if (!text || busy) return;
    await ensureStarted();
    if (!convId) return;
    busy = true;
    sendBtn.disabled = true;
    input.value = "";
    fitInput();
    bubble("customer", text);
    showTyping("");
    let reply = null;
    let replyText = "";
    let card = null;
    const shelf = [];
    const step = (label, text, state) => {
      if (!card) card = trace();
      traceRow(card, label, text, state);
    };
    try {
      const r = await fetch(`${API}/api/conversations/${convId}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (r.status === 429) { bubble("system", "That's a lot of messages at once. Wait a minute, then send again."); return; }
      if (!r.ok || !r.body) { bubble("system", "Your message didn't go through. Send it again."); return; }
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
            hideTyping();
            if (!reply) reply = bubble("bot", "");
            replyText += ev.text;
            setText(reply, replyText);
            scrollDown();
          } else if (ev.type === "reset") {
            replyText = "";
            if (reply) setText(reply, "");
          } else if (ev.type === "analysis") {
            step("Language", languageLine(ev));
          } else if (ev.type === "redacted") {
            step("Removed", `${ev.kinds.join(", ")}, before saving or sending to the model`, "warn");
          } else if (ev.type === "tool") {
            showTyping(ev.label);
          } else if (ev.type === "tool_result") {
            step("Tool", `${ev.name}: ${ev.summary}`, ev.ok ? "ok" : "fail");
          } else if (ev.type === "cards") {
            shelf.push(ev);
          } else if (ev.type === "handoff") {
            step("Handover", "Passed to the support inbox", "warn");
          } else if (ev.type === "done") {
            status = ev.status;
          } else if (ev.type === "error") {
            bubble("system", "Your message didn't go through. Send it again.");
          }
        }
      }
      hideTyping();
      shelf.forEach(drawCards);
      await sync();
    } catch (e) {
      bubble("system", "The connection dropped. Check your internet and send the message again.");
    } finally {
      hideTyping();
      busy = false;
      sendBtn.disabled = false;
      maybePoll();
    }
  }

  function setOpen(open) {
    panel.classList.toggle("open", open);
    launch.setAttribute("aria-expanded", String(open));
    launch.setAttribute("aria-label", open ? "Close chat" : "Chat with Rang Bazaar support");
    if (open) {
      ensureStarted();
      input.focus();
    }
  }

  stepsToggle.addEventListener("click", () => {
    showSteps = !showSteps;
    localStorage.setItem(STEPS_KEY, showSteps ? "1" : "0");
    applySteps();
    scrollDown();
  });
  newChat.addEventListener("click", async () => {
    if (busy) return;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    localStorage.removeItem(KEY);
    convId = null;
    lastId = 0;
    status = "bot";
    started = null;
    log.replaceChildren();
    statusLine.textContent = "";
    quick.hidden = false;
    tellBag(0);
    await ensureStarted();
    input.focus();
  });

  launch.addEventListener("click", () => setOpen(!panel.classList.contains("open")));
  closeBtn.addEventListener("click", () => { setOpen(false); launch.focus(); });
  panel.addEventListener("keydown", (e) => { if (e.key === "Escape") { setOpen(false); launch.focus(); } });
  form.addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
  input.addEventListener("input", fitInput);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); }
  });

  // For the host page: open the chat, and send a message as if the customer typed it.
  window.RBChat = {
    open: () => setOpen(true),
    bag: syncBag,
    send: (text) => { setOpen(true); return send(text); },
  };
})();
