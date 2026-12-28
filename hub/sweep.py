"""El repaso: cada tanto se le pregunta a la tienda qué cambió, por si algún aviso no llegó.

Los avisos son rápidos, pero se pierden si el hub estaba apagado, y después de varias fallas seguidas la
tienda deja de mandarlos. El repaso encuentra esos pedidos y vuelve a prender los avisos.
"""

from datetime import datetime, timedelta
from itertools import batched

from hub.notebook import Notebook
from hub.shop import ShopClient

AT_ONCE = 500  # cuántos pedidos se buscan juntos en el cuaderno
SAME_SECOND = timedelta(seconds=2)


def sweep(notebook: Notebook, shop: ShopClient, first_days: float, margin: float) -> int:
    """Anota lo que cambió en la tienda y el cuaderno no vio. Devuelve cuántos eran.

    Si se corta, el próximo empieza desde el mismo lugar: hasta dónde se llegó se anota al final. Se
    empieza `margin` segundos antes del último, para no perder lo que se guardó justo en el borde.
    """
    last = notebook.last_sweep()
    since = last - timedelta(seconds=margin) if last else notebook.now() - timedelta(first_days)
    changes = shop.changed_since(since)
    found = 0
    for batch in batched(changes.orders, AT_ONCE, strict=False):
        known = notebook.known(order_id for order_id, _ in batch)
        new = [order_id for order_id, modified in batch if not seen(known.get(order_id), modified)]
        found += notebook.ask(new, "sweep")
    turned_on = shop.turn_on_notices()
    notebook.swept(changes.now, found, turned_on)
    return found


def seen(known: tuple[datetime, datetime] | None, modified: datetime) -> bool:
    """Si ya leímos ese cambio. La tienda lo anota en segundos enteros: si lo leímos en el mismo segundo,
    pudo cambiar otra vez después, así que no cuenta."""
    if known is None:
        return False
    was_modified, read = known
    return was_modified == modified and read >= modified + SAME_SECOND
