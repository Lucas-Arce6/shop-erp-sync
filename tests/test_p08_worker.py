"""El que trabaja: qué hace con cada pedido, y qué pasa cuando algo se cae."""

from dataclasses import replace

import pytest
from fake_odoo import OdooError
from fake_shop import FakeShop
from p08_samples import ORDER, client

from hub.notebook import Notebook
from hub.worker import Config, Worker, mark

CONFIG = Config()


@pytest.fixture
def worker(notebook, shop, fake, clock) -> Worker:
    return Worker(notebook, shop.client(), client(fake), CONFIG)


def work(worker: Worker) -> None:
    """Trabaja hasta que no queda nada para hacer ahora."""
    while worker.step():
        pass


def look(worker: Worker, shop: FakeShop, **changes) -> dict:
    """El pedido 42 cambia en la tienda, ella avisa, y se lo mira. Devuelve cómo quedó."""
    if 42 in shop.orders:
        shop.change(42, **changes)
    else:
        shop.buy(42, **changes)
    worker.notebook.notice(42, "order.updated")
    work(worker)
    return order(worker.notebook)


def order(notebook: Notebook, order_id: int = 42) -> dict:
    [found] = [row for row in notebook.board()["orders"] if row["order"] == order_id]
    return found


def case(notebook: Notebook) -> tuple[str, dict] | None:
    """Lo que hay para mirar de los pedidos: uno, o nada."""
    cases = [case for case in notebook.board()["cases"] if case["order"]]
    assert len(cases) < 2
    return (cases[0]["reason"], cases[0]["facts"]) if cases else None


def sales(fake) -> list[tuple[str, str]]:
    return [(row["shop_key"], row["state"]) for row in fake.rows("sale.order")]


# --- Qué se hace según lo que dice la tienda


@pytest.mark.parametrize("status", ["processing", "completed"])
def test_paid_is_loaded(worker, shop, fake, status):
    found = look(worker, shop, status=status)
    assert (found["state"], found["sale"], found["shop_status"]) == ("loaded", "S00001", status)
    assert sales(fake) == [("42", "sale")]
    assert case(worker.notebook) is None


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("on-hold", "waiting_payment"),
        ("pending", "nothing"),
        ("failed", "nothing"),
        ("checkout-draft", "nothing"),
        ("cancelled", "nothing"),
        ("refunded", "nothing"),
        ("trash", "nothing"),
    ],
)
def test_unpaid_is_not_loaded(worker, shop, fake, status, state):
    assert look(worker, shop, status=status)["state"] == state
    assert sales(fake) == [] and case(worker.notebook) is None


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("on-hold", "unpaid_after_loading"),
        ("pending", "unpaid_after_loading"),
        ("failed", "unpaid_after_loading"),
        ("refunded", "refunded"),
        ("trash", "gone_from_shop"),
    ],
)
def test_loaded_and_then_unpaid_goes_to_a_person(worker, shop, fake, status, reason):
    look(worker, shop)
    found = look(worker, shop, status=status)
    assert (found["state"], found["sale"]) == ("loaded", "S00001")
    told, facts = case(worker.notebook)
    assert (told, facts["order"]) == (reason, "S00001")
    assert sales(fake) == [("42", "sale")]  # no se tocó
    look(worker, shop, status="processing")
    assert case(worker.notebook) is None  # se arregló en la tienda: se cierra solo


def test_a_transfer_waits_until_it_is_paid(worker, shop, fake):
    look(worker, shop, status="on-hold")
    assert look(worker, shop, status="processing")["state"] == "loaded"
    assert sales(fake) == [("42", "sale")]


def test_cancelled_in_the_shop_is_cancelled_in_the_warehouse(worker, shop, fake):
    look(worker, shop)
    assert look(worker, shop, status="cancelled")["state"] == "cancelled"
    assert sales(fake) == [("42", "cancel")]
    # Ya está cancelado en los dos: lo que pase después en la tienda no lo cambia.
    assert look(worker, shop, status="refunded")["state"] == "cancelled"
    assert case(worker.notebook) is None


def test_cancelled_after_shipping_goes_to_a_person(worker, shop, fake):
    look(worker, shop)
    fake.ship(1)
    assert look(worker, shop, status="cancelled")["state"] == "loaded"
    assert case(worker.notebook) == ("already_shipped", {"order": "S00001"})
    assert sales(fake) == [("42", "sale")]


def test_shipped_while_cancelling_is_not_forgotten(worker, shop, fake):
    look(worker, shop)
    fake.before["sale.order", "action_cancel"] = lambda: fake.ship(1)
    look(worker, shop, status="cancelled")
    look(worker, shop, status="refunded")  # devolver la plata no trae la caja de vuelta
    assert case(worker.notebook) == ("already_shipped", {"order": "S00001"})


