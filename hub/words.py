"""Las frases para una persona. Los motivos viajan como un código con sus datos, y la frase se arma acá."""

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

NAMES = {
    "shop": "La tienda",
    "warehouse": "El depósito",
    # Lo que hace el hub cada tanto.
    "sweep": "El repaso de la tienda",
    "mirror": "La comparación del stock",
    "check": "El control de la noche",
}
LOOK_FIRST = (
    " Antes de cargarlo a mano, buscá en el depósito la referencia WEB- con su número:"
    " puede haber quedado por la mitad."
)
SENTENCES = {  # siguen a "El pedido 42 ..."
    # Lo que no se puede cargar.
    "not_simple": "tiene algo que no se pasa solo: {odd}.",
    "no_email": "no trae el mail del cliente.",
    "no_address": "no trae la calle o la ciudad de entrega.",
    "unknown_code": "trae códigos que el depósito no conoce: {codes}.",
    "repeated_code": "trae códigos que en el depósito están en más de un producto: {codes}.",
    "two_customers": "es de {email}, y en el depósito hay más de un cliente con ese mail: {customers}.",
    "total_differs": (
        "suma {shop} en la tienda y {warehouse} en el depósito."
        " Quedó cargado como {order}, sin confirmar."
    ),
    "unknown_status": "está en un estado que no conozco: {status}.",
    "changed_before_confirming": (
        "quedó en el depósito como {order}, sin confirmar, y ahora en la tienda es distinto: {changed}."
    ),
    "refused": (
        "no se pudo pasar, y con los mismos datos no va a andar: {system} dijo que no ({message})."
        + LOOK_FIRST
    ),
    "gave_up": "no se pudo pasar en un día de intentos. La última falla: {error}." + LOOK_FIRST,
    # Lo que ya estaba cargado.
    "short_of_stock": "está cargado como {order}, pero no alcanza el stock de {codes} para despacharlo.",
    "shipped_short": (
        "salió incompleto del depósito: de {order} no se mandó todo, y lo que falta ({codes}) se dio de"
        " baja. En la tienda sigue sin completar."
    ),
    "delivery_cancelled": (
        "está cargado como {order}, y en el depósito cancelaron su despacho: así no va a salir nunca."
    ),
    "repeated": (
        "está cargado a mano en el depósito, con su misma referencia: {orders}. No cargué ni cambié nada."
    ),
    "changed_after_loading": (
        "ya estaba cargado como {order}, y ahora en la tienda es distinto: {changed}. No toqué nada."
    ),
    "cancelled_in_warehouse": "ya estaba cargado como {order}, y en el depósito lo cancelaron.",
    "unpaid_after_loading": (
        "ya estaba cargado como {order}, y ahora en la tienda está sin pagar («{status}»)."
        " No toqué nada."
    ),
    "refunded": "se devolvió en la tienda, y en el depósito sigue cargado como {order}.",
    "gone_from_shop": "ya no está en la tienda, y en el depósito sigue cargado como {order}.",
    "already_shipped": "se canceló en la tienda, pero algo de {order} ya salió del depósito.",
    # Lo que ya había resuelto una persona.
    "changed_after_closing": "lo resolvió una persona, y después cambió en la tienda. No toqué nada.",
}
PRODUCT_SENTENCES = {  # siguen a "El producto SPK-001 ..."
    "missing_in_warehouse": "está en la tienda, y el depósito no lo conoce.",
    "missing_in_shop": "está en el depósito, y en la tienda no.",
    "repeated_code": (
        "tiene el código repetido en {where}, y no sé cuál es cuál."
        " No le toco el stock ni el precio."
    ),
    "no_price": "no tiene precio en el depósito. En la tienda queda el que tenía.",
    "shop_said_no": "cambió en el depósito, y la tienda no aceptó el cambio ({message}).",
}
DETAILS = {
    "coupon": "un cupón",
    "refund": "una devolución",
    "fee": "un cargo extra",
    "no_code": "un producto sin código",
    "uneven_price": "un renglón que no se puede dividir en un precio por unidad",
    "currency": "otra moneda",
    # Lo que puede haber cambiado.
    "address": "la dirección de entrega",
    "lines": "los productos, las cantidades o los precios",
    # Quién dijo que no.
    "shop": "la tienda",
    "warehouse": "el depósito",
}


def tell(reason: str, facts: dict) -> str:
    """El motivo, en criollo."""
    return fill(SENTENCES[reason], facts)


