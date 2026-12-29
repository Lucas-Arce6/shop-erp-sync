"""El tablero del hub, en la terminal: qué pasó con cada pedido y qué tiene que mirar una persona.

    python board.py                  cómo viene la mano
    python board.py --watch          lo mismo, y se actualiza solo
    python board.py buy 3            compra tres pedidos de muestra en la tienda
    python board.py again 61         ya arreglé lo que faltaba: probá de nuevo
    python board.py again 61 --load  ya lo había cerrado, pero que lo cargue el hub
    python board.py close 61 "..."   ya lo resolví a mano, y de esta manera
    python board.py close SPK-001 "..."   lo mismo, con un producto
    python board.py check            hace ahora el control de la noche
    python board.py outage           apaga Odoo, compra, y lo vuelve a prender
    python board.py way-back         despacha y vende en Odoo, y la tienda se entera

Hace falta `start.py` antes.
"""

import argparse
import random
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from buy import SAMPLE_BUYER, buy
from hub.errors import Failed, NoAnswer, Refused, Trouble, ask
from hub.words import NAMES, how_long, many, state, tell, tell_event, tell_product
from local import dispatch, hub_url, sell_at_the_counter, shop_url
from start import StartProblem, docker_compose

QUIET = 120  # segundos sin una señal del que trabaja, para decir que no hay nadie
NO_SWEEP = 900  # lo mismo con el repaso, que va cada 5 minutos
NO_LOOK = 120  # con el stock, que se mira cada 15 segundos
NO_CHECK = 26 * 3600  # y con el control, que va una vez por noche
LINE = 8  # cuántos de los que esperan se nombran
PURCHASES = 5  # las del corte
PATIENCE = 120
CLEAR = "\x1b[H\x1b[J"

http = httpx.Client()


# --- Hablar con el hub ------------------------------------------------------------------------


def hub(method: str, path: str, **request: Any) -> dict:
    try:
        return ask("hub", http, method, f"{hub_url()}{path}", **request)
    except (NoAnswer, Failed) as trouble:
        raise SystemExit(
            f"El hub no contesta ({trouble.message}). Se prende con start.py."
        ) from None


def read_board() -> dict:
    return hub("GET", "/api/board")


# --- Lo que se ve -----------------------------------------------------------------------------


def ago(board: dict, moment: str) -> float:
    """Los segundos que pasaron, según el reloj del hub."""
    now, then = (datetime.fromisoformat(text) for text in (board["now"], moment))
    return (now - then).total_seconds()


def warnings(board: dict) -> list[str]:
    """Lo que no anda. Un tablero que solo muestra lo último parecería que está todo bien."""
    found = []
    seen = board["worker_seen"]
    if seen is None or ago(board, seen) > QUIET:
        since = f" desde hace {how_long(ago(board, seen))}" if seen else ""
        found.append(f"nadie está trabajando los pedidos{since}. Se prende con start.py.")
    for name, system in board["down"].items():
        found.append(
            f"{NAMES[name]} no anda desde hace {how_long(ago(board, system['since']))}"
            f" ({system['detail']}). Los pedidos esperan, y cuando vuelva entran solos."
        )
        if name == "warehouse" and "401" in system["detail"]:
            found.append("la clave del hub en Odoo venció, dura 90 días: start.py saca otra.")
    if board["last_sweep"] is None and seen:
        found.append("todavía no se pudo repasar la tienda.")
    elif seen and ago(board, board["last_sweep"]) > NO_SWEEP:
        since = how_long(ago(board, board["last_sweep"]))
        found.append(f"hace {since} que no se puede repasar la tienda.")
    if not seen or board["down"]:  # ya se sabe por qué no se hacen
        return found
    looked, check = board["looked"], board["last_check"]
    if looked is None or ago(board, looked) > NO_LOOK:
        since = f"hace {how_long(ago(board, looked))} que no" if looked else "todavía no"
        found.append(f"{since} se puede llevar el stock a la tienda: puede vender lo que no hay.")
    if check is None:
        found.append("todavía no se hizo el control de los dos lados.")
    elif ago(board, check["made"]) > NO_CHECK:
        since = how_long(ago(board, check["made"]))
        found.append(f"hace {since} que no se hace el control de la noche.")
    return found


