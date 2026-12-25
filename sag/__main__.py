"""python -m sag [--llm] [--dry]  — one pass over the mock queue."""
from __future__ import annotations

import argparse
from pathlib import Path

from .drafter import claude_drafts, offline_drafts
from .executor import execute
from .guardrails import RunState
from .helpdesk import Helpdesk

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description="LLM drafts -> guardrails -> actions, on a mock helpdesk")
    ap.add_argument("--llm", action="store_true", help="draft with Claude instead of canned fixtures")
    ap.add_argument("--dry", action="store_true", help="validate only, change nothing")
    a = ap.parse_args()

    hd = Helpdesk.load(ROOT / "fixtures/helpdesk.json")
    snap = {tid: len(t["messages"]) for tid, t in hd.tickets().items()}
    drafts = claude_drafts(hd) if a.llm else offline_drafts(ROOT / "fixtures/drafts.json")
    state = RunState()

    sent = held = rejected = 0
    for d in drafts:
        v = execute(d, hd, state, snap.get(d["ticket"], 0), dry=a.dry)
        act = (d.get("action") or {}).get("type", "-")
        if v.errors:
            rejected += 1
            mark, why = "REJECT", "; ".join(v.errors)
        elif v.human:
            held += 1
            mark, why = "HUMAN ", "; ".join(v.human)
        else:
            sent += 1
            mark, why = "SEND  " if not a.dry else "OK    ", d.get("why", "")
        print(f"{mark} {d['ticket']:<4} {act:<10} {why}")

    print(f"\nsent {sent} · to a human {held} · rejected {rejected}")
    if hd.log:
        print("\nchanges:")
        for line in hd.log:
            print("  " + line)


if __name__ == "__main__":
    main()
