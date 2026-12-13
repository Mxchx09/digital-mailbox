"""Web-Seiten: oeffentlicher Teil fuer Schueler und Verwaltung fuer Empfaenger."""
import hashlib
import hmac
import secrets
import time
from functools import wraps

from flask import abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from PostfachConsts import (CHAT_BURST, CHAT_MAX, CODE_ALPHABET, MAX_AGE, MAX_LEN, MIN_SECONDS,
                            MIN_UNIQUE, MIN_WORDS, RECIPIENTS, STATUS)


def hash_code(code):
    clean = "".join(ch for ch in code.upper() if ch in CODE_ALPHABET)
    return hashlib.sha256(clean.encode()).hexdigest()


def new_code():
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(16))
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def validate(empfaenger, kategorie, text):
    """Gibt eine Fehlermeldung zurueck oder None, wenn alles passt."""
    words = text.split()
    if empfaenger not in RECIPIENTS:
        return "Bitte wähle aus, an wen du schreiben möchtest."
    if kategorie not in RECIPIENTS[empfaenger]["topics"]:
        return "Bitte wähle ein Thema aus."
    if len(text) > MAX_LEN:
        return f"Deine Nachricht ist zu lang (maximal {MAX_LEN} Zeichen)."
    if len(words) < MIN_WORDS:
        return (f"Bitte beschreibe dein Anliegen etwas genauer: mindestens {MIN_WORDS} Wörter "
                f"(bisher {len(words)}).")
    if len({w.lower() for w in words}) < MIN_UNIQUE:
        return "Bitte schreibe in eigenen, vollständigen Sätzen, damit wir dein Anliegen verstehen."
    return None


class Guard:
    """Schutz vor Bots und Spam. Alles nur im RAM, global und nie pro Client (keine IPs)."""

    def __init__(self, secret_key):
        self.secret_key = secret_key
        self.min_seconds = MIN_SECONDS
        self.recent = []  # Zeitstempel der letzten Anfragen
        self.seen = {}    # Hash -> Zeitpunkt: erkennt doppelt eingeschickte Texte
        self.fails = {}   # username -> (Fehlversuche, gesperrt bis)

    def clear(self):
        self.recent.clear()
        self.seen.clear()
        self.fails.clear()

    def rate_limited(self, limit=30, window=60):
        now = time.time()
        self.recent[:] = [t for t in self.recent if now - t < window]
        if len(self.recent) >= limit:
            return True
        self.recent.append(now)
        return False

    def is_duplicate(self, text, window=3600):
        now = time.time()
        for k in [k for k, t in self.seen.items() if now - t > window]:
            del self.seen[k]
        h = hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()
        if h in self.seen:
            return True
        self.seen[h] = now
        return False

    def _sign(self, ts):
        return hmac.new(self.secret_key.encode(), str(ts).encode(), hashlib.sha256).hexdigest()[:32]

    def make_token(self):
        """Signierter Zeitstempel fuers Formular. Zustandslos: nichts wird gespeichert, keine Nutzerdaten."""
        ts = int(time.time())
        return f"{ts}.{self._sign(ts)}"

    def token_error(self, token):
        try:
            ts, sig = token.split(".", 1)
            if not secrets.compare_digest(sig.encode(), self._sign(int(ts)).encode()):
                raise ValueError
            age = time.time() - int(ts)
        except (ValueError, AttributeError):
            return "Die Seite ist abgelaufen. Bitte sende deine Nachricht noch einmal ab."
        if age < self.min_seconds:
            return "Das ging etwas schnell. Bitte versuche es in ein paar Sekunden noch einmal."
        if age > MAX_AGE:
            return "Die Seite war zu lange geöffnet. Bitte sende deine Nachricht noch einmal ab."
        return None

    def locked(self, name):
        count, until = self.fails.get(name, (0, 0))
        return count >= 5 and time.time() < until

    def login_failed(self, name):
        """Zaehlt einen Fehlversuch. Gibt True zurueck, wenn damit gerade die Sperre erreicht wurde."""
        count = self.fails.get(name, (0, 0))[0] + 1
        self.fails[name] = (count, time.time() + 300)
        return count == 5

    def login_ok(self, name):
        self.fails.pop(name, None)


