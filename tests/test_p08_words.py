"""Cada motivo por el que un pedido va a una persona tiene su frase, con todos sus datos."""

import re
from pathlib import Path

import pytest

import hub
from hub.words import (
    DETAILS,
    EVENTS,
    PRODUCT_SENTENCES,
    SENTENCES,
    STATES,
    how_long,
    tell,
    tell_event,
    tell_product,
)
from hub.worker import IN_ODOO, UNPAID

FACTS = {
    "not_simple": {"odd": ["coupon", "currency"]},
    "no_email": {},
    "unknown_code": {"codes": ["LAMP-X"]},
    "repeated_code": {"codes": ["SPK-1", "TNT-101"]},
    "two_customers": {"email": "ana@mail.test", "customers": ["Ana", "Ana N."]},
    "no_address": {},
    "changed_after_loading": {"order": "S00001", "changed": ["address", "lines"]},
    "changed_before_confirming": {"order": "S00001", "changed": ["address", "lines"]},
    "total_differs": {"order": "S00001", "shop": "10.00 ARS", "warehouse": "12.00 ARS"},
    "cancelled_in_warehouse": {"order": "S00001"},
    "already_shipped": {"order": "S00001"},
    "unpaid_after_loading": {"order": "S00001", "status": "on-hold"},
    "refunded": {"order": "S00001"},
    "gone_from_shop": {"order": "S00001"},
    "unknown_status": {"status": "in-the-oven"},
    "short_of_stock": {"order": "S00001", "codes": ["SPK-1", "TNT-101"]},
    "refused": {"system": "warehouse", "message": "HTTP 422 nope"},
    "gave_up": {"error": "warehouse: HTTP 500"},
    "changed_after_closing": {},
    "shipped_short": {"order": "S00001", "codes": ["SPK-1", "TNT-101"]},
    "repeated": {"orders": ["S00001", "S00002"]},
    "delivery_cancelled": {"order": "S00001"},
}
PRODUCT_FACTS = {
    "missing_in_warehouse": {},
    "missing_in_shop": {},
    "repeated_code": {"where": ["shop", "warehouse"]},
    "no_price": {},
    "shop_said_no": {"message": "nope"},
}


@pytest.mark.parametrize("reason", FACTS)
def test_the_sentence_has_every_fact(reason):
    said = tell(reason, FACTS[reason])
    for fact in FACTS[reason].values():
        for word in [fact] if isinstance(fact, str) else fact:
            assert DETAILS.get(word, word) in said
    assert not re.search(r"[{}\[\]]", said)


@pytest.mark.parametrize("reason", PRODUCT_FACTS)
def test_a_product_has_its_sentence_too(reason):
    facts = PRODUCT_FACTS[reason]
    said = tell_product("SPK-001", reason, facts)
    assert said.startswith("El producto SPK-001 ")
    for fact in facts.values():
        for word in [fact] if isinstance(fact, str) else fact:
            assert DETAILS.get(word, word) in said
    assert not re.search(r"[{}\[\]]", said)
    event = {"product": "SPK-001", "reason": reason, **facts}
    assert tell_event("product_needs_person", event) == said


def test_what_happened_to_a_product():
    change = {"product": "SPK-001", "before": "10", "after": "9"}
    assert "SPK-001" in tell_event("new_stock", change) and "10" in tell_event("new_stock", change)
    assert "9" in tell_event("new_price", change)
    assert "había nada" in tell_event("new_stock", change | {"before": ""})
    assert "9" in tell_event("offer_removed", change)
    closed = {"product": "SPK-001", "reason": "no_price", "note": "va mañana"}
    assert "SPK-001" in tell_event("product_closed", closed)
    assert "va mañana" in tell_event("product_closed", closed)
    assert "SPK-001" in tell_event("product_solved", {"product": "SPK-001", "reason": "no_price"})


@pytest.mark.parametrize("reason", ["refused", "gave_up"])
def test_it_may_be_in_the_warehouse_by_halves(reason):
    """Si se carga a mano sin mirar, puede quedar dos veces."""
    assert "WEB-" in tell(reason, FACTS[reason])


def test_every_reason_has_a_sentence():
    source = "".join(path.read_text("utf-8") for path in Path(hub.__path__[0]).glob("*.py"))
    used = set(re.findall(r'(?:NeedsPerson\(\s*|reason=)"(\w+)"', source))
    assert used == set(SENTENCES) == set(FACTS)
    assert set(PRODUCT_SENTENCES) == set(PRODUCT_FACTS)


def test_every_event_and_state_has_its_words():
    source = Path(hub.__path__[0], "notebook.py").read_text("utf-8")
    written = set(re.findall(r'_write\([^"\n]*"(\w+)"', source))
    assert written | {"new_stock", "new_price", "offer_removed"} == set(EVENTS)
    assert set(UNPAID.values()) | set(IN_ODOO.values()) | {"new", "by_hand", "shipped"} == set(
        STATES
    )


@pytest.mark.parametrize(
    ("seconds", "said"),
    [(0, "0 s"), (89, "89 s"), (90, "1 min"), (5399, "89 min"), (5400, "1 h"), (200000, "2 días")],
)
def test_how_long(seconds, said):
    assert how_long(seconds) == said
