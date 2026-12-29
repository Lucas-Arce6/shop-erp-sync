"""El cuaderno del hub, en SQL: qué avisaron, qué falta hacer, en qué quedó cada pedido y qué pasó.

Guarda y encuentra; no decide nada sobre los pedidos. En el circuito la base es Postgres, y en los tests,
un archivo SQLite. Tres cosas se las exige a la base misma, para que valgan aunque el programa tenga un
error: un pedido o un producto tiene un solo caso abierto, ningún mail se anota dos veces, y del historial
no se borra ni se cambia nada.

Un pedido se trabaja con su renglón trabado en la base hasta terminar. Por eso nunca lo tienen dos a la
vez, y si al que trabajaba lo matan, la base lo suelta en el acto: no hay ninguna marca de "tomado" que
alguien tenga que limpiar.
"""

from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from sqlalchemy import (
    DDL,
    JSON,
    CheckConstraint,
    ColumnElement,
    Connection,
    DateTime,
    ForeignKey,
    Index,
    and_,
    create_engine,
    delete,
    event,
    func,
    inspect,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, aliased, mapped_column
from sqlalchemy.types import TypeDecorator

IN_THE_WAREHOUSE = ("loaded", "shipped", "cancelled")  # está en Odoo: cerrar un caso no cambia eso
NIGHT_ONLY = {"missing_in_shop", "missing_in_warehouse"}  # puede ser que recién lo estén cargando
OVER = "over"  # la marca de un caso de un producto que cerró una persona, y después se arregló
LET_GO = {  # al cerrar uno de estos, una persona decidió que ese pedido ya no va a salir por acá
    "cancelled_in_warehouse",
    "delivery_cancelled",
    "changed_after_closing",
}
SYSTEMS = ("shop", "warehouse")  # sin uno de estos no se puede trabajar
RECENT = 60  # cuántos pedidos, y cuántos renglones del historial, muestra el tablero


class Moment(TypeDecorator):
    """Un instante, siempre en hora universal. SQLite se olvida de cuál es: acá se lo recuerda."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


# --- Las tablas -------------------------------------------------------------------------------


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: Moment, dict: JSON, list: JSON}


class NoticeRow(Base):
    """Un aviso de la tienda. Solo el tema y el número: lo demás se le pregunta a ella."""

    __tablename__ = "notices"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(index=True)
    topic: Mapped[str]
    received: Mapped[datetime]


class OrderRow(Base):
    """Un pedido de la tienda, y cuál es en Odoo."""

    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)  # el de la tienda
    state: Mapped[str]
    shop_status: Mapped[str | None]
    shop_modified: Mapped[datetime | None]
    read: Mapped[datetime | None]  # cuándo lo leímos por última vez
    mark: Mapped[str | None]  # la huella de lo que decía
    tries: Mapped[int]  # las fallas seguidas
    sale_id: Mapped[int | None]
    sale_name: Mapped[str | None]
    there: Mapped[str | None]  # la última novedad que se vio en Odoo (ver `orders.news`)
    item: Mapped[str | None]  # el código de su primer producto, para reconocerlo en el tablero


class PendingRow(Base):
    """Mirar este pedido, a partir de tal momento."""

    __tablename__ = "pending"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    due: Mapped[datetime] = mapped_column(index=True)
    asked: Mapped[datetime]
    why: Mapped[str]  # notice, sweep, warehouse, night, retry o person


class CaseRow(Base):
    """Algo de un pedido, o de un producto, que tiene que mirar una persona. El motivo es un código; la
    frase se arma al mostrarlo."""

    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    product: Mapped[str | None]  # el código
    reason: Mapped[str]
    facts: Mapped[dict]
    mark: Mapped[str | None]  # cómo era el pedido en la tienda
    opened: Mapped[datetime]
    closed: Mapped[datetime | None]
    closed_by: Mapped[str | None]  # hub o person
    note: Mapped[str | None]
    told: Mapped[datetime | None]  # cuándo se avisó por mail

    __table_args__ = (
        CheckConstraint("(order_id IS NULL) <> (product IS NULL)", name="an_order_or_a_product"),
        *(
            Index(
                name,
                column,
                unique=True,
                postgresql_where=text("closed IS NULL"),
                sqlite_where=text("closed IS NULL"),
            )
            for name, column in (
                ("one_open_case_per_order", "order_id"),
                ("one_open_case_per_product", "product"),
            )
        ),
    )


class SystemRow(Base):
    """La tienda, el depósito, el que trabaja, el repaso, la mirada y el control: desde cuándo no andan, y
    la última señal de cada uno. La del control es de cuándo lo pidió una persona."""

    __tablename__ = "systems"
    name: Mapped[str] = mapped_column(primary_key=True)
    down_since: Mapped[datetime | None]
    detail: Mapped[str | None]
    seen: Mapped[datetime | None]


class SweepRow(Base):
    """Un repaso de la tienda, por si algún aviso no llegó."""

    __tablename__ = "sweeps"
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_time: Mapped[
        datetime
    ]  # la hora que tenía la tienda al empezar: desde ahí sigue el próximo
    made: Mapped[datetime]
    found: Mapped[int]
    turned_on: Mapped[list]


class CheckRow(Base):
    """Un control nocturno."""

    __tablename__ = "checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    made: Mapped[datetime]
    orders: Mapped[int]  # cuántos se compararon
    products: Mapped[int]
    again: Mapped[int]  # cuántos pedidos no coincidían, y se pidió revisar
    fixed: Mapped[int]  # cuántos productos hubo que corregir en la tienda


class MailRow(Base):
    """Un mail para mandar, o ya mandado. La clave dice de qué es: el mismo no se anota dos veces."""

    __tablename__ = "mails"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    kind: Mapped[str]
    facts: Mapped[dict]
    due: Mapped[datetime]
    tries: Mapped[int]
    sent: Mapped[datetime | None]


class HistoryRow(Base):
    __tablename__ = "history"
    id: Mapped[int] = mapped_column(primary_key=True)
    moment: Mapped[datetime]
    order_id: Mapped[int | None] = mapped_column(index=True)
    what: Mapped[str]
    facts: Mapped[dict]


for verb in ("UPDATE", "DELETE"):
    guard = f"""
        CREATE TRIGGER history_no_{verb.lower()} BEFORE {verb} ON history
        BEGIN SELECT RAISE(ABORT, 'the history only grows'); END"""
    event.listen(HistoryRow.__table__, "after_create", DDL(guard).execute_if(dialect="sqlite"))
for guard in (
    """CREATE OR REPLACE FUNCTION history_only_grows() RETURNS trigger LANGUAGE plpgsql AS
       $$ BEGIN RAISE EXCEPTION 'the history only grows'; END $$""",
    """CREATE TRIGGER history_only_grows BEFORE UPDATE OR DELETE OR TRUNCATE ON history
       FOR EACH STATEMENT EXECUTE FUNCTION history_only_grows()""",
):
    event.listen(HistoryRow.__table__, "after_create", DDL(guard).execute_if(dialect="postgresql"))


def bring_up_to_date(connection: Connection) -> None:
    """A un cuaderno de una etapa anterior se le suma lo que falta, sin tocar lo que hay. El de la 2 no
    tenía los casos de los productos, y el de la 4 no decía qué se compró.

    Los pedidos van primero, en el mismo orden en que los toma el que trabaja: si hay uno a medio hacer,
    se lo espera, y no se traban entre los dos.
    """
    tables = inspect(connection)
    if not tables.has_table("cases"):
        return

    def lacks(table: str, column: str) -> bool:
        return column not in {found["name"] for found in tables.get_columns(table)}

    changes = ["ALTER TABLE orders ADD COLUMN item VARCHAR"] if lacks("orders", "item") else []
    if lacks("cases", "product"):
        changes += STAGE_3
    for change in changes:
        connection.execute(text(change))


STAGE_3 = (
    "ALTER TABLE orders ADD COLUMN there VARCHAR",
    """ALTER TABLE cases
        ADD COLUMN product VARCHAR,
        ADD COLUMN told TIMESTAMP WITH TIME ZONE,
        ALTER COLUMN order_id DROP NOT NULL,
        ADD CONSTRAINT an_order_or_a_product CHECK ((order_id IS NULL) <> (product IS NULL))""",
    "CREATE UNIQUE INDEX one_open_case_per_product ON cases (product) WHERE closed IS NULL",
)


# --- Cómo termina un pedido -------------------------------------------------------------------


class ByHand(Exception):
    """Este pedido lo resolvió una persona: para que lo cargue el hub, hay que pedirlo aparte."""


@dataclass(frozen=True)
class Visit:
    """En qué quedó un pedido después de mirarlo. Con `reason`, además lo tiene que ver una persona."""

    state: str
    sale: tuple[int, str] | None = None  # número y nombre en Odoo
    reason: str | None = None
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    """Algo que está esperando a una persona."""

    id: int
    order: int | None
    product: str | None
    reason: str
    facts: dict
    opened: datetime
    told: datetime | None  # cuándo se avisó por mail

    def story(self) -> dict:
        """Lo que hace falta para contarlo."""
        return {
            "order": self.order,
            "product": self.product,
            "reason": self.reason,
            "facts": self.facts,
        }


@dataclass(frozen=True)
class Mail:
    """Uno que hay que mandar."""

    id: int
    key: str
    kind: str
    facts: dict
    tries: int


class Job:
    """Un pedido tomado para trabajar. Lo que se anota acá se guarda todo junto al terminar."""

    def __init__(self, session: Session, row: OrderRow, seen: list[int], now: datetime):
        self._session, self._row, self._seen, self._now = session, row, seen, now
        self.order_id, self.state, self.tries = row.id, row.state, row.tries
        self._closed = session.scalars(
            select(CaseRow)
            .where(CaseRow.order_id == row.id, CaseRow.closed_by == "person")
            .order_by(CaseRow.id.desc())
            .limit(1)
        ).first()
        # Qué resolvió la última vez una persona, y cómo era el pedido en ese momento.
        self.closed_reason = self._closed.reason if self._closed else None
        self.closed_mark = self._closed.mark if self._closed else None

    def saw(
        self, status: str, modified: datetime | None, mark: str, item: str | None = None
    ) -> None:
        """Lo que dijo la tienda. Vale aunque después falle Odoo: el repaso no lo trae de nuevo."""
        row = self._row
        row.shop_status, row.shop_modified, row.read, row.mark = status, modified, self._now, mark
        row.item = item or row.item

    def done(self, visit: Visit) -> None:
        self._forget_seen()
        row, facts = self._row, {}
        row.tries = 0
        if visit.sale:
            row.sale_id, row.sale_name = visit.sale
            facts = {"sale": row.sale_name}
        if row.state != visit.state:
            row.state = visit.state
            _write(self._session, self._now, row.id, visit.state, facts)
        self._settle_case(visit)

    def later(self, seconds: float, error: str) -> None:
        """Falló: se prueba de nuevo dentro de un rato."""
        self._forget_seen()
        self._row.tries += 1
        _ask(self._session, self._now, self.order_id, "retry", seconds)
        facts = {"error": error, "tries": self._row.tries, "again_in": seconds}
        _write(self._session, self._now, self.order_id, "failed", facts)

    def _forget_seen(self) -> None:
        """Lo que se pidió antes de empezar ya está hecho. Uno por uno y no "hasta el número tal": un
        aviso puede tener un número más bajo y terminar de guardarse recién ahora."""
        self._session.execute(delete(PendingRow).where(PendingRow.id.in_(self._seen)))

    def _settle_case(self, visit: Visit) -> None:
        session, now, order_id = self._session, self._now, self.order_id
        case = _open_case(session, order_id)
        if case and (case.reason, case.facts) == (visit.reason, visit.facts):
            case.mark = self._row.mark
            return
        if case:
            case.closed, case.closed_by = now, "hub"
            session.flush()  # antes de abrir otro: la base no deja tener dos
            if not visit.reason:
                _write(session, now, order_id, "solved", {"reason": case.reason})
        if not visit.reason:
            return
        old = self._closed
        already_answered = old and (old.reason, old.facts, old.mark) == (
            visit.reason,
            visit.facts,
            self._row.mark,
        )
        # Si no está en Odoo se avisa igual: esa respuesta ya no vale, y nadie más lo tiene.
        if already_answered and visit.state in IN_THE_WAREHOUSE:
            return
        row = CaseRow(order_id=order_id, reason=visit.reason, facts=visit.facts, opened=now)
        row.mark = self._row.mark
        session.add(row)
        _write(session, now, order_id, "needs_person", {"reason": visit.reason, **visit.facts})


def _write(session: Session, now: datetime, order_id: int | None, what: str, facts: dict) -> None:
    session.add(HistoryRow(moment=now, order_id=order_id, what=what, facts=facts))


def _ask(session: Session, now: datetime, order_id: int, why: str, seconds: float = 0) -> None:
    due = now + timedelta(seconds=seconds)
    session.add(PendingRow(order_id=order_id, why=why, asked=now, due=due))


def _open_case(session: Session, order_id: int) -> CaseRow | None:
    return session.scalars(
        select(CaseRow).where(CaseRow.order_id == order_id, CaseRow.closed.is_(None))
    ).first()


# --- El cuaderno ------------------------------------------------------------------------------


def clock() -> datetime:
    return datetime.now(UTC)


class Notebook:
    def __init__(self, url: str, now: Callable[[], datetime] = clock):
        patience = {"connect_timeout": 5} if url.startswith("postgresql") else {}
        self.engine = create_engine(url, pool_pre_ping=True, connect_args=patience)
        self.now = now
        with self.engine.begin() as connection:
            if connection.dialect.name == "postgresql":  # los dos programas arrancan a la vez
                connection.execute(text("SELECT pg_advisory_xact_lock(8090)"))
                bring_up_to_date(connection)
            Base.metadata.create_all(connection)

    def shut(self) -> None:
        self.engine.dispose()

    @contextmanager
    def _open(self) -> Iterator[Session]:
        with Session(self.engine) as session, session.begin():
            yield session

    # --- Lo que hay que hacer

    def notice(self, order_id: int, topic: str, item: str | None = None) -> None:
        """La tienda avisó algo de este pedido. `item` es lo que se compró, según el aviso: alcanza para
        mostrarlo mientras espera, y lo que vale se le pregunta a la tienda al tomarlo."""
        with self._open() as session:
            session.add(NoticeRow(order_id=order_id, topic=topic, received=self.now()))
            self._ask_for(session, [order_id], "notice", item)

    def ask(self, order_ids: Iterable[int], why: str) -> int:
        """Mirar estos pedidos apenas se pueda. Los que ya están esperando no se repiten: así, durante
        un corte largo, la fila no crece sola. Devuelve cuántos agregó."""
        with self._open() as session:
            wanted = list(dict.fromkeys(order_ids))
            due = (PendingRow.order_id.in_(wanted), PendingRow.due <= self.now())
            waiting = set(session.scalars(select(PendingRow.order_id).where(*due)))
            new = [order_id for order_id in wanted if order_id not in waiting]
            self._ask_for(session, new, why)
            return len(new)

    def _ask_for(
        self, session: Session, order_ids: Iterable[int], why: str, item: str | None = None
    ) -> None:
        insert = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}[self.engine.name]
        for order_id in order_ids:
            # Si ya está, no se lo toca: puede tenerlo tomado el que trabaja, y habría que esperarlo.
            new = insert(OrderRow).values(id=order_id, state="new", tries=0, item=item)
            session.execute(new.on_conflict_do_nothing())
            _ask(session, self.now(), order_id, why)

    @contextmanager
    def take(self) -> Iterator[Job | None]:
        """El pedido que espera hace más, trabado hasta salir. `None` si no hay ninguno.

        Si se sale con un error, o sin decir cómo terminó, queda todo como estaba.
        """
        while True:
            with self._open() as session:
                now = self.now()
                first = (
                    select(func.min(PendingRow.id))
                    .where(PendingRow.order_id == OrderRow.id, PendingRow.due <= now)
                    .scalar_subquery()
                )
                # Sin trabar la clave (FOR NO KEY UPDATE): así un aviso nuevo se anota sin esperar.
                lock = {"key_share": True, "skip_locked": True}
                waiting = select(OrderRow).where(first.is_not(None)).order_by(first).limit(1)
                row = session.scalars(waiting.with_for_update(**lock)).first()
                if row is None:
                    yield None
                    return
                mine = select(PendingRow).where(PendingRow.order_id == row.id)
                pending = session.scalars(mine).all()
                if any(one.due <= now for one in pending):
                    yield Job(session, row, [one.id for one in pending], now)
                    return
                # Otro lo terminó justo antes de que lo tomáramos: se busca el que sigue.

    # --- Lo que se ve en Odoo

    def waiting_to_ship(self) -> set[int]:
        """Los que están en Odoo y pueden traer novedades: todavía no salieron, o los cancelaron ahí y en la
        tienda siguen pagados."""
        still_paid = and_(OrderRow.state == "cancelled", OrderRow.shop_status == "processing")
        return self._orders_with(or_(OrderRow.state == "loaded", still_paid))

    def moved(self, there: dict[int, str | None]) -> int:
        """Anota la novedad de cada pedido en Odoo, como la dice `orders.news`. `None` es que va bien.

        Pide revisar solo los que cambiaron, y devuelve cuántos eran. Si se pidiera por cada uno que sigue
        igual, uno que falla se probaría en cada mirada. El que está rehaciendo una persona se deja para
        cuando lo confirme.
        """
        with self._open() as session:
            news = []
            for row in session.scalars(select(OrderRow).where(OrderRow.id.in_(list(there)))):
                if row.there != there[row.id]:
                    row.there = there[row.id]
                    if row.there != "draft":
                        news.append(row.id)
            self._ask_for(session, news, "warehouse")
            return len(news)

    # --- Qué pedidos tienen mercadería apartada

    def _orders_with(self, *terms: ColumnElement[bool]) -> set[int]:
        with self._open() as session:
            return set(session.scalars(select(OrderRow.id).where(*terms)))

    def unloaded(self) -> set[int]:
        """Los que no están en Odoo y pueden tener mercadería apartada, aunque la tienda ya no los dé por
        abiertos: los completados a mano, y los que todavía hay que mirar."""
        to_look_at = select(PendingRow.order_id)
        return self._orders_with(
            OrderRow.state.not_in(IN_THE_WAREHOUSE),
            or_(OrderRow.shop_status == "completed", OrderRow.id.in_(to_look_at)),
        )

    def resolved(self, order_ids: Iterable[int]) -> set[int]:
        """De estos, los que resolvió una persona: el hub ya no los va a cargar, o los cancelaron en Odoo y
        ella ya decidió qué hacer. Si después cambiaron y nadie los volvió a mirar, no cuentan."""
        wanted = OrderRow.id.in_(list(order_ids))
        open_ones = select(CaseRow.order_id).where(
            CaseRow.closed.is_(None), CaseRow.order_id.is_not(None)
        )
        newest = select(func.max(CaseRow.id)).group_by(CaseRow.order_id)
        decided = (
            select(CaseRow.order_id)
            .join(OrderRow)
            .where(
                wanted,
                CaseRow.id.in_(newest),
                CaseRow.closed_by == "person",
                CaseRow.reason.in_(LET_GO),
                CaseRow.mark == OrderRow.mark,
            )
        )
        return self._orders_with(
            wanted,
            or_(OrderRow.state == "by_hand", OrderRow.id.in_(decided)),
            OrderRow.id.not_in(open_ones),
        )

    # --- Los productos

    def product_problems(
        self, found: dict[str, tuple[str, dict]], night: bool, unsure: Collection[str] = ()
    ) -> None:
        """Deja los casos de productos como dice `found`: por cada código, el motivo y sus datos.

        Los de `NIGHT_ONLY` se abren solo en el control nocturno, pero se cierran apenas se arreglan. De
        los de `unsure` esta vez no se sabe: si tenían uno abierto, sigue abierto.
        """
        with self._open() as session:
            now, of_products = self.now(), CaseRow.product.is_not(None)
            open_ones = session.scalars(
                select(CaseRow).where(of_products, CaseRow.closed.is_(None))
            ).all()
            same = set()
            for case in open_ones:
                now_is = found.get(case.product)
                if now_is == (case.reason, case.facts) or (not now_is and case.product in unsure):
                    same.add(case.product)
                    continue
                case.closed, case.closed_by = now, "hub"
                if case.product not in found:
                    facts = {"product": case.product, "reason": case.reason}
                    _write(session, now, None, "product_solved", facts)
            session.flush()  # antes de abrir otros: la base no deja tener dos

            # Lo que ya contestó una persona no se pregunta de nuevo, mientras siga igual.
            by_a_person = (of_products, CaseRow.closed_by == "person", CaseRow.mark.is_(None))
            answered = session.scalars(select(CaseRow).where(*by_a_person)).all()
            for case in answered:
                if case.product not in found and case.product not in unsure:
                    case.mark = OVER
            answers = [(case.product, case.reason, case.facts) for case in answered]
            for code, (reason, facts) in found.items():
                told = code in same or (code, reason, facts) in answers
                if told or (reason in NIGHT_ONLY and not night):
                    continue
                session.add(CaseRow(product=code, reason=reason, facts=facts, opened=now))
                facts = {"product": code, "reason": reason, **facts}
                _write(session, now, None, "product_needs_person", facts)

    def changed_product(self, code: str, what: str, before: str, after: str) -> None:
        """Se cambió algo de un producto en la tienda. `what`: "new_stock", "new_price" u "offer_removed"."""
        with self._open() as session:
            facts = {"product": code, "before": before, "after": after}
            _write(session, self.now(), None, what, facts)

    def looked(self) -> None:
        """Se miraron los dos lados, y la tienda quedó al día."""
        with self._open() as session:
            self._system(session, "mirror").seen = self.now()

    # --- El control nocturno

    def checked(self, orders: int, products: int, again: int, fixed: int) -> None:
        with self._open() as session:
            session.add(
                CheckRow(
                    made=self.now(), orders=orders, products=products, again=again, fixed=fixed
                )
            )

    def in_line(self) -> set[int]:
        """Los que ya están anotados para mirar, ahora o más tarde."""
        return self._orders_with(OrderRow.id.in_(select(PendingRow.order_id)))

    def known_problems(self, order_ids: Iterable[int]) -> set[int]:
        """De estos, los que ya vio una persona: tienen un caso abierto, o lo cerró ella y desde entonces
        no cambiaron en la tienda."""
        with self._open() as session:
            newest = (
                select(func.max(CaseRow.id))
                .where(CaseRow.order_id.in_(list(order_ids)))
                .group_by(CaseRow.order_id)
            )
            rows = session.execute(
                select(CaseRow, OrderRow.mark).join(OrderRow).where(CaseRow.id.in_(newest))
            )
            return {
                case.order_id
                for case, mark in rows
                if case.closed is None or (case.closed_by == "person" and case.mark == mark)
            }

    def want_check(self) -> None:
        """Una persona pide el control ahora, sin esperar a la noche."""
        with self._open() as session:
            self._system(session, "check").seen = self.now()

    def check_wanted(self) -> datetime | None:
        """Cuándo lo pidió, si todavía no se hizo."""
        with self._open() as session:
            row = session.get(SystemRow, "check")
            asked = row.seen if row else None
            last = session.scalars(select(func.max(CheckRow.made))).first()
            return asked if asked and (last is None or last < asked) else None

    def check_made(self) -> dict | None:
        """El último control: cuándo se hizo y qué encontró."""
        with self._open() as session:
            newest = select(CheckRow).order_by(CheckRow.id.desc()).limit(1)
            check = session.scalars(newest).first()
            names = ("made", "orders", "products", "again", "fixed")
            return {name: getattr(check, name) for name in names} if check else None

    def last_check(self) -> datetime | None:
        check = self.check_made()
        return check["made"] if check else None

    # --- Los mails

    def open_cases(self) -> list[Case]:
        """Lo que espera a una persona, en el orden en que apareció."""
        with self._open() as session:
            cases = select(CaseRow).where(CaseRow.closed.is_(None)).order_by(CaseRow.id)
            return [
                Case(row.id, row.order_id, row.product, row.reason, row.facts, row.opened, row.told)
                for row in session.scalars(cases)
            ]

    def told(self, case_ids: Iterable[int]) -> None:
        """De estos casos ya se avisó."""
        with self._open() as session:
            self._tell(session, case_ids)

    def _tell(self, session: Session, case_ids: Iterable[int]) -> None:
        cases = update(CaseRow).where(CaseRow.id.in_(list(case_ids)), CaseRow.told.is_(None))
        session.execute(cases.values(told=self.now()))

    def cuts(self) -> dict[str, dict]:
        """Lo que no anda, sea un sistema o algo que hace el hub cada tanto: desde cuándo, y qué dice."""
        with self._open() as session:
            rows = session.scalars(select(SystemRow).where(SystemRow.down_since.is_not(None)))
            return {row.name: {"since": row.down_since, "detail": row.detail} for row in rows}

    def cuts_told(self) -> list[dict]:
        """Los cortes que se avisaron, y de los que todavía no se dijo que terminaron."""
        end = aliased(MailRow)
        same = end.key == func.replace(MailRow.key, "system_down:", "system_up:")
        with self._open() as session:
            open_ones = select(MailRow).where(
                MailRow.kind == "system_down", ~select(end.id).where(same).exists()
            )
            return [
                {
                    "system": row.facts["system"],
                    "since": datetime.fromisoformat(row.facts["since"]),
                    "about": row.key.partition(":")[2],
                }
                for row in session.scalars(open_ones)
            ]

    def mail_written(self, key: str) -> bool:
        with self._open() as session:
            return self._mail(session, key) is not None

    def _mail(self, session: Session, key: str) -> MailRow | None:
        return session.scalars(select(MailRow).where(MailRow.key == key)).first()

    def write_mail(
        self,
        kind: str,
        key: str,
        facts: dict,
        tells: Iterable[int] = (),
        instead_of: str | None = None,
    ) -> None:
        """Anota un mail para mandar, si no estaba. `tells` son los casos que cuenta, e `instead_of`, la
        clave de otro que ya no hace falta si no llegó a salir. Se guarda todo junto."""
        with self._open() as session:
            if self._mail(session, key):
                return
            old = self._mail(session, instead_of) if instead_of else None
            if old and old.sent is None:
                session.delete(old)
            session.add(MailRow(key=key, kind=kind, facts=facts, due=self.now(), tries=0))
            self._tell(session, tells)

    def mail_due(self) -> Mail | None:
        """El primero de los que toca mandar."""
        with self._open() as session:
            waiting = (MailRow.sent.is_(None), MailRow.due <= self.now())
            row = session.scalars(select(MailRow).where(*waiting).order_by(MailRow.id)).first()
            return Mail(row.id, row.key, row.kind, row.facts, row.tries) if row else None

    def mail_sent(self, mail_id: int) -> None:
        with self._open() as session:
            session.get(MailRow, mail_id).sent = self.now()

    def mail_failed(self, mail_id: int, seconds: float) -> None:
        """No salió: se prueba de nuevo dentro de un rato."""
        with self._open() as session:
            row = session.get(MailRow, mail_id)
            row.tries += 1
            row.due = self.now() + timedelta(seconds=seconds)

    # --- Lo que hace una persona

    def again(self, order_id: int, load: bool = False) -> bool:
        """Probar de nuevo, ahora. `False` si no conocemos ese pedido.

        Si lo resolvió una persona, puede estar en Odoo cargado a mano, sin la clave que evita
        repetirlo: el hub lo cargaría otra vez. Por eso hace falta decirlo aparte, con `load`.
        """
        with self._open() as session:
            row = session.get(OrderRow, order_id, with_for_update={"key_share": True})
            if row is None:
                return False
            if row.state == "by_hand":
                if not load:
                    raise ByHand(order_id)
                row.state = "new"
            row.tries = 0
            _ask(session, self.now(), order_id, "person")
            _write(session, self.now(), order_id, "again", {})
            return True

    def close(self, order_id: int, note: str) -> bool:
        """ "Ya lo resolví a mano". `False` si no había nada abierto."""
        if not note.strip():
            raise ValueError("hace falta el motivo")
        with self._open() as session:
            row = session.get(OrderRow, order_id, with_for_update={"key_share": True})
            case = _open_case(session, order_id) if row else None
            if case is None:
                return False
            case.closed, case.closed_by, case.note = self.now(), "person", note.strip()
            if row.state not in IN_THE_WAREHOUSE:
                row.state = "by_hand"  # desde acá el hub no lo carga
            facts = {"reason": case.reason, "note": case.note}
            _write(session, self.now(), order_id, "closed", facts)
            return True

    def close_product(self, code: str, note: str) -> bool:
        """Lo mismo, con un producto."""
        if not note.strip():
            raise ValueError("hace falta el motivo")
        with self._open() as session:
            case = session.scalars(
                select(CaseRow).where(CaseRow.product == code, CaseRow.closed.is_(None))
            ).first()
            if case is None:
                return False
            case.closed, case.closed_by, case.note = self.now(), "person", note.strip()
            facts = {"product": code, "reason": case.reason, "note": case.note}
            _write(session, self.now(), None, "product_closed", facts)
            return True

    # --- Los sistemas y el repaso

    def _system(self, session: Session, name: str) -> SystemRow:
        row = session.get(SystemRow, name)
        if row is None:
            row = SystemRow(name=name)
            session.add(row)
        return row

    def down(self, system: str, detail: str) -> None:
        with self._open() as session:
            row = self._system(session, system)
            row.detail = detail
            if row.down_since is None:
                row.down_since = self.now()
                facts = {"system": system, "detail": detail}
                _write(session, self.now(), None, "system_down", facts)

    def up(self, system: str) -> None:
        with self._open() as session:
            row = self._system(session, system)
            if row.down_since is not None:
                seconds = round((self.now() - row.down_since).total_seconds())
                row.down_since = row.detail = None
                facts = {"system": system, "seconds": seconds}
                _write(session, self.now(), None, "system_up", facts)

    def systems_down(self) -> dict[str, datetime]:
        """Los sistemas sin los que no se puede trabajar."""
        return {name: cut["since"] for name, cut in self.cuts().items() if name in SYSTEMS}

    def beat(self) -> None:
        """El que trabaja da señales de vida."""
        with self._open() as session:
            self._system(session, "worker").seen = self.now()

    def swept(self, shop_time: datetime, found: int, turned_on: Iterable[str]) -> None:
        topics = list(turned_on)
        with self._open() as session:
            sweep = SweepRow(shop_time=shop_time, made=self.now(), found=found, turned_on=topics)
            session.add(sweep)
            if found:
                _write(session, self.now(), None, "found_by_sweep", {"orders": found})
            if topics:
                _write(session, self.now(), None, "notices_turned_on", {"topics": topics})

    def last_sweep(self) -> datetime | None:
        """Hasta qué hora de la tienda ya se repasó."""
        with self._open() as session:
            newest = select(SweepRow.shop_time).order_by(SweepRow.id.desc()).limit(1)
            return session.scalars(newest).first()

    def known(self, order_ids: Iterable[int]) -> dict[int, tuple[datetime, datetime]]:
        """De los pedidos ya leídos: la fecha que tenían en la tienda, y cuándo se los leyó."""
        with self._open() as session:
            rows = session.scalars(select(OrderRow).where(OrderRow.id.in_(list(order_ids))))
            return {row.id: (row.shop_modified, row.read) for row in rows if row.shop_modified}

    # --- El tablero

    def board(self) -> dict:
        """Todo lo que hace falta para saber cómo viene la mano."""
        with self._open() as session:
            systems = {row.name: row for row in session.scalars(select(SystemRow))}
            waits = (
                select(OrderRow, func.min(PendingRow.due), func.min(PendingRow.asked))
                .join(PendingRow, PendingRow.order_id == OrderRow.id)
                .group_by(OrderRow.id)
                .order_by(func.min(PendingRow.id))
            )
            newest = select(OrderRow).order_by(OrderRow.id.desc()).limit(RECENT)
            orders = session.scalars(newest).all()
            notices = (  # cuándo llegó el primer aviso de cada uno
                select(NoticeRow.order_id, func.min(NoticeRow.received))
                .where(NoticeRow.order_id.in_([row.id for row in orders]))
                .group_by(NoticeRow.order_id)
            )
            noted = {order_id: moment for order_id, moment in session.execute(notices)}
            to_look = (
                select(OrderRow)
                .join(CaseRow, CaseRow.order_id == OrderRow.id)
                .where(CaseRow.closed.is_(None))
            )
            stuck = {row.id: row for row in session.scalars(to_look)}
            recent = select(HistoryRow).order_by(HistoryRow.id.desc()).limit(RECENT)
            counts = select(OrderRow.state, func.count()).group_by(OrderRow.state)
            sweep = session.scalars(select(SweepRow).order_by(SweepRow.id.desc()).limit(1)).first()
            return {
                "now": self.now(),
                "down": {name: cut for name, cut in self.cuts().items() if name in SYSTEMS},
                "worker_seen": systems["worker"].seen if "worker" in systems else None,
                "last_sweep": sweep.made if sweep else None,
                "looked": systems["mirror"].seen if "mirror" in systems else None,
                "last_check": self.check_made(),
                "counts": {state: how_many for state, how_many in session.execute(counts)},
                "waiting": [
                    {
                        "order": row.id,
                        "state": row.state,
                        "item": row.item,
                        "due": due,
                        "since": asked,
                        "tries": row.tries,
                    }
                    for row, due, asked in session.execute(waits)
                ],
                "cases": [
                    case.story()
                    | {
                        "opened": case.opened,
                        "state": stuck[case.order].state if case.order in stuck else None,
                        "item": stuck[case.order].item if case.order in stuck else None,
                    }
                    for case in self.open_cases()
                ],
                "orders": [
                    {
                        "order": row.id,
                        "state": row.state,
                        "shop_status": row.shop_status,
                        "sale": row.sale_name,
                        "tries": row.tries,
                        "item": row.item,
                        "noted": noted.get(row.id),
                    }
                    for row in orders
                ],
                "recent": [
                    {
                        "id": row.id,
                        "moment": row.moment,
                        "order": row.order_id,
                        "what": row.what,
                        "facts": row.facts,
                    }
                    for row in session.scalars(recent)
                ],
            }
