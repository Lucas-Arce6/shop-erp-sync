"""Jugar un día de ventas, sin Docker: las reglas de quien mira el reloj."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from exam.count import Count
from exam.play import (
    CONNECTORS,
    Errands,
    Operator,
    Window,
    checked_at_night,
    doubts,
    during,
    environment,
    save,
    settle,
    stay_off,
    wipe,
)
from hub.errors import NoAnswer

FINE = Count((), (), (), (), (), 0)
BAD = Count((7,), (), (), (), (), 0)


class Time:
    """Un reloj que avanza solo cuando alguien espera."""

    def __init__(self):
        self.at = 0.0

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.at += seconds


@pytest.fixture
def time() -> Time:
    return Time()


# --- El circuito


@pytest.mark.parametrize(
    "project", ["shop-erp-sync", "shop-erp-sync-try", "", "shop-erp-sync-exam-", "otro-exam-direct"]
)
def test_only_deletes_exam_circuits(monkeypatch, project):
    """`down -v` borra las bases. El circuito de siempre tiene pedidos de verdad."""
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", project)
    done = []
    with pytest.raises(SystemExit, match="no es del examen"):
        wipe(lambda *args: done.append(args))
    assert done == []


@pytest.mark.parametrize("name", CONNECTORS)
def test_each_connector_has_its_own_circuit(monkeypatch, name):
    env = environment(name, seed=1)
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", env["COMPOSE_PROJECT_NAME"])
    done = []
    wipe(lambda *args: done.append(args))
    assert done == [("down", "-v", "--remove-orphans")]


def test_circuits_do_not_share_ports():
    ports = [
        value
        for name in CONNECTORS
        for variable, value in environment(name, 1).items()
        if variable.endswith("_PORT")
    ]
    assert len(ports) == 12 == len(set(ports))
    assert not set(ports) & {"8080", "8069", "8090", "8025", "18080", "18069", "18090", "18025"}


def test_the_hub_goes_as_it_is():
    """Ningún ajuste para el examen: con los tiempos de fábrica."""
    assert not {"SWEEP_SECONDS", "TELL_AFTER_SECONDS"} & set(environment("hub", 1))


def test_the_same_day_for_everyone():
    same = {"EXAM_SEED", "EXAM_CALM", "EXAM_SHORT"}
    days = [
        {name: value for name, value in environment(c, 7, calm=True).items() if name in same}
        for c in CONNECTORS
    ]
    assert days[0] == {"EXAM_SEED": "7", "EXAM_CALM": "1", "EXAM_SHORT": ""}
    assert days[0] == days[1] == days[2]


# --- El operario


def test_the_operator_waits_three_minutes():
    operator = Operator(patience=180)
    assert not operator.look(on=True, now=0)
    assert not operator.look(on=False, now=100)
    assert not operator.look(on=False, now=279)
    assert operator.look(on=False, now=280)


def test_the_operator_starts_again_if_they_came_back():
    operator = Operator(patience=180)
    operator.look(on=False, now=100)
    operator.look(on=True, now=200)  # los prendió el conector solo
    assert not operator.look(on=False, now=290)
    assert operator.look(on=False, now=470)
    assert [(window.start, window.end) for window in operator.windows(now=500)] == [
        (100, 200),
        (290, 500),
    ]


def test_the_same_three_minutes_for_everyone():
    """Con Odoo caído, la tienda puede haber apagado sola los avisos del más lento. Si el operario siguiera
    contando desde ahí, los prendería apenas empieza la falla, y a ese conector no le tocaría."""
    operator = Operator(patience=180)
    operator.look(on=False, now=150)
    operator.went_off(now=330)
    assert not operator.look(on=False, now=335)
    assert operator.look(on=False, now=510)
    assert [(window.start, window.end) for window in operator.windows(now=520)] == [(150, 520)]


# --- Lo que hace la gente


def test_what_cannot_be_done_yet_is_done_later(time):
    """Odoo está apagado: quien trabaja en el depósito prueba más tarde."""
    errands, tries = Errands(time.now), []

    def work() -> bool:
        tries.append(time.at)
        return len(tries) == 3

    errands.add(10, work)
    while errands.pending:
        errands.step()
        time.sleep(1)
    assert tries == [10, 13, 16]


def test_one_stuck_errand_does_not_stop_the_rest(time):
    errands, done = Errands(time.now), []
    errands.add(0, lambda: False)
    errands.add(1, lambda: bool(done.append("otro")) or True)
    time.sleep(1)
    errands.step()
    assert (done, errands.pending) == (["otro"], 1)


# --- Hasta cuándo se espera


def test_the_run_stops_when_all_is_clean(time):
    """Cuenta desde la última compra hasta que quedó bien. Después espera un rato: un aviso repetido
    todavía puede arruinarlo."""
    found, caught_up = settle(
        lambda: BAD if time.at < 30 else FINE,
        lambda: False,
        cap=420,
        quiet=45,
        now=time.now,
        sleep=time.sleep,
    )
    assert found is FINE
    assert 30 <= caught_up <= 35
    assert 75 <= time.at <= 85


def test_if_it_breaks_again_it_starts_over(time):
    def look() -> Count:
        return BAD if time.at < 30 or 60 < time.at < 70 else FINE

    _, caught_up = settle(look, lambda: False, 420, 45, time.now, time.sleep)
    assert 70 <= caught_up <= 75


def test_it_waits_for_what_people_have_to_do(time):
    """Falta despachar algo: todavía no terminó."""
    _, caught_up = settle(lambda: FINE, lambda: time.at < 100, 420, 45, time.now, time.sleep)
    assert 100 <= caught_up <= 105


def test_what_never_catches_up_has_a_limit(time):
    found, caught_up = settle(lambda: BAD, lambda: False, 420, 45, time.now, time.sleep)
    assert (found, caught_up) == (BAD, None)
    assert 420 <= time.at <= 430


def test_a_look_that_fails_is_done_again(time):
    def look() -> Count:
        if time.at < 20:
            raise NoAnswer("warehouse", "ReadTimeout")
        return FINE

    found, caught_up = settle(look, lambda: False, 420, 45, time.now, time.sleep)
    assert found is FINE and caught_up >= 20


# --- Si la corrida vale

WINDOWS = [Window("kill", 30, 45), Window("warehouse_off", 60, 250)]


def unanswered(at: float, which: str) -> dict:
    return {"at": at, "what": "unanswered", "which": which, "took": 0}


def test_a_late_day_is_not_valid():
    """La compu se trabó: ese conector no recibió el mismo día que los otros."""
    assert doubts(19, 20, [], WINDOWS, []) == []
    assert "21 s tarde" in doubts(21, 20, [], WINDOWS, [])[0]


def test_a_purchase_that_failed_is_not_valid():
    assert "NoAnswer" in doubts(0, 20, ["shop: NoAnswer"], WINDOWS, [])[0]


def test_what_nobody_broke_is_not_valid():
    planned = [unanswered(31, "connector"), unanswered(251, "warehouse")]
    assert doubts(0, 20, [], WINDOWS, planned) == []
    assert len(doubts(0, 20, [], WINDOWS, [*planned, unanswered(100, "connector")])) == 1
    assert len(doubts(0, 20, [], WINDOWS, [*planned, unanswered(31, "warehouse")])) == 1
    assert doubts(0, 20, [], [], [{"at": 5, "what": "lost", "which": "x"}]) == []


def test_who_waited_in_vain_since_the_fault_does_not_count():
    """El que llamó con todo cortado puede cansarse de esperar cuando ya volvió."""
    late = {"at": 54, "took": 10, "what": "unanswered", "which": "connector"}
    assert doubts(0, 20, [], WINDOWS, [late]) == []
    assert doubts(0, 20, [], WINDOWS, [late | {"took": 2}])
    early = {"at": 262, "took": 200, "what": "unanswered", "which": "warehouse"}
    assert doubts(0, 20, [], WINDOWS, [early]) == []


def test_a_connector_that_does_not_understand_the_shop_is_not_valid():
    refused = {"at": 5, "what": "refused", "which": "42"}
    assert "42" in doubts(0, 20, [], WINDOWS, [refused])[0]


@pytest.mark.parametrize(("start", "end", "helped"), [(1, 2, False), (2, 4, True), (4, 23, False)])
def test_the_check_of_the_night_does_not_count(start, end, helped):
    """A las tres el hub compara todo: en el medio de una corrida, sería una ayuda que no tiene siempre."""
    zone = ZoneInfo("America/Argentina/Buenos_Aires")
    day = datetime(2026, 12, 29, tzinfo=zone)
    assert checked_at_night(day.replace(hour=start), day.replace(hour=end)) is helped


def test_which_fault_was_on():
    """Un aviso tarda unos segundos: lo comprado justo antes de un corte llega cuando ya está cortado. Y una
    cancelación se puede perder mucho después de la compra."""
    assert during([40, None], WINDOWS) == ["kill"]
    assert during([28], WINDOWS) == ["kill"]
    assert during([46], WINDOWS) == []
    assert during([10, 100], WINDOWS) == ["warehouse_off"]


# --- Apagar los avisos de verdad


class Shop:
    """La tienda, que al terminar una entrega guarda el aviso entero, prendido como estaba al empezarla."""

    def __init__(self, time: Time, deliveries: dict[int, float]):
        self.time, self.deliveries, self.on = time, deliveries, True

    def waiting(self) -> set[int]:
        for number, ends in list(self.deliveries.items()):
            if ends <= self.time.now():
                del self.deliveries[number]
                self.on = True
        return set(self.deliveries)

    def turn_off(self) -> bool:
        self.waiting()
        had_to, self.on = self.on, False
        return had_to


def test_the_notices_stay_off(time):
    shop = Shop(time, {1: 4, 2: 9})
    assert stay_off(shop.turn_off, shop.waiting, 90, time.now, time.sleep)
    assert time.now() >= 9
    assert (shop.waiting(), shop.on) == (set(), False)


def test_with_nothing_on_the_way_it_takes_a_moment(time):
    """Si durara más, podría apagar los que el hub acaba de prender."""
    shop = Shop(time, {})
    assert stay_off(shop.turn_off, shop.waiting, 90, time.now, time.sleep)
    assert time.now() <= 3


def test_notices_that_never_stay_off_are_not_a_valid_run(time):
    shop = Shop(time, {1: 9999})
    assert not stay_off(shop.turn_off, shop.waiting, 90, time.now, time.sleep)
    assert not stay_off(lambda: True, set, 90, time.now, time.sleep)  # alguien los prende siempre
    assert "avisos" in doubts(0, 20, [], WINDOWS, [], stayed_off=False)[0]


# --- Guardar


def test_a_cut_run_leaves_no_result(tmp_path, monkeypatch):
    """Se guarda entero o no se guarda."""
    file = tmp_path / "runs" / "direct.json"
    with pytest.raises(TypeError):
        save(file, {"algo": object()})
    assert not file.exists()
    save(file, {"número": 1})
    assert json.loads(file.read_text("utf-8")) == {"número": 1}
    assert [path.name for path in file.parent.iterdir()] == ["direct.json"]


def test_a_connector_leaves_nothing_to_the_next_one():
    """Cada ronda suma las variables de uno arriba de las del otro: si el de reintentos dejara las suyas, el
    directo también reintentaría."""
    everyone = {name: environment(name, 1) for name in CONNECTORS}
    names = {variable for env in everyone.values() for variable in env}
    assert {"RETRIES", "CONNECTOR_URL"} <= names
    assert all(set(env) == names for env in everyone.values())
    assert not (everyone["retries"] | everyone["direct"])["RETRIES"]
    assert not (everyone["hub"] | everyone["direct"])["CONNECTOR_URL"]
