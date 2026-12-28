"""Prueba los dos sistemas de verdad: compra, cruza, repite, apaga Odoo, y mira qué quedó en cada lado.

    python make_keys.py     (una sola vez)
    python try_circuit.py
    python try_circuit.py --keep --only accents twice

Arma un circuito aparte, de cero, y al final lo borra: no toca el de `start.py`, que puede estar prendido.
Tarda unos tres minutos. No corre con los tests de siempre, porque pide Docker.
"""

import argparse
import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal

import httpx

# Antes de importar lo demás: con estas variables, todo lo que sigue habla con el circuito aparte.
os.environ |= {
    "COMPOSE_PROJECT_NAME": "shop-erp-sync-try",
    "SHOP_PORT": "18080",
    "WAREHOUSE_PORT": "18069",
}

import start
from buy import SAMPLE_BUYER, Buyer, buy
from cross_order import address, clients, shop_url
from hub.errors import NoAnswer, Refused
from hub.orders import Crossed, NeedsPerson, carry
from hub.shop import ShopOrder

CATALOG = json.loads((start.HERE / "circuit" / "catalog.json").read_text("utf-8"))
PARTS: dict[str, Callable[["Circuit"], None]] = {}
# Uno de los 30 clientes que ya estaban en Odoo, con otros datos: los de Odoo no tienen que cambiar.
KNOWN = replace(
    SAMPLE_BUYER, first_name="Damián", last_name="O.", email="damian.oconnor@correo.test"
)


def part(work: Callable[["Circuit"], None]) -> Callable[["Circuit"], None]:
    PARTS[work.__name__] = work
    return work


def expect(ok: object, what: str) -> None:
    if not ok:
        raise AssertionError(what)


class Circuit:
    """Las manos: comprar en la tienda, y mirar lo que hay en Odoo."""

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
        fields = ("state", "amount_total", "partner_id", "partner_shipping_id", "note")
        found = self.find("sale.order", [["client_order_ref", "=", f"WEB-{order.id}"]], *fields)
        expect(len(found) == 1, f"hay {len(found)} pedidos WEB-{order.id}")
        return found[0]

    def free(self, code: str) -> float:
        [product] = self.find("product.product", [["default_code", "=", code]], "free_qty")
        return product["free_qty"]

    def count(self) -> dict[str, int]:
        models = ("sale.order", "sale.order.line", "res.partner", "stock.move")
        return {name: self.odoo.call(name, "search_count", domain=[]) for name in models}


# --- Las diez pruebas ------------------------------------------------------------------------


@part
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


@part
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


@part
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


@part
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


@part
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


@part
def only_in_the_shop(c: Circuit) -> None:
    """Un producto que el depósito no conoce va a una persona, y no deja nada en Odoo."""
    create = (
        "$p = new WC_Product_Simple(); $p->set_name('Mystery lamp'); $p->set_sku('LAMP-X');"
        " $p->set_regular_price('1000'); $p->save();"
    )
    wp = "php -d memory_limit=512M /usr/local/bin/wp"
    start.docker_compose(*start.in_shop(f'{wp} eval "{create.replace("$", chr(92) + "$")}"'))
    order, before = c.buy({"LAMP-X": 1, "COK-405": 1}), c.count()
    try:
        c.carry(order)
    except NeedsPerson as asked:
        expect((asked.reason, asked.facts) == ("unknown_code", {"codes": ["LAMP-X"]}), f"{asked}")
    else:
        raise AssertionError("lo cargó igual")
    expect(c.count() == before, f"había {before} y quedó {c.count()}")


@part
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


@part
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


@part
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


@part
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


# --- Correrlas --------------------------------------------------------------------------------


def run(names: list[str]) -> int:
    circuit, failed = Circuit(), 0
    for name in names:
        began = time.monotonic()
        try:
            PARTS[name](circuit)
        except Exception as error:  # noqa: BLE001 (que una rota no tape a las demás)
            failed += 1
            print(f"MAL   {name}: {type(error).__name__}: {error}", flush=True)
        else:
            print(
                f"bien  {name} ({time.monotonic() - began:.0f} s): {PARTS[name].__doc__}",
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