class Web:
    def __init__(self, app, db, logs, guard):
        self.app = app
        self.db = db
        self.logs = logs
        self.guard = guard
        self._register()

    def _register(self):
        app = self.app
        app.teardown_appcontext(self.db.close_request)
        app.before_request(self.protect_admin_posts)
        app.after_request(self.security_headers)
        app.jinja_env.globals["csrf_token"] = self.csrf_token

        # Oeffentlich (Schueler)
        app.add_url_rule("/", "index", self.index)
        app.add_url_rule("/senden", "senden", self.senden, methods=["POST"])
        app.add_url_rule("/status", "status", self.status, methods=["GET", "POST"])
        app.add_url_rule("/status/schreiben", "status_schreiben", self.status_schreiben, methods=["POST"])

        # Verwaltung (Empfaenger)
        app.add_url_rule("/verwaltung/login", "login", self.login, methods=["GET", "POST"])
        app.add_url_rule("/verwaltung/logout", "logout", self.logout, methods=["POST"])
        app.add_url_rule("/verwaltung/", "inbox", self.login_required(self.inbox))
        app.add_url_rule("/verwaltung/<int:mid>", "message", self.login_required(self.message),
                         methods=["GET", "POST"])

    # ---------- Sicherheit ----------
    @staticmethod
    def csrf_token():
        """Nur unter /verwaltung verwenden: Schueler bekommen keine Cookies."""
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @staticmethod
    def protect_admin_posts():
        if request.method == "POST" and request.path.startswith("/verwaltung"):
            sent = request.form.get("csrf", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
                abort(400)

    @staticmethod
    def security_headers(resp):
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------- Oeffentlich (Schueler) ----------
    def render_form(self, status=200, **kw):
        topics = {key: r["topics"] for key, r in RECIPIENTS.items()}
        return render_template("index.html", recipients=RECIPIENTS, topics=topics, max_len=MAX_LEN,
                               min_words=MIN_WORDS, zt=self.guard.make_token(), **kw), status

    def index(self):
        return self.render_form()

    def senden(self):
        if request.form.get("website"):  # Honeypot fuer Bots
            return redirect(url_for("index"))
        if self.guard.rate_limited():
            return self.render_form(429, error="Gerade sind zu viele Nachrichten eingegangen. "
                                               "Bitte versuche es in einer Minute erneut.")
        text = request.form.get("text", "").strip()
        empfaenger = request.form.get("empfaenger", "")
        kategorie = request.form.get("kategorie", "")
        error = self.guard.token_error(request.form.get("zt", "")) or validate(empfaenger, kategorie, text)
        if not error and self.guard.is_duplicate(text):
            error = "Diese Nachricht haben wir bereits erhalten."
        if error:
            return self.render_form(400, text=text, error=error, selected=kategorie, sel_emp=empfaenger)
        code = new_code()
        self.db.add_message(hash_code(code), empfaenger, kategorie, text)
        self.db.commit()
        return render_template("danke.html", code=code)  # kein Redirect: Code steht nie in einer URL

    def find_message(self, code):
        return self.db.message_by_hash(hash_code(code))

    def render_status(self, code="", msg=None, searched=False, status=200, **kw):
        chat = self.db.chat(msg["id"]) if msg else []
        return render_template("status.html", code=code, msg=msg, chat=chat, searched=searched, **kw), status

    def status(self):
        if request.method == "GET":
            return self.render_status()
        if self.guard.rate_limited():
            abort(429)
        code = request.form.get("code", "")
        return self.render_status(code, self.find_message(code), searched=True)

    def status_schreiben(self):
        """Der Absender schreibt eine Rueckfrage. Authentifiziert wird nur ueber den Code."""
        if self.guard.rate_limited():
            abort(429)
        code = request.form.get("code", "")
        msg = self.find_message(code)
        if not msg:
            abort(404)
        text = request.form.get("text", "").strip()
        last = self.db.last_senders(msg["id"], CHAT_BURST)
        error = None
        if not text:
            error = "Bitte schreibe etwas."
        elif len(text) > CHAT_MAX:
            error = f"Deine Nachricht ist zu lang (maximal {CHAT_MAX} Zeichen)."
        elif len(last) == CHAT_BURST and all(von == "schueler" for von in last):
            error = "Du hast schon mehrere Nachrichten geschickt. Bitte warte auf eine Antwort."
        if error:
            return self.render_status(code, msg, True, 400, error=error, text=text)
        self.db.add_chat(msg["id"], "schueler", text)
        self.db.mark_student_reply(msg["id"])
        self.db.commit()
        return self.render_status(code, self.find_message(code), True)  # kein Redirect: Code steht nie in einer URL

    # ---------- Verwaltung (Empfaenger) ----------
    def login_required(self, view):
        @wraps(view)
        def wrapped(*a, **kw):
            uid = session.get("uid")
            user = self.db.user(uid) if uid else None
            if not user:
                session.clear()
                return redirect(url_for("login"))
            g.user = user
            return view(*a, **kw)
        return wrapped

    @staticmethod
    def my_areas():
        """Bereiche, deren Nachrichten der angemeldete Zugang sehen darf."""
        return [b for b in (g.user["sections"] or "").split(",") if b in RECIPIENTS]

    def login(self):
        if request.method == "POST":
            name = request.form.get("username", "").strip().lower()
            user = self.db.user_by_name(name)
            shown = user["username"] if user else "unbekannt"   # nie Freitext ins Log
            if self.guard.locked(name):
                flash("Zu viele Fehlversuche. Bitte warte 5 Minuten.")
                return render_template("login.html"), 429
            if user and check_password_hash(user["pw_hash"], request.form.get("password", "")):
                self.guard.login_ok(name)
                session.clear()
                session["uid"], session["role"] = user["id"], user["role"]
                session["username"] = user["username"]
                self.logs.audit("login_ok", shown, actor=shown)
                return redirect(url_for("inbox"))
            reached_lock = self.guard.login_failed(name)
            flash("Benutzername oder Passwort stimmt nicht.")
            self.logs.audit("login_fail", shown, actor="-")
            if reached_lock:  # nur beim Erreichen der Sperre, nicht bei jedem blockierten Versuch
                self.logs.audit("lockout", shown, actor="-")
        return render_template("login.html")

    def logout(self):
        self.logs.audit("logout", target=session.get("username", "unbekannt"))
        session.clear()
        return redirect(url_for("login"))

    def inbox(self):
        flt = request.args.get("status", "")
        areas = self.my_areas()
        rows = self.db.messages_for(areas, flt if flt in STATUS else None)
        return render_template("inbox.html", rows=rows, flt=flt, statuses=STATUS, areas=areas,
                               multi=len(areas) > 1)

    def message(self, mid):
        row = self.db.message(mid)
        if not row or row["empfaenger"] not in self.my_areas():  # fremde Bereiche sind nicht einmal als vorhanden erkennbar
            abort(404)
        if request.method == "POST":
            st = request.form.get("status", "")
            if st not in STATUS:
                abort(400)
            antwort = request.form.get("antwort", "").strip()[:MAX_LEN]
            if antwort:
                self.db.add_chat(mid, "empfaenger", antwort)
            offen = 0 if (antwort or st == "erledigt") else row["neu_vom_schueler"]
            self.db.update_message(mid, st, request.form.get("notiz", "")[:2000], offen)
            self.db.commit()
            if antwort:
                self.logs.audit("msg_reply", mid)
            if st != row["status"]:
                self.logs.audit("msg_status", f"{mid}:{st}")
            flash("Gespeichert.")
            return redirect(url_for("message", mid=mid))
        return render_template("message.html", m=row, chat=self.db.chat(mid), statuses=STATUS)
