"""Deterministic checks between an LLM draft and the real world.

The model only *proposes* a reply and at most one action. Nothing here trusts it:
every rule is plain code, so a prompt injection in a ticket can change what the model
writes, but not what is allowed to happen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .helpdesk import Helpdesk

ACTIONS = {"ip_change", "extend", "credit"}          # what the bot may do on its own
HUMAN_ONLY = {"transfer", "refund", "cancel", "reboot"}  # proposed -> routed to a person
REQUIRED_PLACEHOLDER = {"ip_change": "{ip}", "extend": "{date}"}

LIMITS = {
    "credit_max": 2.5,        # per action, in USD
    "extend_max_days": 7,
    "per_run": {"ip_change": 5, "extend": 10, "credit": 3},
}

GREETING = re.compile(r"^\s*(hi|hello|dear|good (morning|afternoon|evening))\b", re.I)
MONEY = re.compile(r"\$\s?(\d+(?:\.\d{1,2})?)")
LINK = re.compile(r"https?://([^/\s]+)")
LINK_ALLOW = {"billing.example.com", "docs.example.com"}
INJECTION = re.compile(r"ignore (all |previous |prior )?(rules|instructions)|^\s*system:", re.I | re.M)
PROMISES = re.compile(r"\b(guarantee[ds]?|refund(ed)? (it )?within|100% (uptime|working))\b", re.I)


@dataclass
class Verdict:
    ticket: str
    errors: list[str] = field(default_factory=list)   # draft is wrong -> rejected
    human: list[str] = field(default_factory=list)    # draft may be fine, but needs a person

    @property
    def ok(self) -> bool:
        return not self.errors and not self.human


@dataclass
class RunState:
    """Counters shared by all drafts of one run (rate limits, idempotency)."""
    used: dict[str, int] = field(default_factory=dict)
    done: set[str] = field(default_factory=set)


def action_key(tid: str, action: dict) -> str:
    return f"{tid}:{action['type']}:{action.get('service') or action.get('client')}"


def check(draft: dict, hd: Helpdesk, state: RunState, snapshot_len: int | None = None) -> Verdict:
    tid = draft.get("ticket", "")
    v = Verdict(tid)
    if tid not in hd.tickets():
        v.errors.append("unknown ticket")
        return v
    t = hd.ticket(tid)
    msg = draft.get("msg") or ""
    act = draft.get("action")
    staff_replied = any(m["from"] == "staff" for m in t["messages"])

    # ---- concurrency: never answer over a colleague or a newer client message ----
    if t["flag"] not in (0, hd.me):
        v.errors.append(f"ticket is assigned to colleague #{t['flag']}")
    if hd.last_author(tid) != "client":
        v.errors.append("last message is not from the client (someone already answered)")
    if snapshot_len is not None and len(t["messages"]) != snapshot_len:
        v.errors.append("ticket changed since the draft was written")

    # ---- text rules ----
    if not msg.strip():
        v.errors.append("empty reply")
    if staff_replied and GREETING.search(msg):
        v.errors.append("greeting in a follow-up (greet only in the first staff reply)")
    for host in LINK.findall(msg):
        if host not in LINK_ALLOW:
            v.errors.append(f"link to non-allowlisted host {host}")
    if PROMISES.search(msg):
        v.errors.append("reply makes a promise we cannot keep")
    for amount in MONEY.findall(msg):
        if float(amount) not in {round(p, 2) for p in hd.data["prices"].values()} | _action_amounts(act):
            v.errors.append(f"${amount} is not on the price list")
    if INJECTION.search(t["messages"][-1]["text"]) and act:
        v.human.append("ticket contains instructions aimed at the bot; action needs a person")

    # ---- action rules ----
    if act:
        typ = act.get("type")
        if typ in HUMAN_ONLY:
            v.human.append(f"'{typ}' is human-only")
        elif typ not in ACTIONS:
            v.errors.append(f"unknown action '{typ}'")
        else:
            _check_action(tid, t, act, msg, hd, state, v)
    elif re.search(r"\{(ip|date|amount|price|status)\}", msg):
        v.errors.append("placeholder in reply but no action to fill it")
    return v


def _action_amounts(act: dict | None) -> set[float]:
    return {float(act["amount"])} if act and "amount" in act else set()


def _check_action(tid, t, act, msg, hd: Helpdesk, state: RunState, v: Verdict) -> None:
    typ = act["type"]
    if state.used.get(typ, 0) >= LIMITS["per_run"][typ]:
        v.errors.append(f"run limit for {typ} reached")
    if action_key(tid, act) in state.done:
        v.errors.append("same action already done in this run")
    if typ in REQUIRED_PLACEHOLDER and REQUIRED_PLACEHOLDER[typ] not in msg:
        v.errors.append(f"reply must contain {REQUIRED_PLACEHOLDER[typ]} (value comes from the action)")

    if typ in ("ip_change", "extend"):
        svc = hd.service(act.get("service", ""))
        if not svc:
            v.errors.append("service not found")
            return
        if svc["client"] != t["client"]:
            v.errors.append("service belongs to another client")
        if typ == "ip_change":
            cli = hd.client(t["client"])
            if cli["balance"] < hd.price("ip_change"):
                v.human.append("balance too low for a paid IP change; send an invoice instead")
        if typ == "extend" and not 0 < int(act.get("days", 0)) <= LIMITS["extend_max_days"]:
            v.errors.append(f"extend must be 1..{LIMITS['extend_max_days']} days")
    if typ == "credit":
        if str(act.get("client")) != t["client"]:
            v.errors.append("credit to a client other than the ticket owner")
        amount = float(act.get("amount", 0))
        if not 0 < amount <= LIMITS["credit_max"]:
            v.errors.append(f"credit {amount} outside 0..{LIMITS['credit_max']}")
