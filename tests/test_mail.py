"""Tests for src/mail.py: Mailer and Notifier."""

from contextlib import closing, contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
import re
import sqlite3

import pytest

from conftest import add_message, add_user, GOOD_TEXT, mail_flags, pf
import src.mail as mail_module

# ---------- Notifier.next_run() / seconds_until() (daily mail) ----------
VIENNA = ZoneInfo("Europe/Vienna")


def test_next_run_later_today(monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", "15:00")
    now = datetime(2026, 5, 4, 9, 30, tzinfo=VIENNA)
    assert pf.notifier.next_run(now) == datetime(2026, 5, 4, 15, 0, tzinfo=VIENNA)


def test_next_run_already_passed_means_tomorrow(monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", "07:00")
    now = datetime(2026, 5, 4, 7, 0, tzinfo=VIENNA)  # exactly now counts as passed
    assert pf.notifier.next_run(now) == datetime(2026, 5, 5, 7, 0, tzinfo=VIENNA)


def test_next_run_picks_earliest_of_several(monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", " 15:00 , 07:00,")
    assert pf.notifier.next_run(datetime(2026, 5, 4, 10, 0, tzinfo=VIENNA)).hour == 15
    assert pf.notifier.next_run(datetime(2026, 5, 4, 16, 0, tzinfo=VIENNA)) == datetime(2026, 5, 5, 7, 0, tzinfo=VIENNA)


def test_next_run_without_times_fails(monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", " , ")
    with pytest.raises(ValueError):
        pf.notifier.next_run(datetime.now(VIENNA))


def test_seconds_until_handles_daylight_saving(monkeypatch):
    # Night of 28 -> 29 March 2026 the clocks jump forward: one hour less.
    monkeypatch.setattr(pf.config, "notify_at", "07:00")
    now = datetime(2026, 3, 28, 12, 0, tzinfo=VIENNA)
    assert pf.notifier.seconds_until(pf.notifier.next_run(now), now) == 18 * 3600


# ---------- Notifier.start() ----------

class FakeThread:
    started = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def start(self):
        FakeThread.started.append(self.kwargs["name"])


@pytest.fixture
def fake_thread(monkeypatch):
    FakeThread.started = []
    monkeypatch.setattr(mail_module.threading, "Thread", FakeThread)
    return FakeThread


def test_scheduler_off_without_notify_at(fake_thread, mail_server, monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", "")
    pf.notifier.start()
    assert fake_thread.started == []


def test_scheduler_off_without_smtp(fake_thread, monkeypatch, caplog):
    monkeypatch.setattr(pf.config, "notify_at", "07:00")
    pf.notifier.start()
    assert fake_thread.started == []
    assert "SMTP_HOST" in caplog.text


@pytest.mark.parametrize("notify_at, tz", [("7 Uhr", "Europe/Vienna"), ("25:00", "Europe/Vienna"),
                                           ("07:00", "Mars/Olympus")])
def test_scheduler_off_with_bad_settings(fake_thread, mail_server, monkeypatch, caplog, notify_at, tz):
    monkeypatch.setattr(pf.config, "notify_at", notify_at)
    monkeypatch.setattr(pf.config, "notify_tz", tz)
    pf.notifier.start()
    assert fake_thread.started == []
    assert "Ungueltige" in caplog.text


def test_scheduler_starts_and_releases_stuck_messages(fake_thread, mail_server, monkeypatch):
    monkeypatch.setattr(pf.config, "notify_at", "07:00")
    add_message()
    with pf.db.cli() as c:
        c.execute("UPDATE messages SET mail_gesendet=2")  # claimed by a run that crashed
    pf.notifier.start()
    assert fake_thread.started == ["notify"]
    assert mail_flags() == [0]


# ---------- Notifier._loop() ----------

class StopLoop(Exception):
    """The loop runs forever; the fake sleep raises this to end the test."""


@pytest.fixture
def fake_sleep(monkeypatch):
    """Records sleeps instead of waiting. Stops the loop at the start of the 2nd day."""
    sleeps = []

    def sleep(seconds):
        if seconds != 3600 and any(s != 3600 for s in sleeps):
            raise StopLoop
        sleeps.append(seconds)

    monkeypatch.setattr(pf.config, "notify_at", "07:00")
    monkeypatch.setattr(mail_module.time, "sleep", sleep)
    return sleeps


def test_scheduler_loop_sends_once_per_day(fake_sleep, monkeypatch, caplog):
    runs = []
    monkeypatch.setattr(pf.notifier, "run", lambda: runs.append(1) or "1 Mail(s) gesendet")
    with pytest.raises(StopLoop):
        pf.notifier._loop()
    assert runs == [1]
    assert len(fake_sleep) == 1 and 0 < fake_sleep[0] <= 24 * 3600 + 1  # waits until 07:00
    assert "notify: 1 Mail(s) gesendet" in caplog.text


def test_scheduler_loop_retries_hourly_then_gives_up(fake_sleep, monkeypatch, caplog):
    attempts = []

    def failing():
        attempts.append(1)
        raise RuntimeError("Server nicht erreichbar")

    monkeypatch.setattr(pf.notifier, "run", failing)
    with pytest.raises(StopLoop):
        pf.notifier._loop()
    assert len(attempts) == 6  # then waits for the next day instead of trying forever
    assert fake_sleep[1:] == [3600] * 6
    assert "Versuch 1/6" in caplog.text and "Versuch 6/6" in caplog.text
    assert "Server nicht erreichbar" not in caplog.text  # only the error type, never details


def test_scheduler_loop_stops_retrying_after_success(fake_sleep, monkeypatch):
    results = iter([RuntimeError("weg"), RuntimeError("weg"), "1 Mail(s) gesendet"])

    def flaky():
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(pf.notifier, "run", flaky)
    with pytest.raises(StopLoop):
        pf.notifier._loop()
    assert fake_sleep[1:] == [3600, 3600]


# ========== E-Mail tests ==========

# ---------- Mailer.send() ----------

def test_send_mails_without_settings_fails():
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")


def test_send_mails_builds_correct_message(mail_server):
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")

    [msg] = mail_server.sent
    assert msg["To"] == "a@schule.test"
    assert msg["From"] == "postfach@test.invalid"
    assert msg["Subject"] == "Betreff"
    assert msg["Date"]
    assert msg.get_content().strip() == "Hallo"


def test_send_mails_uses_one_connection_for_many_mails(mail_server):
    pf.mailer.send([("a@schule.test", "1"), ("b@schule.test", "2")], "Betreff")
    assert len(mail_server.connections) == 1
    assert [m["To"] for m in mail_server.sent] == ["a@schule.test", "b@schule.test"]


def test_send_mails_starttls_is_default(mail_server):
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")
    [conn] = mail_server.connections
    assert conn.kind == "plain"
    assert (conn.host, conn.port) == ("smtp.test.invalid", 587)
    assert conn.calls[0] == "starttls"


def test_send_mails_ssl(mail_server, monkeypatch):
    monkeypatch.setattr(pf.config, "smtp_security", "ssl")
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")
    [conn] = mail_server.connections
    assert conn.kind == "ssl"
    assert "starttls" not in conn.calls


def test_send_mails_without_encryption(mail_server, monkeypatch):
    monkeypatch.setattr(pf.config, "smtp_security", "none")
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")
    [conn] = mail_server.connections
    assert conn.kind == "plain"
    assert "starttls" not in conn.calls


def test_send_mails_logs_in_only_with_user(mail_server, monkeypatch):
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")
    assert not any(c[0] == "login" for c in mail_server.connections[0].calls if isinstance(c, tuple))

    monkeypatch.setattr(pf.config, "smtp_user", "postfach")
    monkeypatch.setattr(pf.config, "smtp_password", "geheim")
    pf.mailer.send([("a@schule.test", "Hallo")], "Betreff")
    assert ("login", "postfach", "geheim") in mail_server.connections[1].calls


# ---------- Notifier.run() ----------

def test_notify_nothing_new(mail_server):
    add_user("anna", "anna@schule.test")
    assert pf.notifier.run() == "Nichts zu melden."
    assert mail_server.sent == []


def test_notify_nobody_has_email_for_section(mail_server):
    add_user("anna", "anna@schule.test", sections=("sozial",))
    add_message("sv")
    assert "kein Zugang" in pf.notifier.run()
    assert mail_server.sent == []
    assert mail_flags() == [0]  # stays open, gets reported once someone has an address


def test_notify_sends_to_responsible_user_only(mail_server):
    add_user("anna", "anna@schule.test", sections=("sv",))
    add_user("bert", "bert@schule.test", sections=("sozial",))
    add_message("sv")
    add_message("sv", "Noch eine ganz andere Nachricht hier")

    pf.notifier.run()

    [msg] = mail_server.sent
    assert msg["To"] == "anna@schule.test"
    body = msg.get_content()
    assert "Schülervertretung: 2" in body
    assert "http://postfach.test/verwaltung" in body
    assert mail_flags() == [1, 1]


def test_notify_mail_contains_no_message_text(mail_server):
    # Privacy: the mail only says "there is something new", never what.
    add_user("anna", "anna@schule.test")
    add_message("sv", GOOD_TEXT)
    pf.notifier.run()
    assert GOOD_TEXT not in mail_server.sent[0].get_content()


def test_notify_one_mail_for_several_sections(mail_server):
    add_user("anna", "anna@schule.test", sections=("sv", "direktion"))
    add_message("sv")
    add_message("direktion", "Noch eine ganz andere Nachricht hier")

    pf.notifier.run()

    [msg] = mail_server.sent
    body = msg.get_content()
    assert "Schülervertretung: 1" in body
    assert "Direktion: 1" in body


def test_notify_reports_each_message_only_once(mail_server):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    pf.notifier.run()
    assert pf.notifier.run() == "Nichts zu melden."
    assert len(mail_server.sent) == 1


def test_notify_failure_keeps_messages_open(mail_server):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    mail_server.fail = ConnectionRefusedError("Server nicht erreichbar")

    with pytest.raises(RuntimeError, match="fehlgeschlagen"):
        pf.notifier.run()
    assert mail_flags() == [0]  # not lost: will be retried

    mail_server.fail = None
    pf.notifier.run()
    assert len(mail_server.sent) == 1
    assert mail_flags() == [1]


def test_notify_dry_run_sends_nothing(mail_server):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    result = pf.notifier.run(dry_run=True)
    assert "Nichts gesendet" in result
    assert mail_server.sent == []
    assert mail_flags() == [0]


class RaceConnection:
    """Wraps a DB connection: right before the claim (UPDATE ... SET mail_gesendet=2), a second
    run grabs all open messages, as if two notification runs started at the same moment."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, *args):
        if "SET mail_gesendet=2" in sql:
            with closing(sqlite3.connect(pf.db.path)) as other:
                other.execute("UPDATE messages SET mail_gesendet=2 WHERE mail_gesendet=0")
                other.commit()
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_notify_other_run_was_faster(mail_server, monkeypatch):
    add_user("anna", "anna@schule.test")
    add_message()
    real_cli_db = pf.db.cli  # bound method of the real Database

    @contextmanager
    def racing_cli_db():
        with real_cli_db() as conn:
            yield RaceConnection(conn)

    monkeypatch.setattr(pf.db, "cli", racing_cli_db)
    assert pf.notifier.run() == "Nichts zu melden."
    assert mail_server.sent == []  # the other run sends the mail, not this one


def test_student_reply_triggers_new_notification(client, mail_server, monkeypatch):
    """Whole flow: student writes -> mail -> student asks again via code -> mail again."""
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    add_user("anna", "anna@schule.test")

    html = client.post("/senden", data={"empfaenger": "sv", "kategorie": "Unterricht",
                                        "text": GOOD_TEXT, "zt": pf.guard.make_token()}).get_data(as_text=True)
    code = re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", html).group()
    pf.notifier.run()
    assert len(mail_server.sent) == 1

    response = client.post("/status/schreiben", data={"code": code, "text": "Gibt es schon Neuigkeiten?"})
    assert response.status_code == 200
    pf.notifier.run()
    assert len(mail_server.sent) == 2
