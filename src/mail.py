"""Mailversand, Sammelbenachrichtigung und taeglicher automatischer Versand."""
import smtplib
import ssl
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate
from zoneinfo import ZoneInfo

from PostfachConsts import RECIPIENTS


class Mailer:
    def __init__(self, config):
        self.config = config

    def send(self, items, subject):
        """Verschickt Mails ueber den SMTP-Server aus den Einstellungen. items: Liste von (Adresse, Text)."""
        cfg = self.config
        if not cfg.smtp_ready:
            raise RuntimeError("SMTP_HOST und SMTP_FROM sind nicht gesetzt.")
        ctx = ssl.create_default_context()
        if cfg.smtp_security == "ssl":
            smtp = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=15, context=ctx)
        else:
            smtp = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15)
        with smtp:
            if cfg.smtp_security == "starttls":
                smtp.starttls(context=ctx)
            if cfg.smtp_user:
                smtp.login(cfg.smtp_user, cfg.smtp_password)
            for addr, body in items:
                msg = EmailMessage()
                msg["From"] = cfg.smtp_from
                msg["To"] = addr
                msg["Subject"] = subject
                msg["Date"] = formatdate(localtime=True)
                msg.set_content(body)
                smtp.send_message(msg)


class Notifier:
    """Sammelmails ohne Inhalte: nur Anzahl pro Bereich und ein Link."""

    def __init__(self, config, db, logs, mailer):
        self.config = config
        self.db = db
        self.logs = logs
        self.mailer = mailer

    def run(self, dry_run=False):
        """Meldet Neues per Sammelmail. Jeder Zugang bekommt nur Hinweise zu seinen eigenen Bereichen.
        Gibt eine Meldung zurueck. Wirft RuntimeError, wenn der Versand fehlschlaegt (Nachrichten bleiben dann ungemeldet)."""
        with self.db.cli() as c:
            adressen = {}  # Bereich -> Adressen der Zugaenge, die diesen Bereich betreuen
            for email, sections in c.execute("SELECT email, sections FROM users WHERE email != ''").fetchall():
                for b in sections.split(","):
                    if b in RECIPIENTS:
                        adressen.setdefault(b, []).append(email)
            neu = dict(c.execute("SELECT empfaenger, COUNT(*) FROM messages WHERE mail_gesendet=0 "
                                 "GROUP BY empfaenger").fetchall())
            if not neu:
                return "Nichts zu melden."
            meldbar = [b for b in neu if b in adressen]
            if not meldbar:
                return "Es gibt Neues, aber fuer diese Bereiche hat kein Zugang eine E-Mail-Adresse."
            if dry_run:
                return "; ".join(f"{RECIPIENTS[b]['label']}: {neu[b]} an {len(adressen[b])} Adresse(n)"
                                 for b in meldbar) + ". Nichts gesendet."
            # Beanspruchen (0 -> 2) in einem einzigen UPDATE: so mailen auch zwei gleichzeitige Laeufe nie doppelt
            marks = ",".join("?" * len(meldbar))
            rows = c.execute(f"UPDATE messages SET mail_gesendet=2 WHERE mail_gesendet=0 AND empfaenger IN ({marks}) "
                             "RETURNING id, empfaenger", meldbar).fetchall()
            c.commit()
            if not rows:
                return "Nichts zu melden."
            ids = [r[0] for r in rows]
            mails = self._build_mails(Counter(r[1] for r in rows), adressen)
            try:
                self.mailer.send(mails, "Neues im Schul-Postfach")
            except Exception as e:
                c.executemany("UPDATE messages SET mail_gesendet=0 WHERE id=? AND mail_gesendet=2", [(i,) for i in ids])
                c.commit()
                self.logs.audit("digest_failed", type(e).__name__, actor="system")
                raise RuntimeError(f"Mailversand fehlgeschlagen: {e}")
            c.executemany("UPDATE messages SET mail_gesendet=1 WHERE id=? AND mail_gesendet=2", [(i,) for i in ids])
            c.commit()
        self.logs.audit("digest_sent", f"{len(mails)}mail/{len(ids)}msg", actor="system")
        return f"{len(mails)} Mail(s) gesendet ({len(ids)} Nachricht(en))."

    def _build_mails(self, anzahl, adressen):
        pro_adresse = {}
        for b, n in anzahl.items():
            for addr in adressen[b]:
                pro_adresse.setdefault(addr, []).append((b, n))
        mails = []
        for addr, teile in pro_adresse.items():
            zeilen = "\n".join(f"- {RECIPIENTS[b]['label']}: {n}" for b, n in teile)
            mails.append((addr, "Im Schul-Postfach gibt es Neues (neue oder aktualisierte Nachrichten):\n"
                                f"{zeilen}\n\nBitte melde dich an: {self.config.base_url}/verwaltung\n\n"
                                "Aus Datenschutzgruenden enthaelt diese Mail keine Inhalte."))
        return mails

    # ---------- Taeglicher automatischer Versand ----------
    def next_run(self, now):
        """Naechster Zeitpunkt aus NOTIFY_AT nach 'now' (Ortszeit in NOTIFY_TZ)."""
        kandidaten = []
        for t in self.config.notify_at.split(","):
            t = t.strip()
            if not t:
                continue
            h, m = (int(x) for x in t.split(":"))
            ziel = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if ziel <= now:
                ziel += timedelta(days=1)
            kandidaten.append(ziel)
        if not kandidaten:
            raise ValueError("NOTIFY_AT enthaelt keine Uhrzeit")
        return min(kandidaten)

    @staticmethod
    def seconds_until(ziel, now):
        # ueber UTC rechnen, damit Sommer-/Winterzeit-Umstellungen stimmen
        return (ziel.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()

    def _loop(self):
        tz = ZoneInfo(self.config.notify_tz)
        while True:
            now = datetime.now(tz)
            time.sleep(max(self.seconds_until(self.next_run(now), now), 0) + 1)
            for versuch in range(1, 7):  # bei Fehlern (z. B. Mailserver nicht erreichbar) stuendlich wiederholen
                try:
                    self.logs.service.info("notify: %s", self.run())
                    break
                except Exception as e:
                    self.logs.service.error("notify: Fehler %s (Versuch %d/6, naechster in 1 Stunde)",
                                            type(e).__name__, versuch)
                    time.sleep(3600)

    def start(self):
        """Startet den taeglichen Versand im Hintergrund, falls NOTIFY_AT und SMTP gesetzt sind."""
        cfg, log = self.config, self.logs.service
        if not cfg.notify_at:
            return
        if not cfg.smtp_ready:
            log.warning("notify: NOTIFY_AT ist gesetzt, aber SMTP_HOST/SMTP_FROM fehlen: kein automatischer Versand.")
            return
        try:
            self.next_run(datetime.now(ZoneInfo(cfg.notify_tz)))  # Zeitzone und Uhrzeiten sofort pruefen
        except Exception as e:
            log.warning("notify: Ungueltige Einstellung NOTIFY_AT/NOTIFY_TZ (%s): kein automatischer Versand.", e)
            return
        with self.db.cli() as c:  # nach einem Absturz haengengebliebene Markierungen wieder freigeben
            c.execute("UPDATE messages SET mail_gesendet=0 WHERE mail_gesendet=2")
        threading.Thread(target=self._loop, name="notify", daemon=True).start()
        log.info("notify: Taeglicher Versand aktiv: %s (%s)", cfg.notify_at, cfg.notify_tz)
