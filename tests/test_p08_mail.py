"""Los mails: lo justo para enterarse, una sola vez, y que ninguno frene a los pedidos."""

import re
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import pytest
from fake_shop import FakeShop
from p08_samples import client

import hub.mail
import start
from hub.errors import Failed
from hub.mail import KEY_DAYS, Mailer
from hub.notebook import Notebook, Visit
from hub.words import LANGUAGES, letter
from hub.words_es import LETTERS
from hub.worker import Config, Worker
from run_hub import Alarm

CONFIG = Config()


class Mailbox:
    """Una casilla que se puede romper."""

    def __init__(self):
        self.mails: list[EmailMessage] = []
        self.broken = False
        self.tried = 0

    def __call__(self, message: EmailMessage) -> None:
        self.tried += 1
        if self.broken:
            raise ConnectionRefusedError("no hay nadie")
        self.mails.append(message)

    def subjects(self) -> list[str]:
        return [mail["Subject"] for mail in self.mails]

    def last(self) -> str:
        return self.mails[-1].get_content()


@pytest.fixture
def box() -> Mailbox:
    return Mailbox()


@pytest.fixture
def mailer(notebook, box) -> Mailer:
    return Mailer(notebook, box, CONFIG)


def wait(mailer: Mailer, seconds: float) -> None:
    """Pasa ese rato, y a cada paso se fija si hay algo para mandar."""
    clock = mailer.notebook.now
    until, stride = clock() + timedelta(seconds=seconds), max(10, seconds / 120)
    while clock() < until:
        clock.forward(min(stride, (until - clock()).total_seconds()))
        mailer.step()


def stuck(notebook: Notebook, order_id: int, reason: str, **facts) -> None:
    """El pedido queda para que lo mire una persona."""
    notebook.notice(order_id, "order.updated")
    with notebook.take() as job:
        job.saw("processing", None, "a")
        job.done(Visit("new", reason=reason, facts=facts))


# --- Un sistema no anda


def test_a_short_cut_sends_nothing(mailer, notebook, box):
    notebook.down("warehouse", "ConnectError")
    wait(mailer, CONFIG.tell_after - 1)
    notebook.up("warehouse")
    wait(mailer, 3600)
    assert box.mails == []


def test_down_and_back_are_one_mail_each(mailer, notebook, box):
    notebook.down("warehouse", "ConnectError")
    wait(mailer, 3600)
    assert len(box.mails) == 1
    assert "El depósito" in box.subjects()[0] and "ConnectError" in box.last()
    assert "12:00" in box.last()  # la hora de acá, y no la universal
    for order_id in (42, 43):
        notebook.notice(order_id, "order.created")
    notebook.up("warehouse")
    wait(mailer, 3600)
    assert len(box.mails) == 2
    assert "volvió" in box.subjects()[1] and "2 pedidos" in box.last()
    notebook.down("warehouse", "ConnectError")  # otro corte, otro día
    wait(mailer, 3600)
    assert len(box.mails) == 3


def test_a_cut_told_too_late_is_one_mail(mailer, notebook, box):
    """La casilla no andaba durante el corte. Cuando vuelve, ya no sirve el que decía "no anda"."""
    box.broken = True
    notebook.down("shop", "ConnectError")
    wait(mailer, 1200)
    notebook.up("shop")
    wait(mailer, 60)
    box.broken = False
    wait(mailer, 7200)
    assert box.subjects() == ["La tienda volvió"]
    assert "20 min" in box.last()


def test_an_expired_key_says_what_to_do(mailer, notebook, box):
    notebook.down("warehouse", "HTTP 401 Invalid apikey")
    wait(mailer, 600)
    assert "start.py" in box.last()


# --- Los sistemas andan, y algo que hace el hub cada tanto falla siempre

CHORES = {
    "sweep": "El repaso de la tienda",
    "mirror": "La comparación del stock",
    "check": "El control de la noche",
}


@pytest.fixture
def worker(notebook, shop, fake) -> Worker:
    return Worker(notebook, shop.client(), client(fake), CONFIG)


def about_not_working(box: Mailbox) -> list[str]:
    return [text for text in box.subjects() if text.endswith(("no anda", "volvió"))]


def pass_time(worker: Worker, mailer: Mailer, seconds: float) -> None:
    for _ in range(round(seconds / 10)):
        while worker.step():
            pass
        mailer.step()
        mailer.notebook.now.forward(10)