def test_deleted_from_the_shop(worker, shop, fake):
    look(worker, shop)
    del shop.orders[42]
    worker.notebook.notice(42, "order.deleted")
    work(worker)
    assert case(worker.notebook) == ("gone_from_shop", {"order": "S00001"})
    worker.notebook.notice(43, "order.deleted")  # y uno que nunca se cargó
    work(worker)
    assert order(worker.notebook, 43)["state"] == "nothing"


def test_unknown_status_goes_to_a_person(worker, shop, fake):
    assert look(worker, shop, status="in-the-oven")["state"] == "new"
    assert case(worker.notebook) == ("unknown_status", {"status": "in-the-oven"})
    assert sales(fake) == []


def test_changed_after_loading_goes_to_a_person(worker, shop, fake):
    look(worker, shop)
    moved = shop.orders[42]["shipping"] | {"city": "Rosario"}
    assert look(worker, shop, shipping=moved)["state"] == "loaded"
    reason, facts = case(worker.notebook)
    assert (reason, facts["changed"]) == ("changed_after_loading", ["address"])


def test_changed_before_confirming_is_not_loaded_yet(worker, shop, fake):
    """Quedó en Odoo por la mitad, sin reservar stock: decir "está cargado" sería dejarlo ahí."""

    def guard(model, method, body):
        if method == "action_confirm":
            raise OdooError(500, "ahora no")

    fake.guard = guard
    look(worker, shop)
    fake.guard = None
    moved = shop.orders[42]["shipping"] | {"city": "Rosario"}
    assert look(worker, shop, shipping=moved)["state"] == "new"
    expected = {"order": "S00001", "changed": ["address"]}
    assert case(worker.notebook) == ("changed_before_confirming", expected)


def test_cancelled_only_in_the_warehouse_goes_to_a_person(worker, shop, fake):
    look(worker, shop)
    fake.rows("sale.order")[0]["state"] = "cancel"
    assert look(worker, shop)["state"] == "cancelled"
    assert case(worker.notebook) == ("cancelled_in_warehouse", {"order": "S00001"})


def test_cancelled_before_loading_is_never_loaded(worker, shop, fake):
    fake.down = 0
    look(worker, shop)
    shop.change(42, status="cancelled")
    fake.down = None
    worker.notebook.notice(42, "order.updated")
    worker.now.forward(CONFIG.probe)
    work(worker)
    assert order(worker.notebook)["state"] == "nothing"
    assert sales(fake) == []


def test_short_of_stock_is_loaded_and_told(worker, shop, fake):
    fake.tables["product.product"][1]["free_qty"] = 1
    found = look(worker, shop)
    assert (found["state"], found["sale"]) == ("loaded", "S00001")
    expected = {"order": "S00001", "codes": ["SPK-001"]}
    assert case(worker.notebook) == ("short_of_stock", expected)


# --- Lo que ya resolvió una persona


def by_hand(worker: Worker, shop: FakeShop, fake) -> None:
    """Un pedido con un código que Odoo no conoce, que alguien cargó a mano."""
    product = fake.tables["product.product"].pop(1)
    look(worker, shop)
    assert case(worker.notebook) == ("unknown_code", {"codes": ["SPK-001"]})
    assert worker.notebook.close(42, "Lo cargué a mano")
    fake.tables["product.product"][1] = product


def test_closed_by_hand_is_not_loaded_again(worker, shop, fake):
    by_hand(worker, shop, fake)
    for status in ("processing", "completed"):  # para el depósito es lo mismo
        assert look(worker, shop, status=status)["state"] == "by_hand"
    assert sales(fake) == [] and case(worker.notebook) is None


def test_closed_by_hand_and_then_cancelled_asks_again(worker, shop, fake):
    by_hand(worker, shop, fake)
    assert look(worker, shop, status="cancelled")["state"] == "by_hand"
    assert case(worker.notebook) == ("changed_after_closing", {})
    worker.notebook.close(42, "También lo cancelé a mano")
    look(worker, shop)
    assert case(worker.notebook) is None


def test_a_person_can_ask_to_load_what_was_closed(worker, shop, fake):
    by_hand(worker, shop, fake)
    worker.notebook.again(42, load=True)
    work(worker)
    assert order(worker.notebook)["state"] == "loaded"


def test_asked_to_load_it_and_the_problem_is_still_there(worker, shop, fake):
    """Es el mismo problema que ya había cerrado, pero ahora nadie lo tiene: hay que avisar otra vez."""
    by_hand(worker, shop, fake)
    del fake.tables["product.product"][1]
    worker.notebook.again(42, load=True)
    work(worker)
    assert order(worker.notebook)["state"] == "new"
    assert case(worker.notebook) == ("unknown_code", {"codes": ["SPK-001"]})


