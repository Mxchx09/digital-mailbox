"""Schul-Postfach: anonymes Feedback fuer Schueler.

Anonymitaet by design:
- keine Accounts/Cookies fuer Schueler, keine IP-Speicherung, kein Tracking
- nur Datum (keine Uhrzeit) wird gespeichert
- Rueckmeldecode wird nur als Hash gespeichert
Server-Logs (nginx/gunicorn) muessen ebenfalls ohne IP laufen, siehe README.

Aufbau: dieses Modul setzt nur die Teile zusammen.
  PostfachConsts    feste Werte, Config (Umgebungsvariablen)
  PostfachLog       Service- und Audit-Log
  PostfachDatabase  SQLite: Schema, Migration, Abfragen
  PostfachMail      Mailversand, Sammelbenachrichtigung, taeglicher Versand
  PostfachWeb       Seiten fuer Schueler und Verwaltung, Bot-/Spamschutz
  PostfachCLI       Verwaltungsbefehle (flask --app app <befehl>)
"""
import os

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from src.cli import CLI
from src.constants import Config, recipient_label
from src.db import Database
from src.log import Logs
from src.mail import Mailer, Notifier
from src.web import Guard, Web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # templates/ und static/ liegen dort


class Postfach:
    def __init__(self, config=None):
        self.config = config or Config()
        self.logs = Logs(self.config.db_path)
        self.db = Database(self.config.db_path)
        self.db.migrate()
        self.app = self._create_flask()
        self.guard = Guard(self.config.secret_key)
        self.mailer = Mailer(self.config)
        self.notifier = Notifier(self.config, self.db, self.logs, self.mailer)
        self.web = Web(self.app, self.db, self.logs, self.guard)
        self.cli = CLI(self.app, self.db, self.logs, self.mailer, self.notifier)

    def _create_flask(self):
        cfg = self.config
        app = Flask(__name__, template_folder=os.path.join(ROOT, "templates"),
                    static_folder=os.path.join(ROOT, "static"))
        # Hinter dem Reverse Proxy der Schule (z. B. unter /postfach): Unterpfad und Protokoll aus den
        # X-Forwarded-Headern uebernehmen. x_for ist bewusst 0 (Standard waere 1!), die App soll nie
        # eine Client-IP sehen.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_prefix=1, x_proto=1)
        app.config.update(
            SECRET_KEY=cfg.secret_key,
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_SAMESITE="Strict",
            SESSION_COOKIE_SECURE=cfg.https,
            SESSION_COOKIE_PATH=cfg.cookie_path,
            MAX_CONTENT_LENGTH=32 * 1024,
        )
        app.jinja_env.globals["empfaenger_label"] = recipient_label
        return app


postfach = Postfach()
app = postfach.app

# nur unter Gunicorn starten (nicht bei flask-Befehlen wie create-user)
if "gunicorn" in os.environ.get("SERVER_SOFTWARE", ""):
    postfach.notifier.start()
