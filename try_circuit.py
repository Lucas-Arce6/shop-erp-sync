"""Prueba todo de verdad: compra, apaga Odoo, su base y el hub, lo mata a la mitad, y mira qué quedó.

    python make_keys.py     (una sola vez)
    python try_circuit.py
    python try_circuit.py --keep --only by_itself outage

Arma un circuito aparte, de cero, y al final lo borra: no toca el de `start.py`, que puede estar prendido.
Con `--keep` lo deja, para mirarlo; pero algunas pruebas cuentan con uno sin usar y no salen dos veces.
No corre con los tests de siempre, porque pide Docker y tarda unos minutos.

Hay dos grupos. Las primeras diez llevan un pedido a mano, con el hub en pausa, para mirar ese paso solo.
En las demás el hub trabaja solo, se le apagan cosas, y se despacha y se vende en Odoo.
"""

import argparse
import json
import os
import random
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Self

import httpx

# Antes de importar lo demás: con estas variables, todo lo que sigue habla con el circuito aparte.
os.environ |= {
    "COMPOSE_PROJECT_NAME": "shop-erp-sync-try",
    "SHOP_PORT": "18080",
    "WAREHOUSE_PORT": "18069",
    "HUB_PORT": "18090",
    "MAIL_PORT": "18025",
    "SWEEP_SECONDS": "20",
    "TELL_AFTER_SECONDS": "20",
}

import start
from buy import SAMPLE_BUYER, Buyer, buy
from hub.errors import NoAnswer, Refused, Trouble, ask, send
from hub.orders import Crossed, NeedsPerson, carry
from hub.shop import NOTICES, ORDERS, ShopOrder
from hub.worker import Config
from local import (
    address,
    as_admin,
    clients,
    deliveries,
    dispatch,
    hub_url,
    sell_at_the_counter,
    shop_url,
)

CATALOG = json.loads((start.HERE / "circuit" / "catalog.json").read_text("utf-8"))
WP = "php -d memory_limit=512M /usr/local/bin/wp"
HUB = ("worker", "clock")  # lo que hay que parar para que nadie toque los pedidos


@dataclass(frozen=True)
class Part:
    work: Callable[["Circuit"], None]
    by_hand: bool  # con el hub en pausa


PARTS: dict[str, Part] = {}
# Uno de los 30 clientes que ya estaban en Odoo, con otros datos: los de Odoo no tienen que cambiar.
KNOWN = replace(
    SAMPLE_BUYER, first_name="Damián", last_name="O.", email="damian.oconnor@correo.test"
)


def part(work: Callable[["Circuit"], None]) -> Callable[["Circuit"], None]:
    """Una prueba con el hub trabajando."""
    PARTS[work.__name__] = Part(work, by_hand=False)
    return work


def by_hand(work: Callable[["Circuit"], None]) -> Callable[["Circuit"], None]:
    PARTS[work.__name__] = Part(work, by_hand=True)
    return work


def expect(ok: object, what: str) -> None:
    if not ok:
        raise AssertionError(what)


# --- Leer el tablero --------------------------------------------------------------------------


def ids(orders: list[ShopOrder]) -> set[int]:
    return {order.id for order in orders}


def waiting(board: dict) -> set[int]:
    return {row["order"] for row in board["waiting"]}


def cases(board: dict) -> set[int]:
    return {case["order"] for case in board["cases"]}


def failures(board: dict, orders: list[ShopOrder]) -> list[dict]:
    return [r for r in board["recent"] if r["what"] == "failed" and r["order"] in ids(orders)]


def last(board: dict) -> int:
    return max((row["id"] for row in board["recent"]), default=0)


def turned_on(board: dict, seen: int) -> bool:
    return any(r["what"] == "notices_turned_on" and r["id"] > seen for r in board["recent"])


def summary(board: dict) -> dict:
    states = {row["order"]: row["state"] for row in board["orders"]}
    reasons = {case["order"]: case["reason"] for case in board["cases"]}
    return {"down": board["down"], "waiting": waiting(board), "states": states, "cases": reasons}


