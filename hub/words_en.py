"""Las frases en inglés. `words_es.py` tiene las mismas, con los mismos nombres y los mismos datos."""

NAMES = {
    "shop": "The shop",
    "warehouse": "The warehouse",
    # Lo que hace el hub cada tanto.
    "sweep": "The sweep of the shop",
    "mirror": "The stock comparison",
    "check": "The nightly check",
}
LOOK_FIRST = (
    " Before entering it by hand, search the warehouse for the reference WEB- plus its number:"
    " it may be there already, half done."
)
SENTENCES = {  # siguen a "Order 42 ..."
    # Lo que no se puede cargar.
    "not_simple": "has something that cannot be carried over automatically: {odd}.",
    "no_email": "came without the customer's email.",
    "no_address": "came without the street or the city to deliver to.",
    "unknown_code": "has codes that the warehouse does not know: {codes}.",
    "repeated_code": "has codes that belong to more than one product in the warehouse: {codes}.",
    "two_customers": "is from {email}, and the warehouse has more than one customer with that email: {customers}.",
    "total_differs": (
        "adds up to {shop} in the shop and {warehouse} in the warehouse."
        " It was left there as {order}, not confirmed."
    ),
    "unknown_status": "is in a status that I do not know: {status}.",
    "changed_before_confirming": (
        "was left in the warehouse as {order}, not confirmed, and now it is different in the shop: {changed}."
    ),
    "refused": (
        "could not be carried over, and with the same data it never will: {system} said no ({message})."
        + LOOK_FIRST
    ),
    "gave_up": "could not be carried over after a whole day of tries. The last failure: {error}."
    + LOOK_FIRST,
    # Lo que ya estaba cargado.
    "short_of_stock": "is loaded as {order}, but there is not enough stock of {codes} to ship it.",
    "shipped_short": (
        "left the warehouse incomplete: part of {order} was not sent, and what is missing ({codes}) was"
        " given up. In the shop it is still not completed."
    ),
    "delivery_cancelled": (
        "is loaded as {order}, and its delivery was cancelled in the warehouse: like this, it will never"
        " leave."
    ),
    "repeated": (
        "was typed into the warehouse by hand, with its same reference: {orders}. I did not load or"
        " change anything."
    ),
    "changed_after_loading": (
        "was already loaded as {order}, and now it is different in the shop: {changed}. I did not touch"
        " anything."
    ),
    "cancelled_in_warehouse": "was already loaded as {order}, and somebody cancelled it in the warehouse.",
    "unpaid_after_loading": (
        "was already loaded as {order}, and now the shop has it as not paid (“{status}”)."
        " I did not touch anything."
    ),
    "refunded": "was refunded in the shop, and it is still loaded in the warehouse as {order}.",
    "gone_from_shop": "is no longer in the shop, and it is still loaded in the warehouse as {order}.",
    "already_shipped": "was cancelled in the shop, but part of {order} has already left the warehouse.",
    # Lo que ya había resuelto una persona.
    "changed_after_closing": (
        "was solved by a person, and it changed in the shop afterwards. I did not touch anything."
    ),
}
PRODUCT_SENTENCES = {  # siguen a "Product SPK-001 ..."
    "missing_in_warehouse": "is in the shop, and the warehouse does not know it.",
    "missing_in_shop": "is in the warehouse, and not in the shop.",
    "repeated_code": (
        "has its code repeated in {where}, and I cannot tell which is which."
        " I leave its stock and its price alone."
    ),
    "no_price": "has no price in the warehouse. The shop keeps the one it had.",
    "shop_said_no": "changed in the warehouse, and the shop did not accept the change ({message}).",
}
DETAILS = {
    "coupon": "a coupon",
    "refund": "a refund",
    "fee": "an extra charge",
    "no_code": "a product without a code",
    "uneven_price": "a line that cannot be split into a price per unit",
    "currency": "another currency",
    # Lo que puede haber cambiado.
    "address": "the delivery address",
    "lines": "the products, the quantities or the prices",
    # Quién dijo que no.
    "shop": "the shop",
    "warehouse": "the warehouse",
}
ORDER = "Order {order} {sentence}{others}"
OTHERS = " The same happens to these: {orders}."
PRODUCT = "Product {product} {sentence}"

# --- El historial y los estados ---------------------------------------------------------------

