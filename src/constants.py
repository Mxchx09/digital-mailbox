"""Feste Werte des Postfachs und Einstellungen aus Umgebungsvariablen."""
import os
import secrets

MAX_LEN = 5000
MIN_WORDS = 5        # Mindestanzahl Woerter pro Nachricht
MIN_UNIQUE = 3       # davon mindestens so viele verschiedene (gegen 'asdf asdf asdf ...')
CHAT_MAX = 2000      # maximale Zeichenzahl pro Chat-Nachricht
CHAT_BURST = 3       # so viele Nachrichten in Folge darf der Absender schicken, bevor er auf eine Antwort wartet
MIN_SECONDS = 5      # so lange muss das Formular mindestens offen gewesen sein (Bot-Schutz)
MAX_AGE = 24 * 3600  # aelter als 24 h: Formular gilt als abgelaufen

# Empfaenger-Bereiche: Schluessel (nicht mehr umbenennen, sobald Nachrichten existieren!), Anzeigename, Hinweis, Themen
RECIPIENTS = {
    "sv": {
        "label": "Schülervertretung",
        "hint": "Verwaltung / Allgemeines",
        "topics": ["Unterricht", "Organisation / Verwaltung", "Vorschläge / Feedback", "Sonstiges"],
    },
    "mv": {
        "label": "Mädchenvertretung",
        "hint": "Anliegen von und für Mädchen",
        "topics": [
            "Gleichberechtigung / Diskriminierung",
            "Sicherheit / Wohlbefinden",
            "Ausstattung / Hygiene",
            "Vorschläge / Feedback",
            "Sonstiges",
        ],
    },
    "sozial": {
        "label": "Schulsozialarbeit (Maurice Kumar)",
        "hint": "Persönliches",
        "topics": ["Mobbing / Streit", "Persönliche Probleme", "Stress / Schule", "Sonstiges"],
    },
    "direktion": {
        "label": "Direktion",
        "hint": "Verwaltung / Organisation",
        "topics": ["Organisation / Verwaltung", "Vorschläge / Feedback", "Sonstiges"],
    },
}
STATUS = ["neu", "in Bearbeitung", "erledigt"]
ROLES = ["admin", "empfaenger"]
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # ohne 0/O/1/I


def recipient_label(key):
    return RECIPIENTS.get(key, {}).get("label", key)


class Config:
    """Alle Einstellungen kommen nur aus Umgebungsvariablen (nie ins Repo)."""

    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.secret_key = env.get("SECRET_KEY") or secrets.token_hex(32)
        self.https = env.get("HTTPS", "0") == "1"
        self.cookie_path = env.get("COOKIE_PATH", "/")  # auf dem Schulserver: /postfach
        self.db_path = env.get("DB_PATH", "postfach.db")

        # E-Mail-Benachrichtigung
        self.smtp_host = env.get("SMTP_HOST", "")
        self.smtp_port = int(env.get("SMTP_PORT", "587"))
        self.smtp_security = env.get("SMTP_SECURITY", "starttls")  # starttls | ssl | none
        self.smtp_user = env.get("SMTP_USER", "")
        self.smtp_password = env.get("SMTP_PASSWORD", "")
        self.smtp_from = env.get("SMTP_FROM", "")
        self.base_url = env.get("BASE_URL", "http://localhost:8000").rstrip("/")

        # Taeglicher automatischer Versand (laeuft im Gunicorn-Prozess). Leer = aus. Mehrere Zeiten: "07:00,15:00"
        self.notify_at = env.get("NOTIFY_AT", "")
        self.notify_tz = env.get("NOTIFY_TZ", "Europe/Vienna")

    @property
    def smtp_ready(self):
        return bool(self.smtp_host and self.smtp_from)