class Circuit:
    """Las manos: comprar en la tienda, apagar cosas, y mirar lo que hay en Odoo y en el tablero."""

    def __init__(self):
        self.shop, self.odoo = clients()
        self.http = httpx.Client()

    def __enter__(self) -> Self:
        """Otro par de manos, con su propia conexión, para trabajar a la vez."""
        return self

    def __exit__(self, *_: object) -> None:
        self.http.close()

    def on_sale(self) -> dict[str, int]:
        """El stock de cada código, como lo ve quien compra."""
        found = self.shop.get("/wp-json/wc/v3/products", per_page="100")
        return {product["sku"]: product["stock_quantity"] for product in found}

    def products(self) -> tuple[dict[str, int], dict[str, float]]:
        """El stock de cada código, en la tienda y en Odoo."""
        in_shop = self.on_sale()
        in_odoo = self.find(
            "product.product", [["is_storable", "=", True]], "default_code", "free_qty"
        )
        return in_shop, {product["default_code"]: product["free_qty"] for product in in_odoo}

    def buy(
        self, items: dict[str, int], buyer: Buyer = SAMPLE_BUYER, how: str = "cod"
    ) -> ShopOrder:
        return self.shop.order(buy(shop_url(), items, how, buyer, self.http))

    def carry(self, order: ShopOrder) -> Crossed:
        return carry(order, self.odoo)

    def find(self, model: str, domain: list, *fields: str) -> list[dict]:
        return self.odoo.call(model, "search_read", domain=domain, fields=list(fields))

    def sale(self, order: ShopOrder) -> dict:
        """El pedido en Odoo, comprobando que haya uno solo."""
        fields = ("name", "state", "amount_total", "partner_id", "partner_shipping_id", "note")
        found = self.find("sale.order", [["client_order_ref", "=", f"WEB-{order.id}"]], *fields)
        expect(len(found) == 1, f"hay {len(found)} pedidos WEB-{order.id}")
        return found[0]

    def free(self, code: str) -> float:
        [product] = self.find("product.product", [["default_code", "=", code]], "free_qty")
        return product["free_qty"]

    def sales_of(self, order: ShopOrder) -> list[dict]:
        return self.find("sale.order", [["client_order_ref", "=", f"WEB-{order.id}"]], "state")

    def stuck_units(self) -> Counter[str]:
        """Lo que pagó alguien cuyo pedido no pudo entrar en Odoo, y espera a una persona."""
        units = Counter()
        waiting = cases(self.board())
        for order in self.shop.open_orders():
            reference = ["client_order_ref", "=", f"WEB-{order.id}"]
            if order.id in waiting and not self.find("sale.order", [reference], "state"):
                units.update(dict(order.units))
        return units

    def count(self) -> dict[str, int]:
        models = ("sale.order", "sale.order.line", "res.partner", "stock.move")
        return {name: self.odoo.call(name, "search_count", domain=[]) for name in models}

    # --- La tienda, como quien la administra

    def wordpress(self, code: str) -> str:
        """Corre unas líneas de PHP adentro de la tienda."""
        escaped = code.replace("$", chr(92) + "$")
        return start.docker_compose(*start.in_shop(f'{WP} eval "{escaped}"'))

    def new_in_the_shop(self, code: str) -> None:
        self.wordpress(
            f"$p = new WC_Product_Simple(); $p->set_name('Mystery lamp'); $p->set_sku('{code}');"
            " $p->set_regular_price('1000'); $p->save();"
        )

    def to_the_trash(self, order: ShopOrder) -> None:
        self.wordpress(f"wc_get_order({order.id})->delete(false);")

    def change(self, order: ShopOrder, status: str) -> None:
        self.shop._send("PUT", f"{ORDERS}/{order.id}", json={"status": status})

    def in_shop(self, code: str) -> dict:
        """Un producto, como está en la tienda."""
        [product] = self.shop.get("/wp-json/wc/v3/products", sku=code)
        return product

    def status(self, order: ShopOrder) -> str:
        return self.shop.order(order.id).status

    def still_sold(self, order: ShopOrder, offered: int) -> None:
        """Odoo da por libre lo de este pedido, y alguien lo pagó: no se ofrece hasta que decidan."""
        [line] = order.lines
        time.sleep(17)  # otra mirada
        shown = self.in_shop(line.sku)["stock_quantity"]
        expect(shown == offered, f"ofrecía {offered}, y ahora {shown}")
        self.hub(f"/api/orders/{order.id}/close", note="le devolví la plata")
        self.shows(line.sku, offered + line.quantity)

    # --- Odoo, como quien trabaja en el depósito

    def dispatch(self, order: ShopOrder) -> None:
        """Lo despacha: la mercadería sale."""
        dispatch(self.sale(order)["name"])

    def ship_some(self, order: ShopOrder, count: int, give_up: bool = False) -> None:
        """Salen `count` del único producto. El resto queda para otro envío o, con `give_up`, se da de
        baja."""
        [picking] = deliveries(self.sale(order)["name"])
        [move] = as_admin("stock.move", "search", [["picking_id", "=", picking]])
        as_admin("stock.move", "write", [move], {"quantity": count})
        no_question = {"skip_backorder": True}
        if give_up:
            no_question["picking_ids_not_to_backorder"] = [picking]
        as_admin("stock.picking", "button_validate", [picking], **no_question)

    # --- El hub

    def board(self) -> dict:
        return ask("hub", self.http, "GET", f"{hub_url()}/api/board")

    def hub(self, path: str, **body: str | bool) -> None:
        send("hub", self.http, "POST", f"{hub_url()}{path}", json=body)

    def shows(self, code: str, stock: int, seconds: float = 30) -> float:
        """Espera a que la tienda muestre ese stock, y dice cuánto tardó."""
        began, seen = time.monotonic(), None
        while (lasted := time.monotonic() - began) < seconds:
            if (seen := self.in_shop(code)["stock_quantity"]) == stock:
                return lasted
            time.sleep(0.5)
        raise AssertionError(f"a los {seconds} s la tienda dice {seen} de {code}, y no {stock}")

    def check(self) -> dict:
        """El control de la noche, ahora."""
        before = self.board()["last_check"]
        self.hub("/api/check")
        board = self.until(lambda board: board["last_check"] != before, "hizo el control")
        self.until(lambda board: not board["waiting"], "revisó lo que encontró")
        return board["last_check"]

    def mails(self, word: str) -> list[dict]:
        """Los que tienen esa palabra, del primero al último."""
        url = address("MAIL_PORT", "")
        found = self.http.get(f"{url}/api/v1/messages", params={"limit": 500}).json()["messages"]
        texts = [
            {"subject": row["Subject"]}
            | {"text": self.http.get(f"{url}/api/v1/message/{row['ID']}").json()["Text"]}
            for row in reversed(found)
        ]
        return [mail for mail in texts if word in mail["subject"] + mail["text"]]

    def until(self, ready: Callable[[dict], bool], what: str, seconds: float = 60) -> dict:
        """Espera a que el tablero diga eso."""
        began, seen = time.monotonic(), None
        while time.monotonic() - began < seconds:
            try:
                board = self.board()
            except Trouble as trouble:  # el hub se está prendiendo, o se quedó sin base
                seen = trouble
            else:
                if ready(board):
                    return board
                seen = summary(board)
            time.sleep(0.5)
        raise AssertionError(f"pasaron {seconds} s y no: {what}. Lo último: {seen}")

    def settled(self, orders: dict[int, str], what: str, seconds: float = 60) -> dict:
        """Espera a que esos pedidos queden así, sin nada pendiente."""

        def ready(board: dict) -> bool:
            states = {row["order"]: row["state"] for row in board["orders"]}
            busy = {row["order"] for row in board["waiting"]}
            return all(
                states.get(one) == state and one not in busy for one, state in orders.items()
            )

        return self.until(ready, what, seconds)

    def confirmed(self, orders: list[ShopOrder]) -> None:
        """Espera a que estén en Odoo, uno de cada uno. El tablero no sirve: muestra solo los últimos."""

        def ready(board: dict) -> bool:
            return not board["waiting"] and all(
                [sale["state"] for sale in self.sales_of(order)] == ["sale"] for order in orders
            )

        self.until(ready, "entraron", 90)

    def everything_works(self) -> None:
        self.until(lambda board: board["worker_seen"] and not board["down"], "anda todo", 90)


