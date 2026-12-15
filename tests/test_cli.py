"""Tests for src/cli.py: admin commands."""

from contextlib import closing
from datetime import date, timedelta
import os
import sqlite3
import stat

from conftest import add_chat, add_message, add_user, cli, get_chat, GOOD_TEXT, PASSWORD, pf, login_form

# ---------- CLI: flask --app src.app test-mail / send-notifications ----------

def test_cli_test_mail(mail_server):
    result = pf.app.test_cli_runner().invoke(args=["test-mail", "anna@schule.test"])
    assert result.exit_code == 0, result.output
    assert "Testmail gesendet" in result.output
    assert mail_server.sent[0]["To"] == "anna@schule.test"


def test_cli_test_mail_rejects_bad_address(mail_server):
    result = pf.app.test_cli_runner().invoke(args=["test-mail", "keine-adresse"])
    assert result.exit_code != 0
    assert mail_server.sent == []


def test_cli_send_notifications_reports_failure(mail_server):
    add_user("anna", "anna@schule.test")
    add_message("sv")
    mail_server.fail = ConnectionRefusedError("Server nicht erreichbar")
    result = pf.app.test_cli_runner().invoke(args=["send-notifications"])
    assert result.exit_code != 0
    assert "fehlgeschlagen" in result.output


# ========== CLI: user and data management ==========

def users():
    with pf.db.cli() as c:
        return c.execute("SELECT username, role, email, sections FROM users ORDER BY username").fetchall()


def message_ids():
    with pf.db.cli() as c:
        return [r[0] for r in c.execute("SELECT id FROM messages ORDER BY id")]


# ---------- create-user ----------

def test_cli_create_user(client):
    result = cli("create-user", "Anna", "--password", PASSWORD, "--email", "anna@schule.test",
                 "--section", "sv", "--section", "direktion", "--section", "sv")
    assert result.exit_code == 0, result.output
    assert users() == [("anna", "empfaenger", "anna@schule.test", "sv,direktion")]  # lowercased, no doubles
    assert login_form(client, "anna", PASSWORD).status_code == 302  # password really works


def test_cli_create_user_without_section_gives_hint():
    result = cli("create-user", "anna", "--password", PASSWORD)
    assert result.exit_code == 0, result.output
    assert "set-sections anna" in result.output


def test_cli_create_user_short_password():
    result = cli("create-user", "anna", "--password", "kurz")
    assert result.exit_code != 0
    assert "10 Zeichen" in result.output
    assert users() == []


def test_cli_create_user_bad_email():
    result = cli("create-user", "anna", "--password", PASSWORD, "--email", "anna-at-schule")
    assert result.exit_code != 0
    assert users() == []


def test_cli_create_user_unknown_section():
    assert cli("create-user", "anna", "--password", PASSWORD, "--section", "hausmeister").exit_code != 0
    assert users() == []


def test_cli_create_user_duplicate():
    add_user("anna")
    result = cli("create-user", "ANNA", "--password", PASSWORD)
    assert result.exit_code != 0
    assert "gibt es schon" in result.output


# ---------- list-users / set-sections / set-email / rename-user / set-password ----------

def test_cli_list_users():
    assert "Noch keine Zugaenge" in cli("list-users").output
    add_user("anna", "anna@schule.test", sections=("sv", "sozial"), role="admin")
    assert "anna  (admin)  anna@schule.test  Bereiche: sv,sozial" in cli("list-users").output


def test_cli_set_sections():
    add_user("anna", sections=("sv",))
    assert cli("set-sections", "anna", "sozial", "direktion").exit_code == 0
    assert users()[0][3] == "sozial,direktion"
    assert cli("set-sections", "anna").exit_code == 0  # none: sees nothing
    assert users()[0][3] == ""


def test_cli_unknown_user():
    for args in (["set-sections", "niemand", "sv"], ["set-email", "niemand", "a@b.at"],
                 ["set-role", "niemand", "admin"], ["remove-user", "niemand", "--yes"],
                 ["set-password", "niemand", "--password", PASSWORD]):
        result = cli(*args)
        assert result.exit_code != 0, args
        assert "nicht gefunden" in result.output, args


def test_cli_set_and_remove_email():
    add_user("anna")
    assert cli("set-email", "anna", "anna@schule.test").exit_code == 0
    assert users()[0][2] == "anna@schule.test"
    assert cli("set-email", "anna", "quatsch").exit_code != 0
    assert users()[0][2] == "anna@schule.test"
    result = cli("set-email", "anna")
    assert "entfernt" in result.output
    assert users()[0][2] == ""


def test_cli_rename_user():
    add_user("anna")
    add_user("bert")
    assert cli("rename-user", "anna", "Anna.M").exit_code == 0
    assert [u[0] for u in users()] == ["anna.m", "bert"]
    result = cli("rename-user", "bert", "anna.m")
    assert result.exit_code != 0
    assert "gibt es schon" in result.output


def test_cli_set_password(client):
    add_user("anna", password="altes-passwort-123")
    assert cli("set-password", "anna", "--password", "kurz").exit_code != 0
    assert cli("set-password", "anna", "--password", PASSWORD).exit_code == 0
    assert login_form(client, "anna", PASSWORD).status_code == 302


# ---------- last admin protection ----------

def test_cli_last_admin_cannot_be_demoted_or_removed():
    add_user("chef", role="admin")
    result = cli("set-role", "chef", "empfaenger")
    assert result.exit_code != 0
    assert "letzte Admin" in result.output
    result = cli("remove-user", "chef", "--yes")
    assert result.exit_code != 0
    assert users()[0][:2] == ("chef", "admin")


