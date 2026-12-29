"""Qué hay que cambiar en la tienda para que muestre lo que hay en el depósito. Solo la cuenta.

Lo que se publica de un producto es lo que está libre en Odoo, menos lo que la tienda ya vendió y Odoo
todavía no sabe. Y a la tienda no se le manda ese número: se le manda la diferencia con el que tiene. Si
alguien compra mientras tanto, la tienda descuenta lo suyo y la cuenta sigue dando bien; con el número, se
pisaría esa venta.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

SHIPPING = "SHIPPING"  # el producto de Odoo que representa el envío: no está en la tienda
ALMOST = 1e-6  # Odoo guarda cantidades con decimales, y 3 puede venir como 2,9999999997

Problems = dict[str, tuple[str, dict]]  # por cada código, el motivo y sus datos


@dataclass(frozen=True)
class OnSale:
    """Un producto como está en la tienda."""

    id: int
    code: str
    stock: int | None  # `None`: la tienda no lo cuenta, vende sin límite
    price: Decimal | None  # el de lista, sin la oferta
    offer: bool


@dataclass(frozen=True)
class Kept:
    """El mismo producto, en el depósito."""

    code: str
    free: float  # sin reservar
    on_hand: float  # lo que hay, reservado o no
    promised: float  # todo lo que falta entregar, alcance o no
    price: Decimal
    counted: bool  # si el depósito le lleva la cuenta


@dataclass(frozen=True)
class Change:
    """Lo que hay que publicar de un producto. Lo que va en `None` queda como está."""

    product: OnSale
    add: int | None  # cuántas unidades sumar o, si es negativo, restar
    stock: int | None  # cuántas hay: solo para el que la tienda todavía no contaba
    price: Decimal | None  # y sin oferta


def compare(
    shop: list[OnSale], warehouse: list[Kept], sold: Counter[str]
) -> tuple[list[Change], Problems]:
    """Qué publicar, y qué productos tienen algo que resolver.

    `sold` son las unidades de cada código que la tienda vendió y Odoo todavía no confirmó.
    """
    if not warehouse:  # un depósito sin ningún producto no existe: algo contestó mal
        return [], {}
    on_sale, kept = defaultdict(list), defaultdict(list)
    for product in shop:
        if product.code:
            on_sale[product.code].append(product)
    for product in warehouse:
        if product.code != SHIPPING:
            kept[product.code].append(product)
    changes, problems = [], {}
    for code in sorted(on_sale.keys() | kept.keys()):
        here, there = on_sale[code], kept[code]
        if not there:
            problems[code] = ("missing_in_warehouse", {})
        elif not here:
            problems[code] = ("missing_in_shop", {})
        elif len(here) > 1 or len(there) > 1:
            where = [name for name, found in (("shop", here), ("warehouse", there)) if found[1:]]
            problems[code] = ("repeated_code", {"where": where})
        else:
            if there[0].price <= 0:
                problems[code] = ("no_price", {})
            if change := difference(here[0], there[0], sold[code]):
                changes.append(change)
    return changes, problems


def difference(here: OnSale, there: Kept, sold: int) -> Change | None:
    add = stock = price = None
    if there.counted:
        available = left(there, sold)
        if here.stock is None:
            stock = available
        elif here.stock != available:
            add = available - here.stock
    if there.price > 0 and (here.offer or here.price != there.price):
        price = there.price
    if (add, stock, price) == (None, None, None):
        return None
    return Change(here, add, stock, price)


def left(product: Kept, sold: int) -> int:
    """Cuántas unidades se pueden vender. Si se vendió más de lo que hay, lo libre no alcanza para
    saberlo: lo que entre primero va a los que ya compraron."""
    free = min(product.free, product.on_hand - product.promised)
    return max(math.floor(free + ALMOST) - sold, 0)