# --- Un pedido, llevado a mano ---------------------------------------------------------------


@by_hand
def accents(c: Circuit) -> None:
    """Una compra con ñ, acentos y apóstrofo llega entera, y el stock libre baja lo vendido."""
    before = {code: c.free(code) for code in ("TOL-606", "SLP-205")}
    order = c.buy({"TOL-606": 3, "SLP-205": 2})  # precios con centavos
    crossed = c.carry(order)
    expect(crossed.short == (), f"avisó que falta {crossed.short}")
    sale = c.sale(order)
    expect(sale["state"] == "sale", f"quedó en {sale['state']}")
    expect(Decimal(str(sale["amount_total"])) == order.total, f"suma {sale['amount_total']}")
    lines = c.find(
        "sale.order.line",
        [["order_id", "=", sale["id"]]],
        "product_id",
        "product_uom_qty",
        "price_unit",
    )
    got = {
        (
            line["product_id"][1].split("]")[0].strip("["),
            line["product_uom_qty"],
            line["price_unit"],
        )
        for line in lines
    }
    paid = {(line.sku, line.quantity, float(line.unit)) for line in order.lines}
    expect(got == paid | {("SHIPPING", 1, float(order.shipping))}, f"los renglones son {got}")
    expect(SAMPLE_BUYER.note in sale["note"], f"la nota del cliente quedó {sale['note']!r}")
    fields = ("name", "street", "city", "zip", "state_id", "country_id", "phone", "type")
    [place] = c.find("res.partner", [["id", "=", sale["partner_shipping_id"][0]]], *fields)
    buyer = SAMPLE_BUYER
    expect(
        place["name"] == f"{buyer.first_name} {buyer.last_name}", f"el nombre es {place['name']}"
    )
    expect(
        (place["street"], place["city"], place["zip"]) == (buyer.street, buyer.city, buyer.zip),
        f"la dirección es {place}",
    )
    expect("Córdoba" in place["state_id"][1], f"la provincia es {place['state_id']}")
    expect(place["type"] == "delivery" and place["phone"], "le falta el teléfono o el tipo")
    expect(c.free("TOL-606") == before["TOL-606"] - 3, "el stock de TOL-606 no bajó 3")
    expect(c.free("SLP-205") == before["SLP-205"] - 2, "el stock de SLP-205 no bajó 2")


@by_hand
def twice(c: Circuit) -> None:
    """Cruzarlo otra vez no agrega nada, y seis a la vez dejan uno solo."""
    order = c.buy({"COK-405": 1})
    first, before = c.carry(order), c.count()
    expect(c.carry(order) == first, "la segunda vez contestó otra cosa")
    expect(c.count() == before, f"había {before} y quedó {c.count()}")

    new = replace(SAMPLE_BUYER, email="seis.a.la.vez@correo.test")
    order = c.buy({"COK-405": 1, "CLO-804": 1}, new)
    with ThreadPoolExecutor(6) as pool:  # cada uno con su conexión, como seis programas distintos
        results = list(pool.map(lambda odoo: carry(order, odoo), [clients()[1] for _ in range(6)]))
    expect(len(set(results)) == 1, f"contestaron distinto: {results}")
    expect(c.sale(order)["state"] == "sale", "no quedó confirmado")
    after = c.count()
    added = {name: after[name] - before[name] for name in after}
    expected = {"sale.order": 1, "sale.order.line": 3, "res.partner": 2, "stock.move": 2}
    expect(added == expected, f"se agregó {added}")


@by_hand
def changed_in_the_shop(c: Circuit) -> None:
    """Corrigen la calle en la tienda después de cargarlo: no se da por bueno, va a una persona."""
    order = c.buy({"BAG-302": 1})
    c.carry(order)
    corrected = replace(order, address=replace(order.address, street="Belgrano 450"))
    try:
        c.carry(corrected)
    except NeedsPerson as asked:
        expect(asked.reason == "changed_after_loading", f"{asked}")
        expect(asked.facts["changed"] == ["address"], f"{asked}")
    else:
        raise AssertionError("dijo que estaba todo bien")


@by_hand
def pages(c: Circuit) -> None:
    """Después de comprar se abren las páginas del cliente: la de gracias y la de sus pedidos."""
    order = c.buy({"FUR-701": 1})
    own = {"Host": f"localhost:{os.environ['SHOP_PORT']}"}  # con otro nombre, la tienda redirige
    for page, piece in (
        (f"checkout/order-received/{order.id}/", "order-confirmation-status"),
        ("my-account/orders/", "woocommerce-form-login"),
    ):
        answer = c.http.get(f"{shop_url()}/{page}", headers=own, timeout=30)
        expect(answer.status_code == 200, f"/{page} contesta {answer.status_code}")
        # El 200 solo no alcanza: mal configurada, la tienda contesta la portada a cualquier dirección.
        expect(piece in answer.text, f"/{page} muestra otra página")


@by_hand
def same_mail(c: Circuit) -> None:
    """El mail con mayúsculas es el mismo cliente, y uno que ya estaba en Odoo no cambia."""
    new = replace(SAMPLE_BUYER, email="mayusculas@correo.test")
    loud = replace(new, email="Mayusculas@Correo.TEST")
    sales = []
    for buyer in (new, loud):
        order = c.buy({"LGT-507": 1}, buyer)
        c.carry(order)
        sales.append(c.sale(order))
    expect(sales[0]["partner_id"] == sales[1]["partner_id"], "quedaron dos clientes")

    fields = ("name", "email", "phone", "street", "city", "zip", "state_id", "write_date")
    known = [["email", "=", KNOWN.email]]
    before = c.find("res.partner", known, *fields)
    order = c.buy({"LGT-507": 1}, KNOWN)
    c.carry(order)
    expect(c.sale(order)["partner_id"][0] == before[0]["id"], "no usó el cliente que ya estaba")
    expect(c.find("res.partner", known, *fields) == before, "le cambió los datos")


