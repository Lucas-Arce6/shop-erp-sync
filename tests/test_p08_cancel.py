"""Cancelar en Odoo lo que se canceló en la tienda, sin tocar lo que ya salió para el cliente."""

import pytest
from fake_odoo import FakeOdoo
from p08_samples import ORDER, client

from hub.errors import NoAnswer
from hub.orders import NeedsPerson, cancel, carry


def stock(fake: FakeOdoo) -> list[float]:
    return [product["free_qty"] for product in fake.rows("product.product")]


def loaded(fake: FakeOdoo) -> dict:
    carry(ORDER, client(fake))
    fake.calls.clear()
    return fake.rows("sale.order")[0]


def shipped(fake: FakeOdoo) -> NeedsPerson:
    with pytest.raises(NeedsPerson) as caught:
        cancel(ORDER.id, client(fake))
    return caught.value


def test_cancelling_frees_the_stock(fake):
    before = stock(fake)
    sale = loaded(fake)
    assert stock(fake) != before
    assert cancel(ORDER.id, client(fake)) == "S00001"
    assert (sale["state"], stock(fake)) == ("cancel", before)


def test_cancelling_twice_is_the_same(fake):
    loaded(fake)
    cancel(ORDER.id, client(fake))
    after = stock(fake)
    assert cancel(ORDER.id, client(fake)) == "S00001"
    assert stock(fake) == after


def test_never_loaded_has_nothing_to_cancel(fake):
    assert cancel(ORDER.id, client(fake)) is None
    assert ("sale.order", "action_cancel") not in fake.calls


def test_a_draft_is_cancelled(fake):
    sale = loaded(fake)
    sale["state"] = "draft"
    assert cancel(ORDER.id, client(fake)) == "S00001"
    assert sale["state"] == "cancel"


def test_shipped_is_not_touched(fake):
    sale = loaded(fake)
    fake.ship(sale["id"])
    caught = shipped(fake)
    assert (caught.reason, caught.facts) == ("already_shipped", {"order": "S00001"})
    assert sale["state"] == "sale"
    assert ("sale.order", "action_cancel") not in fake.calls


def test_partly_shipped_is_not_touched(fake):
    sale = loaded(fake)
    fake.ship(sale["id"], only=1)
    assert shipped(fake).reason == "already_shipped"
    assert sale["state"] == "sale"


def test_shipped_while_cancelling_goes_to_a_person(fake):
    """Odoo lo cancela igual y dice que salió bien: solo se nota mirando de nuevo."""
    sale = loaded(fake)
    fake.before["sale.order", "action_cancel"] = lambda: fake.ship(sale["id"])
    assert shipped(fake).reason == "already_shipped"
    assert sale["state"] == "cancel"
    assert shipped(fake).reason == "already_shipped"  # y no se olvida si se lo mira otra vez


@pytest.mark.parametrize("how", ["lose_answer", "unplug_at"])
@pytest.mark.parametrize("cut", [1, 2, 3, 4])  # buscarlo, ver si salió, cancelar, ver de nuevo
def test_cancel_can_be_cut_at_any_step(fake, how, cut):
    before = stock(fake)
    sale = loaded(fake)
    setattr(fake, how, cut)
    with pytest.raises(NoAnswer):
        cancel(ORDER.id, client(fake))
    setattr(fake, how, None)
    assert cancel(ORDER.id, client(fake)) == "S00001"
    assert (sale["state"], stock(fake)) == ("cancel", before)
