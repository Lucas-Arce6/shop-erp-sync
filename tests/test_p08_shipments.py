"""Lo que sale del depósito se completa en la tienda, y lo que no cierra lo mira una persona."""

import pytest
from fake_shop import FakeShop
from p08_samples import client

from hub.worker import Config, Worker

CONFIG = Config()


@pytest.fixture
def worker(notebook, shop, fake) -> Worker:
    notebook.checked(0, 0, 0, 0)  # el control de la noche ya pasó
    return Worker(notebook, shop.client(), client(fake), CONFIG)


def work(worker: Worker) -> None:
    """Pasa un rato: se miran los dos lados y se trabaja lo que haya."""
    worker.now.forward(CONFIG.look)
    while worker.step():
        pass


@pytest.fixture
def loaded(worker, shop) -> None:
    """El pedido 42 de la tienda, con dos estacas, ya es el S00001 de Odoo."""
    shop.buy(42)
    worker.notebook.notice(42, "order.created")
    work(worker)
    assert state(worker) == "loaded"


def state(worker: Worker) -> str:
    [found] = [row for row in worker.notebook.board()["orders"] if row["order"] == 42]
    return found["state"]


def cases(worker: Worker) -> list[tuple[str, dict]]:
    return [(case["reason"], case["facts"]) for case in worker.notebook.board()["cases"]]


def changes(shop: FakeShop) -> list[str]:
    """Lo que se le pidió cambiar a la tienda."""
    return [request.url.path for request in shop.requests if request.method != "GET"]


# --- La tabla: qué se hace según cómo salió


