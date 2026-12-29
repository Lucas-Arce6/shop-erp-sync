"""Las frases para una persona. Los motivos viajan como un código con sus datos, y la frase se arma acá,
en el idioma que se pida: `words_es.py` o `words_en.py`."""

from datetime import date, datetime
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

from hub import words_en, words_es

LANGUAGES: dict[str, ModuleType] = {"es": words_es, "en": words_en}


def tell(reason: str, facts: dict, lang: str = "es") -> str:
    """El motivo, en criollo."""
    book = LANGUAGES[lang]
    return fill(book.SENTENCES[reason], facts, book)


def tell_product(code: str, reason: str, facts: dict, lang: str = "es") -> str:
    """Lo mismo, con el motivo de un producto."""
    book = LANGUAGES[lang]
    sentence = fill(book.PRODUCT_SENTENCES[reason], facts, book)
    return book.PRODUCT.format(product=code, sentence=sentence)


def fill(sentence: str, facts: dict, book: ModuleType) -> str:
    words = {
        name: ", ".join(
            book.DETAILS.get(word, word) for word in ([fact] if type(fact) is str else fact)
        )
        for name, fact in plain(facts).items()
    }
    return sentence.format(**words)


def plain(fact: Any) -> Any:
    """Lo mismo, en un solo renglón y sin caracteres raros. Algunos datos los escribe un cliente: con un
    salto de línea podría inventar un renglón, y con otros, pintar la terminal."""
    if isinstance(fact, str):
        return "".join(letter for letter in " ".join(fact.split()) if letter.isprintable())
    if isinstance(fact, dict):
        return {name: plain(value) for name, value in fact.items()}
    return [plain(value) for value in fact] if isinstance(fact, list | tuple) else fact


def many(how_many: int, thing: str, lang: str = "es") -> str:
    """ "1 pedido", "2 pedidos". `thing` es "order" o "product"."""
    one, more = LANGUAGES[lang].THINGS[thing]
    return f"{how_many} {one if how_many == 1 else more}"


def how_long(seconds: float, lang: str = "es") -> str:
    """Un rato, en una sola unidad: "40 s", "3 min", "2 h" o "4 días"."""
    units = LANGUAGES[lang].UNITS
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 1.5 * size:
            return f"{int(seconds / size)} {units[unit]}"
    return f"{int(seconds)} {units['seconds']}"


# --- El historial y los estados ---------------------------------------------------------------


def state(name: str, sale: str | None = None, lang: str = "es") -> str:
    """En qué está un pedido, con su nombre en Odoo si ya lo tiene."""
    said = LANGUAGES[lang].STATES[name]
    return f"{said} ({sale})" if sale else said


def tell_event(what: str, facts: dict, lang: str = "es") -> str:
    """Un renglón del historial. Si es un estado, es que el pedido pasó a él."""
    book = LANGUAGES[lang]
    if what in book.STATES:
        return state(what, facts.get("sale"), lang) + "."
    words = plain(facts)
    if what == "needs_person":
        return book.EVENTS[what].format(sentence=tell(words.pop("reason"), words, lang))
    if what == "product_needs_person":
        code, reason = words.pop("product"), words.pop("reason")
        return book.EVENTS[what].format(sentence=tell_product(code, reason, words, lang))
    if words.get("before") == "":
        return book.FIRST[what].format(**words)
    if "system" in facts:
        words["name"] = book.NAMES[facts["system"]]
        go_on = facts["system"] in book.MEANWHILE
        words["orders"] = book.ORDERS_MEANWHILE["go_on" if go_on else "wait"]
    for name in ("seconds", "again_in"):
        if name in facts:
            words["wait"] = how_long(facts[name], lang)
    if what == "found_by_sweep":
        words["orders"] = many(facts["orders"], "order", lang)
    if "topics" in facts:
        words["topics"] = ", ".join(facts["topics"])
    return book.EVENTS[what].format(**words)


# --- El tablero -------------------------------------------------------------------------------


def tell_alert(what: str, facts: dict, lang: str = "es") -> str:
    """Algo que no anda, y desde cuándo."""
    book, words = LANGUAGES[lang], plain(facts)
    if "system" in facts:
        words["name"] = book.NAMES[facts["system"]]
    if "seconds" in facts:
        words["ago"] = how_long(facts["seconds"], lang)
    if "orders" in facts:
        words["orders"] = many(facts["orders"], "order", lang)
    return book.ALERTS[what].format(**words)


