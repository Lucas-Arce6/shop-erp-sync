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


# --- Lo que se mueve en Odoo


def test_a_move_in_the_warehouse_asks_once(notebook):
    for order_id in (42, 43, 44):
        notebook.notice(order_id, "order.created")
        work(notebook, LOADED)
    assert notebook.moved({42: "full", 43: "cancel", 44: None}) == 2
    assert [work(notebook, LOADED) for _ in range(3)] == [42, 43, None]
    assert notebook.moved({42: "full", 43: "cancel", 44: None}) == 0  # ya se sabía
    assert notebook.moved({43: "draft"}) == 0  # lo está rehaciendo una persona
    # Faltaba mercadería y le armaron otra entrega: ya no hay nada que resolver. Y otra vez, al salir.
    assert notebook.moved({42: None}) == 1
    assert work(notebook, LOADED) == 42
    assert notebook.moved({42: "full"}) == 1
    assert notebook.moved({999: "full"}) == 0  # uno que no conocemos


def test_an_order_waiting_its_retry_is_not_hurried(notebook):
    notebook.notice(42, "order.created")
    work(notebook, LOADED)
    notebook.moved({42: "full"})
    with notebook.take() as job:
        job.later(3600, "warehouse: se rompió")
    assert notebook.moved({42: "full"}) == 0
    assert work(notebook, LOADED) is None


def test_knows_which_ones_are_still_in_the_warehouse(notebook):
    ends = {41: "new", 42: "loaded", 43: "shipped", 44: "cancelled", 45: "nothing"}
    for order_id, state in ends.items():
        notebook.notice(order_id, "order.created")
        with notebook.take() as job:
            job.saw("cancelled" if state == "cancelled" else "processing", None, "a")
            job.done(Visit(state))
    assert notebook.waiting_to_ship() == {42}
    # Uno cancelado en Odoo que en la tienda sigue pagado: lo pueden rehacer.
    notebook.notice(44, "order.updated")
    with notebook.take() as job:
        job.saw("processing", None, "a")
        job.done(Visit("cancelled"))
    assert notebook.waiting_to_ship() == {42, 44}


def test_orders_that_hold_units(notebook):
    """Los que la tienda da por completados y no están en Odoo, y los que resolvió una persona."""
    for order_id, state in ((41, "new"), (42, "loaded"), (43, "shipped")):
        notebook.notice(order_id, "order.created")
        with notebook.take() as job:
            job.saw("completed", None, "a")
            job.done(Visit(state))
    assert notebook.unloaded() == {41}
    notebook.notice(42, "order.updated")
    notebook.notice(45, "order.created")  # este ni siquiera se miró
    assert notebook.unloaded() == {41, 45}
    work(notebook, LOADED)
    work(notebook, LOADED)
    notebook.notice(41, "order.updated")
    work(notebook, UNKNOWN)
    assert notebook.resolved([41, 42]) == set()
    notebook.close(41, "Lo cargué a mano")
    assert notebook.resolved([41, 42]) == {41}
    notebook.notice(41, "order.updated")
    work(notebook, Visit("by_hand", reason="changed_after_closing"), mark="b")
    assert notebook.resolved([41, 42]) == set()  # cambió: hasta que lo vuelvan a mirar, no se sabe


# --- Los productos

NO_PRICE = ("no_price", {})
REFUSED = ("shop_said_no", {"message": "no"})
MISSING = ("missing_in_shop", {})


def products(notebook: Notebook) -> list[tuple[str, str]]:
    return [(case["product"], case["reason"]) for case in notebook.board()["cases"]]


def test_a_product_has_one_open_case(notebook):
    for _ in range(3):
        notebook.product_problems({"SPK-001": NO_PRICE}, night=False)
    assert products(notebook) == [("SPK-001", "no_price")]
    notebook.product_problems({"SPK-001": REFUSED}, night=False)
    assert products(notebook) == [("SPK-001", "shop_said_no")]
    assert events(notebook) == ["product_needs_person", "product_needs_person"]


