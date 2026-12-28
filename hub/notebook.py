"""El cuaderno del hub, en SQL: qué avisaron, qué falta hacer, en qué quedó cada pedido y qué pasó.

Guarda y encuentra; no decide nada sobre los pedidos. En el circuito la base es Postgres, y en los tests,
un archivo SQLite. Dos cosas se las exige a la base misma, para que valgan aunque el programa tenga un
error: un pedido tiene un solo caso abierto, y del historial no se borra ni se cambia nada.

Un pedido se trabaja con su renglón trabado en la base hasta terminar. Por eso nunca lo tienen dos a la
vez, y si al que trabajaba lo matan, la base lo suelta en el acto: no hay ninguna marca de "tomado" que
alguien tenga que limpiar.
"""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from sqlalchemy import (
    DDL,
    JSON,
    DateTime,
    ForeignKey,
    Index,
    create_engine,
    delete,
    event,
    func,
    select,
    text,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.types import TypeDecorator

IN_THE_WAREHOUSE = ("loaded", "cancelled")  # ya está en Odoo: cerrar un caso no cambia eso
RECENT = 12  # cuántos renglones del historial muestra el tablero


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


class PendingRow(Base):
    """Mirar este pedido, a partir de tal momento."""

    __tablename__ = "pending"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    due: Mapped[datetime] = mapped_column(index=True)
    asked: Mapped[datetime]
    why: Mapped[str]  # notice, sweep, retry o person


class CaseRow(Base):
    """Algo que tiene que mirar una persona. El motivo es un código; la frase se arma al mostrarlo."""

    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    reason: Mapped[str]
    facts: Mapped[dict]
    mark: Mapped[str | None]  # cómo era el pedido en la tienda
    opened: Mapped[datetime]
    closed: Mapped[datetime | None]
    closed_by: Mapped[str | None]  # hub o person
    note: Mapped[str | None]

    __table_args__ = (
        Index(
            "one_open_case_per_order",
            "order_id",
            unique=True,
            postgresql_where=text("closed IS NULL"),
            sqlite_where=text("closed IS NULL"),
        ),
    )


class SystemRow(Base):
    """La tienda, el depósito y el que trabaja: desde cuándo no andan, y la última señal."""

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

    def saw(self, status: str, modified: datetime | None, mark: str) -> None:
        """Lo que dijo la tienda. Vale aunque después falle Odoo: el repaso no lo trae de nuevo."""
        row = self._row
        row.shop_status, row.shop_modified, row.read, row.mark = status, modified, self._now, mark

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
            Base.metadata.create_all(connection)

    def shut(self) -> None:
        self.engine.dispose()

    @contextmanager
    def _open(self) -> Iterator[Session]:
        with Session(self.engine) as session, session.begin():
            yield session

    # --- Lo que hay que hacer

    def notice(self, order_id: int, topic: str) -> None:
        """La tienda avisó algo de este pedido."""
        with self._open() as session:
            session.add(NoticeRow(order_id=order_id, topic=topic, received=self.now()))
            self._ask_for(session, [order_id], "notice")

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

    def _ask_for(self, session: Session, order_ids: Iterable[int], why: str) -> None:
        insert = {"postgresql": postgresql.insert, "sqlite": sqlite.insert}[self.engine.name]
        for order_id in order_ids:
            # Si ya está, no se lo toca: puede tenerlo tomado el que trabaja, y habría que esperarlo.
            new = insert(OrderRow).values(id=order_id, state="new", tries=0)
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
        with self._open() as session:
            rows = session.scalars(select(SystemRow).where(SystemRow.down_since.is_not(None)))
            return {row.name: row.down_since for row in rows}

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
                select(PendingRow.order_id, func.min(PendingRow.due), func.min(PendingRow.asked))
                .group_by(PendingRow.order_id)
                .order_by(func.min(PendingRow.id))
            )
            cases = select(CaseRow).where(CaseRow.closed.is_(None)).order_by(CaseRow.id)
            orders = select(OrderRow).order_by(OrderRow.id.desc()).limit(RECENT)
            recent = select(HistoryRow).order_by(HistoryRow.id.desc()).limit(RECENT)
            counts = select(OrderRow.state, func.count()).group_by(OrderRow.state)
            sweep = session.scalars(select(SweepRow).order_by(SweepRow.id.desc()).limit(1)).first()
            return {
                "now": self.now(),
                "down": {
                    name: {"since": row.down_since, "detail": row.detail}
                    for name, row in systems.items()
                    if row.down_since
                },
                "worker_seen": systems["worker"].seen if "worker" in systems else None,
                "last_sweep": sweep.made if sweep else None,
                "counts": {state: how_many for state, how_many in session.execute(counts)},
                "waiting": [
                    {"order": order_id, "due": due, "since": asked}
                    for order_id, due, asked in session.execute(waits)
                ],
                "cases": [
                    {
                        "order": case.order_id,
                        "reason": case.reason,
                        "facts": case.facts,
                        "opened": case.opened,
                    }
                    for case in session.scalars(cases)
                ],
                "orders": [
                    {
                        "order": row.id,
                        "state": row.state,
                        "shop_status": row.shop_status,
                        "sale": row.sale_name,
                        "tries": row.tries,
                    }
                    for row in session.scalars(orders)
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