@pytest.mark.parametrize("chore", CHORES)
@pytest.mark.parametrize("error", [Failed("shop", "HTTP 500 oh no"), KeyError("total")])
def test_a_chore_that_always_fails_is_told(
    worker, mailer, notebook, box, shop, monkeypatch, chore, error
):
    """La tienda y el depósito contestan, así que no es un corte: sin este mail, no se entera nadie."""

    def broken(*args):
        raise error

    with monkeypatch.context() as patched:
        patched.setattr(f"hub.worker.{chore}", broken)
        pass_time(worker, mailer, 200)
        assert about_not_working(box) == []
        shop.buy(42)
        notebook.notice(42, "order.created")
        pass_time(worker, mailer, 900)
        assert notebook.systems_down() == {}
        assert notebook.board()["orders"][0]["state"] == "loaded"  # los pedidos siguen
        assert about_not_working(box) == [f"{CHORES[chore]} no anda"]
    pass_time(worker, mailer, 400)
    assert about_not_working(box)[1:] == [f"{CHORES[chore]} volvió"]


def test_a_chore_that_fails_once_is_not_told(worker, mailer, box, monkeypatch):
    def broken(*args):
        raise Failed("shop", "HTTP 500")

    with monkeypatch.context() as patched:
        patched.setattr("hub.worker.mirror", broken)
        pass_time(worker, mailer, 60)
    pass_time(worker, mailer, 600)
    assert about_not_working(box) == []


def test_a_cut_is_one_mail_even_if_a_chore_was_failing(mailer, notebook, box):
    notebook.down("mirror", "warehouse: HTTP 500")  # empezó a fallar justo antes de caerse
    notebook.down("warehouse", "ConnectError")
    wait(mailer, 3600)
    assert box.subjects() == ["El depósito no anda"]


# --- Algo necesita una persona


def test_twenty_orders_with_the_same_code_are_one_mail(mailer, notebook, box):
    for order_id in range(1, 21):
        stuck(notebook, order_id, "unknown_code", codes=["LAMP-X"])
        wait(mailer, 1)
    wait(mailer, 3600)
    assert len(box.mails) == 1
    assert box.last().count("LAMP-X") == 1  # una frase, y los otros 19 números al lado
    assert all(re.search(rf"\b{order_id}\b", box.last()) for order_id in range(1, 21))


def test_another_order_with_that_code_sends_nothing(mailer, notebook, box):
    stuck(notebook, 42, "unknown_code", codes=["LAMP-X", "LAMP-Y"])
    wait(mailer, 3600)
    stuck(notebook, 43, "unknown_code", codes=["LAMP-Y"])
    wait(mailer, 3600)
    assert len(box.mails) == 1
    stuck(notebook, 44, "unknown_code", codes=["LAMP-Z"])  # este es otro problema
    wait(mailer, 3600)
    assert len(box.mails) == 2 and "LAMP-Y" not in box.last()
    for order_id in (42, 43, 44):
        notebook.close(order_id, "Creé los tres productos")
    stuck(notebook, 45, "unknown_code", codes=["LAMP-Y"])  # se había resuelto, y volvió
    wait(mailer, 3600)
    assert len(box.mails) == 3


def test_two_customers_out_of_stock_are_both_told(mailer, notebook, box):
    """El código es el mismo, pero hay que avisarle a cada cliente."""
    for order_id in (42, 43):
        stuck(notebook, order_id, "short_of_stock", order=f"S{order_id}", codes=["SPK-001"])
        wait(mailer, 3600)
    assert len(box.mails) == 2 and "S43" in box.last()


def test_a_case_solved_in_a_minute_sends_nothing(mailer, notebook, box):
    stuck(notebook, 42, "unknown_code", codes=["LAMP-X"])
    wait(mailer, CONFIG.gather - 1)
    notebook.notice(42, "order.updated")
    with notebook.take() as job:
        job.done(Visit("loaded", sale=(7, "S00007")))
    wait(mailer, 3600)
    assert box.mails == []


def test_a_product_is_told_too(mailer, notebook, box):
    notebook.product_problems({"SPK-001": ("no_price", {})}, night=False)
    wait(mailer, 3600)
    assert len(box.mails) == 1 and "SPK-001" in box.last()