def test_cli_admin_can_be_removed_if_another_exists():
    add_user("chef", role="admin")
    add_user("vize", role="admin")
    assert cli("set-role", "chef", "empfaenger").exit_code == 0
    assert cli("remove-user", "vize", "--yes").exit_code != 0  # now vize is the last one
    assert cli("remove-user", "chef", "--yes").exit_code == 0
    assert [u[0] for u in users()] == ["vize"]


def test_cli_remove_user_asks_first():
    add_user("anna")
    assert cli("remove-user", "anna", input="n\n").exit_code != 0
    assert len(users()) == 1
    assert cli("remove-user", "anna", input="y\n").exit_code == 0
    assert users() == []


# ---------- stats ----------

def test_cli_stats():
    add_user("anna")
    add_message("sv", datum="2026-01-01")
    add_message("sozial", "Noch eine ganz andere Nachricht", datum="2026-03-15", status="erledigt")
    out = cli("stats").output
    assert "Nachrichten gesamt: 2" in out
    assert "an Schülervertretung: 1" in out
    assert "erledigt: 1" in out
    assert "Zeitraum: 2026-01-01 bis 2026-03-15" in out
    assert "Zugaenge: 1" in out


def test_cli_stats_empty():
    out = cli("stats").output
    assert "Nachrichten gesamt: 0" in out
    assert "Zeitraum" not in out


# ---------- delete-message / purge / clear-messages / reset-db ----------

def test_cli_delete_message_also_deletes_chat():
    mid = add_message()
    other = add_message(text="Bleibt bestehen, ganz sicher ja")
    add_chat(mid, "schueler")
    assert cli("delete-message", str(mid), "--yes").exit_code == 0
    assert message_ids() == [other]
    assert get_chat(mid) == []  # ON DELETE CASCADE


def test_cli_delete_message_unknown():
    result = cli("delete-message", "42", "--yes")
    assert result.exit_code != 0
    assert "nicht gefunden" in result.output


def test_cli_purge_by_age():
    old = (date.today() - timedelta(days=100)).isoformat()
    new = (date.today() - timedelta(days=10)).isoformat()
    add_message(datum=old)
    keep = add_message(text="Neuere Nachricht bleibt im System", datum=new)
    result = cli("purge", "--days", "30", "--yes")
    assert result.exit_code == 0, result.output
    assert "1 Nachricht(en) geloescht" in result.output
    assert message_ids() == [keep]


def test_cli_purge_only_done():
    old = (date.today() - timedelta(days=100)).isoformat()
    keep = add_message(datum=old, status="in Bearbeitung")
    add_message(text="Erledigte alte Nachricht hier drin", datum=old, status="erledigt")
    assert cli("purge", "--days", "30", "--only-done", "--yes").exit_code == 0
    assert message_ids() == [keep]


def test_cli_purge_nothing_to_do():
    add_message(datum=date.today().isoformat())
    assert "Keine passenden" in cli("purge", "--days", "30", "--yes").output
    assert len(message_ids()) == 1


def test_cli_purge_negative_days_rejected():
    assert cli("purge", "--days", "-1", "--yes").exit_code != 0


def test_cli_clear_messages_keeps_users():
    add_user("anna")
    add_message()
    assert cli("clear-messages", "--yes").exit_code == 0
    assert message_ids() == []
    assert len(users()) == 1


def test_cli_delete_commands_ask_first():
    """Without --yes, every delete command asks. 'n' keeps everything, 'y' deletes."""
    old = (date.today() - timedelta(days=100)).isoformat()
    for args in (["delete-message", "1"], ["purge", "--days", "30"], ["clear-messages"]):
        add_message(datum=old, text=f"Nachricht fuer den Befehl {args[0]} hier")
        assert cli(*args, input="n\n").exit_code != 0, args
        assert len(message_ids()) == 1, args
        result = cli(*args, input="y\n")
        assert result.exit_code == 0, (args, result.output)
        assert message_ids() == [], args


def test_cli_reset_db_needs_exact_confirmation():
    add_user("anna")
    add_message()
    assert cli("reset-db", input="ja\n").exit_code != 0
    assert len(users()) == 1
    assert cli("reset-db", input="LOESCHEN\n").exit_code == 0
    assert users() == [] and message_ids() == []


# ---------- backup ----------

def test_cli_backup(tmp_path):
    add_message()
    target = tmp_path / "sicherung.db"
    result = cli("backup", str(target))
    assert result.exit_code == 0, result.output
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600  # contains messages: owner only
    with closing(sqlite3.connect(target)) as c:
        assert c.execute("SELECT text FROM messages").fetchone()[0] == GOOD_TEXT


def test_cli_backup_does_not_overwrite(tmp_path):
    target = tmp_path / "sicherung.db"
    target.write_text("wichtig")
    result = cli("backup", str(target))
    assert result.exit_code != 0
    assert target.read_text() == "wichtig"


# ---------- send-notifications ----------

def test_cli_send_notifications_success(mail_server):
    add_user("anna", "anna@schule.test")
    add_message()
    result = cli("send-notifications")
    assert result.exit_code == 0, result.output
    assert "1 Mail(s) gesendet (1 Nachricht(en))" in result.output


def test_cli_send_notifications_dry_run(mail_server):
    add_user("anna", "anna@schule.test")
    add_message()
    result = cli("send-notifications", "--dry-run")
    assert "Schülervertretung: 1 an 1 Adresse(n)" in result.output
    assert mail_server.sent == []


def test_cli_test_mail_reports_server_error(mail_server):
    mail_server.fail = ConnectionRefusedError("Server nicht erreichbar")
    result = cli("test-mail", "anna@schule.test")
    assert result.exit_code != 0
    assert "nicht erreichbar" in result.output
