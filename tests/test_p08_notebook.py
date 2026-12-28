"""El cuaderno: qué falta hacer, en qué quedó cada pedido y qué tiene que mirar una persona."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from hub.notebook import ByHand, Notebook, Visit

LOADED = Visit("loaded", sale=(7, "S00007"))
UNKNOWN = Visit("new", reason="unknown_code", facts={"codes": ["LAMP-X"]})


def work(notebook: Notebook, visit: Visit, mark: str = "a") -> int | None:
    """Toma el que sigue y lo termina así. Devuelve cuál era."""
    with notebook.take() as job:
        if job is None:
            return None
        job.saw("processing", None, mark)
        job.done(visit)
        return job.order_id


def order(notebook: Notebook, order_id: int) -> dict:
    [found] = [row for row in notebook.board()["orders"] if row["order"] == order_id]
    return found


def events(notebook: Notebook) -> list[str]:
    return [row["what"] for row in reversed(notebook.board()["recent"])]


# --- La fila


def test_three_notices_are_one_visit(notebook):
    for topic in ("order.created", "order.updated", "order.updated"):
        notebook.notice(42, topic)
    assert work(notebook, LOADED) == 42
    assert work(notebook, LOADED) is None
    assert order(notebook, 42)["sale"] == "S00007"


def test_the_oldest_goes_first(notebook):
    for order_id in (44, 42, 43, 44):
        notebook.notice(order_id, "order.updated")
    assert [work(notebook, LOADED) for _ in range(4)] == [44, 42, 43, None]


def test_later_waits_its_turn(notebook, clock):
    notebook.notice(42, "order.created")
    with notebook.take() as job:
        assert job.tries == 0
        job.later(60, "shop: se rompió")
    clock.forward(59)
    assert work(notebook, LOADED) is None
    clock.forward(1)
    with notebook.take() as job:
        assert (job.order_id, job.tries) == (42, 1)
        job.done(LOADED)
    notebook.notice(42, "order.updated")
    with notebook.take() as job:
        assert job.tries == 0  # salió bien: la próxima falla empieza de nuevo


def test_a_new_notice_does_not_wait_for_the_retry(notebook):
    notebook.notice(42, "order.created")
    with notebook.take() as job:
        job.later(3600, "shop: se rompió")
    notebook.notice(42, "order.updated")
    assert work(notebook, LOADED) == 42
    assert notebook.board()["waiting"] == []  # el reintento de dentro de una hora ya no hace falta


def test_notice_during_the_work_is_not_lost(notebook):
    notebook.notice(42, "order.created")
    with notebook.take() as job:
        notebook.notice(42, "order.updated")
        job.done(LOADED)
    assert work(notebook, LOADED) == 42
    assert work(notebook, LOADED) is None


def test_leaving_with_an_error_changes_nothing(notebook):
    notebook.notice(42, "order.created")
    with pytest.raises(ZeroDivisionError), notebook.take() as job:
        job.saw("processing", None, "a")
        job.done(LOADED)
        raise ZeroDivisionError
    assert order(notebook, 42)["state"] == "new"
    with notebook.take() as job:
        assert job.order_id == 42  # y sin hacer nada tampoco se pierde
    assert work(notebook, LOADED) == 42


# --- Lo que mira una persona


def ask_again(notebook: Notebook, visit: Visit, mark: str = "a") -> list[dict]:
    notebook.notice(42, "order.updated")
    assert work(notebook, visit, mark) == 42
    return notebook.board()["cases"]


def test_same_problem_is_one_case(notebook, clock):
    [first] = ask_again(notebook, UNKNOWN)
    assert (first["order"], first["reason"]) == (42, "unknown_code")
    assert first["facts"] == {"codes": ["LAMP-X"]}
    clock.forward(60)
    assert ask_again(notebook, UNKNOWN) == [first]
    assert events(notebook).count("needs_person") == 1


def test_another_problem_replaces_it(notebook):
    ask_again(notebook, UNKNOWN)
    [case] = ask_again(notebook, Visit("new", reason="no_email"))
    assert (case["reason"], case["facts"]) == ("no_email", {})


def test_a_good_visit_closes_the_case(notebook):
    ask_again(notebook, UNKNOWN)
    assert ask_again(notebook, LOADED) == []
    assert events(notebook) == ["needs_person", "loaded", "solved"]


def test_a_person_closes_an_order_that_never_got_in(notebook):
    ask_again(notebook, UNKNOWN)
    assert notebook.close(42, "Lo cargué a mano")
    assert notebook.board()["cases"] == []
    assert order(notebook, 42)["state"] == "by_hand"
    notebook.notice(42, "order.updated")
    with notebook.take() as job:
        assert (job.state, job.closed_mark) == ("by_hand", "a")


def test_closing_a_loaded_order_leaves_it_loaded(notebook):
    short = Visit("loaded", sale=(7, "S00007"), reason="short_of_stock", facts={"codes": ["A"]})
    ask_again(notebook, short)
    assert notebook.close(42, "Llega el martes")
    assert order(notebook, 42)["state"] == "loaded"
    assert ask_again(notebook, short) == []  # ya lo resolvió: no se le pregunta lo mismo
    [case] = ask_again(notebook, short, mark="b")  # cambió en la tienda: sí
    assert case["reason"] == "short_of_stock"


def test_there_is_nothing_to_close(notebook):
    assert not notebook.close(42, "no existe")
    ask_again(notebook, LOADED)
    assert not notebook.close(42, "no tiene ningún caso")


def test_closing_needs_a_note(notebook):
    ask_again(notebook, UNKNOWN)
    with pytest.raises(ValueError, match="motivo"):
        notebook.close(42, "  ")


def test_try_again_forgets_that_it_was_closed(notebook):
    ask_again(notebook, UNKNOWN)
    notebook.close(42, "Lo cargo a mano")
    with pytest.raises(ByHand):  # si ya lo cargó, el hub lo cargaría otra vez
        notebook.again(42)
    assert notebook.board()["waiting"] == []
    assert notebook.again(42, load=True)
    with notebook.take() as job:
        assert (job.order_id, job.state, job.tries) == (42, "new", 0)
    assert not notebook.again(999)


# --- Los sistemas, el repaso y el historial


def test_a_system_goes_down_once_and_comes_back(notebook, clock):
    went_down = clock()
    notebook.down("warehouse", "ConnectError")
    clock.forward(200)
    notebook.down("warehouse", "ConnectError")
    assert notebook.systems_down() == {"warehouse": went_down}
    notebook.up("warehouse")
    notebook.up("warehouse")
    assert notebook.systems_down() == {}
    assert events(notebook) == ["system_down", "system_up"]
    assert notebook.board()["recent"][0]["facts"] == {"system": "warehouse", "seconds": 200}


def test_the_board_knows_when_somebody_worked_last(notebook, clock):
    assert notebook.board()["worker_seen"] is None
    notebook.beat()
    seen = clock()
    clock.forward(30)
    assert notebook.board()["worker_seen"] == seen


def test_the_last_sweep_is_the_time_of_the_shop(notebook, clock):
    assert notebook.last_sweep() is None
    shop_time = clock()
    clock.forward(5)
    notebook.swept(shop_time, found=2, turned_on=("order.updated",))
    assert notebook.last_sweep() == shop_time
    assert events(notebook) == ["found_by_sweep", "notices_turned_on"]
    notebook.swept(clock(), found=0, turned_on=())
    assert notebook.last_sweep() == clock()
    assert len(events(notebook)) == 2  # un repaso sin novedades no llena el historial


def test_knows_which_orders_it_has_seen(notebook, clock):
    notebook.notice(42, "order.created")
    modified = clock()
    with notebook.take() as job:
        job.saw("processing", modified, "a")
        job.done(LOADED)
    assert notebook.known([42, 43]) == {42: (modified, clock())}


def test_history_only_grows(notebook):
    ask_again(notebook, LOADED)
    for change in ("UPDATE history SET what = 'x'", "DELETE FROM history"):
        with (
            pytest.raises(DatabaseError, match="only grows"),
            notebook.engine.begin() as connection,
        ):
            connection.execute(text(change))
    assert events(notebook) == ["loaded"]


def test_opening_it_again_keeps_everything(notebook, clock):
    ask_again(notebook, UNKNOWN)
    again = Notebook(notebook.engine.url.render_as_string(hide_password=False), clock)
    assert again.board()["cases"] == notebook.board()["cases"]
    again.shut()