@by_hand
def only_in_the_shop(c: Circuit) -> None:
    """Un producto que el depósito no conoce va a una persona, y no deja nada en Odoo."""
    c.new_in_the_shop("LAMP-X")
    order, before = c.buy({"LAMP-X": 1, "COK-405": 1}), c.count()
    try:
        c.carry(order)
    except NeedsPerson as asked:
        expect((asked.reason, asked.facts) == ("unknown_code", {"codes": ["LAMP-X"]}), f"{asked}")
    else:
        raise AssertionError("lo cargó igual")
    expect(c.count() == before, f"había {before} y quedó {c.count()}")


@by_hand
def sold_at_the_counter(c: Circuit) -> None:
    """El mostrador vende todo antes: el pedido web se confirma igual, y se avisa que falta."""
    code, left = "TNT-104", int(c.free("TNT-104"))
    order = c.buy({code: left, "COK-405": 1})  # la tienda todavía no se enteró
    sell_at_the_counter(code, left)
    crossed = c.carry(order)
    expect(crossed.short == (code,), f"avisó que falta {crossed.short}")
    expect(c.sale(order)["state"] == "sale", "no quedó confirmado")


@by_hand
def warehouse_off(c: Circuit) -> None:
    """Con Odoo apagado se sabe que no contesta. Se prende, y el mismo pedido cruza."""
    order = c.buy({"CLO-805": 1})
    start.docker_compose("stop", "warehouse")
    try:
        c.carry(order)
    except NoAnswer as trouble:
        expect(trouble.system == "warehouse", f"le echó la culpa a {trouble.system}")
    else:
        raise AssertionError("cruzó con Odoo apagado")
    finally:
        start.docker_compose("up", "-d", "--wait", "warehouse")
    c.carry(order)
    c.sale(order)


@by_hand
def start_again(c: Circuit) -> None:
    """Correr start.py de nuevo, aunque sea sobre uno viejo, no repite productos ni devuelve el stock."""
    c.carry(c.buy({"FUR-701": 1}))
    before, file = c.products(), start.keys_path()
    key = json.loads(file.read_text("utf-8"))
    file.write_text(json.dumps(key | {"setup": 2}), "utf-8")  # como si fuera de la etapa anterior
    start.main()
    expect(json.loads(file.read_text("utf-8"))["key"] != key["key"], "no completó lo que faltaba")
    expect(c.products() == before, "cambiaron los productos o su stock")
    first = {product["sku"]: product["stock"] for product in CATALOG}
    for name, stock in zip(("la tienda", "Odoo"), before, strict=True):
        expect(set(first) <= set(stock), f"faltan productos en {name}")
        expect(stock["FUR-701"] < first["FUR-701"], f"{name} no descontó la venta")


@by_hand
def locked_doors(c: Circuit) -> None:
    """La clave del hub no puede cambiar precios ni stock, y `admin` no entra con la clave de fábrica."""
    [product] = c.find("product.product", [["default_code", "=", "TNT-101"]], "product_tmpl_id")
    template, stock = product["product_tmpl_id"][0], {"product_id": product["id"], "location_id": 5}
    for model, method, ids, params in (
        ("product.template", "write", [template], {"vals": {"list_price": 1}}),
        ("product.template", "unlink", [template], {}),
        ("stock.quant", "create", [], {"vals_list": [stock | {"inventory_quantity": 999}]}),
        ("res.users", "create", [], {"vals_list": [{"name": "x", "login": "x"}]}),
    ):
        try:
            c.odoo.call(model, method, ids, **params)
        except Refused as refused:
            expect(refused.status == 403, f"{model}.{method} dio {refused.status}")
        else:
            raise AssertionError(f"lo dejó hacer {model}.{method}")
    url = address("WAREHOUSE_PORT", "") + "/web/session/authenticate"

    def enters(password: str) -> bool:
        login = {"params": {"db": "odoo", "login": "admin", "password": password}}
        return bool(c.http.post(url, json=login, timeout=30).json().get("result"))

    expect(not enters("admin"), "entró con la clave de fábrica")
    # Con la suya sí: si no, lo de arriba no probaría nada.
    own = start.read_keys(start.HERE / ".env")["WAREHOUSE_ADMIN_PASSWORD"]
    expect(enters(own), "no entra ni con la suya")


# --- El hub, solo ----------------------------------------------------------------------------


@part
def the_page(c: Circuit) -> None:
    """La página abre con todos sus archivos, y el tablero dice qué se acaba de comprar."""
    page = c.http.get(f"{hub_url()}/")
    files = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text)
    expect(page.status_code == 200 and files, f"contesta {page.status_code}, con {files}")
    missing = [file for file in files if c.http.get(f"{hub_url()}{file}").status_code != 200]
    expect(not missing, f"le falta {missing}")
    order = c.buy({"SLP-205": 1})
    board = c.settled({order.id: "loaded"}, "llegó", 30)
    [row] = [row for row in board["orders"] if row["order"] == order.id]
    expect(row["item"] == "SLP-205", f"dice que se compró {row['item']}")
    # Si el repaso la encontró primero, la hora aparece recién con el aviso, que llega después.
    c.until(
        lambda board: any(row["noted"] for row in board["orders"] if row["order"] == order.id),
        "dice cuándo se compró",
    )


@part
def by_itself(c: Circuit) -> None:
    """Una compra llega sola en segundos, una vez, y el stock baja."""
    before, began = c.free("SLP-205"), time.monotonic()
    order = c.buy({"SLP-205": 2})
    c.settled({order.id: "loaded"}, "llegó", 20)
    expect(time.monotonic() - began < 20, "tardó más de 20 segundos")
    expect(c.sale(order)["state"] == "sale", "no quedó confirmado")
    expect(c.free("SLP-205") == before - 2, "el stock no bajó 2")


