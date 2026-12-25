"""Runs an approved draft: re-check, act, fill placeholders, then reply.

Order matters: the action runs first and its real result is written into the reply.
If the action fails, the reply is not sent, so a client is never told "done" for
something that did not happen.
"""
from __future__ import annotations

from .guardrails import RunState, Verdict, action_key, check
from .helpdesk import Helpdesk


def execute(draft: dict, hd: Helpdesk, state: RunState, snapshot_len: int, dry: bool = False) -> Verdict:
    # re-check right before acting: the ticket may have changed while the model was thinking
    v = check(draft, hd, state, snapshot_len)
    if not v.ok or dry:
        return v
    tid, act, msg = draft["ticket"], draft.get("action"), draft["msg"]
    t = hd.ticket(tid)
    hd.claim(tid)
    values: dict[str, str] = {}
    try:
        if act:
            typ = act["type"]
            if typ == "ip_change":
                price = hd.price("ip_change")
                hd.charge(t["client"], price)
                values = {"ip": hd.change_ip(act["service"]), "price": f"{price:.2f}"}
            elif typ == "extend":
                values = {"date": hd.extend(act["service"], int(act["days"]))}
            elif typ == "credit":
                hd.credit(t["client"], float(act["amount"]))
                values = {"amount": f"{float(act['amount']):.2f}"}
            state.used[typ] = state.used.get(typ, 0) + 1
            state.done.add(action_key(tid, act))
    except Exception as e:  # noqa: BLE001 - any failure blocks the reply
        v.errors.append(f"action failed: {e}; reply NOT sent")
        return v
    for k, val in values.items():
        msg = msg.replace("{" + k + "}", val)
    hd.reply(tid, msg)
    return v
