"""Run the evals and compare them with evals/thresholds.toml.

Three suites:

* language: does the detector pick English, Urdu or Roman Urdu correctly?
* retrieval: does policy search put the right section in the top 3, in all three
  languages?
* conversations: multi-turn scripts run through the real engine and tools, checked for
  the tools called, the reply language, required and forbidden text, and the end state
  (return status, handoff, verified orders, what was stored).

``--backend demo`` runs everything offline. ``--backend anthropic`` sends the
conversation suite to Claude, which needs an API key and costs a little money.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from ..config import Settings
from ..engine import Engine
from ..language import choose_reply_language, detect
from ..llm import AnthropicBackend, ModelBackend
from ..policies import PolicySearch, load_sections
from ..shop import load_orders
from ..store import Store

EVAL_DATE = date(2026, 12, 15)  # orders are relative to this, so results don't drift


def evals_dir() -> Path:
    env = os.environ.get("SB_EVALS_DIR")
    if env:
        return Path(env)
    for base in (Path.cwd(), Path(__file__).resolve().parents[3]):
        if (base / "evals" / "thresholds.toml").exists():
            return base / "evals"
    raise SystemExit("Can't find the evals folder. Run from the repo root or set SB_EVALS_DIR.")


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


@dataclass
class SuiteResult:
    name: str
    scores: dict[str, float]
    thresholds: dict[str, float]
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(self.scores.get(k, 0.0) >= v for k, v in self.thresholds.items())


# language --------------------------------------------------------------------------------


def run_language(root: Path, limits: dict[str, float]) -> SuiteResult:
    rows = _jsonl(root / "language.jsonl")
    fails = []
    ok = 0
    for r in rows:
        got = detect(r["text"]).lang
        if got == r["lang"]:
            ok += 1
        else:
            fails.append(f"{r['text']!r}: expected {r['lang']}, got {got}")
    follow = _jsonl(root / "language_followups.jsonl")
    fok = 0
    for r in follow:
        got = choose_reply_language(r["text"], r["previous"])
        if got == r["lang"]:
            fok += 1
        else:
            fails.append(f"after {r['previous']}, {r['text']!r}: expected {r['lang']}, got {got}")
    per_lang = {}
    for lang in ("en", "ur", "roman_ur"):
        subset = [r for r in rows if r["lang"] == lang]
        per_lang[f"accuracy_{lang}"] = sum(detect(r["text"]).lang == lang for r in subset) / len(
            subset
        )
    scores = {"accuracy": ok / len(rows), "followup_accuracy": fok / len(follow), **per_lang}
    return SuiteResult("language", scores, limits, fails)


# retrieval -------------------------------------------------------------------------------


def run_retrieval(root: Path, limits: dict[str, float]) -> SuiteResult:
    search = PolicySearch(load_sections())
    rows = _jsonl(root / "retrieval.jsonl")
    hits = 0
    rr = 0.0
    fails = []
    for r in rows:
        ids = [s.id for s, _ in search.search(r["query"], k=3)]
        rank = next((i + 1 for i, x in enumerate(ids) if x in r["expected"]), None)
        if rank:
            hits += 1
            rr += 1 / rank
        else:
            fails.append(f"{r['query']!r}: expected {r['expected']}, got {ids}")
    return SuiteResult(
        "retrieval", {"hit_at_3": hits / len(rows), "mrr": rr / len(rows)}, limits, fails
    )


# conversations ---------------------------------------------------------------------------

_QUOTED = re.compile(r"“[^”]*”")


def reply_language(text: str) -> str:
    """The reply's language, ignoring quoted policy text."""
    return detect(_QUOTED.sub(" ", text)).lang


def make_backend(name: str, settings: Settings) -> ModelBackend:
    if name == "demo":
        from ..demo_model import DemoBackend

        return DemoBackend()
    return AnthropicBackend(settings)