def test_all_shipped_is_completed(worker, shop, fake, loaded):
    fake.ship(1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("shipped", "completed")
    assert cases(worker) == [] and shop.stock("SPK-001") == 98


def test_partly_shipped_waits_for_the_rest(worker, shop, fake, loaded):
    fake.ship_some(1, 1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"], cases(worker)) == ("loaded", "processing", [])
    fake.ship(1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("shipped", "completed")


def test_shipped_and_the_rest_given_up_goes_to_a_person(worker, shop, fake, loaded):
    """Odoo dice "entregado del todo", y el cliente pagó una que no salió."""
    fake.ship_some(1, 1, give_up=True)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("loaded", "processing")
    assert cases(worker) == [("shipped_short", {"order": "S00001", "codes": ["SPK-001"]})]


def test_the_rest_goes_out_later(worker, shop, fake, loaded):
    """Alguien arma otra entrega con lo que faltaba: apenas sale, se completa y se cierra el caso."""
    fake.ship_some(1, 1, give_up=True)
    work(worker)
    fake.ask_for_the_rest(1)
    work(worker)
    fake.ship(1)
    work(worker)
    assert (shop.orders[42]["status"], cases(worker)) == ("completed", [])


def test_cancelled_in_the_warehouse_is_noticed_alone(worker, shop, fake, loaded):
    fake.cancel(1)
    work(worker)
    assert state(worker) == "cancelled"
    assert cases(worker) == [("cancelled_in_warehouse", {"order": "S00001"})]
    assert shop.orders[42]["status"] == "processing"


def test_a_cancelled_delivery_goes_to_a_person(worker, shop, fake, loaded):
    """Cancelan el despacho y no el pedido: sigue en pie, pero así no sale nunca."""
    fake.cancel_delivery(1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("loaded", "processing")
    assert cases(worker) == [("delivery_cancelled", {"order": "S00001"})]
    work(worker)
    assert shop.stock("SPK-001") == 98  # el que pagó las sigue esperando
    fake.ask_for_the_rest(1)
    work(worker)
    assert cases(worker) == []
    fake.ship(1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("shipped", "completed")


def test_cancelled_and_confirmed_again_in_the_warehouse(worker, shop, fake, loaded):
    """Lo cancelan, lo rehacen y lo despachan: se nota sin esperar a la noche."""
    fake.cancel(1)
    work(worker)
    fake.reopen(1)
    work(worker)
    [sale] = fake.rows("sale.order")
    assert sale["state"] == "draft"  # lo está tocando una persona: no se lo confirma nadie más
    assert cases(worker) == [("cancelled_in_warehouse", {"order": "S00001"})]
    fake.confirm(1)
    work(worker)
    assert (state(worker), cases(worker)) == ("loaded", [])
    fake.ship(1)
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("shipped", "completed")


def test_another_one_with_the_same_reference_goes_to_a_person(worker, shop, fake, loaded):
    fake.by_hand("WEB-42")
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert cases(worker) == [("repeated", {"orders": ["S00001", "S00002"]})]
    fake.cancel(2)
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert (state(worker), cases(worker)) == ("loaded", [])


def test_somebody_loaded_it_first(worker, shop, fake):
    fake.by_hand("WEB-42")
    shop.buy(42)
    worker.notebook.notice(42, "order.created")
    work(worker)
    assert cases(worker) == [("repeated", {"orders": ["S00001"]})]
    assert len(fake.rows("sale.order")) == 1
    worker.notebook.close(42, "Es el que cargué yo")
    work(worker)
    assert (state(worker), len(fake.rows("sale.order"))) == ("by_hand", 1)


# --- Completar una sola vez


def test_completing_twice_is_the_same(worker, shop, fake, loaded):
    fake.ship(1)
    for _ in range(3):
        worker.notebook.notice(42, "order.updated")
        work(worker)
    assert changes(shop).count("/wp-json/wc/v3/orders/42") == 1


def test_a_lost_answer_when_completing(worker, shop, fake, loaded):
    fake.ship(1)
    shop.lose_answer = "/orders/42", "PUT"
    work(worker)
    assert (state(worker), shop.orders[42]["status"]) == ("loaded", "completed")
    worker.now.forward(CONFIG.waits[0])
    work(worker)
    assert (state(worker), cases(worker)) == ("shipped", [])
    assert changes(shop).count("/wp-json/wc/v3/orders/42") == 1


def test_the_shops_echo_changes_nothing(worker, shop, fake, loaded):
    """La tienda nos avisa del cambio que acabamos de hacer."""
    fake.ship(1)
    work(worker)
    before = worker.notebook.board()["recent"]
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert (state(worker), worker.notebook.board()["recent"]) == ("shipped", before)


def test_cancelled_while_looking_is_not_completed(worker, shop, fake, loaded):
    """El cliente cancela mientras se lo mira: ese cambio no se puede pisar."""
    fake.ship(1)
    fake.before["stock.move", "search_read"] = lambda: shop.change(42, status="cancelled")
    work(worker)
    assert shop.orders[42]["status"] == "cancelled"
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert cases(worker) == [("already_shipped", {"order": "S00001"})]


def test_completed_by_hand_is_not_shipped_yet(worker, shop, fake, loaded):
    shop.change(42, status="completed")
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert state(worker) == "loaded"
    fake.ship(1)
    work(worker)
    assert (state(worker), cases(worker)) == ("shipped", [])


# --- Lo que pasa después


def test_returned_goods_after_shipping_stay_shipped(worker, shop, fake, loaded):
    fake.ship(1)
    work(worker)
    fake.give_back(1, 1)
    worker.notebook.notice(42, "order.updated")
    work(worker)
    assert (state(worker), cases(worker)) == ("shipped", [])


def test_refunded_after_shipping_goes_to_a_person_and_stays_shipped(worker, shop, fake, loaded):
    fake.ship(1)
    work(worker)
    for status, reason in (("refunded", "refunded"), ("cancelled", "already_shipped")):
        shop.change(42, status=status)
        worker.notebook.notice(42, "order.updated")
        work(worker)
        assert (state(worker), cases(worker)) == ("shipped", [(reason, {"order": "S00001"})])


# --- La mirada, adentro de la vuelta


def looks(shop: FakeShop) -> int:
    return sum(request.url.path.endswith("/products") for request in shop.requests)


def test_the_look_runs_with_a_long_line(worker, shop, clock):
    """Con cien pedidos esperando, a uno por segundo, el stock se sigue mirando."""
    for order_id in range(1, 101):
        shop.buy(order_id)
        worker.notebook.notice(order_id, "order.created")
    for _ in range(int(CONFIG.look * 4)):
        assert worker.step()
        clock.forward(1)
    assert looks(shop) == 4


@pytest.mark.parametrize("system", ["shop", "warehouse"])
def test_no_look_with_a_system_down(worker, shop, fake, clock, system):
    broken = {"shop": shop, "warehouse": fake}[system]
    broken.down = 0
    work(worker)
    assert set(worker.notebook.systems_down()) == {system}  # se dio cuenta mirando
    before = looks(shop)
    for _ in range(60):
        worker.step()
        clock.forward(1)
    assert looks(shop) == before
    broken.down = None
    work(worker)
    assert looks(shop) == before + 1


@pytest.mark.parametrize("error", [KeyError("sku"), None])
def test_a_broken_look_does_not_stop_the_orders(worker, shop, monkeypatch, error):
    """Un error nuestro, o que la tienda conteste mal justo ahí."""
    if error:

        def strange(*args):
            raise error

        monkeypatch.setattr("hub.worker.mirror", strange)
    else:
        shop.broken = "/products"
    shop.buy(42)
    worker.notebook.notice(42, "order.created")
    work(worker)
    assert (state(worker), worker.notebook.systems_down()) == ("loaded", {})
    assert worker.notebook.board()["looked"] is None


def test_what_the_look_finds_is_worked_right_away(worker, shop, fake, loaded):
    fake.ship(1)
    worker.now.forward(CONFIG.look)
    assert worker.step()  # en la misma vuelta: no hay que esperar a la próxima
    assert shop.orders[42]["status"] == "completed"