def test_done_again_by_hand_and_then_cancelled_asks(worker, shop, fake):
    """En el depósito lo cancelaron y armaron otro a mano. Si el cliente cancela, ese otro sale igual."""
    look(worker, shop)
    fake.rows("sale.order")[0]["state"] = "cancel"
    look(worker, shop)
    worker.notebook.close(42, "Lo rehice: es el S00019")
    assert look(worker, shop, status="cancelled")["state"] == "cancelled"
    assert case(worker.notebook) == ("changed_after_closing", {})
    worker.notebook.close(42, "Cancelé el S00019")
    look(worker, shop)
    assert case(worker.notebook) is None


def test_done_again_by_hand_before_we_knew(worker, shop, fake):
    look(worker, shop)
    look(worker, shop, shipping=shop.orders[42]["shipping"] | {"city": "Rosario"})
    fake.rows("sale.order")[0]["state"] = "cancel"
    worker.notebook.close(42, "Cancelé ese y armé otro")
    look(worker, shop, status="cancelled")
    assert case(worker.notebook) == ("changed_after_closing", {})


def test_what_the_hub_cancels_asks_nobody(worker, shop, fake):
    look(worker, shop)
    look(worker, shop, shipping=shop.orders[42]["shipping"] | {"city": "Rosario"})
    worker.notebook.close(42, "Le corregí la dirección")
    for _ in range(2):  # la tienda avisa cada cambio más de una vez
        assert look(worker, shop, status="cancelled")["state"] == "cancelled"
        assert case(worker.notebook) is None
    assert sales(fake) == [("42", "cancel")]


def test_the_mark_is_about_what_matters():
    assert mark(ORDER) == mark(replace(ORDER, status="completed", note="hola"))
    assert mark(ORDER) != mark(None)
    changes = (
        {"status": "cancelled"},
        {"total": ORDER.total + 1},
        {"lines": ORDER.lines[:1]},
        {"address": replace(ORDER.address, street="Otra 1")},
        {"email": "otra@mail.test"},
        {"odd": ("refund",)},
    )
    assert len({mark(ORDER)} | {mark(replace(ORDER, **change)) for change in changes}) == 7


# --- Cuando algo se cae


@pytest.mark.parametrize("answer", [0, 404, 401, 500])
@pytest.mark.parametrize("system", ["shop", "warehouse"])
def test_a_no_from_a_broken_system_is_not_the_orders_fault(worker, shop, fake, system, answer):
    """Con su base caída, Odoo contesta 404. Con la clave vencida, los dos contestan 401."""
    broken = {"shop": shop, "warehouse": fake}[system]
    broken.down = answer
    found = look(worker, shop)
    assert (found["state"], found["tries"]) == ("new", 0)
    assert case(worker.notebook) is None
    assert set(worker.notebook.systems_down()) == {system}
    broken.down = None
    worker.now.forward(CONFIG.probe)
    work(worker)
    assert order(worker.notebook)["state"] == "loaded"
    assert worker.notebook.systems_down() == {}


def test_outage_spends_no_tries_and_keeps_the_order(worker, shop, fake):
    fake.down = 0
    for order_id in (45, 41, 43, 44, 42):
        shop.buy(order_id)
        worker.notebook.notice(order_id, "order.created")
    worker.step()  # con el primero se da cuenta
    for _ in range(24 * 4):  # un día entero, mirando cada 15 minutos
        assert not worker.step()
        worker.now.forward(900)
    assert {row["tries"] for row in worker.notebook.board()["orders"]} == {0}
    fake.down = None
    work(worker)
    assert [key for key, _ in sales(fake)] == ["45", "41", "43", "44", "42"]


def test_the_board_knows_what_is_wrong_now(worker, shop, fake):
    """Estaba apagado, y volvió con la clave vencida: es otra cosa la que hay que hacer."""
    fake.down = 0
    look(worker, shop)
    fake.down = 401
    worker.now.forward(CONFIG.probe)
    worker.step()
    assert "401" in worker.notebook.board()["down"]["warehouse"]["detail"]


def test_a_strange_sweep_does_not_stop_the_line(worker, shop, monkeypatch):
    def strange(*args):
        raise KeyError("date_modified_gmt")

    monkeypatch.setattr("hub.worker.sweep", strange)
    assert look(worker, shop)["state"] == "loaded"


def test_does_not_ask_a_broken_system_all_the_time(worker, shop, fake):
    fake.down = 0
    look(worker, shop)
    fake.calls.clear()
    for _ in range(CONFIG.probe * 4):  # un minuto, con una vuelta por segundo
        worker.step()
        worker.now.forward(1)
    assert len(fake.calls) == 3  # a los 15, 30 y 45 segundos


