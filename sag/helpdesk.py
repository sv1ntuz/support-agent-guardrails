"""In-memory helpdesk + billing mock.

Stands in for a real ticket system / billing API (WHMCS, Zendesk, ...). Every write goes
through a method here, so the executor never touches state directly and the log shows
exactly what an agent run would have changed.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path


class Helpdesk:
    def __init__(self, data: dict):
        self.data = copy.deepcopy(data)
        self.me: int = self.data["me"]
        self.log: list[str] = []

    @classmethod
    def load(cls, path: str | Path) -> "Helpdesk":
        return cls(json.loads(Path(path).read_text()))

    # ---------- reads ----------
    def ticket(self, tid: str) -> dict:
        return self.data["tickets"][tid]

    def tickets(self) -> dict[str, dict]:
        return self.data["tickets"]

    def service(self, sid: str) -> dict | None:
        return self.data["services"].get(str(sid))

    def client(self, cid: str) -> dict | None:
        return self.data["clients"].get(str(cid))

    def price(self, key: str) -> float:
        return float(self.data["prices"][key])

    def last_author(self, tid: str) -> str:
        m = self.ticket(tid)["messages"][-1]
        return "client" if m["from"] == "client" else f"staff:{m.get('admin')}"

    # ---------- writes ----------
    def reply(self, tid: str, text: str) -> None:
        t = self.ticket(tid)
        t["messages"].append({"from": "staff", "admin": self.me, "text": text})
        t["status"] = "Answered"
        self.log.append(f"{tid}: reply sent ({len(text)} chars)")

    def claim(self, tid: str) -> None:
        self.ticket(tid)["flag"] = self.me
        self.log.append(f"{tid}: assigned to me")

    def change_ip(self, sid: str) -> str:
        s = self.service(sid)
        a, b, c, d = s["ip"].split(".")
        s["ip"] = f"{a}.{b}.{c}.{(int(d) + 100) % 254 + 1}"
        self.log.append(f"service {sid}: IP changed -> {s['ip']}")
        return s["ip"]

    def charge(self, cid: str, amount: float) -> None:
        self.client(cid)["balance"] = round(self.client(cid)["balance"] - amount, 2)
        self.log.append(f"client {cid}: charged {amount:.2f}")

    def credit(self, cid: str, amount: float) -> None:
        self.client(cid)["balance"] = round(self.client(cid)["balance"] + amount, 2)
        self.log.append(f"client {cid}: credited {amount:.2f}")

    def extend(self, sid: str, days: int) -> str:
        s = self.service(sid)
        s["due"] = (dt.date.fromisoformat(s["due"]) + dt.timedelta(days=days)).isoformat()
        self.log.append(f"service {sid}: due date +{days}d -> {s['due']}")
        return s["due"]
