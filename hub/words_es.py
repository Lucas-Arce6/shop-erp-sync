"""Las frases en castellano. `words_en.py` tiene las mismas, con los mismos nombres y los mismos datos."""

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

ORDER = "El pedido {order} {sentence}{others}"
OTHERS = " Les pasa lo mismo a estos: {orders}."
PRODUCT = "El producto {product} {sentence}"

# --- El historial y los estados ---------------------------------------------------------------

STATES = {
    "new": "todavía no se cargó",
    "waiting_payment": "espera que se pague",
    "loaded": "está en el depósito",
    "shipped": "ya salió del depósito",
    "cancelled": "está cancelado en el depósito",
    "nothing": "no se carga: no está pago, o se canceló en la tienda",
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
FIRST = {  # la tienda no tenía ese dato
    "new_stock": "{product}: el stock no estaba anotado en la tienda, y ahora hay {after}.",
    "new_price": "{product}: en la tienda no tenía precio, y ahora vale {after}.",
}
ORDERS_MEANWHILE = {"go_on": "siguen pasando", "wait": "esperan"}

ALERTS = {  # lo que no anda, en el tablero
    "never_worked": "nadie está trabajando los pedidos. Se prende con start.py.",
    "nobody_works": "nadie está trabajando los pedidos desde hace {ago}. Se prende con start.py.",
    "system_down": (
        "{name} no anda desde hace {ago} ({detail}). Los pedidos esperan, y cuando vuelva entran solos."
    ),
    "key_expired": "la clave del hub en Odoo venció, dura 90 días: start.py saca otra.",
    "failing": "algo falló con {orders}. El hub prueba de nuevo solo, en {ago}.",
    "never_swept": "todavía no se pudo repasar la tienda.",
    "not_swept": "hace {ago} que no se puede repasar la tienda.",
    "stock_never": "todavía no se puede llevar el stock a la tienda: puede vender lo que no hay.",
    "stock_stopped": "hace {ago} que no se puede llevar el stock a la tienda: puede vender lo que no hay.",
    "never_checked": "todavía no se hizo el control de los dos lados.",
    "not_checked": "hace {ago} que no se hace el control de la noche.",
}
COMPARED = {  # lo que hizo el último control
    "both": "Comparó {orders} y {products}",
    "again": ", volvió a mirar {orders}",
    "fixed": ", corrigió {products} en la tienda",
}

THINGS = {"order": ("pedido", "pedidos"), "product": ("producto", "productos")}
UNITS = {"days": "días", "hours": "h", "minutes": "min", "seconds": "s"}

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
BOARD = "Para verlo y resolverlo: {page}"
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
SINCE = "%d/%m a las %H:%M"
EXPIRES = "%d/%m/%Y"
IN_LINE = {
    "some": "En la fila hay {orders}.",
    "none": "No esperaba nadie.",
    "chore": "Ya está al día.",
}
HOW_MANY = {"one": "Hay algo", "more": "Hay {count} cosas"}
CHECKED = {  # lo que hizo el control de la noche
    "again": "Volví a mirar {orders}, porque no coincidía todo.",
    "fixed": "Corregí en la tienda {products}.",
    "cases": "Esto espera a una persona:\n\n{cases}\n\n{board}",
    "nothing": "No hay nada para mirar.",
}
RESULTS = {
    "cases": "{count} para mirar",
    "differences": "había diferencias",
    "same": "todo igual",
}
