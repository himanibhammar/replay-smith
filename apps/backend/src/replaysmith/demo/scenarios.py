"""The demo scenarios. Both run on the clean derived reference app ``demo-shop-l`` (no seeded-bug gate, no annotation comments, single-commit workspace).

hb002 is the primary scenario (accepted 4 of 4 in pilot-1, no output-cap hit). hb004 is the second (accepted in pilot-1; shortest pipeline).
The classic DemoShop BUG-001 is NOT offered: its workspace carries the answer-bearing benchmark annotation and a bug-mode gate (the v4 problem)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class Scenario:
    id: str
    bug: str
    ticket_title: str
    har_rel: str
    note: str


SCENARIOS: Dict[str, Scenario] = {
    "hb002": Scenario("hb002", "HB-002", "Cannot add items to the cart after cancelling an order", "apps/backend/tests/fixtures/har/demoshopl_hb002.har",
                      "primary: clean workspace, held-out validation, accepted 4/4 in pilot-1 with no output-cap hit"),
    "hb004": Scenario("hb004", "HB-004", "Checkout is rejected after the session token is refreshed", "apps/backend/tests/fixtures/har/demoshopl_hb004.har",
                      "second: clean workspace, accepted in pilot-1 (2 of 4 attempts hit the 4,096 output cap), shortest analysis"),
}
