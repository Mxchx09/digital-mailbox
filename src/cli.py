"""Verwaltungsbefehle: flask --app src.app <befehl>"""
import os
import re
import sqlite3
from datetime import date, timedelta

import click
from werkzeug.security import generate_password_hash

from src.constants import RECIPIENTS, ROLES, recipient_label


def _name(s):
    return s.strip().lower()


def _check_email(addr):
    addr = addr.strip()
    if addr and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", addr):
        raise click.ClickException("Das sieht nicht nach einer E-Mail-Adresse aus.")
    return addr


def _check_pw(pw):
    if len(pw) < 10:
        raise click.ClickException("Das Passwort braucht mindestens 10 Zeichen.")


def _user(conn, name):
    row = conn.execute("SELECT id, role FROM users WHERE username=?", (_name(name),)).fetchone()
    if not row:
        raise click.ClickException(f"Benutzer '{name}' nicht gefunden.")
    return row


def _is_last_admin(conn, uid):
    return conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND id!=?", (uid,)).fetchone()[0] == 0


class CLI:
    def __init__(self, app, db, logs, mailer, notifier):
        self.app = app
        self.db = db
        self.logs = logs
        self.mailer = mailer
        self.notifier = notifier
        self._register_users()
        self._register_messages()
        self._register_mail()

    # ---------- Zugaenge ----------
    def _register_users(self):
        cli, db, audit = self.app.cli, self.db, self.logs.audit
        roles = click.Choice(ROLES)
        yes_option = click.option("--yes", is_flag=True, help="Ohne Rueckfrage ausfuehren")

        @cli.command("create-user")
        @click.argument("username")
        @click.option("--role", type=roles, default="empfaenger")
        @click.option("--email", default="", help="E-Mail-Adresse fuer Benachrichtigungen (optional)")
        @click.option("--section", "sections", multiple=True, type=click.Choice(list(RECIPIENTS)),
                      help="Bereich, dessen Nachrichten dieser Zugang sieht und per Mail gemeldet bekommt "
                           "(mehrfach moeglich)")
        @click.password_option()
        def create_user(username, role, email, sections, password):
            """Neuen Zugang anlegen."""
            _check_pw(password)
            email = _check_email(email)
            try:
                with db.cli() as c:
                    c.execute("INSERT INTO users (username, pw_hash, role, email, sections) VALUES (?,?,?,?,?)",
                              (_name(username), generate_password_hash(password), role, email,
                               ",".join(dict.fromkeys(sections))))
                audit("user_create", _name(username))
            except sqlite3.IntegrityError:
                raise click.ClickException("Diesen Benutzernamen gibt es schon.")
            click.echo(f"Zugang '{username}' ({role}) angelegt.")
            if not sections:
                click.echo(f"Hinweis: Dieser Zugang sieht noch keine Nachrichten. Bereich zuweisen mit: "
                           f"set-sections {_name(username)} {' '.join(RECIPIENTS)}")

        @cli.command("list-users")
        def list_users():
            """Alle Zugaenge anzeigen."""
            with db.cli() as c:
                rows = c.execute("SELECT username, role, email, sections FROM users ORDER BY username").fetchall()
            for name, role, email, sections in rows:
                click.echo(f"{name}  ({role})  {email or '-'}  Bereiche: {sections or '-'}")
            if not rows:
                click.echo("Noch keine Zugaenge angelegt.")

        @cli.command("set-sections")
        @click.argument("username")
        @click.argument("sections", nargs=-1, type=click.Choice(list(RECIPIENTS)))
        def set_sections(username, sections):
            """Legt fest, welche Nachrichten ein Zugang sieht und per Mail gemeldet bekommt (ohne Angabe: keine)."""
            with db.cli() as c:
                uid, _ = _user(c, username)
                c.execute("UPDATE users SET sections=? WHERE id=?", (",".join(dict.fromkeys(sections)), uid))
            audit("section_set", _name(username))
            click.echo(f"Bereiche von '{username}': {', '.join(dict.fromkeys(sections)) or 'keine'}")

        @cli.command("set-password")
        @click.argument("username")
        @click.password_option()
        def set_password(username, password):
            """Passwort eines Zugangs aendern."""
            _check_pw(password)
            with db.cli() as c:
                uid, _ = _user(c, username)
                c.execute("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(password), uid))
            audit("password_set", _name(username))
            click.echo("Passwort geaendert.")

        @cli.command("rename-user")
        @click.argument("old")
        @click.argument("new")
        def rename_user(old, new):
            """Benutzernamen aendern."""
            try:
                with db.cli() as c:
                    uid, _ = _user(c, old)
                    c.execute("UPDATE users SET username=? WHERE id=?", (_name(new), uid))
            except sqlite3.IntegrityError:
                raise click.ClickException("Diesen Benutzernamen gibt es schon.")
            audit("user_rename", f"{_name(old)}->{_name(new)}")
            click.echo("Benutzername geaendert.")

        @cli.command("set-role")
        @click.argument("username")
        @click.argument("role", type=roles)
        def set_role(username, role):
            """Rolle aendern (admin / empfaenger)."""
            with db.cli() as c:
                uid, old = _user(c, username)
                if old == "admin" and role != "admin" and _is_last_admin(c, uid):
                    raise click.ClickException("Das ist der letzte Admin und kann nicht herabgestuft werden.")
                c.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
            audit("role_set", f"{_name(username)}:{role}")
            click.echo(f"'{username}' ist jetzt {role}.")

        @cli.command("remove-user")
        @click.argument("username")
        @yes_option
        def remove_user(username, yes):
            """Zugang loeschen."""
            with db.cli() as c:
                uid, role = _user(c, username)
                if role == "admin" and _is_last_admin(c, uid):
                    raise click.ClickException("Das ist der letzte Admin und kann nicht geloescht werden.")
                if not yes:
                    click.confirm(f"Zugang '{username}' wirklich loeschen?", abort=True)
                c.execute("DELETE FROM users WHERE id=?", (uid,))
            audit("user_remove", _name(username))
            click.echo("Zugang geloescht. Laufende Sitzungen enden beim naechsten Seitenaufruf.")

        @cli.command("set-email")
        @click.argument("username")
        @click.argument("adresse", required=False, default="")
        def set_email(username, adresse):
            """E-Mail-Adresse setzen (ohne Adresse: entfernen, dann gibt es keine Benachrichtigung)."""
            adresse = _check_email(adresse)
            with db.cli() as c:
                uid, _ = _user(c, username)
                c.execute("UPDATE users SET email=? WHERE id=?", (adresse, uid))
            audit("email_set", _name(username))
            click.echo("E-Mail-Adresse gesetzt." if adresse else "E-Mail-Adresse entfernt.")

    # ---------- Nachrichten und Datenbank ----------
    def _register_messages(self):
        cli, db, audit = self.app.cli, self.db, self.logs.audit
        yes_option = click.option("--yes", is_flag=True, help="Ohne Rueckfrage ausfuehren")

        @cli.command("stats")
        def stats():
            """Uebersicht: Anzahl Nachrichten und Zugaenge."""
            with db.cli() as c:
                total = c.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
                click.echo(f"Nachrichten gesamt: {total}")
                for k, n in c.execute("SELECT empfaenger, COUNT(*) FROM messages GROUP BY empfaenger"):
                    click.echo(f"  an {recipient_label(k)}: {n}")
                offen = c.execute("SELECT COUNT(*) FROM messages WHERE neu_vom_schueler=1").fetchone()[0]
                click.echo(f"Offene Rueckfragen: {offen}")
                for st, n in c.execute("SELECT status, COUNT(*) FROM messages GROUP BY status"):
                    click.echo(f"  {st}: {n}")
                for k, n in c.execute("SELECT kategorie, COUNT(*) FROM messages GROUP BY kategorie"):
                    click.echo(f"  Thema {k}: {n}")
                first, last = c.execute("SELECT MIN(datum), MAX(datum) FROM messages").fetchone()
                if first:
                    click.echo(f"Zeitraum: {first} bis {last}")
                click.echo(f"Zugaenge: {c.execute('SELECT COUNT(*) FROM users').fetchone()[0]}")

        @cli.command("delete-message")
        @click.argument("message_id", type=int)
        @yes_option
        def delete_message(message_id, yes):
            """Eine Nachricht anhand ihrer Nummer loeschen."""
            with db.cli() as c:
                if not c.execute("SELECT 1 FROM messages WHERE id=?", (message_id,)).fetchone():
                    raise click.ClickException("Nachricht nicht gefunden.")
                if not yes:
                    click.confirm(f"Nachricht {message_id} wirklich loeschen?", abort=True)
                c.execute("DELETE FROM messages WHERE id=?", (message_id,))
            db.vacuum()
            audit("msg_delete", message_id)
            click.echo("Nachricht geloescht.")

        @cli.command("purge")
        @click.option("--days", type=click.IntRange(min=0), required=True, help="Nachrichten aelter als N Tage")
        @click.option("--only-done", is_flag=True, help="Nur Nachrichten mit Status 'erledigt'")
        @yes_option
        def purge(days, only_done, yes):
            """Alte Nachrichten loeschen (Datensparsamkeit)."""
            cutoff = (date.today() - timedelta(days=days)).isoformat()
            where = "FROM messages WHERE datum < ?" + (" AND status='erledigt'" if only_done else "")
            with db.cli() as c:
                n = c.execute(f"SELECT COUNT(*) {where}", (cutoff,)).fetchone()[0]
                if not n:
                    click.echo("Keine passenden Nachrichten.")
                    return
                if not yes:
                    click.confirm(f"{n} Nachricht(en) vor {cutoff} loeschen?", abort=True)
                c.execute(f"DELETE {where}", (cutoff,))
            db.vacuum()
            audit("purge", f"{n}<{cutoff}")
            click.echo(f"{n} Nachricht(en) geloescht.")

        @cli.command("clear-messages")
        @yes_option
        def clear_messages(yes):
            """Alle Nachrichten loeschen, Zugaenge bleiben."""
            with db.cli() as c:
                n = c.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
                if not yes:
                    click.confirm(f"Wirklich ALLE {n} Nachrichten loeschen?", abort=True)
                c.execute("DELETE FROM messages")
            db.vacuum()
            audit("clear_messages", n)
            click.echo("Alle Nachrichten geloescht.")

        @cli.command("reset-db")
        @yes_option
        def reset_db(yes):
            """Komplett zuruecksetzen: loescht Nachrichten UND Zugaenge."""
            if not yes and click.prompt("Das loescht ALLES. Tippe LOESCHEN zur Bestaetigung") != "LOESCHEN":
                raise click.Abort()
            db.reset()
            audit("reset_db")
            click.echo("Datenbank zurueckgesetzt. Lege jetzt mit create-user einen Admin an.")

        @cli.command("backup")
        @click.argument("ziel", required=False)
        def backup(ziel):
            """Sicherungskopie der Datenbank anlegen (enthaelt Nachrichten, gut schuetzen!)."""
            ziel = ziel or f"postfach-backup-{date.today().isoformat()}.db"
            if os.path.exists(ziel):
                raise click.ClickException(f"'{ziel}' existiert schon.")
            db.backup(ziel)
            audit("backup", os.path.basename(ziel))
            click.echo(f"Sicherung: {ziel}")

    # ---------- E-Mail ----------
    def _register_mail(self):
        cli, audit, mailer, notifier = self.app.cli, self.logs.audit, self.mailer, self.notifier

        @cli.command("test-mail")
        @click.argument("adresse")
        def test_mail(adresse):
            """Schickt eine Testmail, um die SMTP-Einstellungen zu pruefen."""
            try:
                mailer.send([(_check_email(adresse), "Wenn du das liest, funktioniert der Mailversand.")],
                            "Testmail Schul-Postfach")
            except click.ClickException:
                raise
            except Exception as e:
                raise click.ClickException(f"Mailversand fehlgeschlagen: {e}")
            audit("test_mail", "ok")
            click.echo("Testmail gesendet.")

        @cli.command("send-notifications")
        @click.option("--dry-run", is_flag=True, help="Nur anzeigen, nichts senden")
        def send_notifications(dry_run):
            """Sammelmail an alle Empfaenger mit E-Mail-Adresse, wenn es Neues gibt."""
            try:
                click.echo(notifier.run(dry_run))
            except RuntimeError as e:
                raise click.ClickException(str(e))
