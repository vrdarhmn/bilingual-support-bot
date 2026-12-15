// Runs the support bot's Python code in the browser with Pyodide, so this page needs
// no server. Calls to /api/... are answered by the bot's own FastAPI app, which runs
// in demo mode (an offline, rule-based stand-in for the model).
(() => {
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.28.0/full/";
  const realFetch = window.fetch.bind(window);
  const bootNote = () => document.getElementById("rb-boot");
  const say = (text) => { const n = bootNote(); if (n) n.textContent = text; };

  async function boot() {
    say("Loading the bot in your browser…");
    const script = document.createElement("script");
    script.src = PYODIDE + "pyodide.js";
    document.head.append(script);
    await new Promise((ok, fail) => { script.onload = ok; script.onerror = fail; });
    const py = await loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(["micropip", "pydantic", "sqlite3"]);
    await py.pyimport("micropip").install([
      // Pinned to versions that work with the packages Pyodide 0.28 ships.
      "fastapi==0.115.12", "starlette==0.46.2", "pydantic-settings==2.8.1",
    ]);
    const bundle = await realFetch("bundle.json").then((r) => r.json());
    for (const [path, text] of Object.entries(bundle)) {
      const full = "/home/pyodide/" + path;
      py.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
      py.FS.writeFile(full, text);
    }
    await py.runPythonAsync(await realFetch("bridge.py").then((r) => r.text()));
    say("The bot is ready. It runs entirely in your browser.");
    return py.globals.get("handle");
  }

  let handlePromise = null;
  function getHandle() {
    if (!handlePromise) {
      handlePromise = boot().catch((err) => {
        say("The bot could not load in this browser.");
        handlePromise = null;
        throw err;
      });
    }
    return handlePromise;
  }

  // The inbox page, opened from the shop page, uses the shop page's copy of the bot,
  // so both see the same chats.
  function owner() {
    try { if (window.opener && window.opener.__rbRequest) return window.opener; } catch (e) { /* other origin */ }
    return window;
  }

  window.__rbRequest = async (method, path, query, headersJson, body, onStart, onChunk) => {
    const handle = await getHandle();
    return handle(method, path, query, headersJson, body, onStart, onChunk);
  };

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return realFetch(input, init);
    const headers = {};
    new Headers(init.headers || {}).forEach((v, k) => { headers[k] = v; });
    const encoder = new TextEncoder();
    let controller;
    const stream = new ReadableStream({ start(c) { controller = c; } });
    let started;
    const start = new Promise((ok) => { started = ok; });
    const run = owner().__rbRequest(
      (init.method || "GET").toUpperCase(), url.pathname, url.search.replace(/^\?/, ""),
      JSON.stringify(headers), init.body ? String(init.body) : "",
      (status, hdrs) => started([status, JSON.parse(hdrs)]),
      (chunk) => controller.enqueue(encoder.encode(chunk)),
    );
    Promise.resolve(run).then(() => controller.close(), (err) => { started([500, {}]); controller.error(err); });
    const [status, hdrs] = await start;
    const empty = status === 204 || status === 304;
    return new Response(empty ? null : stream, { status, headers: hdrs });
  };

  if (owner() === window) getHandle().catch(() => {});
})();