def test_lost_answer_is_loaded_once(worker, shop, fake):
    worker.config = replace(CONFIG, look=1e6)  # que las preguntas sean solo las de los pedidos
    work(worker)
    fake.calls.clear()
    look(worker, shop)
    steps = len(fake.calls)
    for lost in range(1, steps + 1):
        order_id = 100 + lost
        buyer = shop.orders[42]["billing"] | {"email": f"cliente{lost}@mail.test"}
        shop.buy(order_id, billing=buyer)
        worker.notebook.notice(order_id, "order.created")
        fake.calls.clear()
        fake.lose_answer = lost
        work(worker)
        fake.lose_answer = None
        assert order(worker.notebook, order_id)["tries"] == 1
        worker.now.forward(CONFIG.waits[0])
        work(worker)
        assert order(worker.notebook, order_id)["state"] == "loaded"
    assert len(sales(fake)) == len(set(sales(fake))) == steps + 1
    assert {state for _, state in sales(fake)} == {"sale"}


def broken_order(fake, status: int = 500) -> None:
    """Odoo anda, pero se rompe cada vez que le mandan el pedido 42."""

    def guard(model, method, body):
        if (model, method) == ("sale.order", "create") and body["vals_list"][0]["shop_key"] == "42":
            raise OdooError(status, "no con este")

    fake.guard = guard


def test_one_broken_order_does_not_stop_the_line(worker, shop, fake):
    broken_order(fake)
    for order_id in (42, 43, 44):
        shop.buy(order_id)
        worker.notebook.notice(order_id, "order.created")
    work(worker)
    assert [key for key, _ in sales(fake)] == ["43", "44"]
    assert order(worker.notebook, 42)["tries"] == 1


def test_waits_grow_and_then_a_person(worker, shop, fake):
    broken_order(fake)
    look(worker, shop)
    for number, wait in enumerate(CONFIG.waits, start=1):
        assert order(worker.notebook)["tries"] == number
        worker.now.forward(wait - 1)
        assert not worker.step()
        worker.now.forward(1)
        assert worker.step()
    reason, facts = case(worker.notebook)
    assert reason == "gave_up" and "no con este" in facts["error"]
    assert 23 < sum(CONFIG.waits) / 3600 < 24
    assert not worker.notebook.board()["waiting"]


def test_a_real_no_goes_straight_to_a_person(worker, shop, fake):
    broken_order(fake, status=422)
    look(worker, shop)
    reason, facts = case(worker.notebook)
    assert (reason, facts["system"]) == ("refused", "warehouse")
    assert "no con este" in facts["message"]


def test_our_own_bug_does_not_stop_the_line(worker, shop, fake):
    shop.buy(42)
    del shop.orders[42]["line_items"]  # un pedido que no sabemos leer
    shop.buy(43)
    for order_id in (42, 43):
        worker.notebook.notice(order_id, "order.created")
    work(worker)
    assert [key for key, _ in sales(fake)] == ["43"]
    assert order(worker.notebook, 42)["tries"] == 1


def test_the_worker_says_it_is_alive(worker, clock):
    worker.step()
    assert worker.notebook.board()["worker_seen"] == clock()
    clock.forward(3600)
    worker.step()
    assert worker.notebook.board()["worker_seen"] == clock()


# --- El repaso, desde el que trabaja


def test_the_first_step_always_sweeps(worker, shop, fake, clock):
    """Lo que pasó con el hub apagado no lo avisa nadie."""
    shop.buy(42)
    clock.forward(3600)
    work(worker)
    assert sales(fake) == [("42", "sale")]


def test_sweeps_every_five_minutes(worker, shop, fake, clock):
    work(worker)
    shop.buy(42)
    clock.forward(CONFIG.sweep - 1)
    work(worker)
    assert sales(fake) == []
    clock.forward(1)
    work(worker)
    assert sales(fake) == [("42", "sale")]


def test_sweeps_as_soon_as_the_shop_comes_back(worker, shop, fake, clock):
    work(worker)
    clock.forward(CONFIG.sweep)
    shop.down = 0
    work(worker)
    assert set(worker.notebook.systems_down()) == {"shop"}
    shop.buy(42)
    shop.down = None
    clock.forward(CONFIG.probe)
    work(worker)
    assert sales(fake) == [("42", "sale")]


def test_a_failed_sweep_does_not_stop_the_line(worker, shop, fake, clock):
    shop.broken = "/webhooks"
    assert look(worker, shop)["state"] == "loaded"
    assert worker.notebook.systems_down() == {}
    assert worker.notebook.last_sweep() is None