def show(board: dict) -> str:
    lines = [f"OJO: {warning}" for warning in warnings(board)] or ["El hub anda bien."]
    if board["last_sweep"]:
        lines.append(
            f"Último repaso de la tienda: hace {how_long(ago(board, board['last_sweep']))}."
        )
    if check := board["last_check"]:
        lines.append(
            f"Último control: hace {how_long(ago(board, check['made']))}. {compared(check)}"
        )
    if waiting := board["waiting"]:
        names = ", ".join(f"#{row['order']}" for row in waiting[:LINE])
        more = f" y {len(waiting) - LINE} más" if len(waiting) > LINE else ""
        lines += ["", f"Esperan: {len(waiting)} ({names}{more})"]
    if board["orders"]:
        lines += ["", "Los últimos pedidos"]
        lines += [
            f"  #{row['order']}  {state(row['state'], row['sale'])}" for row in board["orders"]
        ]
    if board["cases"]:
        lines += ["", f"Para mirar: {len(board['cases'])}"]
    for case in board["cases"]:
        number = case["order"] or f'"{case["product"]}"'
        if case["product"]:
            lines.append(f"  {tell_product(case['product'], case['reason'], case['facts'])}")
        else:
            lines.append(f"  #{number}  {tell(case['reason'], case['facts'])}")
        # De un producto, si se arregló el hub se da cuenta solo. Y el otro ya es de una persona.
        if case["order"] and case["reason"] != "changed_after_closing":
            lines.append(f"       Si ya lo arreglaste:        board.py again {number}")
        lines.append(f'       Si lo resolviste a mano:    board.py close {number} "qué hiciste"')
    if board["recent"]:
        lines += ["", "Lo último"]
        lines += [f"  {told(row)}" for row in board["recent"]]
    return "\n".join(lines)


def compared(check: dict) -> str:
    """Lo que hizo el último control."""
    said = f"Comparó {many(check['orders'], 'pedido')} y {many(check['products'], 'producto')}"
    if check["again"]:
        said += f", volvió a mirar {many(check['again'], 'pedido')}"
    if check["fixed"]:
        said += f", corrigió {many(check['fixed'], 'producto')} en la tienda"
    return f"{said}."


def told(row: dict) -> str:
    """Un renglón del historial."""
    moment = datetime.fromisoformat(row["moment"]).astimezone()
    order = f"#{row['order']} " if row["order"] else ""
    return f"{moment:%d/%m %H:%M:%S}  {order}{tell_event(row['what'], row['facts'])}"


def watch() -> None:
    while True:
        print(f"{CLEAR}{show(read_board())}\n\n(Ctrl+C para salir)", flush=True)
        time.sleep(2)


# --- Lo que se puede pedir --------------------------------------------------------------------


def buy_a_sample() -> int:
    """Dos productos al azar, uno de cada uno, de los que tienen stock."""
    asked = {"stock_status": "instock", "per_page": 100}
    with httpx.Client() as shop:
        url = f"{shop_url()}/wp-json/wc/store/v1/products"
        products = ask("shop", shop, "GET", url, params=asked)
        items = {product["sku"]: 1 for product in random.sample(products, 2)}
        order_id = buy(shop_url(), items, "cod", SAMPLE_BUYER, shop)
    print(f"  Compré {' y '.join(items)}: es el pedido #{order_id} de la tienda.", flush=True)
    return order_id


def again(order_id: int, load: bool) -> None:
    try:
        hub("POST", f"/api/orders/{order_id}/again", json={"load": load})
    except Refused as refused:
        if refused.status == 409:
            raise SystemExit(
                f"El pedido {order_id} lo resolvió una persona. Si está en Odoo, dejalo así: el hub lo"
                f" cargaría otra vez. Si no está, pedíselo con: board.py again {order_id} --load"
            ) from None
        raise SystemExit(f"El hub no conoce el pedido {order_id}.") from None
    print(f"El pedido {order_id} se mira de nuevo ahora.")


def close(what: str, note: str) -> None:
    """Un pedido, por su número, o un producto, por su código."""
    # Un código también puede ser un número: es de un producto si está entre los que esperan.
    product = what in {case["product"] for case in read_board()["cases"]}
    if not product and not (what.isascii() and what.isdigit()):
        raise SystemExit(f"{what} no tiene nada para cerrar.")
    path = f"products/{quote(what, safe='')}" if product else f"orders/{what}"
    try:
        hub("POST", f"/api/{path}/close", json={"note": note})
    except Refused as refused:
        if refused.status == 422:
            raise SystemExit("Hace falta escribir, en un renglón, cómo se resolvió.") from None
        raise SystemExit(f"{what} no tiene nada para cerrar.") from None
    print(f"El {'producto' if product else 'pedido'} {what} queda como resuelto a mano.")


def check() -> None:
    """El control de la noche, ahora."""
    before = read_board()["last_check"]
    hub("POST", "/api/check")

    def done(board: dict) -> bool:
        return board["last_check"] != before

    board, _ = follow(done, last_seen(read_board()))
    print(compared(board["last_check"]))


