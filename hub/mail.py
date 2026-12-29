"""Los mails: que una persona se entere de lo que tiene que mirar, sin que la tapen de avisos.

Primero se anota el mail en el cuaderno, y recién después se manda. Así, si la casilla no anda, sale
cuando vuelve, y ninguno se anota dos veces: cada uno tiene una clave que la base no deja repetir.
"""

import hashlib
import logging
import smtplib
from collections.abc import Callable
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import localtime
from zoneinfo import ZoneInfo

from hub.notebook import SYSTEMS, Mail, Notebook
from hub.words import letter
from hub.worker import Config

log = logging.getLogger("hub")
Send = Callable[[EmailMessage], None]
TIMEOUT = 10  # segundos: mientras se manda uno, los pedidos esperan
WAITS = (60, 300, 1200, 3600)  # si no sale, cuándo se prueba de nuevo. Después, cada hora
KEY_DAYS = 10  # con menos que esto, `start.py` saca otra clave de Odoo
BY_CODE = {"unknown_code", "repeated_code"}  # se arreglan en el producto, no pedido por pedido


def mailbox(host: str, port: int, sender: str, to: str) -> Send:
    def send(message: EmailMessage) -> None:
        message["From"], message["To"] = sender, to
        with smtplib.SMTP(host, port, timeout=TIMEOUT) as server:
            server.send_message(message)

    return send


def envelope(key: str, kind: str, facts: dict, config: Config) -> EmailMessage:
    """El mail armado. El número sale de la clave: si se manda otra vez, es el mismo."""
    message = EmailMessage()
    message["Subject"], body = letter(kind, facts, config.zone, config.lang, config.page)
    message["Date"] = localtime()
    message["Message-ID"] = f"<{hashlib.sha256(key.encode()).hexdigest()[:32]}@hub>"
    message.set_content(body)
    return message


class Mailer:
    def __init__(
        self,
        notebook: Notebook,
        send: Send,
        config: Config,
        key_expires: Callable[[], date | None] = lambda: None,
    ):
        self.notebook, self.config = notebook, config
        self._send, self._key_expires = send, key_expires

    def step(self) -> None:
        """Anota los que correspondan, y manda uno. Si algo falla, los pedidos siguen igual."""
        try:
            self._cuts()
            self._key()
            if not self._check():
                self._cases()
            if mail := self.notebook.mail_due():
                self._deliver(mail)
        except Exception:
            log.exception("no pude con los mails")

    def _deliver(self, mail: Mail) -> None:
        try:
            self._send(envelope(mail.key, mail.kind, mail.facts, self.config))
        except Exception as error:  # noqa: BLE001 (sea lo que sea, se prueba más tarde)
            log.warning("no salió el mail %s: %s: %.200s", mail.key, type(error).__name__, error)
            self.notebook.mail_failed(mail.id, WAITS[min(mail.tries, len(WAITS) - 1)])
        else:
            self.notebook.mail_sent(mail.id)

    # --- Qué se avisa

    def _cuts(self) -> None:
        """Algo que no anda hace rato y, si se avisó, que volvió."""
        now, cuts = self.notebook.now(), self.notebook.cuts()
        for told in self.notebook.cuts_told():
            if told["system"] in cuts and cuts[told["system"]]["since"] == told["since"]:
                continue
            facts = {
                "system": told["system"],
                "seconds": round((now - told["since"]).total_seconds()),
                "waiting": len(self.notebook.in_line()),
            }
            # Si el que decía "no anda" todavía no salió, ya no sirve: este lo cuenta todo.
            old, new = (f"{kind}:{told['about']}" for kind in ("system_down", "system_up"))
            self.notebook.write_mail("system_up", new, facts, instead_of=old)
        off = [system for system in SYSTEMS if system in cuts]
        for system, cut in cuts.items():
            if off and system not in off:  # con un sistema caído, lo demás no puede andar
                continue
            if (now - cut["since"]).total_seconds() >= self.config.tell_after:
                since = cut["since"].isoformat()
                facts = {"system": system, "since": since, "detail": cut["detail"]}
                self.notebook.write_mail("system_down", f"system_down:{system}:{since}", facts)

    def _key(self) -> None:
        """La clave de Odoo, cuando le queda poco."""
        expires = self._key_expires()
        today = self.notebook.now().astimezone(ZoneInfo(self.config.zone)).date()
        if expires and (expires - today).days < KEY_DAYS:
            self.notebook.write_mail("key", f"key:{expires}", {"expires": expires.isoformat()})

    def _check(self) -> bool:
        """El control de la noche, un rato después de hacerlo: para que se vea en qué quedó lo que mandó
        a revisar. Dice si todavía está esperando, porque lo que encontró va en ese mismo mail."""
        last = self.notebook.check_made()
        if last is None or self.notebook.mail_written(key := f"check:{last['made'].isoformat()}"):
            return False
        if not self._ripe(last.pop("made")):
            return True
        cases = self.notebook.open_cases()
        facts = last | {"cases": [case.story() for case in cases]}
        self.notebook.write_mail("check", key, facts, tells=[case.id for case in cases])
        return False

    def _cases(self) -> None:
        """Lo que necesita una persona. Uno solo con todo, un rato después del primero."""
        cases = self.notebook.open_cases()
        known = {
            (case.reason, code)
            for case in cases
            if case.told and case.reason in BY_CODE
            for code in case.facts.get("codes", [])
        }
        news, repeated = [], []
        for case in cases:
            if case.told:
                continue
            codes = case.facts.get("codes", []) if case.reason in BY_CODE else []
            seen = codes and all((case.reason, code) in known for code in codes)
            (repeated if seen else news).append(case)
        if repeated:  # del mismo código ya se avisó, y sigue sin arreglarse
            self.notebook.told([case.id for case in repeated])
        if news and self._ripe(news[0].opened):
            facts = {"cases": [case.story() for case in news]}
            ids = [case.id for case in news]
            self.notebook.write_mail("cases", f"cases:{ids[-1]}", facts, tells=ids)

    def _ripe(self, moment: datetime) -> bool:
        return self.notebook.now() - moment >= timedelta(seconds=self.config.gather)
