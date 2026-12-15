"""Shared test setup."""
import logging
import os
import smtplib
import sqlite3
import sys
import tempfile

import pytest
from werkzeug.security import generate_password_hash

_tmpdir = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmpdir, "test.db")
os.environ["SECRET_KEY"] = "test-secret"

# The app lives in src/ as a package (`from src.web import ...`).
# Put the repo root first, so `src` is always this project's package.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.app as app_module  # noqa: E402  (must come after setting DB_PATH)
from src.web import hash_code, new_code  # noqa: E402

pf = app_module.postfach  # one Postfach instance; config, db, guard ... are shared by all parts


@pytest.fixture
def client():
    pf.app.config["TESTING"] = True
    # In-memory rate limit, duplicate check and login lockouts would otherwise leak between tests.
    pf.guard.clear()
    with pf.app.test_client() as c:
        yield c


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    # Web, CLI and Notifier all use the same Database object, so changing its path is enough.
    monkeypatch.setattr(pf.db, "path", str(tmp_path / "test.db"))
    pf.db.migrate()


@pytest.fixture
def audit_lines():
    """Records audit log entries as 'actor action target'. The audit logger doesn't
    propagate to the root logger, so `caplog` can't see it."""
    lines = []

    class Recorder(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())

    handler = Recorder()
    audit_logger = logging.getLogger("postfach.audit")
    audit_logger.addHandler(handler)
    yield lines
    audit_logger.removeHandler(handler)


# ========== E-Mail ==========

@pytest.fixture(autouse=True)
def no_real_mail(monkeypatch):
    """SMTP settings come from the environment at import time; make sure no test can
    send real mail, even if they are set in the shell. Use `mail_server` to test mail."""
    for name in ("smtp_host", "smtp_user", "smtp_password", "smtp_from"):
        monkeypatch.setattr(pf.config, name, "")
    monkeypatch.setattr(pf.config, "smtp_security", "starttls")

    def refuse(*args, **kwargs):
        raise AssertionError("Test tried to open a real SMTP connection. Use the `mail_server` fixture.")

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    monkeypatch.setattr(smtplib, "SMTP_SSL", refuse)


class FakeConnection:
    """Stands in for smtplib.SMTP / SMTP_SSL and records calls and messages."""

    def __init__(self, kind, host, port, **kwargs):
        self.kind = kind  # "plain" (SMTP) or "ssl" (SMTP_SSL)
        self.host = host
        self.port = port
        self.calls = []
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("quit")
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.sent.append(msg)


class FakeMailServer:
    def __init__(self):
        self.connections = []
        self.fail = None  # exception to raise on connect

    def connect(self, kind, host, port, **kwargs):
        if self.fail:
            raise self.fail
        conn = FakeConnection(kind, host, port, **kwargs)
        self.connections.append(conn)
        return conn

    @property
    def sent(self):
        return [m for c in self.connections for m in c.sent]


@pytest.fixture
def mail_server(no_real_mail, monkeypatch):
    """Fake SMTP settings and server. Depends on `no_real_mail` so it runs after it."""
    server = FakeMailServer()
    monkeypatch.setattr(pf.config, "smtp_host", "smtp.test.invalid")
    monkeypatch.setattr(pf.config, "smtp_port", 587)
    monkeypatch.setattr(pf.config, "smtp_from", "postfach@test.invalid")
    monkeypatch.setattr(pf.config, "base_url", "http://postfach.test")
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **kw: server.connect("plain", *a, **kw))
    monkeypatch.setattr(smtplib, "SMTP_SSL", lambda *a, **kw: server.connect("ssl", *a, **kw))
    return server


# ========== Helpers shared by several test files ==========
GOOD_TEXT = "Im Klassenzimmer ist es immer viel zu kalt"

CODE_RE = r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}"
PASSWORD = "richtig-langes-passwort"


def add_user(username, email="", sections=("sv",), role="empfaenger", password="x"):
    """Inserts a user; pass a real `password` only when the test logs in with it (hashing is slow)."""
    pw_hash = password if password == "x" else generate_password_hash(password)
    with pf.db.cli() as c:
        return c.execute("INSERT INTO users (username, pw_hash, role, email, sections) VALUES (?,?,?,?,?)",
                         (username, pw_hash, role, email, ",".join(sections))).lastrowid


def add_message(empfaenger="sv", text=GOOD_TEXT, datum="2026-01-01", status="neu", code=None):
    with pf.db.cli() as c:
        return c.execute("INSERT INTO messages (code_hash, empfaenger, kategorie, text, datum, status) "
                         "VALUES (?, ?, 'Sonstiges', ?, ?, ?)",
                         (hash_code(code or new_code()), empfaenger, text, datum, status)).lastrowid


def add_chat(mid, von, text="Hallo"):
    with pf.db.cli() as c:
        c.execute("INSERT INTO chat (message_id, von, text, datum) VALUES (?, ?, ?, '2026-01-01')",
                  (mid, von, text))


def get_message(mid):
    with pf.db.cli() as c:
        c.row_factory = sqlite3.Row
        return c.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()


def get_chat(mid):
    with pf.db.cli() as c:
        return c.execute("SELECT von, text FROM chat WHERE message_id=? ORDER BY id", (mid,)).fetchall()


def mail_flags():
    """mail_gesendet per message: 0 = not reported yet, 1 = reported."""
    with pf.db.cli() as c:
        return [r[0] for r in c.execute("SELECT mail_gesendet FROM messages ORDER BY id")]


def log_in(client, uid):
    """Logs in without the password form and sets the CSRF token to 'csrf'."""
    with client.session_transaction() as s:
        s["uid"] = uid
        s["csrf"] = "csrf"


def send_form(client, **overrides):
    data = {"empfaenger": "sv", "kategorie": "Unterricht", "text": GOOD_TEXT, "zt": pf.guard.make_token()}
    data.update(overrides)
    return client.post("/senden", data=data)


def html_of(response):
    return response.get_data(as_text=True)


def login_form(client, username, password):
    client.get("/verwaltung/login")  # creates the CSRF token in the session
    with client.session_transaction() as s:
        csrf = s["csrf"]
    return client.post("/verwaltung/login", data={"username": username, "password": password, "csrf": csrf})


def cli(*args, input=None):
    return pf.app.test_cli_runner().invoke(args=list(args), input=input)