def follow(done: Callable[[dict], bool], last: int) -> tuple[dict, int]:
    """Cuenta lo que va pasando hasta que se cumpla `done`. `last` es lo último que ya se contó."""
    for _ in range(PATIENCE):
        board = read_board()
        for row in reversed(board["recent"]):
            if row["id"] > last:
                print(f"  {told(row)}", flush=True)
                last = row["id"]
        if done(board):
            return board, last
        time.sleep(1)
    raise SystemExit(f"Pasaron {how_long(PATIENCE)} y no terminó. Mirá qué dice el tablero.")


def last_seen(board: dict) -> int:
    """El último renglón del historial: lo que sigue es nuevo."""
    return max((row["id"] for row in board["recent"]), default=0)


def ready_to_show() -> int:
    """Se fija que ande todo, y devuelve el último renglón del historial."""
    board = read_board()
    if problems := warnings(board):
        raise SystemExit("\n".join(["Antes de empezar tiene que andar todo:", *problems]))
    return last_seen(board)


def way_back() -> None:
    """Lo que pasa en Odoo se ve en la tienda: un despacho, y una venta por mostrador."""
    last = ready_to_show()
    bought = buy_a_sample()

    def reached(name: str) -> Callable[[dict], bool]:
        return lambda board: (bought, name) in {(r["order"], r["state"]) for r in board["orders"]}

    board, last = follow(reached("loaded"), last)
    [sale] = [row["sale"] for row in board["orders"] if row["order"] == bought]
    print(f"Lo despacho en Odoo ({sale}), como quien trabaja en el depósito...", flush=True)
    dispatch(sale)
    _, last = follow(reached("shipped"), last)
    print(f"En la tienda, el pedido #{bought} ya figura completado.")
    code = sell_at_the_counter()
    print(f"Vendo por mostrador 1 unidad de {code}, sin pasar por la tienda...", flush=True)

    def published(board: dict) -> bool:
        news = [row for row in board["recent"] if row["id"] > last and row["what"] == "new_stock"]
        return code in {row["facts"]["product"] for row in news}

    follow(published, last)
    print("La tienda ya no ofrece esa unidad.")


def outage() -> None:
    """Un corte de verdad: se apaga Odoo, entran compras, y al volver se pone al día solo."""
    last = ready_to_show()
    print("Apago el depósito (Odoo), y sigo comprando en la tienda.", flush=True)
    try:
        docker_compose("stop", "warehouse")
        bought = {buy_a_sample() for _ in range(PURCHASES)}

        def noted(board: dict) -> bool:
            return bool(board["down"]) and bought <= {row["order"] for row in board["waiting"]}

        _, last = follow(noted, last)
        print(f"Los {PURCHASES} esperan anotados. Prendo el depósito...", flush=True)
    finally:  # pase lo que pase, y también con Ctrl+C
        docker_compose("up", "-d", "--wait", "warehouse")

    def loaded(board: dict) -> bool:
        return bought <= {row["order"] for row in board["orders"] if row["state"] == "loaded"}

    board, _ = follow(loaded, last)
    print("Entraron todos:")
    for row in reversed(board["orders"]):
        if row["order"] in bought:
            print(f"  #{row['order']}  {state(row['state'], row['sale'])}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="El tablero del hub.")
    parser.add_argument("--watch", action="store_true", help="se actualiza solo")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("buy", help="compra pedidos de muestra en la tienda").add_argument(
        "count", nargs="?", type=int, default=1
    )
    retry = commands.add_parser("again", help="probar un pedido de nuevo")
    retry.add_argument("order", type=int)
    retry.add_argument("--load", action="store_true", help="aunque lo haya resuelto una persona")
    closing = commands.add_parser("close", help="cerrar uno que se resolvió a mano")
    closing.add_argument("what", help="el número de un pedido, o el código de un producto")
    closing.add_argument("note", help="cómo se resolvió")
    commands.add_parser("check", help="hace ahora el control de la noche")
    commands.add_parser("outage", help="apaga Odoo, compra, y lo vuelve a prender")
    commands.add_parser("way-back", help="despacha y vende en Odoo, y la tienda se entera")
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "buy":
                for _ in range(args.count):
                    buy_a_sample()
                print("En unos segundos se ven en el tablero, y en Odoo.")
            case "again":
                again(args.order, args.load)
            case "close":
                close(args.what, args.note)
            case "check":
                check()
            case "outage":
                outage()
            case "way-back":
                way_back()
            case _ if args.watch:
                watch()
            case _:
                print(show(read_board()))
    except StartProblem as problem:
        raise SystemExit(str(problem)) from None
    except Trouble as trouble:
        raise SystemExit(f"No pude comprar: {trouble}. ¿Corriste start.py?") from None


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
