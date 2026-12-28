"""Prueba todo de verdad: compra, apaga Odoo, su base y el hub, lo mata a la mitad, y mira qué quedó.

    python make_keys.py     (una sola vez)
    python try_circuit.py
    python try_circuit.py --keep --only by_itself outage

Arma un circuito aparte, de cero, y al final lo borra: no toca el de `start.py`, que puede estar prendido.
Con `--keep` lo deja, para mirarlo; pero algunas pruebas cuentan con uno sin usar y no salen dos veces.
No corre con los tests de siempre, porque pide Docker y tarda unos minutos.

Hay dos grupos. Las primeras diez llevan un pedido a mano, con el hub en pausa, para mirar ese paso solo.
En las demás el hub trabaja solo, y se le apagan cosas.
"""

import argparse
import json
import os
import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from decimal import Decimal

import httpx

# Antes de importar lo demás: con estas variables, todo lo que sigue habla con el circuito aparte.
os.environ |= {
    "COMPOSE_PROJECT_NAME": "shop-erp-sync-try",
    "SHOP_PORT": "18080",
    "WAREHOUSE_PORT": "18069",
    "HUB_PORT": "18090",
    "SWEEP_SECONDS": "20",
}

import start
from buy import SAMPLE_BUYER, Buyer, buy
from hub.errors import NoAnswer, Refused, Trouble, ask, send
from hub.orders import Crossed, NeedsPerson, carry
from hub.shop import NOTICES, ORDERS, ShopOrder
from local import address, clients, hub_url, shop_url

CATALOG = json.loads((start.HERE / "circuit" / "catalog.json").read_text("utf-8"))
WP = "php -d memory_limit=512M /usr/local/bin/wp"
HUB = ("worker", "clock")  # lo que hay que parar para que nadie toque los pedidos


@dataclass(frozen=True)
class Part:
    work: Callable[["Circuit"], None]
    by_hand: bool  # con el hub en pausa


PARTS: dict[str, Part] = {}
NO_WIZARD = {"skip_sms": True, "skip_backorder": True}  # sin las preguntas de la pantalla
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

    def products(self) -> tuple[dict[str, int], dict[str, float]]:
        """El stock de cada código, en la tienda y en Odoo."""
        in_shop = self.shop.get("/wp-json/wc/v3/products", per_page="100")
        in_odoo = self.find(
            "product.product", [["is_storable", "=", True]], "default_code", "free_qty"
        )
        return (
            {product["sku"]: product["stock_quantity"] for product in in_shop},
            {product["default_code"]: product["free_qty"] for product in in_odoo},
        )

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

    # --- Odoo, como quien trabaja en el depósito

    def as_admin(self, model: str, method: str, ids: list[int], **context: object) -> object:
        """Lo mismo que apretar un botón en la pantalla de Odoo."""
        url = address("WAREHOUSE_PORT", "")
        password = start.read_keys(start.HERE / ".env")["WAREHOUSE_ADMIN_PASSWORD"]
        with httpx.Client(timeout=60) as web:
            login = {"params": {"db": "odoo", "login": "admin", "password": password}}
            web.post(f"{url}/web/session/authenticate", json=login).raise_for_status()
            call = {"model": model, "method": method, "args": [ids], "kwargs": {"context": context}}
            answer = web.post(f"{url}/web/dataset/call_kw", json={"params": call}).json()
        expect("error" not in answer, f"{model}.{method}: {answer.get('error')}")
        return answer["result"]

    def dispatch(self, order: ShopOrder) -> None:
        """Lo despacha: la mercadería sale."""
        domain = [["origin", "=", self.sale(order)["name"]], ["state", "!=", "done"]]
        found = self.find("stock.picking", domain, "state")
        self.as_admin("stock.picking", "button_validate", [row["id"] for row in found], **NO_WIZARD)

    # --- El hub

    def board(self) -> dict:
        return ask("hub", self.http, "GET", f"{hub_url()}/api/board")

    def hub(self, path: str, **body: str | bool) -> None:
        send("hub", self.http, "POST", f"{hub_url()}{path}", json=body)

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
    [product] = c.find("product.product", [["default_code", "=", code]], "name")
    [walk_in] = c.find("res.partner", [["email", "=", "zoe.aguirre@sur.test"]], "name")
    line = [0, 0, {"product_id": product["id"], "product_uom_qty": left}]
    values = {"partner_id": walk_in["id"], "order_line": [line]}
    [counter] = c.odoo.call("sale.order", "create", vals_list=[values])
    c.odoo.call("sale.order", "action_confirm", [counter])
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
    """Correr start.py de nuevo no repite productos ni devuelve el stock de lo vendido."""
    c.carry(c.buy({"FUR-701": 1}))
    before = c.products()
    start.main()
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
    for order in (kept, sent):
        c.change(order, "cancelled")
    board = c.until(lambda board: sent.id in cases(board), "avisó del despachado")
    board = c.settled({kept.id: "cancelled", sent.id: "loaded"}, "canceló el otro")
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
    c.as_admin("product.product", "create", [values])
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
