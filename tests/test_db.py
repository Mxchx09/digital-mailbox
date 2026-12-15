"""Tests for src/db.py: Database and migrations."""

from contextlib import closing
import sqlite3

from src.db import Database
import src.constants as consts

# ---------- Database.migrate_conn() ----------

def test_migrate_upgrades_old_database(tmp_path):
    path = tmp_path / "alt.db"
    with closing(sqlite3.connect(path)) as c:
        c.executescript("""
            CREATE TABLE messages (id INTEGER PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE,
                kategorie TEXT NOT NULL, text TEXT NOT NULL, datum TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'neu', notiz TEXT NOT NULL DEFAULT '',
                antwort TEXT NOT NULL DEFAULT '');
            CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'empfaenger', bereiche TEXT);
            INSERT INTO messages (code_hash, kategorie, text, datum, antwort)
                VALUES ('h1', 'Sonstiges', 'alt', '2025-01-01', 'Alte Antwort');
            INSERT INTO users (username, pw_hash, bereiche) VALUES ('anna', 'x', 'sozial');
        """)
        Database.migrate_conn(c)
        c.commit()

        msg = c.execute("SELECT empfaenger, mail_gesendet, neu_vom_schueler, antwort FROM messages").fetchone()
        assert msg == ("sv", 1, 0, "")  # old messages: first section, never re-reported
        assert c.execute("SELECT von, text FROM chat").fetchall() == [("empfaenger", "Alte Antwort")]
        assert c.execute("SELECT email, sections FROM users").fetchone() == ("", "sozial")


def test_migrate_old_users_without_sections_see_everything(tmp_path):
    with closing(sqlite3.connect(tmp_path / "alt.db")) as c:
        c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, "
                  "pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'empfaenger')")
        c.execute("INSERT INTO users (username, pw_hash) VALUES ('anna', 'x')")
        Database.migrate_conn(c)
        assert c.execute("SELECT sections FROM users").fetchone()[0] == ",".join(consts.RECIPIENTS)


def test_migrate_twice_changes_nothing(tmp_path):
    with closing(sqlite3.connect(tmp_path / "neu.db")) as c:
        Database.migrate_conn(c)
        c.execute("INSERT INTO messages (code_hash, empfaenger, kategorie, text, datum) "
                  "VALUES ('h', 'sozial', 'Sonstiges', 't', '2026-01-01')")
        Database.migrate_conn(c)
        assert c.execute("SELECT empfaenger, mail_gesendet FROM messages").fetchone() == ("sozial", 0)


def test_database_migrate_creates_file(tmp_path):
    path = tmp_path / "neu.db"
    Database(str(path)).migrate()
    with closing(sqlite3.connect(path)) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"messages", "chat", "users"} <= tables