def test_a_name_with_a_line_break_does_not_break_the_mail(mailer, notebook, box):
    """Lo escribe un cliente: que no pueda armar un renglón, ni un encabezado, ni pintar la terminal."""
    names = ["Ana\r\nBcc: otra@mail.test", "Ana\x1b[31m"]
    stuck(notebook, 42, "two_customers", email="ana@mail.test", customers=names)
    wait(mailer, 3600)
    [mail] = box.mails
    assert mail["Bcc"] is None and "\nBcc" not in mail.get_content()
    assert "\x1b" not in mail.get_content()
    assert "Ana Bcc: otra@mail.test" in mail.get_content()


# --- La clave y el control


@pytest.mark.parametrize(("days", "expected"), [(KEY_DAYS, 0), (KEY_DAYS - 1, 1), (-3, 1)])
def test_key_about_to_expire_is_told_once(notebook, box, days, expected):
    expires = notebook.now().date() + timedelta(days=days)
    mailer = Mailer(notebook, box, CONFIG, lambda: expires)
    wait(mailer, 3600)
    assert len(box.mails) == expected
    for mail in box.mails:
        assert "start.py" in mail.get_content() and f"{expires:%d/%m}" in mail.get_content()


def test_when_it_is_told_start_makes_another():
    """Si el mail dice "corré start.py", ese día start.py tiene que sacar una nueva."""
    assert start.RENEW_DAYS == KEY_DAYS


def test_without_a_key_there_is_nothing_to_tell(notebook, box):
    wait(Mailer(notebook, box, CONFIG, lambda: None), 3600)
    assert box.mails == []


def test_the_check_is_one_mail(mailer, notebook, box):
    stuck(notebook, 42, "short_of_stock", order="S00001", codes=["SPK-001"])
    wait(mailer, 3600)  # este ya se avisó ayer, y nadie lo miró
    notebook.checked(orders=40, products=60, again=1, fixed=2)
    stuck(notebook, 43, "repeated", orders=["S00002"])  # esto lo encontró el control
    wait(mailer, 3600)
    assert len(box.mails) == 2  # uno solo con todo, y no otro más por el 43
    said = box.last()
    assert all(word in said for word in ("40 pedidos", "60 productos", "S00001", "S00002"))


def test_a_check_with_nothing_to_say_is_short(mailer, notebook, box):
    notebook.checked(orders=40, products=60, again=0, fixed=0)
    wait(mailer, 3600)
    assert len(box.mails) == 1
    assert "todo igual" in box.subjects()[0]


# --- Cuando el mail no sale


def test_a_broken_mailbox_stops_nothing(notebook, shop: FakeShop, fake, box, clock):
    worker = Worker(notebook, shop.client(), client(fake), CONFIG)
    mailer = Mailer(notebook, box, CONFIG)
    box.broken = True
    stuck(notebook, 42, "no_email")
    wait(mailer, 60)
    shop.buy(43)
    worker.step()
    mailer.step()
    assert len(fake.rows("sale.order")) == 1
    tried = box.tried
    wait(mailer, 24 * 3600)
    assert 20 < box.tried - tried < 30  # de a poco: 1, 5 y 20 minutos, y después cada hora
    box.broken = False
    wait(mailer, 3600)
    assert len(box.mails) == 1
    wait(mailer, 3600)
    assert len(box.mails) == 1


def test_one_that_never_goes_out_does_not_hold_the_rest(notebook, box, clock):
    """La casilla anda, pero a uno lo rechaza siempre."""

    def picky(message: EmailMessage) -> None:
        if "SPK-001" in message.get_content():
            raise ValueError("a este no lo quiero")
        box(message)

    mailer = Mailer(notebook, picky, CONFIG)
    notebook.product_problems({"SPK-001": ("no_price", {})}, night=False)
    wait(mailer, 120)
    notebook.down("shop", "ConnectError")
    wait(mailer, 3600)
    assert len(box.mails) == 1 and "La tienda" in box.subjects()[0]


def test_the_same_mail_has_the_same_number(mailer, notebook, box):
    """Si salió y se perdió la respuesta, va otra vez: así la casilla puede ver que es el mismo."""
    notebook.down("shop", "ConnectError")
    wait(mailer, 600)
    first = box.mails[0]["Message-ID"]
    assert re.fullmatch(r"<[0-9a-f]+@hub>", first)
    notebook.up("shop")
    wait(mailer, 600)
    assert box.mails[1]["Message-ID"] != first


