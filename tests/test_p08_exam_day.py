"""El día de ventas del examen: sale entero de un número, y es el mismo para los tres conectores."""

import json
from collections import Counter
from itertools import pairwise
from pathlib import Path

import pytest

from exam.day import SHORT, Setup, asked, make_day

CIRCUIT = Path(__file__).parent.parent / "circuit"
CATALOG = json.loads((CIRCUIT / "catalog.json").read_text("utf-8"))
CUSTOMERS = json.loads((CIRCUIT / "customers.json").read_text("utf-8"))
SETUP = Setup()


def day_of(seed: int, setup: Setup = SETUP):
    return make_day(seed, setup, CATALOG, CUSTOMERS)


def test_same_seed_same_day():
    assert day_of(1) == day_of(1)


def test_another_seed_another_day():
    one, other = day_of(1), day_of(2)
    assert one.purchases != other.purchases
    assert one.counter_sales != other.counter_sales
    assert one.faults != other.faults


def test_a_calm_day_sells_the_same():
    calm = day_of(1, SETUP.calm())
    assert calm.faults == ()
    assert (calm.purchases, calm.counter_sales) == (day_of(1).purchases, day_of(1).counter_sales)


def test_the_amounts_of_the_plan():
    day = day_of(1)
    assert len(day.purchases) == 200
    assert len(day.counter_sales) == 25
    assert sum(purchase.cancel_at is not None for purchase in day.purchases) == 16
    assert sum(purchase.ship_at is not None for purchase in day.purchases) == 60
    assert {len(purchase.items) for purchase in day.purchases} == {1, 2, 3}
    assert Counter(fault.kind for fault in day.faults) == {
        "kill": 2,
        "warehouse_off": 1,
        "notices_off": 1,
    }


@pytest.mark.parametrize("seed", range(5))
def test_everything_happens_while_it_sells(seed):
    """Lo último del día es una compra: desde ahí se mide cuánto tarda cada uno en ponerse al día."""
    day = day_of(seed)
    times = [purchase.at for purchase in day.purchases]
    assert times == sorted(times)
    last = SETUP.selling
    assert 0 <= times[0] and times[-1] <= last
    assert all(0 <= sale.at <= last for sale in day.counter_sales)
    for purchase in day.purchases:
        if purchase.cancel_at is not None:
            assert purchase.at + 20 <= purchase.cancel_at <= min(purchase.at + 120, last)
        if purchase.ship_at is not None:
            assert purchase.at + 60 <= purchase.ship_at <= last


@pytest.mark.parametrize("seed", range(5))
def test_nothing_cancelled_is_shipped(seed):
    """Cancelar algo que ya salió lo tiene que decidir una persona, y acá no hay ninguna."""
    for purchase in day_of(seed).purchases:
        assert purchase.cancel_at is None or purchase.ship_at is None


def test_faults_do_not_step_on_each_other():
    """Cada falla empieza cuando la anterior ya terminó. Si no, no se sabría cuál fue."""
    for seed in range(100):
        faults = day_of(seed).faults
        assert [fault.kind for fault in faults] == ["kill", "warehouse_off", "kill", "notices_off"]
        for fault, following in pairwise(faults):
            waits = SETUP.kill_patience if fault.kind == "kill" else 0
            assert fault.at + waits + fault.lasts <= following.at


def test_known_and_new_customers_buy():
    emails = {customer["email"] for customer in CUSTOMERS}
    known = [purchase.buyer.email in emails for purchase in day_of(1).purchases]
    assert any(known) and not all(known)


def test_the_short_day_fits_too():
    """El de probar que todo anda tiene las mismas cuatro fallas, sin pisarse."""
    for seed in range(100):
        faults = make_day(seed, SHORT, CATALOG, CUSTOMERS).faults
        for fault, following in pairwise(faults):
            waits = SHORT.kill_patience if fault.kind == "kill" else 0
            assert fault.at + waits + fault.lasts <= following.at


def test_what_was_asked_for():
    assert asked({"EXAM_SEED": "7", "EXAM_CALM": "", "EXAM_SHORT": ""}) == (7, SETUP)
    assert asked({"EXAM_SEED": "7", "EXAM_CALM": "1"}) == (7, SETUP.calm())
    assert asked({"EXAM_SEED": "7", "EXAM_SHORT": "1", "EXAM_CALM": "1"}) == (7, SHORT.calm())
