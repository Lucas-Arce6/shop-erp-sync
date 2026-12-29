"""El día de ventas del examen: quién compra qué y cuándo, y qué se rompe.

Sale entero de un número, la semilla. Con el mismo número, los tres conectores reciben el mismo día. Acá no
hay reloj ni red: es la lista de lo que va a pasar, con los segundos contados desde que abre la tienda.
"""

import random
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal, Self

from buy import Buyer

STREETS = ("Belgrano", "Los Ñires", "9 de Julio", "Av. San Martín", "Pasaje O'Higgins")
NAMES = ("Íñigo", "Lucía", "Nahuel", "Mercedes", "Joaquín", "Sofía", "Begoña", "Tomás")
SURNAMES = ("Núñez", "D'Angelo", "Peña", "Agüero", "Ibáñez", "Quiroga", "Müller", "Sosa")
NEW_CUSTOMERS = 60  # cuántos clientes nuevos hay dando vueltas: algunos vuelven a comprar


@dataclass(frozen=True)
class Setup:
    """Los números del examen. Los tiempos, en segundos."""

    purchases: int = 200
    selling: float = 480
    counter_sales: int = 25
    known: float = 0.4  # compras de alguien que ya estaba en Odoo
    cancelled: float = 0.08
    cancel_after: tuple[float, float] = (20, 120)
    shipped: float = 0.30
    ship_after: float = 60
    # Lo que se rompe
    faults: bool = True
    kills: tuple[float, float] = (30, 270)
    kill_patience: float = 15  # si en este rato no se crea ningún pedido, se lo mata igual
    kill_lasts: float = 10
    warehouse_off: float = 65
    warehouse_lasts: float = 180
    notices_off: float = 330
    operator: float = 180  # cuánto tarda una persona en ver que los avisos están apagados
    shake: float = 5  # cuánto se puede correr cada falla, para los dos lados
    lost_answer: float = 1 / 20
    repeated: float = 1 / 10
    repeat_within: float = 3
    delayed: float = 1 / 20
    delay_up_to: float = 40
    # Hasta dónde se espera
    catch_up: float = 420
    late: float = 20  # si una compra sale más tarde que esto, el día no fue el mismo

    def calm(self) -> Self:
        """El mismo día, sin que falle nada."""
        return replace(self, faults=False)


# Para ver en un par de minutos que todo anda. No sirve para sacar conclusiones.
SHORT = Setup(
    purchases=20,
    selling=70,
    counter_sales=3,
    cancelled=0.1,
    cancel_after=(5, 15),
    ship_after=15,
    kills=(6, 50),
    kill_patience=2,
    kill_lasts=5,
    warehouse_off=18,
    warehouse_lasts=20,
    notices_off=62,
    operator=20,
    shake=1,
    catch_up=60,
)


def asked(env: Mapping[str, str]) -> tuple[int, Setup]:
    """La semilla y los números de esta corrida. Los pone `run_exam.py`, iguales para todos."""
    setup = SHORT if env.get("EXAM_SHORT") else Setup()
    return int(env["EXAM_SEED"]), setup.calm() if env.get("EXAM_CALM") else setup


@dataclass(frozen=True)
class Purchase:
    number: int
    at: float
    buyer: Buyer
    items: dict[str, int]  # código y cantidad
    cancel_at: float | None = None
    ship_at: float | None = None


@dataclass(frozen=True)
class CounterSale:
    at: float
    code: str
    count: int


@dataclass(frozen=True)
class Fault:
    kind: Literal["kill", "warehouse_off", "notices_off"]
    at: float
    lasts: float


@dataclass(frozen=True)
class Day:
    seed: int
    purchases: tuple[Purchase, ...]
    counter_sales: tuple[CounterSale, ...]
    faults: tuple[Fault, ...]


def make_day(seed: int, setup: Setup, catalog: list[dict], customers: list[dict]) -> Day:
    # Dados aparte para lo que se vende y para lo que se rompe: sacar las fallas no cambia las ventas.
    sales, breaks = random.Random(f"ventas {seed}"), random.Random(f"fallas {seed}")
    return Day(
        seed,
        make_purchases(sales, setup, catalog, customers),
        make_counter_sales(sales, setup, catalog),
        make_faults(breaks, setup) if setup.faults else (),
    )


def pick(dice: random.Random, catalog: list[dict], count: int) -> list[str]:
    """Códigos distintos. Se vende más de lo que más hay, como en cualquier negocio."""
    chosen: list[str] = []
    while len(chosen) < count:
        [item] = dice.choices(catalog, weights=[item["stock"] for item in catalog])
        if item["sku"] not in chosen:
            chosen.append(item["sku"])
    return chosen


def make_purchases(
    dice: random.Random, setup: Setup, catalog: list[dict], customers: list[dict]
) -> tuple[Purchase, ...]:
    every = setup.selling / setup.purchases
    times = [(number + dice.random()) * every for number in range(setup.purchases)]
    # Solo las que dan tiempo: así, lo último del día es una compra.
    early = [n for n, at in enumerate(times) if at <= setup.selling - setup.cancel_after[1]]
    cancelled, shipped = (
        round(part * setup.purchases) for part in (setup.cancelled, setup.shipped)
    )
    chosen = dice.sample(early, cancelled + shipped)
    to_cancel, to_ship = set(chosen[:cancelled]), set(chosen[cancelled:])
    purchases = []
    for number, at in enumerate(times):
        codes = pick(dice, catalog, dice.choice((1, 1, 2, 2, 3)))
        items = {code: dice.choice((1, 1, 1, 2)) for code in codes}
        buyer = make_buyer(dice, setup, customers)
        cancel_after = dice.uniform(*setup.cancel_after)
        purchases.append(
            Purchase(
                number,
                at,
                buyer,
                items,
                cancel_at=at + cancel_after if number in to_cancel else None,
                ship_at=at + setup.ship_after if number in to_ship else None,
            )
        )
    return tuple(purchases)


def make_buyer(dice: random.Random, setup: Setup, customers: list[dict]) -> Buyer:
    if dice.random() < setup.known:
        known = dice.choice(customers)
        first_name, _, last_name = known["name"].partition(" ")
        place = {field: known[field] for field in ("email", "street", "city", "state", "zip")}
        return Buyer(first_name, last_name, **place, phone="294 555 0100")
    number = dice.randrange(NEW_CUSTOMERS)
    return Buyer(
        first_name=NAMES[number % len(NAMES)],
        last_name=SURNAMES[number // len(NAMES) % len(SURNAMES)],
        email=f"cliente{number:02}@correo.test",
        street=f"{STREETS[number % len(STREETS)]} {100 + number * 7}",
        city="Córdoba",
        state="X",
        zip="5000",
        phone=f"351 555 {number:04}",
    )


def make_counter_sales(
    dice: random.Random, setup: Setup, catalog: list[dict]
) -> tuple[CounterSale, ...]:
    times = sorted(dice.uniform(0, setup.selling) for _ in range(setup.counter_sales))
    return tuple(CounterSale(at, pick(dice, catalog, 1)[0], dice.choice((1, 1, 2))) for at in times)


def make_faults(dice: random.Random, setup: Setup) -> tuple[Fault, ...]:
    def around(at: float) -> float:
        return at + dice.uniform(-setup.shake, setup.shake)

    first, second = setup.kills
    return (
        Fault("kill", around(first), setup.kill_lasts),
        Fault("warehouse_off", around(setup.warehouse_off), setup.warehouse_lasts),
        Fault("kill", around(second), setup.kill_lasts),
        Fault("notices_off", around(setup.notices_off), setup.operator),
    )