def tell_compared(check: dict, lang: str = "es") -> str:
    """Lo que hizo el último control."""
    said = LANGUAGES[lang].COMPARED
    text = said["both"].format(
        orders=many(check["orders"], "order", lang),
        products=many(check["products"], "product", lang),
    )
    if check["again"]:
        text += said["again"].format(orders=many(check["again"], "order", lang))
    if check["fixed"]:
        text += said["fixed"].format(products=many(check["fixed"], "product", lang))
    return f"{text}."


# --- Los mails --------------------------------------------------------------------------------


def letter(kind: str, facts: dict, zone: str, lang: str = "es", page: str = "") -> tuple[str, str]:
    """El asunto y el texto de un mail. `page` es la dirección del tablero."""
    book, words = LANGUAGES[lang], plain(facts)
    if "system" in words:
        words["name"] = book.NAMES[words["system"]]
    if "since" in words:
        since = datetime.fromisoformat(words["since"]).astimezone(ZoneInfo(zone))
        words["since"] = since.strftime(book.SINCE)
    if kind == "system_down":
        no_key = words["system"] == "warehouse" and "HTTP 401" in words["detail"]
        chore = words["system"] in book.MEANWHILE
        words["meanwhile"] = book.MEANWHILE.get(words["system"], book.ORDERS_WAIT)
        words["advice"] = book.SEE_WHY if chore else book.NEW_KEY if no_key else ""
    elif kind == "system_up":
        words["wait"] = how_long(words["seconds"], lang)
        chore = words["system"] in book.MEANWHILE
        line = book.IN_LINE["chore" if chore else "some" if words["waiting"] else "none"]
        words["line"] = line.format(orders=many(words["waiting"], "order", lang))
    elif kind == "key":
        words["expires"] = date.fromisoformat(words["expires"]).strftime(book.EXPIRES)
    elif kind == "cases":
        count = len(words["cases"])
        words["how_many"] = book.HOW_MANY["one" if count == 1 else "more"].format(count=count)
        words |= {"cases": tell_cases(words["cases"], lang), "board": book.BOARD.format(page=page)}
    elif kind == "check":
        words |= tell_check(words, lang, page)
    subject, body = book.LETTERS[kind]
    return subject.format(**words), body.format(**words)


def tell_check(found: dict, lang: str, page: str) -> dict:
    """Qué dejó el control de la noche."""
    book, cases, parts = LANGUAGES[lang], found["cases"], []
    if found["again"]:
        parts.append(book.CHECKED["again"].format(orders=many(found["again"], "order", lang)))
    if found["fixed"]:
        parts.append(book.CHECKED["fixed"].format(products=many(found["fixed"], "product", lang)))
    if cases:
        told = tell_cases(cases, lang)
        result = book.RESULTS["cases"].format(count=len(cases))
        board = book.BOARD.format(page=page)
        parts.append(book.CHECKED["cases"].format(cases=told, board=board))
    else:
        result = book.RESULTS["differences" if parts else "same"]
        parts.append(book.CHECKED["nothing"])
    return {
        "result": result,
        "orders": many(found["orders"], "order", lang),
        "products": many(found["products"], "product", lang),
        "found": "".join(f"\n\n{part}" for part in parts),
    }


def tell_cases(cases: list[dict], lang: str = "es") -> str:
    """Un renglón por problema: si a varios pedidos les pasa lo mismo, van juntos."""
    book = LANGUAGES[lang]
    same: dict[str, list[int]] = {}
    lines = []
    for case in cases:
        if case["product"]:
            lines.append(tell_product(case["product"], case["reason"], case["facts"], lang))
        else:
            same.setdefault(tell(case["reason"], case["facts"], lang), []).append(case["order"])
    for sentence, (first, *rest) in same.items():
        others = book.OTHERS.format(orders=", ".join(map(str, rest))) if rest else ""
        lines.append(book.ORDER.format(order=first, sentence=sentence, others=others))
    return "\n".join(f"- {line}" for line in lines)
