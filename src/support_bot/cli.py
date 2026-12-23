"""Command line: run the web app, chat in the terminal, check language detection,
and run the evals."""

from __future__ import annotations

import asyncio
import os
from typing import Annotated

import typer

from .config import Settings
from .language import LANG_NAMES, detect

app = typer.Typer(help="Rang Bazaar bilingual support bot.", no_args_is_help=True)


def _settings(backend: str | None) -> Settings:
    if backend:
        os.environ["SB_BACKEND"] = backend
    return Settings()


@app.command()
def serve(
    host: str = "127.0.0.1",
    port: int = 8000,
    backend: Annotated[str | None, typer.Option(help="anthropic or demo")] = None,
) -> None:
    """Run the web app: the demo shop with the chat widget at /, the inbox at /agent."""
    import uvicorn

    from .api import create_app

    settings = _settings(backend)
    uvicorn.run(
        create_app(settings),
        host=host,
        port=port,
        proxy_headers=True,
        # None keeps uvicorn's default: its FORWARDED_ALLOW_IPS variable, else 127.0.0.1.
        forwarded_allow_ips=settings.forwarded_allow_ips or None,
    )


@app.command()
def chat(backend: Annotated[str | None, typer.Option(help="anthropic or demo")] = None) -> None:
    """Chat with the bot in this terminal. Type 'quit' to stop."""
    from .api import build_engine
    from .store import Store

    settings = _settings(backend)
    engine = build_engine(settings, Store(":memory:"))
    conv_id = engine.store.create_conversation()

    async def loop() -> None:
        while True:
            try:
                text = input("\nyou> ")
            except EOFError:
                return
            if text.strip().lower() in {"quit", "exit"}:
                return
            print("bot> ", end="", flush=True)
            async for ev in engine.respond(conv_id, text):
                if ev["type"] == "text":
                    print(ev["text"], end="", flush=True)
                elif ev["type"] == "tool":
                    print(f"[{ev['label']}] ", end="", flush=True)
                elif ev["type"] == "done":
                    cost = ev.get("cost_usd")
                    print(f"\n      ({LANG_NAMES[ev['language']]}, chat cost ${cost})")

    asyncio.run(loop())


@app.command()
def lang(text: str) -> None:
    """Show which language the detector sees in TEXT."""
    d = detect(text)
    typer.echo(f"{d.lang} ({LANG_NAMES[d.lang]}), confidence {d.confidence:.2f}")


@app.command("eval")
def run_eval(
    suite: Annotated[str, typer.Argument(help="language, retrieval, conversations or all")] = "all",
    backend: Annotated[
        str, typer.Option(help="demo (offline) or anthropic (live, costs money)")
    ] = "demo",
    report: Annotated[str | None, typer.Option(help="write a Markdown report here")] = None,
) -> None:
    """Run the evals and fail if any suite is under its threshold."""
    from .evals.run import main

    raise typer.Exit(main(suite, backend, report))
