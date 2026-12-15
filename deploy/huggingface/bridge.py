# Runs inside Pyodide. Serves the support bot's FastAPI app to the page without a
# server: the page's fetch calls for /api/... are handed to handle() below.
import json
import os
import sys

sys.path.insert(0, "/home/pyodide")
os.environ.update(
    {
        "SB_BACKEND": "demo",  # offline, rule-based stand-in for the model
        "SB_AGENT_TOKEN": "demo-token",  # safe here: every visitor has their own copy
        "SB_DB_PATH": ":memory:",
        "SB_RATE_LIMIT_PER_MINUTE": "60",
    }
)

import fastapi.concurrency  # noqa: E402
import fastapi.dependencies.utils  # noqa: E402
import fastapi.routing  # noqa: E402
import starlette.concurrency  # noqa: E402
import starlette.responses  # noqa: E402


# The browser has no threads, so run FastAPI's sync endpoints and dependencies inline.
async def _run_inline(func, *args, **kwargs):
    return func(*args, **kwargs)


async def _iterate_inline(iterator):
    for item in iterator:
        yield item


for _mod in (
    starlette.concurrency,
    fastapi.concurrency,
    fastapi.routing,
    fastapi.dependencies.utils,
):
    if hasattr(_mod, "run_in_threadpool"):
        _mod.run_in_threadpool = _run_inline
for _mod in (starlette.concurrency, starlette.responses):
    if hasattr(_mod, "iterate_in_threadpool"):
        _mod.iterate_in_threadpool = _iterate_inline

from support_bot.api import create_app  # noqa: E402
from support_bot.config import Settings  # noqa: E402

app = create_app(Settings())


async def handle(method, path, query, headers_json, body, on_start, on_chunk):
    payload = (body or "").encode("utf-8")
    headers = [(k.lower().encode(), str(v).encode()) for k, v in json.loads(headers_json).items()]
    headers.append((b"content-length", str(len(payload)).encode()))
    scope = {
        "type": "http",
        # spec 2.4 lets Starlette stream without a background disconnect listener
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": (query or "").encode(),
        "root_path": "",
        "headers": headers,
        "client": ("browser", 0),
        "server": ("browser", 443),
    }
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            hdrs = {k.decode(): v.decode() for k, v in message.get("headers", [])}
            on_start(message["status"], json.dumps(hdrs))
        elif message["type"] == "http.response.body":
            chunk = message.get("body", b"")
            if chunk:
                on_chunk(chunk.decode("utf-8", "replace"))

    await app(scope, receive, send)