STATES = {
    "new": "is not loaded yet",
    "waiting_payment": "is waiting to be paid",
    "loaded": "is in the warehouse",
    "shipped": "has left the warehouse",
    "cancelled": "is cancelled in the warehouse",
    "nothing": "is not loaded: it is not paid, or it was cancelled in the shop",
    "by_hand": "was solved by a person",
}
EVENTS = {
    "solved": "nobody needs to look at it any more.",
    "closed": "a person closed it: {note}",
    "again": "a person asked to try it again.",
    "needs_person": "a person has to look at it. It {sentence}",
    "failed": "failed ({error}). It will be tried again in {wait}.",
    "product_solved": "{product}: nobody needs to look at it any more.",
    "product_closed": "{product}: a person closed it: {note}",
    "product_needs_person": "{sentence}",
    "new_stock": "{product}: the shop had {before} and now it has {after}.",
    "new_price": "{product}: in the shop it cost {before} and now it costs {after}.",
    "offer_removed": "{product}: I removed the sale price that it had in the shop. It costs {after}.",
    "system_down": "{name} is not working ({detail}). Orders {orders}.",
    "system_up": "{name} is back, after {wait}.",
    "found_by_sweep": "The sweep found {orders} without a notice.",
    "notices_turned_on": "The shop had turned off its notices ({topics}). I turned them on.",
}
FIRST = {  # la tienda no tenía ese dato
    "new_stock": "{product}: the shop had no stock written down, and now it has {after}.",
    "new_price": "{product}: it had no price in the shop, and now it costs {after}.",
}
ORDERS_MEANWHILE = {"go_on": "keep going through", "wait": "wait"}

ALERTS = {  # lo que no anda, en el tablero
    "never_worked": "nobody is working on the orders. start.py turns it on.",
    "nobody_works": "nobody has been working on the orders for {ago}. start.py turns it on.",
    "system_down": (
        "{name} has not been working for {ago} ({detail}). Orders wait, and go in by themselves when it"
        " is back."
    ),
    "key_expired": "the hub's key for Odoo expired, it lasts 90 days: start.py gets another one.",
    "failing": "something failed with {orders}. The hub will try again on its own in {ago}.",
    "never_swept": "the shop could not be swept yet.",
    "not_swept": "the shop has not been swept for {ago}.",
    "stock_never": "the stock cannot be taken to the shop yet: it may sell something that is gone.",
    "stock_stopped": (
        "the stock has not been taken to the shop for {ago}: it may sell something that is gone."
    ),
    "never_checked": "both sides have not been compared yet.",
    "not_checked": "the nightly check has not been done for {ago}.",
}
COMPARED = {  # lo que hizo el último control
    "both": "It compared {orders} and {products}",
    "again": ", looked again at {orders}",
    "fixed": ", corrected {products} in the shop",
}

THINGS = {"order": ("order", "orders"), "product": ("product", "products")}
UNITS = {"days": "days", "hours": "h", "minutes": "min", "seconds": "s"}

# --- Los mails --------------------------------------------------------------------------------

LETTERS = {  # el asunto y el texto
    "system_down": (
        "{name} is not working",
        """{name} has not been working since {since} ({detail}).

{meanwhile}{advice}""",
    ),
    "system_up": (
        "{name} is back",
        "{name} is back, after {wait}. {line}",
    ),
    "cases": (
        "{how_many} to look at",
        """{cases}

{board}""",
    ),
    "key": (
        "The Odoo key is good until {expires}",
        """The key that the hub uses to enter the warehouse is good until {expires}.

To get another one, run python start.py. Nothing else has to be changed.""",
    ),
    "check": (
        "Nightly check: {result}",
        "I compared {orders} and {products} on both sides.{found}",
    ),
    "no_notebook": (
        "The hub cannot work",
        """The hub has not been able to work since {since} ({detail}). Most likely its database is not working.

No order is lost: when it comes back, it sweeps the shop and finds the missing ones.

To see what is going on, run docker compose ps.""",
    ),
}
BOARD = "To see it and solve it: {page}"
ORDERS_WAIT = "Orders are not lost: they are written down, and go in by themselves when it is back."
MEANWHILE = {  # la tienda y el depósito andan: qué se deja de hacer en cada caso
    "sweep": (
        "Orders keep going through. But if a notice from the shop gets lost, that order will not be"
        " found until this is back."
    ),
    "mirror": (
        "Orders keep going through. But the stock and the prices in the shop stay as they were:"
        " it may sell something that is gone."
    ),
    "check": (
        "Orders, stock and prices are up to date. What is missing is comparing everything, in case"
        " something slipped through."
    ),
}
SEE_WHY = """

To see what is going on, run docker compose logs worker."""
NEW_KEY = """

It does not accept the hub's key. To get another one, run python start.py."""
SINCE = "%d %B at %H:%M"
EXPIRES = "%d %B %Y"
IN_LINE = {
    "some": "In line: {orders}.",
    "none": "Nobody was waiting.",
    "chore": "It is up to date.",
}
HOW_MANY = {"one": "Something", "more": "{count} things"}
CHECKED = {  # lo que hizo el control de la noche
    "again": "I looked again at {orders}, because not everything matched.",
    "fixed": "I corrected {products} in the shop.",
    "cases": "This is waiting for a person:\n\n{cases}\n\n{board}",
    "nothing": "There is nothing to look at.",
}
RESULTS = {
    "cases": "{count} to look at",
    "differences": "there were differences",
    "same": "everything matches",
}
