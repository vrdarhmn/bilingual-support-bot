// Rang Bazaar demo shop: the product grid, filters and search, and the stylist hand-offs.
// Products come from /api/products, the same catalogue the chat stylist searches, so the
// page and the chat never disagree. The chat lives in widget.js; anything with data-say
// sends that message to it. All text is set with textContent, never innerHTML.
(function () {
  "use strict";

  const API = (window.RB_CHAT_API || "").replace(/\/$/, "");
  const grid = document.getElementById("grid");
  const search = document.getElementById("search");
  const empty = document.getElementById("empty");
  const chips = Array.from(document.querySelectorAll(".chips [data-filter]"));
  const bagCount = document.getElementById("bag-count");
  const toast = document.getElementById("toast");
  const ask = document.getElementById("ask");
  let cards = grid ? Array.from(grid.querySelectorAll("article")) : [];
  let filter = "all";
  let inBag = 0;
  let toastTimer = 0;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const rs = (n) => "Rs " + Number(n).toLocaleString("en-US");
  const KINDS = { kurta: "kurtas", set: "kurtas", unstitched: "kurtas", trousers: "kurtas",
    waistcoat: "kurtas", dupatta: "dupattas", shawl: "dupattas" };

  function chat(message) {
    if (window.RBChat) window.RBChat.send(message);
  }

  function article(p) {
    const sale = p.was && p.was > p.price;
    const kinds = [KINDS[p.category] || "kurtas"];
    if (sale) kinds.push("sale");
    if (p.for === "men" || p.for === "unisex") kinds.push("men");
    const a = el("article");
    a.dataset.kind = kinds.join(" ");
    a.dataset.name = p.name;
    a.dataset.oneSize = String(p.sizes.length === 1);
    const cloth = el("div", `cloth fabric-${p.swatch}`);
    cloth.setAttribute("role", "img");
    cloth.setAttribute("aria-label", p.name);
    if (p.final_sale) cloth.append(el("span", "badge badge-sale", "Final sale"));
    else if (sale) cloth.append(el("span", "badge badge-sale", "Sale"));
    else if (p.bestseller) cloth.append(el("span", "badge", "Best seller"));
    const price = el("p", "price");
    if (sale) price.append(el("s", "", rs(p.was)));
    price.append(rs(p.price));
    const rating = el("span", "stars", `★ ${p.rating.toFixed(1)}`);
    rating.setAttribute("aria-label", `Rated ${p.rating} out of 5`);
    price.append(rating);
    const actions = el("div", "actions");
    const add = el("button", "add", "Add to bag");
    add.type = "button";
    const more = el("button", "ask-about", "Ask the stylist");
    more.type = "button";
    more.dataset.say = `Tell me about the ${p.name}`;
    actions.append(add, more);
    a.append(cloth, el("h3", "", p.name), el("p", "fabric", p.fabric), price, actions);
    return a;
  }

  async function loadProducts() {
    if (!grid) return;
    try {
      const r = await fetch(`${API}/api/products`);
      if (!r.ok) return;
      const data = await r.json();
      grid.replaceChildren(...data.products.map(article));
      cards = Array.from(grid.querySelectorAll("article"));
      show();
    } catch (e) { /* keep the built-in products */ }
  }

  function show() {
    const words = (search ? search.value : "").trim().toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const card of cards) {
      const kinds = card.dataset.kind.split(" ");
      const text = card.textContent.toLowerCase();
      const ok = (filter === "all" || kinds.includes(filter)) && words.every((w) => text.includes(w));
      card.hidden = !ok;
      if (ok) shown += 1;
    }
    if (empty) empty.hidden = shown > 0;
  }

  function setFilter(name) {
    filter = name;
    for (const chip of chips) chip.setAttribute("aria-pressed", String(chip.dataset.filter === name));
    show();
  }

  function say(message) {
    if (!toast) return;
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 3200);
  }

  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-say], [data-open], [data-filter], .add, #bag");
    if (!el) return;
    if (el.hasAttribute("data-say")) {
      chat(el.dataset.say);
    } else if (el.hasAttribute("data-open")) {
      if (window.RBChat) window.RBChat.open();
    } else if (el.hasAttribute("data-filter")) {
      setFilter(el.dataset.filter);
    } else if (el.classList.contains("add")) {
      // The bag lives in the chat: the stylist adds it, or asks which size first.
      const card = el.closest("article");
      const name = card.dataset.name || card.querySelector("h3").textContent;
      chat(`Add ${name} to my bag`);
    } else if (inBag) {
      chat("What's in my bag?");
    } else {
      say("Your bag is empty. Ask the stylist for ideas, or tap Add to bag on anything you like.");
    }
  });

  window.addEventListener("rb:bag", (e) => {
    inBag = e.detail.count;
    if (bagCount) bagCount.textContent = String(inBag);
  });

  if (ask) {
    ask.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = ask.querySelector("input");
      const text = input.value.trim() || input.placeholder;
      input.value = "";
      chat(text);
    });
  }

  if (search) {
    search.addEventListener("input", show);
    search.addEventListener("keydown", (e) => {
      if (e.key === "Enter") document.getElementById("shop").scrollIntoView();
    });
  }

  loadProducts();
  // The widget loads first (both are deferred, in order); show the saved chat's bag count.
  if (window.RBChat && window.RBChat.bag) window.RBChat.bag();
})();