@part
def outage(c: Circuit) -> None:
    """Se apaga Odoo y se compra igual. Al volver entran todos, en orden, menos el que se canceló."""
    start.docker_compose("stop", "warehouse")
    try:
        orders = [c.buy({"COK-405": 1}) for _ in range(6)]
        c.change(orders[2], "cancelled")
        c.until(lambda board: "warehouse" in board["down"], "se dio cuenta")
        # Que lo prueben todo lo que quieran: a ningún pedido se le tiene que gastar un intento.
        c.until(lambda board: len(waiting(board) & ids(orders)) == 6, "los seis esperan")
    finally:
        start.docker_compose("up", "-d", "--wait", "warehouse")
    kept = [order for order in orders if order is not orders[2]]
    board = c.settled(
        {order.id: "loaded" for order in kept} | {orders[2].id: "nothing"}, "entraron"
    )
    names = [c.sale(order)["name"] for order in kept]
    expect(names == sorted(names), f"entraron en otro orden: {names}")
    expect(c.sales_of(orders[2]) == [], "cargó el cancelado")
    expect(not cases(board) & ids(orders), "mandó alguno a una persona")
    expect(not failures(board, orders), f"gastó intentos: {failures(board, orders)}")


@part
def database_off(c: Circuit) -> None:
    """Se apaga la base de los dos: Odoo contesta "no existe" a todo, y nadie paga por eso."""
    c.odoo.call("sale.order", "search_count", domain=[])
    start.docker_compose("stop", "db")
    try:
        orders = [c.buy({"COK-405": 1}) for _ in range(2)]
        time.sleep(12)  # que la tienda intente avisar, y el que trabaja, trabajar
    finally:
        start.docker_compose("up", "-d", "--wait", "db", "warehouse")
    board = c.settled({order.id: "loaded" for order in orders}, "entraron", 90)
    for order in orders:
        c.sale(order)
    expect(not cases(board) & ids(orders), "mandó alguno a una persona")


@part
def warehouse_database_off(c: Circuit) -> None:
    """Solo Odoo se queda sin base: contesta 404, y el hub entiende que es Odoo y no el pedido."""
    psql = ("exec", "-T", "db", "psql", "-U", "postgres", "-qc")
    start.docker_compose(*psql, "ALTER DATABASE odoo ALLOW_CONNECTIONS false")
    try:
        end = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'odoo'"
        start.docker_compose(*psql, end)
        orders = [c.buy({"COK-405": 1}) for _ in range(2)]
        board = c.until(lambda board: "warehouse" in board["down"], "se dio cuenta")
        c.until(lambda board: ids(orders) <= waiting(board), "los dos esperan")
    finally:
        start.docker_compose(*psql, "ALTER DATABASE odoo ALLOW_CONNECTIONS true")
    expect(not cases(board) & ids(orders), "mandó alguno a una persona")
    board = c.settled({order.id: "loaded" for order in orders}, "entraron")
    expect(not failures(board, orders), f"gastó intentos: {failures(board, orders)}")


@part
def hub_off(c: Circuit) -> None:
    """Con el hub apagado se compra, y otro va a la papelera. Nadie avisa: lo encuentra el repaso."""
    thrown = c.buy({"COK-405": 1})
    c.settled({thrown.id: "loaded"}, "llegó")
    start.docker_compose("stop", "hub", *HUB)
    try:
        orders = [c.buy({"COK-405": 1}) for _ in range(2)]
        c.to_the_trash(thrown)
        # Los avisos de esas compras se pierden del todo.
        c.wordpress("as_unschedule_all_actions('woocommerce_deliver_webhook_async');")
    finally:
        start.docker_compose("up", "-d", "--wait", "hub", *HUB)
    board = c.settled({order.id: "loaded" for order in orders}, "las encontró")
    found = [row for row in board["recent"] if row["what"] == "found_by_sweep"]
    expect(found, "no fue el repaso")
    c.until(lambda board: thrown.id in cases(board), "avisó del que está en la papelera")


@part
def killed_while_working(c: Circuit) -> None:
    """Diez compras, y se mata al que trabaja cuatro veces en el medio: diez pedidos y diez despachos."""
    start.docker_compose("stop", "worker")
    orders = [c.buy({"COK-405": 1, "TOL-606": 1}) for _ in range(10)]
    c.until(lambda board: ids(orders) <= waiting(board), "las diez esperan")
    before = c.count()
    try:
        for _ in range(4):
            start.docker_compose("up", "-d", "--no-deps", "worker")
            time.sleep(random.uniform(1.2, 2.5))
            start.docker_compose("kill", "worker")
    finally:
        start.docker_compose("up", "-d", "--no-deps", "worker")
    c.settled({order.id: "loaded" for order in orders}, "entraron")
    for order in orders:
        sale = c.sale(order)
        pickings = c.find("stock.picking", [["origin", "=", sale["name"]]], "state")
        expect(len(pickings) == 1, f"{sale['name']} tiene {len(pickings)} despachos")
    expect(c.count()["sale.order"] <= before["sale.order"] + 10, "hay pedidos de más")


@part
def cancelled(c: Circuit) -> None:
    """Cancelar en la tienda devuelve el stock. Si ya se despachó, lo mira una persona."""
    before = c.free("FUR-701")
    kept, sent = c.buy({"FUR-701": 1}), c.buy({"FUR-701": 1})
    c.settled({kept.id: "loaded", sent.id: "loaded"}, "llegaron")
    c.dispatch(sent)
    c.settled({sent.id: "shipped"}, "vio que salió")
    for order in (kept, sent):
        c.change(order, "cancelled")
    board = c.until(lambda board: sent.id in cases(board), "avisó del despachado")
    board = c.settled({kept.id: "cancelled", sent.id: "shipped"}, "canceló el otro")
    [case] = [case for case in board["cases"] if case["order"] == sent.id]
    expect(case["reason"] == "already_shipped", f"el motivo es {case['reason']}")
    expect(c.sale(kept)["state"] == "cancel" and c.sale(sent)["state"] == "sale", "tocó el otro")
    expect(c.free("FUR-701") == before - 1, "el stock no volvió")
    c.hub(f"/api/orders/{sent.id}/close", note="Lo devuelve el correo")
    expect(sent.id not in cases(c.board()), "no se cerró")