# --- Sin la base no se puede anotar nada


def test_without_the_notebook_one_mail_goes_out(box, clock):
    alarm = Alarm(box, CONFIG, clock)
    for _ in range(int(CONFIG.tell_after / 5)):
        alarm.failed(ConnectionError("sin base"))
        clock.forward(5)
    assert box.mails == []
    box.broken = True  # justo ahí no anda el mail: se insiste
    alarm.failed(ConnectionError("sin base"))
    box.broken = False
    for _ in range(100):
        clock.forward(60)
        alarm.failed(ConnectionError("sin base"))
    assert len(box.mails) == 1
    assert "ConnectionError" in box.last()
    alarm.fine()
    alarm.failed(ConnectionError("sin base"))
    assert len(box.mails) == 1  # empieza a contar de nuevo


# --- Las palabras


FACTS = {
    "system_down": {"system": "shop", "since": "2026-12-28T15:00:00+00:00", "detail": "HTTP 500"},
    "system_up": {"system": "shop", "seconds": 600, "waiting": 7},
    "cases": {"cases": [{"order": 42, "product": None, "reason": "no_email", "facts": {}}]},
    "key": {"expires": "2027-03-28"},
    "check": {"orders": 40, "products": 60, "again": 2, "fixed": 1, "cases": []},
    "no_notebook": {"since": "2026-12-28T15:00:00+00:00", "detail": "OperationalError"},
}


def test_every_mail_has_a_sentence():
    source = "".join(
        Path(module.__file__).read_text("utf-8") for module in (hub.mail, __import__("run_hub"))
    )
    used = set(re.findall(r'(?:write_mail|envelope)\([^)]*?"(\w+)"', source, re.DOTALL))
    assert used == set(LETTERS) == set(FACTS)


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("kind", FACTS)
def test_a_letter_is_complete(kind, lang):
    subject, body = letter(kind, FACTS[kind], CONFIG.zone, lang)
    assert subject and "\n" not in subject and len(subject) < 90
    assert not re.search(r"[{}\[\]]|None", subject + body)


def test_numbers_agree(mailer, notebook, box):
    """ "1 pedido", y no "1 pedidos"."""
    _, one = letter("check", FACTS["check"] | {"orders": 1, "products": 1}, CONFIG.zone)
    assert "1 pedido " in one and "1 producto" in one and "1 pedidos" not in one


def test_dates_are_from_here():
    moment = datetime(2026, 12, 28, 2, 30, tzinfo=UTC).isoformat()
    _, body = letter("system_down", FACTS["system_down"] | {"since": moment}, CONFIG.zone)
    assert "23:30" in body
    assert date(2027, 3, 28).strftime("%d/%m") in letter("key", FACTS["key"], CONFIG.zone)[1]


def test_the_mail_goes_in_the_chosen_language(notebook, box):
    mailer = Mailer(notebook, box, Config(lang="en"))
    notebook.down("warehouse", "ConnectError")
    stuck(notebook, 42, "unknown_code", codes=["LAMP-X"])
    wait(mailer, 3600)
    assert box.subjects() == ["Something to look at", "The warehouse is not working"]
    told, down = (mail.get_content() for mail in box.mails)
    assert "Order 42 " in told and "LAMP-X" in told
    assert "28 December at 12:00" in down and "Orders are not lost" in down


def test_without_the_notebook_the_mail_goes_in_that_language_too(box, clock):
    alarm = Alarm(box, Config(lang="en", tell_after=0), clock)
    alarm.failed(ConnectionError("sin base"))
    assert box.subjects() == ["The hub cannot work"]


def test_an_unknown_language_stops_at_the_start():
    with pytest.raises(ValueError, match="es o en"):
        Config(lang="fr")


@pytest.mark.parametrize("lang", ["es", "en"])
def test_what_needs_a_person_comes_with_the_link(notebook, box, lang):
    """Del mail a la página, donde se resuelve, sin buscar nada."""
    page = "http://localhost:18090"
    stuck(notebook, 42, "unknown_code", codes=["LAMP-X"])
    wait(Mailer(notebook, box, Config(lang=lang, page=page)), 3600)
    assert box.last().rstrip().endswith(page)
    found = FACTS["check"] | {"cases": FACTS["cases"]["cases"]}
    _, body = letter("check", found, CONFIG.zone, lang, page)
    assert body.rstrip().endswith(page)