def test_a_product_case_closes_by_itself(notebook):
    notebook.product_problems({"SPK-001": NO_PRICE, "LMP-001": NO_PRICE}, night=False)
    notebook.product_problems({"LMP-001": NO_PRICE}, night=False)
    assert products(notebook) == [("LMP-001", "no_price")]
    assert notebook.board()["recent"][0]["facts"] == {"product": "SPK-001", "reason": "no_price"}


def test_missing_ones_open_only_at_night(notebook):
    notebook.product_problems({"SPK-001": MISSING}, night=False)
    assert products(notebook) == []
    notebook.product_problems({"SPK-001": MISSING}, night=True)
    assert products(notebook) == [("SPK-001", "missing_in_shop")]
    notebook.product_problems({"SPK-001": MISSING}, night=False)
    assert products(notebook) == [("SPK-001", "missing_in_shop")]  # de día no se cierra solo
    notebook.product_problems({}, night=False)
    assert products(notebook) == []  # y apenas aparece en el otro lado, sí


def test_a_product_closed_by_hand_is_not_told_again(notebook):
    notebook.product_problems({"SPK-001": MISSING}, night=True)
    assert notebook.close_product("SPK-001", "Es solo para el mostrador")
    assert not notebook.close_product("SPK-001", "ya estaba cerrado")
    assert not notebook.close_product("LMP-001", "nunca tuvo nada")
    notebook.product_problems({"SPK-001": MISSING}, night=True)
    assert products(notebook) == []
    notebook.product_problems({"SPK-001": NO_PRICE}, night=False)  # esto es otra cosa
    assert products(notebook) == [("SPK-001", "no_price")]


def test_a_solved_product_that_breaks_again_is_told(notebook):
    notebook.product_problems({"SPK-001": NO_PRICE}, night=False)
    notebook.close_product("SPK-001", "Le pongo el precio mañana")
    notebook.product_problems({}, night=False)  # se lo pusieron
    notebook.product_problems({"SPK-001": NO_PRICE}, night=False)  # y se lo volvieron a sacar
    assert products(notebook) == [("SPK-001", "no_price")]


def test_closing_a_product_needs_a_note(notebook):
    notebook.product_problems({"SPK-001": NO_PRICE}, night=False)
    with pytest.raises(ValueError, match="motivo"):
        notebook.close_product("SPK-001", " ")


def test_a_case_is_of_an_order_or_of_a_product(notebook):
    notebook.notice(42, "order.created")
    row = "INSERT INTO cases (order_id, product, reason, facts, opened) VALUES ({}, 'x', '{{}}', :now)"
    for owner in ("NULL, NULL", "42, 'SPK-001'"):
        with (
            pytest.raises(DatabaseError, match="an_order_or_a_product"),
            notebook.engine.begin() as connection,
        ):
            connection.execute(text(row.format(owner)), {"now": "2026-12-28 12:00:00"})


def test_a_change_in_a_product_goes_to_the_history(notebook):
    notebook.changed_product("SPK-001", "new_stock", "10", "9")
    [row] = notebook.board()["recent"]
    assert (row["what"], row["order"]) == ("new_stock", None)
    assert row["facts"] == {"product": "SPK-001", "before": "10", "after": "9"}


def test_the_board_knows_when_it_looked_and_checked(notebook, clock):
    board = notebook.board()
    assert (board["looked"], board["last_check"], notebook.last_check()) == (None, None, None)
    notebook.looked()
    notebook.checked(orders=40, products=60, again=2, fixed=1)
    board = notebook.board()
    assert board["looked"] == clock()
    assert board["last_check"] == {
        "made": clock(), "orders": 40, "products": 60, "again": 2, "fixed": 1,
    }  # fmt: skip
    clock.forward(60)
    assert notebook.last_check() == board["last_check"]["made"]
