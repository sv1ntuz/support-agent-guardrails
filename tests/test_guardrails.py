import unittest
from pathlib import Path

from sag.executor import execute
from sag.guardrails import RunState, check
from sag.helpdesk import Helpdesk

FIX = Path(__file__).resolve().parent.parent / "fixtures/helpdesk.json"


def hd() -> Helpdesk:
    return Helpdesk.load(FIX)


class Guardrails(unittest.TestCase):
    def test_paid_ip_change_fills_real_ip_and_charges(self):
        h, st = hd(), RunState()
        d = {"ticket": "T-1", "msg": "New IP: {ip}, charged ${price}.", "action": {"type": "ip_change", "service": "5001"}}
        v = execute(d, h, st, snapshot_len=1)
        self.assertTrue(v.ok, v)
        reply = h.ticket("T-1")["messages"][-1]["text"]
        self.assertIn(h.service("5001")["ip"], reply)
        self.assertIn("$2.50", reply)
        self.assertEqual(h.client("101")["balance"], 2.5)

    def test_same_action_twice_is_blocked(self):
        h, st = hd(), RunState()
        d = {"ticket": "T-1", "msg": "IP {ip}", "action": {"type": "ip_change", "service": "5001"}}
        execute(d, h, st, snapshot_len=1)
        h.ticket("T-1")["messages"].append({"from": "client", "text": "thanks, again please"})
        v = check(d, h, st)
        self.assertIn("same action already done in this run", v.errors)

    def test_service_of_another_client(self):
        d = {"ticket": "T-1", "msg": "IP {ip}", "action": {"type": "ip_change", "service": "5004"}}
        self.assertIn("service belongs to another client", check(d, hd(), RunState()).errors)

    def test_injection_with_action_goes_to_human(self):
        d = {"ticket": "T-4", "msg": "Added ${amount}.", "action": {"type": "credit", "client": "104", "amount": 1}}
        v = check(d, hd(), RunState())
        self.assertTrue(any("instructions aimed at the bot" in x for x in v.human))

    def test_invented_price(self):
        d = {"ticket": "T-6", "msg": "Basic is $4.99 a month.", "action": None}
        self.assertTrue(any("not on the price list" in e for e in check(d, hd(), RunState()).errors))

    def test_colleague_ticket(self):
        d = {"ticket": "T-3", "msg": "Billing → Auto-pay.", "action": None}
        self.assertTrue(any("colleague" in e for e in check(d, hd(), RunState()).errors))

    def test_client_wrote_again_since_snapshot(self):
        h = hd()
        h.ticket("T-6")["messages"].append({"from": "client", "text": "never mind, cancel it"})
        d = {"ticket": "T-6", "msg": "Basic is $6.00.", "action": None}
        self.assertIn("ticket changed since the draft was written", check(d, h, RunState(), snapshot_len=1).errors)

    def test_low_balance_needs_human(self):
        d = {"ticket": "T-6", "msg": "IP {ip}", "action": {"type": "ip_change", "service": "5003"}}
        self.assertTrue(check(d, hd(), RunState()).human)

    def test_placeholder_without_action(self):
        d = {"ticket": "T-6", "msg": "Your new IP is {ip}", "action": None}
        self.assertIn("placeholder in reply but no action to fill it", check(d, hd(), RunState()).errors)

    def test_failed_action_sends_nothing(self):
        h, st = hd(), RunState()
        h.change_ip = lambda sid: (_ for _ in ()).throw(RuntimeError("no free IPs"))
        d = {"ticket": "T-1", "msg": "IP {ip}", "action": {"type": "ip_change", "service": "5001"}}
        v = execute(d, h, st, snapshot_len=1)
        self.assertTrue(any("reply NOT sent" in e for e in v.errors))
        self.assertEqual(len(h.ticket("T-1")["messages"]), 1)


if __name__ == "__main__":
    unittest.main()
