"""Shared test setup."""
import logging
import os
import smtplib
import sys
import tempfile

import pytest

_tmpdir = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmpdir, "test.db")
os.environ["SECRET_KEY"] = "test-secret"

# The app lives in source/ and imports its modules flat (`from PostfachWeb import ...`).
# Put source/ first, so `import app` never picks up another app.py on the path.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "source"))

import app as app_module  # noqa: E402  (must come after setting DB_PATH)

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
