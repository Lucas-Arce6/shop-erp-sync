"""El control de la noche: compara todo de a muchos, y lo que no coincide lo manda a revisar."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fake_shop import FakeShop
from p08_samples import client

from hub.check import Checked, check, due
from hub.errors import NoAnswer
from hub.worker import Config, Worker

HERE = ZoneInfo("America/Argentina/Buenos_Aires")  # tres horas menos que la hora universal


@pytest.fixture
def worker(notebook, shop, fake) -> Worker:
    """Sin el control de por medio: acá se lo llama aparte."""
    notebook.checked(0, 0, 0, 0)
    return Worker(notebook, shop.client(), client(fake), Config())


@pytest.fixture
def run(notebook, shop, fake):
    return lambda: check(notebook, shop.client(), client(fake))


def work(worker: Worker) -> None:
    while worker.step():
        pass


def load(worker: Worker, shop: FakeShop, *order_ids: int) -> None:
    for order_id in order_ids:
        shop.buy(order_id)
        worker.notebook.notice(order_id, "order.created")
    work(worker)


def cases(notebook) -> dict:
    return {case["order"] or case["product"]: case["reason"] for case in notebook.board()["cases"]}


# --- Cuándo toca


@pytest.mark.parametrize(
    ("last", "now", "expected"),
    [
        (None, "28T15:00", True),  # nunca se hizo
        ("27T06:00", "28T05:59", False),  # las 2:59 de acá
        ("27T06:00", "28T06:00", True),  # las 3 en punto
        ("28T06:00", "28T06:01", False),
        ("28T06:00", "29T05:00", False),
        ("25T06:00", "28T15:00", True),  # estuvo apagado tres días: uno solo, apenas prende
        ("28T04:00", "28T06:00", True),  # lo pidieron a la 1: a las 3 va igual
    ],
)
def test_due_at_three_and_after_being_off(last, now, expected):
    def moment(text: str) -> datetime:
        return datetime.fromisoformat(f"2026-12-{text}:00").replace(tzinfo=UTC)

    assert due(moment(now), last and moment(last), 3, HERE) is expected


# --- Lo que encuentra


def test_everything_equal_asks_nothing(run, worker, shop, fake, notebook):
    """Uno en cada estado, y todos como tienen que estar."""
    load(worker, shop, 41, 42, 43)
    fake.ship(2)
    shop.change(42, status="completed")
    shop.change(43, status="cancelled")
    fake.cancel(3)
    shop.buy(44, status="on-hold")
    shop.buy(45, status="trash")
    shop.buy(46, status="failed")
    assert run() == Checked(orders=6, products=2, again=[], fixed=0)
    assert notebook.last_check() == notebook.now()
    assert cases(notebook) == {}


def test_paid_and_never_loaded(run, worker, shop, fake, notebook):
    """Nadie avisó, y el repaso tampoco lo vio."""
    load(worker, shop, 41)
    shop.buy(42)
    assert run().again == [42]
    work(worker)
    assert len(fake.rows("sale.order")) == 2


def test_two_with_the_same_reference(run, worker, shop, fake, notebook):
    load(worker, shop, 42)
    fake.by_hand("WEB-42")
    assert run().again == [42]
    work(worker)
    assert cases(notebook) == {42: "repeated"}


def test_another_total(run, worker, shop, fake, notebook):
    load(worker, shop, 42)
    fake.rows("sale.order")[0]["amount_total"] += 100
    assert run().again == [42]
    work(worker)
    assert cases(notebook) == {42: "total_differs"}


def test_cancelled_on_one_side(run, worker, shop, fake, notebook):
    load(worker, shop, 42, 43)
    shop.change(42, status="cancelled")
    fake.cancel(2)
    assert run().again == [42, 43]
    work(worker)
    assert fake.rows("sale.order")[0]["state"] == "cancel"
    assert cases(notebook) == {43: "cancelled_in_warehouse"}


def test_shipped_and_not_completed(run, worker, shop, fake, notebook):
    load(worker, shop, 42)
    fake.ship(1)
    assert run().again == [42]
    work(worker)
    assert shop.orders[42]["status"] == "completed"


def test_a_cancelled_delivery(run, worker, shop, fake, notebook):
    load(worker, shop, 42)
    fake.cancel_delivery(1)
    assert run().again == [42]
    work(worker)
    assert cases(notebook) == {42: "delivery_cancelled"}
    assert run().again == []  # ya lo sabe una persona


@pytest.mark.parametrize("how", ["trash", "deleted"])
def test_gone_from_the_shop(run, worker, shop, fake, notebook, how):
    load(worker, shop, 42)
    if how == "trash":
        shop.change(42, status="trash")
    else:
        del shop.orders[42]
    assert run().again == [42]
    work(worker)
    assert cases(notebook) == {42: "gone_from_shop"}


def test_products_on_one_side_only(run, worker, shop, fake, notebook):
    fake.product("TNT-101")
    shop.sells("OLD-1", 5)
    fake.counter_sale("SPK-001", 3)
    assert run() == Checked(orders=0, products=3, again=[], fixed=1)
    assert cases(notebook) == {"OLD-1": "missing_in_warehouse", "TNT-101": "missing_in_shop"}


# --- Lo que no hace


def test_one_waiting_its_retry_is_not_hurried(run, worker, shop, fake, notebook):
    fake.guard = lambda model, method, body: 1 / 0 if method == "create" else None
    load(worker, shop, 42)
    fake.guard = None
    [waiting] = notebook.board()["waiting"]
    assert run().again == []
    assert notebook.board()["waiting"] == [waiting]


def test_a_cut_check_is_done_again(run, worker, shop, fake, notebook):
    shop.buy(42)
    before = notebook.last_check()
    notebook.now.forward(60)
    fake.down = 0
    with pytest.raises(NoAnswer):
        run()
    assert notebook.last_check() == before
    fake.down = None
    assert run().again == [42]


def test_what_a_person_closed_is_not_told_every_night(run, worker, shop, fake, notebook):
    load(worker, shop, 42, 43)
    fake.cancel(1)
    fake.by_hand("WEB-43")
    shop.buy(44, line_items=[shop.orders[42]["line_items"][0] | {"sku": "LAMP-X"}])
    assert run().again == [42, 43, 44]
    work(worker)
    assert run().again == []  # ya los tiene una persona
    for order_id in (42, 43, 44):
        assert notebook.close(order_id, "Lo resolví a mano")
    for _ in range(2):
        assert run().again == []
        work(worker)
        assert cases(notebook) == {}


def test_what_changed_after_closing_is_told(run, worker, shop, fake, notebook):
    """Cerraron una cosa, y después pasó otra: se pide revisar igual, y ahí se ve que es distinta."""
    load(worker, shop, 42)
    fake.cancel(1)
    run()
    work(worker)
    notebook.close(42, "Lo cancelé yo")
    fake.by_hand("WEB-42")
    run()
    work(worker)
    assert cases(notebook) == {42: "repeated"}


def test_an_order_older_than_30_days_is_left_alone(run, worker, shop, clock):
    shop.buy(42)  # pagado y sin cargar, pero de hace 31 días
    clock.forward(timedelta(days=31).total_seconds())
    shop.buy(43)
    assert run() == Checked(orders=1, products=2, again=[43], fixed=0)


def test_loaded_long_after_the_purchase_is_not_gone(run, worker, shop, fake, clock):
    """Lo compraron hace 31 días y se cargó hace 29: sigue en la tienda."""
    load(worker, shop, 42)
    fake.rows("sale.order")[0]["create_date"] = "2027-01-01 00:00:00"
    clock.forward(timedelta(days=31).total_seconds())
    assert run().again == []


def test_check_reads_every_page(run, worker, shop, fake):
    for order_id in range(1, 251):
        shop.buy(order_id, status="cancelled")
    shop.buy(251)
    assert run() == Checked(orders=251, products=2, again=[251], fixed=0)


# --- Adentro de la vuelta


def test_the_worker_checks_when_the_line_is_empty(notebook, shop, fake, clock):
    """El hub estuvo apagado: lo que recién va a cargar no es una diferencia."""
    for order_id in (41, 42, 43):
        shop.buy(order_id)
    worker = Worker(notebook, shop.client(), client(fake), Config())
    work(worker)
    assert notebook.board()["last_check"] == {
        "made": clock(), "orders": 3, "products": 2, "again": 0, "fixed": 0,
    }  # fmt: skip
    clock.forward(3600)
    work(worker)
    assert notebook.last_check() < clock()  # hasta las 3 de la mañana, no hay otro
    clock.forward(24 * 3600)
    work(worker)
    assert notebook.last_check() == clock()


def test_a_broken_check_is_tried_later(notebook, shop, fake, clock, monkeypatch):
    tried = []

    def strange(*args):
        tried.append(clock())
        raise KeyError("total")

    monkeypatch.setattr("hub.worker.check", strange)
    worker = Worker(notebook, shop.client(), client(fake), Config())
    for _ in range(int(Config.sweep)):
        worker.step()
        clock.forward(1)
    assert len(tried) == 1
    worker.step()
    assert len(tried) == 2


def test_a_broken_check_somebody_asked_for(notebook, shop, fake, clock, monkeypatch):
    """No se prueba en cada vuelta. Si lo piden de nuevo, sí: puede ser que ya lo hayan arreglado."""
    tried = []

    def strange(*args):
        tried.append(clock())
        raise KeyError("total")

    monkeypatch.setattr("hub.worker.check", strange)
    notebook.checked(0, 0, 0, 0)
    worker = Worker(notebook, shop.client(), client(fake), Config())
    clock.forward(1)
    for _ in range(3):
        notebook.want_check()
        for _ in range(30):
            worker.step()
            clock.forward(1)
    assert len(tried) == 3


def test_somebody_asks_for_a_check_now(worker, notebook, clock):
    work(worker)
    clock.forward(60)
    notebook.want_check()
    work(worker)
    assert notebook.last_check() == clock()
    clock.forward(60)
    work(worker)
    assert notebook.last_check() < clock()  # uno solo
