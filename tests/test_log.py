"""Tests for src/log.py: service and audit log."""

from datetime import date, timedelta
from logging.handlers import TimedRotatingFileHandler
import logging
import os
import re

from flask import session
import pytest

from conftest import add_message, add_user, cli, CODE_RE, html_of, log_in, login_form, PASSWORD, pf, send_form

# ========== Logging ==========

# ---------- Logs.audit() ----------

def test_audit_line_format(audit_lines):
    pf.logs.audit("msg_status", "7:erledigt", actor="anna")
    assert audit_lines == ["anna msg_status 7:erledigt"]


def test_audit_actor_is_cli_outside_requests(audit_lines):
    pf.logs.audit("reset_db")
    assert audit_lines == ["CLI reset_db -"]


def test_audit_actor_from_session(audit_lines):
    with pf.app.test_request_context():
        session["username"] = "anna"
        pf.logs.audit("msg_reply", 3)
    assert audit_lines == ["anna msg_reply 3"]


def test_audit_actor_unknown_without_login(audit_lines):
    with pf.app.test_request_context():
        pf.logs.audit("logout", "unbekannt")
    assert audit_lines == ["- logout unbekannt"]


def test_audit_log_goes_to_rotating_file_only():
    audit_logger = logging.getLogger("postfach.audit")
    assert audit_logger.propagate is False  # not mixed into the service log on stdout
    [handler] = [h for h in audit_logger.handlers if isinstance(h, TimedRotatingFileHandler)]
    # Next to the database (conftest sets DB_PATH before the import)
    assert handler.baseFilename == os.path.join(os.path.dirname(os.environ["DB_PATH"]), "audit.log")
    assert handler.when == "MIDNIGHT"
    assert handler.backupCount == 180
    pf.logs.audit("test_mail", "datei-test")
    handler.flush()
    with open(handler.baseFilename, encoding="utf-8") as f:
        assert "CLI test_mail datei-test" in f.read()


def test_logs_setup_twice_adds_no_second_file_handler():
    from src.log import Logs
    Logs(os.environ["DB_PATH"])
    handlers = logging.getLogger("postfach.audit").handlers
    # otherwise every line is written twice (pytest adds its own capture handlers, ignore those)
    assert len([h for h in handlers if isinstance(h, TimedRotatingFileHandler)]) == 1


def test_werkzeug_access_log_stays_off():
    # werkzeug's request log contains client IPs
    assert not logging.getLogger("werkzeug").isEnabledFor(logging.INFO)


# ---------- web: login, logout, messages ----------

def test_audit_login_ok(client, audit_lines):
    add_user("anna", password=PASSWORD)
    login_form(client, " Anna ", PASSWORD)
    assert audit_lines == ["anna login_ok anna"]


def test_audit_login_fail_known_user(client, audit_lines):
    add_user("anna", password=PASSWORD)
    login_form(client, "anna", "falsch")
    assert audit_lines == ["- login_fail anna"]


def test_audit_login_fail_never_logs_typed_name(client, audit_lines):
    # People type their password into the username field; that must never end up in a log.
    login_form(client, PASSWORD, "egal")
    assert audit_lines == ["- login_fail unbekannt"]
    assert not any(PASSWORD in line for line in audit_lines)


def test_audit_lockout_logged_once(client, audit_lines):
    add_user("anna", password=PASSWORD)
    for _ in range(7):  # attempts 6 and 7 are blocked and not logged again
        login_form(client, "anna", "falsch")
    assert audit_lines.count("- login_fail anna") == 5
    assert audit_lines.count("- lockout anna") == 1
    assert audit_lines.index("- lockout anna") == 5  # right after the 5th failure


def test_audit_logout(client, audit_lines):
    add_user("anna", password=PASSWORD)
    login_form(client, "anna", PASSWORD)
    with client.session_transaction() as s:
        s["csrf"] = "csrf"  # login clears the session, including the old token
    client.post("/verwaltung/logout", data={"csrf": "csrf"})
    assert audit_lines == ["anna login_ok anna", "anna logout anna"]


