"""Las frases para una persona. Los motivos viajan como un código con sus datos, y la frase se arma acá."""

NAMES = {"shop": "La tienda", "warehouse": "El depósito"}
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
    words = {
        name: ", ".join(DETAILS.get(word, word) for word in ([fact] if type(fact) is str else fact))
        for name, fact in facts.items()
    }
    return SENTENCES[reason].format(**words)


# --- El historial y los estados ---------------------------------------------------------------

STATES = {
    "new": "todavía no se cargó",
    "waiting_payment": "espera que se pague",
    "loaded": "está en el depósito",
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
    "system_down": "{name} no anda ({detail}). Los pedidos esperan.",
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
    words = dict(facts)
    if what == "needs_person":
        reason = words.pop("reason")
        return EVENTS[what].format(sentence=tell(reason, words))
    if "system" in facts:
        words["name"] = NAMES[facts["system"]]
    for name in ("seconds", "again_in"):
        if name in facts:
            words["wait"] = how_long(facts[name])
    if "topics" in facts:
        words["topics"] = ", ".join(facts["topics"])
    return EVENTS[what].format(**words)