@part
def bank_transfer(c: Circuit) -> None:
    """Paga por transferencia: espera, y entra cuando la tienda la da por cobrada."""
    order = c.buy({"LGT-507": 1}, how="bacs")
    c.settled({order.id: "waiting_payment"}, "lo anotó")
    expect(c.sales_of(order) == [], "lo cargó sin cobrar")
    c.change(order, "processing")
    c.settled({order.id: "loaded"}, "entró al cobrarse")
    c.sale(order)


@part
def needs_a_person(c: Circuit) -> None:
    """Un código que Odoo no conoce no frena a los demás. Alguien lo cierra, se arrepiente, y entra."""
    c.new_in_the_shop("LAMP-Y")
    odd, fine = c.buy({"LAMP-Y": 1}), c.buy({"COK-405": 1})
    c.until(lambda board: odd.id in cases(board), "avisó")
    c.settled({fine.id: "loaded"}, "el otro siguió")
    c.hub(f"/api/orders/{odd.id}/close", note="Lo cargo a mano")
    try:
        c.hub(f"/api/orders/{odd.id}/again")
    except Refused as refused:
        expect(refused.status == 409, f"contestó {refused.status}")
    else:
        raise AssertionError("lo cargaría otra vez sin preguntar")
    c.hub(f"/api/orders/{odd.id}/again", load=True)
    c.until(lambda board: odd.id in cases(board), "volvió a avisar")
    values = {"name": "Mystery lamp", "default_code": "LAMP-Y", "type": "consu"}
    as_admin("product.product", "create", [values])
    c.hub(f"/api/orders/{odd.id}/again")
    board = c.settled({odd.id: "loaded"}, "entró")
    expect(odd.id not in cases(board), "el caso sigue abierto")
    c.sale(odd)


@part
def notices_off(c: Circuit) -> None:
    """La tienda se cansó de avisar y apagó sus avisos: el repaso los prende."""
    c.wordpress(
        "foreach (WC_Data_Store::load('webhook')->search_webhooks(array('limit' => -1)) as $id)"
        " { $n = wc_get_webhook($id); $n->set_status('disabled'); $n->save(); }"
    )
    seen = last(c.board())
    c.until(lambda board: turned_on(board, seen), "los prendió")
    states = {notice["status"] for notice in c.shop.get(NOTICES, per_page="100")}
    expect(states == {"active"}, f"quedaron en {states}")


@part
def trash_and_back(c: Circuit) -> None:
    """Un pedido a la papelera y de vuelta: avisa a una persona, y al volver se cierra solo."""
    order = c.buy({"LGT-507": 1})
    c.settled({order.id: "loaded"}, "llegó")
    c.to_the_trash(order)
    c.until(lambda board: order.id in cases(board), "avisó")
    c.wordpress(f"wc_get_order({order.id})->untrash();")
    c.until(lambda board: order.id not in cases(board), "se cerró al volver")
    c.sale(order)


@part
def false_notice(c: Circuit) -> None:
    """Un aviso sin la firma, o con una mala, no deja nada anotado."""
    before = {row["order"] for row in c.board()["orders"]}
    for headers in ({}, {"X-WC-Webhook-Signature": "bm8="}):
        try:
            url = f"{hub_url()}/shop/notices"
            send("hub", c.http, "POST", url, headers=headers, json={"id": 999999})
        except Refused as refused:
            expect(refused.status == 401, f"contestó {refused.status}")
        else:
            raise AssertionError("lo aceptó")
    expect({row["order"] for row in c.board()["orders"]} == before, "anotó algo")


# --- La vuelta: de Odoo a la tienda ----------------------------------------------------------


@part
def counter_sale(c: Circuit) -> None:
    """El mostrador vende dos: la tienda deja de ofrecerlas en menos de 30 segundos."""
    before = c.in_shop("TNT-106")["stock_quantity"]
    expect(before == c.free("TNT-106"), "no arrancaron iguales")
    sell_at_the_counter("TNT-106", 2)
    c.shows("TNT-106", before - 2)


@part
def new_price(c: Circuit) -> None:
    """Un precio cambia en Odoo y cambia en la tienda. Una oferta puesta en la tienda se va."""
    product = c.in_shop("TNT-107")
    c.shop._send("PUT", f"/wp-json/wc/v3/products/{product['id']}", json={"sale_price": "100"})
    ids = as_admin("product.product", "search", [["default_code", "=", "TNT-107"]])
    as_admin("product.product", "write", ids, {"list_price": 47999.99})
    began = time.monotonic()
    while c.in_shop("TNT-107")["price"] != "47999.99":
        expect(time.monotonic() - began < 30, f"quedó en {c.in_shop('TNT-107')['price']}")
        time.sleep(0.5)
    after = c.in_shop("TNT-107")
    expect((after["regular_price"], after["sale_price"]) == ("47999.99", ""), "quedó la oferta")
    expect(after["stock_quantity"] == product["stock_quantity"], "cambió el stock")


@part
def shipped(c: Circuit) -> None:
    """Se despacha en Odoo y se completa en la tienda. El stock no se mueve: ya estaba descontado."""
    order = c.buy({"SLP-207": 2})
    c.settled({order.id: "loaded"}, "llegó")
    before = c.in_shop("SLP-207")["stock_quantity"]
    c.dispatch(order)
    c.settled({order.id: "shipped"}, "vio que salió", 30)
    expect(c.status(order) == "completed", f"en la tienda está {c.status(order)}")
    time.sleep(16)  # otra mirada
    expect(c.in_shop("SLP-207")["stock_quantity"] == before, "se movió el stock")
    expect(c.free("SLP-207") == before, "no quedaron iguales")


@part
def in_two_parts(c: Circuit) -> None:
    """Sale una parte: el pedido espera. Sale el resto: se completa."""
    order = c.buy({"SLP-207": 3})
    c.settled({order.id: "loaded"}, "llegó")
    c.ship_some(order, 1)
    time.sleep(20)  # que lo mire al menos una vez
    expect(c.status(order) == "processing", "lo completó con una parte sin salir")
    expect(order.id not in cases(c.board()), "llamó a una persona, y no hacía falta")
    c.dispatch(order)
    c.settled({order.id: "shipped"}, "vio que salió el resto", 30)
    expect(c.status(order) == "completed", f"en la tienda está {c.status(order)}")