def test_audit_message_reply_and_status(client, audit_lines):
    log_in(client, add_user("anna"))
    with client.session_transaction() as s:
        s["username"] = "anna"
    mid = add_message()
    client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "in Bearbeitung",
                                            "antwort": "Geheime Antwort", "notiz": "Geheime Notiz"})
    assert audit_lines == [f"anna msg_reply {mid}", f"anna msg_status {mid}:in Bearbeitung"]
    assert not any("Geheim" in line for line in audit_lines)  # never content


def test_audit_message_note_only_not_logged(client, audit_lines):
    log_in(client, add_user("anna"))
    mid = add_message()
    client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "neu", "notiz": "später"})
    assert audit_lines == []


def test_student_actions_are_not_logged(client, audit_lines, caplog, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    code = re.search(CODE_RE, html_of(send_form(client))).group()
    client.post("/status", data={"code": code})
    client.post("/status/schreiben", data={"code": code, "text": "Noch eine Frage"})
    assert audit_lines == []
    assert [r for r in caplog.records if r.name.startswith("postfach")] == []


# ---------- CLI ----------

@pytest.mark.parametrize("args, expected", [
    (["create-user", "Carl", "--password", PASSWORD], "CLI user_create carl"),
    (["set-sections", "Anna", "sv"], "CLI section_set anna"),
    (["set-password", "anna", "--password", PASSWORD], "CLI password_set anna"),
    (["rename-user", "Anna", "Anja"], "CLI user_rename anna->anja"),
    (["set-role", "anna", "empfaenger"], "CLI role_set anna:empfaenger"),
    (["remove-user", "anna", "--yes"], "CLI user_remove anna"),
    (["set-email", "anna", "anna@schule.test"], "CLI email_set anna"),
    (["delete-message", "1", "--yes"], "CLI msg_delete 1"),
    (["purge", "--days", "30", "--yes"], f"CLI purge 1<{(date.today() - timedelta(days=30)).isoformat()}"),
    (["clear-messages", "--yes"], "CLI clear_messages 1"),
    (["reset-db", "--yes"], "CLI reset_db -"),
])
def test_audit_cli_commands(audit_lines, args, expected):
    add_user("anna", role="admin")
    add_user("bert", role="admin")
    add_message(datum="2026-01-01")
    result = cli(*args)
    assert result.exit_code == 0, result.output
    assert audit_lines == [expected]


def test_audit_cli_failed_commands_not_logged(audit_lines):
    add_user("anna", role="admin")
    cli("set-role", "anna", "empfaenger")         # last admin
    cli("remove-user", "anna", input="n\n")       # aborted
    cli("set-email", "niemand", "x@schule.test")  # unknown user
    cli("delete-message", "99", "--yes")          # unknown message
    assert audit_lines == []


def test_audit_cli_backup_logs_file_name_only(audit_lines, tmp_path):
    ziel = tmp_path / "sicherung.db"
    assert cli("backup", str(ziel)).exit_code == 0
    assert audit_lines == ["CLI backup sicherung.db"]


def test_audit_cli_test_mail(mail_server, audit_lines):
    cli("test-mail", "anna@schule.test")
    assert audit_lines == ["CLI test_mail ok"]
    assert not any("anna@schule.test" in line for line in audit_lines)


# ---------- notifications ----------

def test_audit_digest_sent(mail_server, audit_lines):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    add_message("sv", "Noch eine andere Nachricht an die SV")
    pf.notifier.run()
    assert audit_lines == ["system digest_sent 1mail/2msg"]


def test_audit_digest_failed_logs_error_type_only(mail_server, audit_lines):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    mail_server.fail = ConnectionRefusedError("smtp.test.invalid nicht erreichbar")
    with pytest.raises(RuntimeError):
        pf.notifier.run()
    assert audit_lines == ["system digest_failed ConnectionRefusedError"]


def test_audit_digest_nothing_to_do_or_dry_run_not_logged(mail_server, audit_lines):
    pf.notifier.run()
    add_user("anna", "anna@schule.test")
    add_message("sv")
    pf.notifier.run(dry_run=True)
    assert audit_lines == []
