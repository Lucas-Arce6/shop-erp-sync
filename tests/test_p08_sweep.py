"""El repaso: encuentra lo que ningún aviso contó, y prende los avisos que la tienda apagó."""

from datetime import timedelta

import pytest
from fake_shop import FakeShop

from hub import sweep as sweeping
from hub.errors import Failed
from hub.notebook import Visit
from hub.shop import NOTICES_URL
from hub.worker import Config

CONFIG = Config()


@pytest.fixture
def shop(clock) -> FakeShop:
    return FakeShop(clock)


def sweep(notebook, shop: FakeShop) -> int:
    return sweeping.sweep(notebook, shop.client(), CONFIG.first_days, CONFIG.margin)


def read(notebook, shop) -> list[int]:
    """Lee en la tienda todo lo que hay para mirar. Devuelve cuáles eran."""
    done = []
    while True:
        with notebook.take() as job:
            if job is None:
                return done
            order = shop.client().order(job.order_id)
            job.saw(order.status, order.modified, "a")
            job.done(Visit("loaded"))
            done.append(job.order_id)


def test_sweep_finds_what_no_notice_told(notebook, shop, clock):
    shop.buy(42)
    clock.forward(5)
    assert sweep(notebook, shop) == 1
    assert read(notebook, shop) == [42]
    [told] = [row for row in notebook.board()["recent"] if row["what"] == "found_by_sweep"]
    assert told["facts"] == {"orders": 1}


def test_sweep_does_not_repeat_what_it_knows(notebook, shop, clock):
    shop.buy(42)
    clock.forward(5)
    notebook.notice(42, "order.created")
    assert sweep(notebook, shop) == 0  # ya está esperando
    assert len(notebook.board()["waiting"]) == 1
    assert read(notebook, shop) == [42]
    clock.forward(CONFIG.sweep)
    assert sweep(notebook, shop) == 0  # ya se lo miró
    shop.change(42, status="cancelled")
    clock.forward(5)
    assert sweep(notebook, shop) == 1  # cambió, y nadie avisó


def test_sweep_finds_what_went_to_the_trash(notebook, shop, clock):
    """La lista de siempre no trae la papelera, y el depósito lo iba a despachar igual."""
    shop.buy(42)
    notebook.notice(42, "order.created")
    clock.forward(5)
    assert read(notebook, shop) == [42]
    shop.change(42, status="trash")
    clock.forward(5)
    assert sweep(notebook, shop) == 1
    assert read(notebook, shop) == [42]


def test_during_an_outage_the_line_does_not_grow(notebook, shop, clock):
    shop.buy(42)
    for _ in range(5):
        sweep(notebook, shop)
        clock.forward(60)
    assert read(notebook, shop) == [42]
    [_] = [row for row in notebook.board()["recent"] if row["what"] == "found_by_sweep"]


def test_second_change_in_the_same_second_is_seen(notebook, shop, clock):
    """La tienda anota el cambio en segundos enteros: si se lo leyó en ese mismo segundo, puede haber
    cambiado otra vez después, y la fecha no lo dice."""
    shop.buy(42)
    notebook.notice(42, "order.created")
    assert read(notebook, shop) == [42]
    shop.change(42, status="cancelled")
    clock.forward(5)
    assert sweep(notebook, shop) == 1


def test_each_sweep_starts_a_bit_before_the_last_one(notebook, shop, clock):
    def asked_since() -> str:
        lists = [r for r in shop.requests if "modified_after" in r.url.params]
        return lists[-1].url.params["modified_after"]

    start = clock()
    sweep(notebook, shop)
    first = start - timedelta(days=CONFIG.first_days)
    assert asked_since() == f"{first:%Y-%m-%dT%H:%M:%S}"
    clock.forward(300)
    sweep(notebook, shop)
    assert asked_since() == f"{start - timedelta(seconds=CONFIG.margin):%Y-%m-%dT%H:%M:%S}"


def test_a_cut_sweep_starts_again_from_the_same_place(notebook, shop, clock):
    sweep(notebook, shop)
    last = notebook.last_sweep()
    clock.forward(3600)
    for broken in ("/orders", "/webhooks"):
        shop.broken = broken
        with pytest.raises(Failed):
            sweep(notebook, shop)
        assert notebook.last_sweep() == last


def test_sweep_reads_every_page(notebook, shop, clock):
    for order_id in range(1, 251):
        shop.buy(order_id)
    clock.forward(5)
    assert sweep(notebook, shop) == 250
    lists = [r.url.params["status"] for r in shop.requests if r.url.path.endswith("/orders")]
    assert lists == ["any"] * 3 + ["trash"]


def test_notices_turned_off_are_turned_on_and_told(notebook, shop):
    def hook(number: int, topic: str, status: str, url: str = NOTICES_URL) -> dict:
        return {"id": number, "topic": topic, "status": status, "delivery_url": url}

    shop.hooks = [
        hook(1, "order.created", "active"),
        hook(2, "order.updated", "disabled"),  # la apagó la tienda, sola, después de varias fallas
        hook(3, "order.deleted", "paused"),  # la pausó una persona
        hook(4, "order.updated", "disabled", "https://otro.test/"),  # no es nuestra
    ]
    sweep(notebook, shop)
    assert [one["status"] for one in shop.hooks] == ["active", "active", "paused", "disabled"]
    assert notebook.board()["recent"][0]["facts"] == {"topics": ["order.updated"]}
    sweep(notebook, shop)
    assert len(notebook.board()["recent"]) == 1
