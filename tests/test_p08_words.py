"""Cada motivo por el que un pedido va a una persona tiene su frase, con todos sus datos y en los dos
idiomas."""

import re
from pathlib import Path
from string import Formatter
from types import ModuleType

import pytest

import hub
from hub import words_en, words_es
from hub.words import LANGUAGES, how_long, many, state, tell, tell_event, tell_product
from hub.words_es import DETAILS, EVENTS, PRODUCT_SENTENCES, SENTENCES, STATES
from hub.worker import IN_ODOO, UNPAID

SPANISH = re.compile(
    r"[áéíóúñ¿¡«»]|\b(?:pedidos?|tienda|clientes?|productos?|precio|mail de|está|quedó|para|los|las|una?)\b",
    re.IGNORECASE,
)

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


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("reason", FACTS)
def test_the_sentence_has_every_fact(reason, lang):
    said = tell(reason, FACTS[reason], lang)
    for fact in FACTS[reason].values():
        for word in [fact] if isinstance(fact, str) else fact:
            assert LANGUAGES[lang].DETAILS.get(word, word) in said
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
    first = change | {"before": ""}
    assert "no estaba anotado" in tell_event("new_stock", first)
    assert "no tenía precio" in tell_event("new_price", first)
    assert "nothing" not in tell_event("new_stock", first, "en")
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


# --- Los dos idiomas


def phrases(book: ModuleType) -> dict[str, str]:
    """Todas las frases de un idioma, cada una con su lugar."""
    found = {}

    def walk(place: str, value: object) -> None:
        if isinstance(value, str):
            found[place] = value
        elif isinstance(value, dict | tuple):
            pairs = value.items() if isinstance(value, dict) else enumerate(value)
            for name, inside in pairs:
                walk(f"{place}.{name}", inside)

    for name, value in vars(book).items():
        if name.isupper():
            walk(name, value)
    return found


def test_both_languages_have_the_same_phrases():
    assert phrases(words_es).keys() == phrases(words_en).keys()
    assert len(phrases(words_es)) > 80


def test_both_languages_use_the_same_facts():
    """Si una frase tuviera un dato de más, se rompería recién al mostrarla."""

    def holes(text: str) -> set:
        return {name for _, name, _, _ in Formatter().parse(text) if name is not None}

    spanish, english = phrases(words_es), phrases(words_en)
    assert {place: holes(text) for place, text in spanish.items()} == {
        place: holes(text) for place, text in english.items()
    }


def test_no_spanish_is_left_in_the_english_phrases():
    left = {place: text for place, text in phrases(words_en).items() if SPANISH.search(text)}
    assert left == {}


@pytest.mark.parametrize("reason", FACTS)
def test_every_reason_reads_well_in_english(reason):
    said = tell(reason, FACTS[reason], "en")
    assert not SPANISH.search(said) and said.endswith(".")


def test_an_order_and_a_product_in_english():
    assert state("loaded", "S00007", "en") == "is in the warehouse (S00007)"
    assert tell_event("loaded", {"sale": "S00007"}, "en") == "is in the warehouse (S00007)."
    assert tell_product("SPK-001", "no_price", {}, "en").startswith("Product SPK-001 ")
    up = tell_event("system_up", {"system": "warehouse", "seconds": 178}, "en")
    assert up == "The warehouse is back, after 2 min."
    new = {"product": "SPK-001", "before": "", "after": "9"}
    assert "no stock written down" in tell_event("new_stock", new, "en")


def test_plurals_in_english():
    assert many(1, "order", "en") == "1 order" and many(2, "order", "en") == "2 orders"
    assert many(1, "order") == "1 pedido" and many(2, "product") == "2 productos"
    assert how_long(3 * 86400, "en") == "3 days" and how_long(90, "en") == "1 min"


def test_what_the_sweep_found_is_counted():
    assert tell_event("found_by_sweep", {"orders": 1}) == "El repaso encontró 1 pedido sin aviso."
    said = tell_event("found_by_sweep", {"orders": 2}, "en")
    assert said == "The sweep found 2 orders without a notice."


def test_the_history_reads_well():
    odd = {"reason": "unknown_code", "codes": ["X"]}
    assert tell_event("needs_person", odd, "en") == (
        "a person has to look at it. It has codes that the warehouse does not know: X."
    )
    # Puede ser uno sin pagar o uno que el cliente canceló: la frase vale para los dos.
    assert "se canceló" in tell_event("nothing", {}) and "no está pago" in tell_event("nothing", {})
    assert "cancelled" in tell_event("nothing", {}, "en")
