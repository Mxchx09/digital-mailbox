
import logging
import os
import sys
from logging.handlers import TimedRotatingFileHandler

from flask import has_request_context, session

SERVICE_FMT = "[%(asctime)s][%(levelname)s] %(name)s: %(message)s"
AUDIT_FMT = "%(asctime)s %(message)s"  # Level und Loggername sind im Audit-Log immer gleich
DATEFMT = "%Y-%m-%d %H:%M"


class Logs:
    """Richtet beide Logs einmal ein: Service-Log (stdout) und Audit-Log (Datei)."""

    def __init__(self, db_path):
        # Service-Log: Root-Logger nach stdout, damit es in den Container-Logs steht
        logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                            format=SERVICE_FMT, datefmt=DATEFMT, force=True)
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self.service = logging.getLogger("postfach")

        # Audit-Log: eigene Datei neben der DB, taeglich neu, 180 Tage Aufbewahrung
        path = os.environ.get("AUDIT_LOG") or os.path.join(
            os.path.dirname(os.path.abspath(db_path)), "audit.log")
        self._audit = logging.getLogger("postfach.audit")
        self._audit.setLevel(logging.INFO)
        self._audit.propagate = False          # nicht zusaetzlich in den Service-Log
        if not self._audit.handlers:           # nie zwei Handler am selben Logger
            handler = TimedRotatingFileHandler(path, when="midnight",
                                               backupCount=180, encoding="utf-8")
            handler.setFormatter(logging.Formatter(AUDIT_FMT, DATEFMT))
            self._audit.addHandler(handler)
            

    def audit(self, action, target="-", actor=None):
        """Fester Aktionscode + Ziel, kein Freitext. Akteur: Benutzer, CLI oder system."""
        if actor is None:
            actor = session.get("username", "-") if has_request_context() else "CLI"
        self._audit.info("%s %s %s", actor, action, target)