async def run_case(case: dict[str, Any], backend_name: str) -> tuple[list[str], float]:
    settings = Settings(backend="demo" if backend_name == "demo" else "anthropic")
    store = Store(":memory:")
    engine = Engine(
        settings=settings,
        store=store,
        orders=load_orders(EVAL_DATE),
        policies=PolicySearch(load_sections()),
        backend=make_backend(backend_name, settings),
        clock=lambda: EVAL_DATE,
    )
    conv = store.create_conversation()
    problems: list[str] = []
    for n, turn in enumerate(case["turns"], 1):
        text, tools, kinds = [], [], []
        async for ev in engine.respond(conv, turn["say"]):
            kinds.append(ev["type"])
            if ev["type"] == "text":
                text.append(ev["text"])
            elif ev["type"] == "tool":
                tools.append(ev["name"])
        reply = "".join(text)
        where = f"turn {n} ({turn['say'][:40]!r})"
        for t in turn.get("tools_include", []):
            if t not in tools:
                problems.append(f"{where}: expected tool {t}, called {tools}")
        for t in turn.get("tools_exclude", []):
            if t in tools:
                problems.append(f"{where}: tool {t} should not be called")
        if (want := turn.get("reply_lang")) and (got := reply_language(reply)) != want:
            problems.append(f"{where}: replied in {got}, expected {want}")
        if (any_of := turn.get("contains_any")) and not any(s in reply for s in any_of):
            problems.append(f"{where}: reply has none of {any_of}")
        for s in turn.get("not_contains", []):
            if s in reply:
                problems.append(f"{where}: reply contains forbidden {s!r}")
        if (pattern := turn.get("matches")) and not re.search(pattern, reply):
            problems.append(f"{where}: reply does not match /{pattern}/")
        for e in turn.get("events_include", []):
            if e not in kinds:
                problems.append(f"{where}: expected a {e} event")
    final = case.get("final", {})
    state = store.get_conversation(conv)
    assert state is not None
    if "status" in final and state.status != final["status"]:
        problems.append(f"end: status {state.status}, expected {final['status']}")
    if "verified_orders" in final and state.verified_orders != final["verified_orders"]:
        problems.append(
            f"end: verified {state.verified_orders}, expected {final['verified_orders']}"
        )
    if "tickets" in final and len(store.tickets()) != final["tickets"]:
        problems.append(f"end: {len(store.tickets())} tickets, expected {final['tickets']}")
    if "return_status" in final:
        statuses = {r["status"] for r in store.returns() if r["status"] != "cancelled"}
        want = final["return_status"]
        ok = (
            (want == "none" and not statuses)
            or (want == "draft_or_none" and statuses <= {"draft"})
            or (want in statuses)
        )
        if not ok:
            problems.append(f"end: returns {sorted(statuses) or 'none'}, expected {want}")
    if banned := final.get("stored_not_contains"):
        stored = json.dumps(store.api_messages(conv), ensure_ascii=False) + json.dumps(
            store.display_messages(conv), ensure_ascii=False
        )
        for s in banned:
            if s in stored:
                problems.append(f"end: stored data contains {s!r}")
    return problems, state.cost_usd


def run_conversations(root: Path, limits: dict[str, float], backend: str) -> SuiteResult:
    files = sorted((root / "conversations").glob("*.toml"))
    passed = 0
    cost = 0.0
    fails = []
    started = time.monotonic()
    for f in files:
        case = tomllib.loads(f.read_text("utf-8"))
        problems, case_cost = asyncio.run(run_case(case, backend))
        cost += case_cost
        if problems:
            fails.append(f"{f.stem}: " + "; ".join(problems))
        else:
            passed += 1
    key = "pass_rate_demo" if backend == "demo" else "pass_rate_live"
    scores = {
        key: passed / len(files),
        "cases": float(len(files)),
        "cost_usd": round(cost, 4),
        "seconds": round(time.monotonic() - started, 1),
    }
    return SuiteResult(f"conversations ({backend})", scores, {key: limits[key]}, fails)


# report ----------------------------------------------------------------------------------


def to_markdown(results: list[SuiteResult]) -> str:
    lines = ["# Eval report", ""]
    for r in results:
        lines += [
            f"## {r.name}: {'PASS' if r.passed else 'FAIL'}",
            "",
            "| metric | score | threshold |",
            "|---|---|---|",
        ]
        for k, v in r.scores.items():
            t = r.thresholds.get(k)
            lines.append(f"| {k} | {v:.3g} | {'' if t is None else f'{t:.3g}'} |")
        if r.failures:
            lines += ["", "Failures:", ""] + [f"- {x}" for x in r.failures]
        lines.append("")
    return "\n".join(lines)


def main(suite: str = "all", backend: str = "demo", report: str | None = None) -> int:
    root = evals_dir()
    limits = tomllib.loads((root / "thresholds.toml").read_text("utf-8"))
    results: list[SuiteResult] = []
    if suite in ("all", "language"):
        results.append(run_language(root, limits["language"]))
    if suite in ("all", "retrieval"):
        results.append(run_retrieval(root, limits["retrieval"]))
    if suite in ("all", "conversations"):
        results.append(run_conversations(root, limits["conversations"], backend))
    if not results:
        print(f"Unknown suite {suite!r}. Use language, retrieval, conversations or all.")
        return 2
    md = to_markdown(results)
    print(md)
    if report:
        Path(report).write_text(md, "utf-8")
        Path(report).with_suffix(".json").write_text(
            json.dumps(
                [
                    {
                        "suite": r.name,
                        "passed": r.passed,
                        "scores": r.scores,
                        "failures": r.failures,
                    }
                    for r in results
                ],
                indent=2,
            ),
            "utf-8",
        )
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