@part
def never_sent(c: Circuit) -> None:
    """Sale una parte y el resto se da de baja: Odoo dice "entregado", y no es cierto. Una persona."""
    order = c.buy({"SLP-207": 3})
    c.settled({order.id: "loaded"}, "llegó")
    c.ship_some(order, 2, give_up=True)
    board = c.until(lambda board: order.id in cases(board), "avisó")
    [case] = [case for case in board["cases"] if case["order"] == order.id]
    expect(case["reason"] == "shipped_short", f"el motivo es {case['reason']}")
    expect(case["facts"]["codes"] == ["SLP-207"], f"dice que faltan {case['facts']}")
    expect(c.status(order) == "processing", "lo completó igual")


@part
def cancelled_there(c: Circuit) -> None:
    """Lo cancelan en Odoo: en la tienda sigue cobrado, así que lo mira una persona."""
    order = c.buy({"SLP-208": 1})
    c.settled({order.id: "loaded"}, "llegó")
    offered = c.in_shop("SLP-208")["stock_quantity"]
    as_admin("sale.order", "action_cancel", [c.sale(order)["id"]])
    board = c.until(lambda board: order.id in cases(board), "avisó")
    [case] = [case for case in board["cases"] if case["order"] == order.id]
    expect(case["reason"] == "cancelled_in_warehouse", f"el motivo es {case['reason']}")
    expect(c.status(order) == "processing", "tocó el pedido de la tienda")
    c.still_sold(order, offered)


@part
def delivery_cancelled(c: Circuit) -> None:
    """Cancelan el despacho y no el pedido: Odoo no dice nada, y así no sale nunca. Una persona."""
    order = c.buy({"SLP-208": 2})
    c.settled({order.id: "loaded"}, "llegó")
    offered = c.in_shop("SLP-208")["stock_quantity"]
    as_admin("stock.picking", "action_cancel", deliveries(c.sale(order)["name"]))
    board = c.until(lambda board: order.id in cases(board), "avisó")
    [case] = [case for case in board["cases"] if case["order"] == order.id]
    expect(case["reason"] == "delivery_cancelled", f"el motivo es {case['reason']}")
    expect(c.status(order) == "processing", "tocó el pedido de la tienda")
    c.still_sold(order, offered)


class Till:
    """Anota cada venta con su hora, y se fija que la tienda nunca ofrezca de más ni de menos."""

    LATE = 40  # segundos que puede tardar en verse una venta de mostrador

    def __init__(self, circuit: Circuit, codes: list[str]):
        self.circuit = circuit
        stock = circuit.on_sale()
        self.start = {code: stock[code] for code in codes}
        self.sales: list[
            list
        ] = []  # código, unidades, si fue por mostrador, cuándo empezó y terminó

    def sell(self, code: str, count: int, counter: bool, work: Callable[[], object]) -> object:
        sale = [code, count, counter, time.monotonic(), None]
        self.sales.append(sale)
        made = work()
        sale[4] = time.monotonic()
        return made

    def look(self) -> str | None:
        """Una mirada a la tienda. Devuelve qué está mal."""
        began = time.monotonic()
        shows = self.circuit.on_sale()  # solo la tienda: Odoo está apagado un rato
        ended = time.monotonic()
        for code, start_with in self.start.items():
            mine = [sale for sale in list(self.sales) if sale[0] == code]
            sure = sum(
                count
                for _, count, counter, _, done in mine
                if done and done < began - (self.LATE if counter else 0)
            )
            maybe = sum(count for _, count, _, since, _ in mine if since < ended)
            if not start_with - maybe <= shows[code] <= start_with - sure:
                return f"{code}: muestra {shows[code]}, y tenía que estar entre" + (
                    f" {start_with - maybe} y {start_with - sure}"
                )
        return None


# Cuánto se puede estar sin mirar. Un stock mal publicado dura hasta la próxima mirada del hub: con la mitad
# de ese rato, alguna mirada lo agarra. No se cuentan las miradas, que dependen de la velocidad de la compu.
BLIND = Config().look / 2


