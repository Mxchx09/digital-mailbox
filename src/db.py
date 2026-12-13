"""SQLite-Zugriff: Schema, Migration, Verbindungen und Abfragen (kein ORM)."""
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import date

from flask import g

from PostfachConsts import RECIPIENTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    empfaenger TEXT NOT NULL DEFAULT '',
    kategorie TEXT NOT NULL,
    text TEXT NOT NULL,
    datum TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'neu',
    notiz TEXT NOT NULL DEFAULT '',
    neu_vom_schueler INTEGER NOT NULL DEFAULT 0,
    mail_gesendet INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chat (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    von TEXT NOT NULL CHECK (von IN ('schueler', 'empfaenger')),
    text TEXT NOT NULL,
    datum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'empfaenger',
    email TEXT NOT NULL DEFAULT '',
    sections TEXT NOT NULL DEFAULT ''
);
"""


def today():
    """Nur das Datum, nie die Uhrzeit."""
    return date.today().isoformat()


class Database:
    def __init__(self, path):
        self.path = path

    # ---------- Verbindungen ----------
    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys=ON")   # Chat-Verlauf wird mit der Nachricht geloescht
        conn.execute("PRAGMA secure_delete=ON")  # geloeschte Inhalte werden ueberschrieben
        return conn

    @property
    def conn(self):
        """Verbindung fuer die laufende Anfrage, wird in close_request geschlossen."""
        if "db" not in g:
            g.db = self._connect()
            g.db.row_factory = sqlite3.Row
        return g.db

    def close_request(self, _exc=None):
        conn = g.pop("db", None)
        if conn:
            conn.close()

    def commit(self):
        self.conn.commit()

    @contextmanager
    def cli(self):
        """Eigene Verbindung fuer CLI-Befehle und den Versand, ausserhalb einer Anfrage."""
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def vacuum(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("VACUUM")

    def backup(self, ziel):
        with closing(sqlite3.connect(self.path)) as src, closing(sqlite3.connect(ziel)) as dst:
            with dst:
                src.backup(dst)
        os.chmod(ziel, 0o600)

    # ---------- Schema ----------
    def migrate(self):
        with closing(sqlite3.connect(self.path)) as conn:
            self.migrate_conn(conn)
            conn.commit()

    @staticmethod
    def migrate_conn(conn):
        """Legt Tabellen an und uebernimmt Daten aus aelteren Versionen."""
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
        if "neu_vom_schueler" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN neu_vom_schueler INTEGER NOT NULL DEFAULT 0")
        if "mail_gesendet" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN mail_gesendet INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE messages SET mail_gesendet=1")  # alte Nachrichten nicht nachmelden
        if "empfaenger" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN empfaenger TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE messages SET empfaenger=?", (next(iter(RECIPIENTS)),))  # alte Nachrichten: erster Bereich
        ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        if "email" not in ucols:
            conn.execute("ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''")
        if "sections" not in ucols:
            if "bereiche" in ucols:  # Spalte hiess frueher "bereiche": umbenennen, Zuordnungen bleiben erhalten
                conn.execute("ALTER TABLE users RENAME COLUMN bereiche TO sections")
            else:
                conn.execute("ALTER TABLE users ADD COLUMN sections TEXT NOT NULL DEFAULT ''")
                conn.execute("UPDATE users SET sections=?", (",".join(RECIPIENTS),))  # bestehende Zugaenge sehen weiter alles
        if "antwort" in cols:  # fruehere Einzelantworten in den Verlauf uebernehmen
            for mid, txt in conn.execute("SELECT id, antwort FROM messages WHERE antwort != ''").fetchall():
                conn.execute("INSERT INTO chat (message_id, von, text, datum) VALUES (?, 'empfaenger', ?, ?)",
                             (mid, txt, today()))
                conn.execute("UPDATE messages SET antwort='' WHERE id=?", (mid,))

    def reset(self):
        """Loescht alle Tabellen samt Inhalt und legt sie leer neu an."""
        with self.cli() as c:
            c.executescript("DROP TABLE IF EXISTS chat; DROP TABLE IF EXISTS messages; DROP TABLE IF EXISTS users;")
            c.executescript(SCHEMA)
        self.vacuum()

    # ---------- Nachrichten (laufende Anfrage, Commit macht der Aufrufer) ----------
    def add_message(self, code_hash, empfaenger, kategorie, text):
        self.conn.execute(
            "INSERT INTO messages (code_hash, empfaenger, kategorie, text, datum) VALUES (?,?,?,?,?)",
            (code_hash, empfaenger, kategorie, text, today()))

    def message(self, mid):
        return self.conn.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()

    def message_by_hash(self, code_hash):
        return self.conn.execute("SELECT * FROM messages WHERE code_hash=?", (code_hash,)).fetchone()

    def messages_for(self, areas, status=None):
        """Nachrichten der angegebenen Bereiche, offene Rueckfragen zuerst."""
        if not areas:
            return []
        marks = ",".join("?" * len(areas))
        where = f"empfaenger IN ({marks})" + (" AND status=?" if status else "")
        args = (*areas, status) if status else tuple(areas)
        order = "ORDER BY neu_vom_schueler DESC, id DESC"
        return self.conn.execute(f"SELECT * FROM messages WHERE {where} {order}", args).fetchall()

    def update_message(self, mid, status, notiz, offen):
        self.conn.execute("UPDATE messages SET status=?, notiz=?, neu_vom_schueler=? WHERE id=?",
                          (status, notiz, offen, mid))

    def mark_student_reply(self, mid):
        """Rueckfrage markieren; war die Nachricht schon erledigt, wird sie wieder geoeffnet."""
        self.conn.execute("UPDATE messages SET neu_vom_schueler=1, mail_gesendet=0, "
                          "status=CASE WHEN status='erledigt' THEN 'in Bearbeitung' ELSE status END WHERE id=?",
                          (mid,))

    # ---------- Chat ----------
    def chat(self, mid):
        return self.conn.execute("SELECT von, text, datum FROM chat WHERE message_id=? ORDER BY id",
                                 (mid,)).fetchall()

    def add_chat(self, mid, von, text):
        self.conn.execute("INSERT INTO chat (message_id, von, text, datum) VALUES (?, ?, ?, ?)",
                          (mid, von, text, today()))

    def last_senders(self, mid, n):
        return [r["von"] for r in self.conn.execute(
            "SELECT von FROM chat WHERE message_id=? ORDER BY id DESC LIMIT ?", (mid, n))]

    # ---------- Zugaenge ----------
    def user(self, uid):
        return self.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def user_by_name(self, name):
        return self.conn.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