def tell_product(code: str, reason: str, facts: dict) -> str:
    """Lo mismo, con el motivo de un producto."""
    return f"El producto {code} {fill(PRODUCT_SENTENCES[reason], facts)}"


def fill(sentence: str, facts: dict) -> str:
    words = {
        name: ", ".join(DETAILS.get(word, word) for word in ([fact] if type(fact) is str else fact))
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


# --- El historial y los estados ---------------------------------------------------------------

STATES = {
    "new": "todavía no se cargó",
    "waiting_payment": "espera que se pague",
    "loaded": "está en el depósito",
    "shipped": "ya salió del depósito",
    "cancelled": "está cancelado en el depósito",
    "nothing": "no está pagado: no hay nada que cargar",
    "by_hand": "lo resolvió una persona",
}
EVENTS = {
    "solved": "ya no hace falta que lo mire nadie.",
    "closed": "lo cerró una persona: {note}",
    "again": "una persona pidió mirarlo de nuevo.",
    "needs_person": "lo tiene que mirar una persona: {sentence}",
    "failed": "falló ({error}). Se prueba de nuevo en {wait}.",
    "product_solved": "{product}: ya no hace falta que lo mire nadie.",
    "product_closed": "{product}: lo cerró una persona: {note}",
    "product_needs_person": "{sentence}",
    "new_stock": "{product}: en la tienda había {before} y ahora hay {after}.",
    "new_price": "{product}: en la tienda valía {before} y ahora vale {after}.",
    "offer_removed": "{product}: le saqué la oferta que tenía en la tienda. Vale {after}.",
    "system_down": "{name} no anda ({detail}). Los pedidos {orders}.",
    "system_up": "{name} volvió, después de {wait}.",
    "found_by_sweep": "El repaso encontró {orders} sin aviso.",
    "notices_turned_on": "La tienda había apagado sus avisos ({topics}). Los prendí.",
}


def how_long(seconds: float) -> str:
    """Un rato, en una sola unidad: "40 s", "3 min", "2 h" o "4 días"."""
    for size, unit in ((86400, "días"), (3600, "h"), (60, "min")):
        if seconds >= 1.5 * size:
            return f"{int(seconds / size)} {unit}"
    return f"{int(seconds)} s"


def state(name: str, sale: str | None = None) -> str:
    """En qué está un pedido, con su nombre en Odoo si ya lo tiene."""
    return f"{STATES[name]} ({sale})" if sale else STATES[name]


def tell_event(what: str, facts: dict) -> str:
    """Un renglón del historial. Si es un estado, es que el pedido pasó a él."""
    if what in STATES:
        return state(what, facts.get("sale")) + "."
    words = plain(facts)
    if what == "needs_person":
        return EVENTS[what].format(sentence=tell(words.pop("reason"), words))
    if what == "product_needs_person":
        code, reason = words.pop("product"), words.pop("reason")
        return EVENTS[what].format(sentence=tell_product(code, reason, words))
    if words.get("before") == "":  # la tienda no lo contaba, o no le habían puesto precio
        words["before"] = "nada"
    if "system" in facts:
        words["name"] = NAMES[facts["system"]]
        words["orders"] = "siguen pasando" if facts["system"] in MEANWHILE else "esperan"
    for name in ("seconds", "again_in"):
        if name in facts:
            words["wait"] = how_long(facts[name])
    if "topics" in facts:
        words["topics"] = ", ".join(facts["topics"])
    return EVENTS[what].format(**words)


# --- Los mails --------------------------------------------------------------------------------

LETTERS = {  # el asunto y el texto
    "system_down": (
        "{name} no anda",
        """{name} no anda desde el {since} ({detail}).

{meanwhile}{advice}""",
    ),
    "system_up": (
        "{name} volvió",
        "{name} volvió, después de {wait}. {line}",
    ),
    "cases": (
        "{how_many} para mirar",
        """{cases}

{board}""",
    ),
    "key": (
        "La clave de Odoo dura hasta el {expires}",
        """La clave con la que el hub entra al depósito dura hasta el {expires}.

Para sacar otra, corré python start.py. No hay que tocar nada más.""",
    ),
    "check": (
        "Control de la noche: {result}",
        "Comparé {orders} y {products} de los dos lados.{found}",
    ),
    "no_notebook": (
        "El hub no puede trabajar",
        """El hub no puede trabajar desde el {since} ({detail}). Lo más probable es que no ande su base.

No se pierde ningún pedido: cuando vuelva, repasa la tienda y encuentra los que faltan.

Para ver qué pasa, corré docker compose ps.""",
    ),
}
BOARD = (
    "Para ver todo, corré python board.py. Si algo ya lo resolviste a mano,"
    ' python board.py close NÚMERO "qué hiciste".'
)
ORDERS_WAIT = "Los pedidos no se pierden: quedan anotados y pasan solos cuando vuelva."
MEANWHILE = {  # la tienda y el depósito andan: qué se deja de hacer en cada caso
    "sweep": (
        "Los pedidos siguen pasando. Pero si se pierde un aviso de la tienda, ese pedido no se va a"
        " encontrar hasta que esto vuelva."
    ),
    "mirror": (
        "Los pedidos siguen pasando. Pero el stock y los precios de la tienda quedaron como estaban:"
        " puede vender algo que ya no hay."
    ),
    "check": (
        "Los pedidos, el stock y los precios siguen al día. Lo que falta es comparar todo, por si algo"
        " se escapó."
    ),
}
SEE_WHY = """

Para ver qué pasa, corré docker compose logs worker."""
NEW_KEY = """

No acepta la clave del hub. Para sacar otra, corré python start.py."""


def letter(kind: str, facts: dict, zone: str) -> tuple[str, str]:
    """El asunto y el texto de un mail."""
    words = plain(facts)
    if "system" in words:
        words["name"] = NAMES[words["system"]]
    if "since" in words:
        since = datetime.fromisoformat(words["since"]).astimezone(ZoneInfo(zone))
        words["since"] = f"{since:%d/%m a las %H:%M}"
    if kind == "system_down":
        no_key = words["system"] == "warehouse" and "HTTP 401" in words["detail"]
        words["meanwhile"] = MEANWHILE.get(words["system"], ORDERS_WAIT)
        words["advice"] = SEE_WHY if words["system"] in MEANWHILE else NEW_KEY if no_key else ""
    elif kind == "system_up":
        words["wait"] = how_long(words["seconds"])
        waiting = many(words["waiting"], "pedido")
        words["line"] = f"En la fila hay {waiting}." if words["waiting"] else "No esperaba nadie."
        if words["system"] in MEANWHILE:
            words["line"] = "Ya está al día."
    elif kind == "key":
        words["expires"] = f"{date.fromisoformat(words['expires']):%d/%m/%Y}"
    elif kind == "cases":
        how_many = len(words["cases"])
        words["how_many"] = "Hay algo" if how_many == 1 else f"Hay {how_many} cosas"
        words |= {"cases": tell_cases(words["cases"]), "board": BOARD}
    elif kind == "check":
        words |= tell_check(words)
    subject, body = LETTERS[kind]
    return subject.format(**words), body.format(**words)


def tell_check(found: dict) -> dict:
    """Qué dejó el control de la noche."""
    cases, parts = found["cases"], []
    if found["again"]:
        parts.append(f"Volví a mirar {many(found['again'], 'pedido')}, porque no coincidía todo.")
    if found["fixed"]:
        parts.append(f"Corregí en la tienda {many(found['fixed'], 'producto')}.")
    if cases:
        parts.append(f"Esto espera a una persona:\n\n{tell_cases(cases)}\n\n{BOARD}")
        result = f"{len(cases)} para mirar"
    else:
        result = "había diferencias" if parts else "todo igual"
        parts.append("No hay nada para mirar.")
    return {
        "result": result,
        "orders": many(found["orders"], "pedido"),
        "products": many(found["products"], "producto"),
        "found": "".join(f"\n\n{part}" for part in parts),
    }


def tell_cases(cases: list[dict]) -> str:
    """Un renglón por problema: si a varios pedidos les pasa lo mismo, van juntos."""
    same: dict[str, list[int]] = {}
    lines = []
    for case in cases:
        if case["product"]:
            lines.append(tell_product(case["product"], case["reason"], case["facts"]))
        else:
            same.setdefault(tell(case["reason"], case["facts"]), []).append(case["order"])
    for sentence, (first, *others) in same.items():
        rest = f" Les pasa lo mismo a estos: {', '.join(map(str, others))}." if others else ""
        lines.append(f"El pedido {first} {sentence}{rest}")
    return "\n".join(f"- {line}" for line in lines)


def many(how_many: int, thing: str) -> str:
    """ "1 pedido", "2 pedidos"."""
    return f"{how_many} {thing}{'' if how_many == 1 else 's'}"