def keep_looking(
    look: Callable[[], None],
    over: threading.Event,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Mira sin parar hasta `over`. Devuelve el rato más largo que pasó sin una mirada terminada."""
    blind, last = 0.0, now()
    while not over.is_set():
        look()
        blind, last = max(blind, now() - last), now()
        sleep(0.2)
    return blind


@part
def never_more_than_there_is(c: Circuit) -> None:
    """Un corte con compras y, al volver, mostrador y tienda a la vez: nunca se ofrece lo que no hay."""
    codes = ["CLO-804", "CLO-805", "TOL-605"]
    c.until(lambda board: not board["waiting"], "no queda nada de antes")
    for code in codes:
        c.shows(code, int(c.free(code)))
    till, wrong, over = Till(c, codes), [], threading.Event()

    def look() -> None:
        if problem := till.look():
            wrong.append(problem)

    def watch() -> float:
        with Circuit() as eyes:
            till.circuit = eyes
            return keep_looking(look, over)

    def buy_one(code: str, count: int = 1, how: str = "cod") -> ShopOrder:
        with Circuit() as hands:
            return till.sell(code, count, False, lambda: hands.buy({code: count}, how=how))

    watchers = ThreadPoolExecutor(1)
    watcher = watchers.submit(watch)
    try:
        start.docker_compose("stop", "warehouse")
        try:
            orders = [buy_one(code, 2) for code in codes]
            unpaid = [buy_one(code, 1, "bacs") for code in codes]
            c.change(orders[0], "completed")  # lo entregaron en mano, y Odoo no lo sabe
            c.until(lambda board: "warehouse" in board["down"], "se dio cuenta")
        finally:
            start.docker_compose("up", "-d", "--wait", "warehouse")
        with ThreadPoolExecutor(2) as pool:
            bought = pool.map(buy_one, codes * 3)
            for code in codes * 2:
                till.sell(code, 1, True, lambda code=code: sell_at_the_counter(code))
            orders += bought
        c.confirmed(orders)
        for order in unpaid:  # llegó la transferencia
            c.change(order, "processing")
        c.confirmed(unpaid)
        for code in codes:
            c.shows(code, int(c.free(code)), Till.LATE)
    finally:
        over.set()
        blind = watcher.result(30)  # si se rompió en el medio, no estuvo mirando
        watchers.shutdown()
    expect(not wrong, f"{len(wrong)} veces mal. La primera: {wrong[:1]}")
    expect(blind < BLIND, f"estuvo {blind:.1f} s sin mirar la tienda")
    for code in codes:
        sold = sum(count for name, count, *_ in till.sales if name == code)
        expect(c.free(code) == till.start[code] - sold, f"la cuenta de {code} no cierra")
    (in_shop, in_odoo), stuck = c.products(), c.stuck_units()
    first = [product["sku"] for product in CATALOG]
    different = {
        code: (in_shop[code], in_odoo[code], stuck[code])
        for code in first
        if in_shop[code] != max(in_odoo[code] - stuck[code], 0)
    }
    expect(not different, f"de los {len(first)} productos, no coinciden {different}")


@part
def the_night(c: Circuit) -> None:
    """Algo que nadie avisó: uno repetido a mano, uno borrado y un producto en un solo lado. Los tres."""
    twice, erased = c.buy({"LGT-501": 1}), c.buy({"LGT-501": 1})
    c.settled({twice.id: "loaded", erased.id: "loaded"}, "llegaron")
    c.check()
    before = {(case["order"], case["product"]) for case in c.board()["cases"]}

    copied = {"client_order_ref": f"WEB-{twice.id}"}
    [again] = as_admin("sale.order", "copy", [c.sale(twice)["id"]])
    as_admin("sale.order", "write", [again], copied)
    product = {"name": "Forgotten lamp", "default_code": "LAMP-N", "type": "consu"}
    as_admin("product.product", "create", [product | {"list_price": 10}])
    start.docker_compose("stop", "clock")  # sin el reloj, la tienda no avisa
    try:
        c.wordpress(f"wc_get_order({erased.id})->delete(true);")
        c.wordpress("as_unschedule_all_actions('woocommerce_deliver_webhook_async');")
    finally:
        start.docker_compose("up", "-d", "clock")
    time.sleep(20)
    now = {(case["order"], case["product"]) for case in c.board()["cases"]}
    expect(now == before, f"se enteró antes: {now - before}")

    found = c.check()
    expect(found["again"] == 2, f"mandó a revisar {found['again']}")
    reasons = {
        case["order"] or case["product"]: case["reason"]
        for case in c.board()["cases"]
        if (case["order"], case["product"]) not in before
    }
    expected = {twice.id: "repeated", erased.id: "gone_from_shop", "LAMP-N": "missing_in_shop"}
    expect(reasons == expected, f"encontró {reasons}")


@part
def letters(c: Circuit) -> None:
    """Un corte largo son dos mails, y tres pedidos con el mismo problema, uno."""
    down, up = len(c.mails("depósito no anda")), len(c.mails("depósito volvió"))
    start.docker_compose("stop", "warehouse")
    try:
        c.until(lambda board: "warehouse" in board["down"], "se dio cuenta")
        time.sleep(25)
        expect(len(c.mails("depósito no anda")) == down + 1, "no avisó del corte")
    finally:
        start.docker_compose("up", "-d", "--wait", "warehouse")
    c.everything_works()
    c.new_in_the_shop("LAMP-Z")
    orders = [c.buy({"LAMP-Z": 1}) for _ in range(3)]
    c.until(lambda board: ids(orders) <= cases(board), "los tres esperan a una persona")
    began = time.monotonic()
    while not (found := c.mails("LAMP-Z")):
        expect(time.monotonic() - began < 90, "no avisó de los pedidos")
        time.sleep(1)
    time.sleep(5)
    found = c.mails("LAMP-Z")
    expect(len(found) == 1, f"mandó {len(found)} mails por lo mismo")
    missing = [order.id for order in orders if str(order.id) not in found[0]["text"]]
    expect(not missing, f"el mail no nombra a {missing}")
    expect(len(c.mails("depósito volvió")) == up + 1, "no avisó que volvió")
    expect(len(c.mails("depósito no anda")) == down + 1, "avisó dos veces del mismo corte")


# --- Correrlas --------------------------------------------------------------------------------


def run(names: list[str]) -> int:
    circuit, failed = Circuit(), 0
    paused = None
    for name in sorted(names, key=lambda name: not PARTS[name].by_hand):  # primero, las de a mano
        if PARTS[name].by_hand != paused:
            paused = PARTS[name].by_hand
            start.docker_compose(*(("stop",) if paused else ("up", "-d", "--wait")), *HUB)
        began = time.monotonic()
        try:
            if not paused:
                circuit.everything_works()  # lo que apagó la anterior ya volvió
            PARTS[name].work(circuit)
        except Exception as error:  # noqa: BLE001 (que una rota no tape a las demás)
            failed += 1
            print(f"MAL   {name}: {type(error).__name__}: {error}", flush=True)
        else:
            print(
                f"bien  {name} ({time.monotonic() - began:.0f} s): {PARTS[name].work.__doc__}",
                flush=True,
            )
    print(f"\n{len(names) - failed} de {len(names)} pruebas bien.")
    return failed


def main() -> None:
    parser = argparse.ArgumentParser(description="Prueba la tienda y el depósito de verdad.")
    parser.add_argument("--only", nargs="+", choices=PARTS, default=list(PARTS))
    parser.add_argument("--keep", action="store_true", help="no borra el circuito al terminar")
    args = parser.parse_args()
    if not args.keep:
        start.docker_compose("down", "-v")  # por si quedó uno de una corrida cortada
    try:
        start.main()
        failed = run(args.only)
    finally:
        if not args.keep:
            start.docker_compose("down", "-v")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
