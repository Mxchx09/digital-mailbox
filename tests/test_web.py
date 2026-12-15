"""Tests for src/web.py: Guard, validate, hash_code, new_code and all routes."""

from datetime import date
import re
import time

import pytest

from conftest import add_chat, add_message, add_user, CODE_RE, get_chat, get_message, GOOD_TEXT, html_of, log_in, login_form, PASSWORD, pf, send_form
from src.web import Guard, hash_code, new_code, validate
import src.constants as consts

# ========== Pure functions ==========

# ---------- validate() ----------

def test_validate_accepts_good_message():
    assert validate("sv", "Unterricht", GOOD_TEXT) is None


def test_validate_rejects_unknown_recipient():
    assert validate("gibts-nicht", "Unterricht", GOOD_TEXT) is not None


def test_validate_rejects_topic_of_other_recipient():
    # "Mobbing / Streit" exists, but only for "sozial", not for "sv"
    assert validate("sv", "Mobbing / Streit", GOOD_TEXT) is not None


def test_validate_rejects_too_few_words():
    error = validate("sv", "Unterricht", "zu kurz")
    assert "mindestens" in error


def test_validate_rejects_repeated_word():
    assert validate("sv", "Unterricht", "asdf asdf asdf asdf asdf") is not None

# Different words, so only the word count is wrong (not the repeated-word check).
WORDS = "eins zwei drei vier fuenf sechs sieben acht".split()


def test_validate_word_limit():
    just_enough = " ".join(WORDS[:consts.MIN_WORDS])
    one_short = " ".join(WORDS[:consts.MIN_WORDS - 1])
    assert validate("sv", "Unterricht", just_enough) is None
    assert "mindestens" in validate("sv", "Unterricht", one_short)


def test_validate_length_limit():
    # MAX_LEN counts characters, not words.
    exactly_max = ((GOOD_TEXT + " ") * 200)[:consts.MAX_LEN]
    assert validate("sv", "Unterricht", exactly_max) is None
    assert "zu lang" in validate("sv", "Unterricht", exactly_max + "x")


# ---------- hash_code() ----------

def test_hash_code_ignores_case_and_dashes():
    assert hash_code("abcd-efgh-jkmn-pqrs") == hash_code("ABCDEFGHJKMNPQRS")


def test_hash_code_does_not_contain_the_code():
    code = new_code()
    assert code.replace("-", "") not in hash_code(code)

# ---------- is_duplicate() ----------
# These take `client` only so the duplicate memory is cleared first.

def test_is_duplicate_first_message_is_new(client):
    assert pf.guard.is_duplicate("testnachricht") is False


def test_is_duplicate_detects_duplicate(client):
    pf.guard.is_duplicate("testnachricht")
    assert pf.guard.is_duplicate("testnachricht") is True


def test_is_duplicate_ignores_case_and_outer_spaces(client):
    pf.guard.is_duplicate("testnachricht")
    assert pf.guard.is_duplicate("  TestNachricht  ") is True


def test_is_duplicate_collapses_inner_spaces(client):
    pf.guard.is_duplicate("test nachricht")
    assert pf.guard.is_duplicate("Test    Nachricht") is True


def test_is_duplicate_different_text_is_new(client):
    pf.guard.is_duplicate("test nachricht")
    assert pf.guard.is_duplicate("andere nachricht") is False


# ---------- new_code() ----------

def test_new_code_format():
    code = new_code()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    # Only letters from the alphabet (no O/0/I/1, which look alike)
    assert all(ch in consts.CODE_ALPHABET for ch in code.replace("-", ""))


# ---------- make_token() / token_error() ----------

def test_token_too_fast_is_rejected():
    # MIN_SECONDS is the bot protection: a fresh token is refused.
    assert "schnell" in pf.guard.token_error(pf.guard.make_token())


def test_token_old_enough_is_accepted(monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    assert pf.guard.token_error(pf.guard.make_token()) is None


def test_token_expired(monkeypatch):
    ts = int(time.time()) - consts.MAX_AGE - 10
    assert "zu lange" in pf.guard.token_error(f"{ts}.{pf.guard._sign(ts)}")


@pytest.mark.parametrize("token", ["", "kaputt", "123", "abc.def", None])
def test_token_garbage_is_rejected(token):
    assert "abgelaufen" in pf.guard.token_error(token)


def test_token_with_forged_timestamp_is_rejected(monkeypatch):
    # A bot can't just set an old timestamp: the signature no longer matches.
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    ts, sig = pf.guard.make_token().split(".")
    assert pf.guard.token_error(f"{int(ts) - 60}.{sig}") is not None


# ---------- rate_limited() ----------

def test_rate_limit_kicks_in_after_limit(client):
    assert not any(pf.guard.rate_limited(limit=3) for _ in range(3))
    assert pf.guard.rate_limited(limit=3) is True


def test_rate_limit_forgets_old_requests(client):
    pf.guard.recent.extend([time.time() - 120] * 30)
    assert pf.guard.rate_limited() is False


# ---------- is_duplicate() window ----------

def test_is_duplicate_forgets_after_window(client):
    pf.guard.is_duplicate("testnachricht")
    pf.guard.seen.update({k: time.time() - 7200 for k in pf.guard.seen})
    assert pf.guard.is_duplicate("testnachricht") is False


# ---------- hash_code() ----------

def test_hash_code_differs_for_different_codes():
    assert hash_code(new_code()) != hash_code(new_code())


def test_new_code_is_random():
    assert len({new_code() for _ in range(100)}) == 100


# ---------- Guard: login lockout ----------

def test_guard_locks_after_five_failures():
    guard = Guard("s")
    assert [guard.login_failed("anna") for _ in range(5)] == [False] * 4 + [True]  # True only once
    assert guard.locked("anna") and not guard.locked("bert")
    guard.login_ok("anna")
    assert not guard.locked("anna")


def test_guard_clear_forgets_everything():
    guard = Guard("s")
    guard.rate_limited()
    guard.is_duplicate("text")
    guard.login_failed("anna")
    guard.clear()
    assert guard.recent == [] and guard.seen == {} and guard.fails == {}


# ========== HTTP requests ==========

def test_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"


def test_student_pages_set_no_cookie(client):
    # Anonymity: students get no session cookie, not even on the form.
    assert "Set-Cookie" not in client.get("/").headers
    assert "Set-Cookie" not in client.get("/status").headers


# ---------- /senden ----------
def test_send_message_and_look_it_up(client, monkeypatch):
    # The form refuses submissions faster than MIN_SECONDS (bot protection).
    monkeypatch.setattr(pf.guard, "min_seconds", 0)

    response = client.post(
        "/senden",
        data={
            "empfaenger": "sv",
            "kategorie": "Unterricht",
            "text": GOOD_TEXT,
            "zt": pf.guard.make_token(),
        },
    )
    assert response.status_code == 200

    html = response.get_data(as_text=True)
    code = re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", html).group()

    # Anonymity: the code must not end up in a URL (no redirect to e.g. /danke?code=...)
    assert "Location" not in response.headers

    # Looking the code up on the status page must find the message again.
    status = client.post("/status", data={"code": code})
    assert GOOD_TEXT in status.get_data(as_text=True)


def test_send_stores_only_hash_and_date(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    code = re.search(CODE_RE, html_of(send_form(client))).group()
    msg = get_message(1)
    assert msg["code_hash"] == hash_code(code)
    assert code not in msg["code_hash"]
    assert msg["datum"] == date.today().isoformat()  # date only, no time of day
    assert (msg["empfaenger"], msg["kategorie"], msg["status"]) == ("sv", "Unterricht", "neu")


def test_send_too_fast_is_rejected(client):
    response = send_form(client)  # MIN_SECONDS not patched: the form was "open" 0 s
    assert response.status_code == 400
    assert "schnell" in html_of(response)
    assert get_message(1) is None


def test_send_invalid_keeps_text_in_form(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    response = send_form(client, text="nur drei Wörter")
    assert response.status_code == 400
    assert "mindestens" in html_of(response)
    assert "nur drei Wörter" in html_of(response)  # student doesn't lose what they typed
    assert get_message(1) is None


def test_send_honeypot_drops_message_silently(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    response = send_form(client, website="http://spam.example")
    assert response.status_code == 302
    assert get_message(1) is None


def test_send_same_text_twice_is_rejected(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    assert send_form(client).status_code == 200
    response = send_form(client)
    assert response.status_code == 400
    assert "bereits erhalten" in html_of(response)
    assert get_message(2) is None


def test_send_rate_limited(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    pf.guard.recent.extend([time.time()] * 30)
    response = send_form(client)
    assert response.status_code == 429
    assert get_message(1) is None


def test_send_text_is_stripped(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    send_form(client, text=f"   {GOOD_TEXT}  \n")
    assert get_message(1)["text"] == GOOD_TEXT


def test_message_text_is_html_escaped(client, monkeypatch):
    monkeypatch.setattr(pf.guard, "min_seconds", 0)
    evil = "<script>alert(1)</script> und noch ein paar Wörter dazu"
    code = re.search(CODE_RE, html_of(send_form(client, text=evil))).group()
    html = html_of(client.post("/status", data={"code": code}))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


# ---------- /status ----------

def test_status_unknown_code(client):
    response = client.post("/status", data={"code": new_code()})
    assert response.status_code == 200
    assert "keine Nachricht" in html_of(response)


def test_status_code_is_case_and_dash_insensitive(client):
    code = new_code()
    add_message(code=code)
    sloppy = code.lower().replace("-", " ")
    assert GOOD_TEXT in html_of(client.post("/status", data={"code": sloppy}))


def test_status_shows_reply_from_school(client):
    code = new_code()
    mid = add_message(code=code)
    add_chat(mid, "empfaenger", "Wir kümmern uns darum.")
    html = html_of(client.post("/status", data={"code": code}))
    assert "Wir kümmern uns darum." in html
    assert "Noch keine Antwort" not in html


def test_status_rate_limited(client):
    pf.guard.recent.extend([time.time()] * 30)
    assert client.post("/status", data={"code": new_code()}).status_code == 429


# ---------- /status/schreiben ----------

def test_reply_unknown_code_is_404(client):
    response = client.post("/status/schreiben", data={"code": new_code(), "text": "Hallo?"})
    assert response.status_code == 404


def test_reply_is_stored_and_flags_message(client):
    code = new_code()
    mid = add_message(code=code)
    response = client.post("/status/schreiben", data={"code": code, "text": "  Gibt es Neuigkeiten?  "})
    assert response.status_code == 200
    assert "Gibt es Neuigkeiten?" in html_of(response)
    assert get_chat(mid) == [("schueler", "Gibt es Neuigkeiten?")]
    assert get_message(mid)["neu_vom_schueler"] == 1


@pytest.mark.parametrize("text, error", [("   ", "Bitte schreibe etwas"),
                                         ("x" * (consts.CHAT_MAX + 1), "zu lang")])
def test_reply_invalid_text(client, text, error):
    code = new_code()
    mid = add_message(code=code)
    response = client.post("/status/schreiben", data={"code": code, "text": text})
    assert response.status_code == 400
    assert error in html_of(response)
    assert get_chat(mid) == []


def test_reply_burst_limit(client):
    code = new_code()
    mid = add_message(code=code)
    for i in range(consts.CHAT_BURST):
        assert client.post("/status/schreiben", data={"code": code, "text": f"Nr {i}"}).status_code == 200
    response = client.post("/status/schreiben", data={"code": code, "text": "Noch eine"})
    assert response.status_code == 400
    assert "warte auf eine Antwort" in html_of(response)

    # After the school answers, the student may write again.
    add_chat(mid, "empfaenger", "Antwort")
    assert client.post("/status/schreiben", data={"code": code, "text": "Danke"}).status_code == 200


def test_reply_reopens_finished_message(client):
    code = new_code()
    mid = add_message(code=code, status="erledigt")
    client.post("/status/schreiben", data={"code": code, "text": "Ist doch nicht gelöst"})
    assert get_message(mid)["status"] == "in Bearbeitung"


def test_reply_keeps_status_new(client):
    code = new_code()
    mid = add_message(code=code, status="neu")
    client.post("/status/schreiben", data={"code": code, "text": "Nachtrag"})
    assert get_message(mid)["status"] == "neu"


def test_reply_rate_limited(client):
    code = new_code()
    mid = add_message(code=code)
    pf.guard.recent.extend([time.time()] * 30)
    assert client.post("/status/schreiben", data={"code": code, "text": "Hallo?"}).status_code == 429
    assert get_chat(mid) == []


# ---------- /verwaltung ----------

def test_admin_path_without_slash_redirects(client):
    # Flask adds the trailing slash itself (308). This is NOT the login check.
    response = client.get("/verwaltung")
    assert response.status_code == 308
    assert response.headers["Location"].endswith("/verwaltung/")


def test_admin_page_requires_login(client):
    response = client.get("/verwaltung/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/verwaltung/login")


def test_login_success(client):
    add_user("anna", password=PASSWORD)
    response = login_form(client, " Anna ", PASSWORD)  # username: case and spaces don't matter
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/verwaltung/")
    assert client.get("/verwaltung/").status_code == 200


def test_login_wrong_password(client):
    add_user("anna", password=PASSWORD)
    response = login_form(client, "anna", "falsch")
    assert response.status_code == 200
    assert "stimmt nicht" in html_of(response)
    assert client.get("/verwaltung/").status_code == 302


def test_login_unknown_user_same_error(client):
    # Don't reveal which usernames exist.
    assert "stimmt nicht" in html_of(login_form(client, "gibtsnicht", "egal"))


def test_login_locked_after_five_failures(client):
    add_user("anna", password=PASSWORD)
    for _ in range(5):
        login_form(client, "anna", "falsch")
    response = login_form(client, "anna", PASSWORD)  # even the right password is refused now
    assert response.status_code == 429
    assert "Fehlversuche" in html_of(response)


def test_login_lock_expires(client):
    add_user("anna", password=PASSWORD)
    pf.guard.fails["anna"] = (5, time.time() - 1)
    assert login_form(client, "anna", PASSWORD).status_code == 302


def test_admin_post_without_csrf_is_rejected(client):
    add_user("anna", password=PASSWORD)
    client.get("/verwaltung/login")  # session now has a CSRF token, the form below doesn't send it
    response = client.post("/verwaltung/login", data={"username": "anna", "password": PASSWORD})
    assert response.status_code == 400


def test_admin_post_without_any_csrf_token_is_rejected(client):
    add_user("anna", password=PASSWORD)
    response = client.post("/verwaltung/login", data={"username": "anna", "password": PASSWORD})
    assert response.status_code == 400


def test_logout(client):
    log_in(client, add_user("anna"))
    assert client.get("/verwaltung/").status_code == 200
    assert client.post("/verwaltung/logout", data={"csrf": "csrf"}).status_code == 302
    assert client.get("/verwaltung/").status_code == 302


def test_deleted_user_session_ends(client):
    uid = add_user("anna")
    log_in(client, uid)
    with pf.db.cli() as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    response = client.get("/verwaltung/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/verwaltung/login")


# ---------- inbox ----------

def test_inbox_shows_only_own_sections(client):
    log_in(client, add_user("anna", sections=("sv",)))
    add_message("sv", "Nachricht an die SV hier drin")
    add_message("sozial", "Geheime Nachricht an Sozialarbeit")
    html = html_of(client.get("/verwaltung/"))
    assert "Nachricht an die SV hier drin" in html
    assert "Geheime Nachricht" not in html


def test_inbox_without_sections(client):
    log_in(client, add_user("anna", sections=()))
    add_message("sv")
    html = html_of(client.get("/verwaltung/"))
    assert "kein Bereich zugewiesen" in html
    assert GOOD_TEXT not in html


def test_inbox_status_filter(client):
    log_in(client, add_user("anna"))
    add_message(text="Offene Nachricht", status="neu")
    add_message(text="Fertige Nachricht", status="erledigt")
    html = html_of(client.get("/verwaltung/?status=erledigt"))
    assert "Fertige Nachricht" in html
    assert "Offene Nachricht" not in html
    # Unknown filter: show everything instead of failing.
    html = html_of(client.get("/verwaltung/?status=quatsch"))
    assert "Fertige Nachricht" in html and "Offene Nachricht" in html


def test_inbox_open_questions_first(client):
    log_in(client, add_user("anna"))
    first = add_message(text="Erste Nachricht mit Rueckfrage")
    add_message(text="Zweite Nachricht ohne Rueckfrage")
    with pf.db.cli() as c:
        c.execute("UPDATE messages SET neu_vom_schueler=1 WHERE id=?", (first,))
    html = html_of(client.get("/verwaltung/"))
    assert html.index("Erste Nachricht") < html.index("Zweite Nachricht")


# ---------- single message ----------

def test_message_page_of_other_section_is_404(client):
    log_in(client, add_user("anna", sections=("sv",)))
    mid = add_message("sozial")
    assert client.get(f"/verwaltung/{mid}").status_code == 404
    assert client.get("/verwaltung/9999").status_code == 404


def test_message_post_to_other_section_is_404(client):
    log_in(client, add_user("anna", sections=("sv",)))
    mid = add_message("sozial")
    response = client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "erledigt", "antwort": "x"})
    assert response.status_code == 404
    assert get_chat(mid) == []
    assert get_message(mid)["status"] == "neu"


def test_message_answer_status_and_note(client):
    log_in(client, add_user("anna"))
    mid = add_message()
    with pf.db.cli() as c:
        c.execute("UPDATE messages SET neu_vom_schueler=1 WHERE id=?", (mid,))

    response = client.post(f"/verwaltung/{mid}", data={
        "csrf": "csrf", "status": "in Bearbeitung", "antwort": "  Danke, wir schauen es uns an.  ",
        "notiz": "Mit Klassenvorstand reden"})
    assert response.status_code == 302

    msg = get_message(mid)
    assert msg["status"] == "in Bearbeitung"
    assert msg["notiz"] == "Mit Klassenvorstand reden"
    assert msg["neu_vom_schueler"] == 0  # answered, so no longer open
    assert get_chat(mid) == [("empfaenger", "Danke, wir schauen es uns an.")]
    assert "Gespeichert." in html_of(client.get(f"/verwaltung/{mid}"))


def test_message_note_only_keeps_question_open(client):
    log_in(client, add_user("anna"))
    mid = add_message()
    with pf.db.cli() as c:
        c.execute("UPDATE messages SET neu_vom_schueler=1 WHERE id=?", (mid,))
    client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "neu", "notiz": "später"})
    assert get_message(mid)["neu_vom_schueler"] == 1
    assert get_chat(mid) == []


def test_message_done_closes_question(client):
    log_in(client, add_user("anna"))
    mid = add_message()
    with pf.db.cli() as c:
        c.execute("UPDATE messages SET neu_vom_schueler=1 WHERE id=?", (mid,))
    client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "erledigt"})
    assert get_message(mid)["neu_vom_schueler"] == 0


def test_message_invalid_status_is_400(client):
    log_in(client, add_user("anna"))
    mid = add_message()
    assert client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "gelöscht"}).status_code == 400


def test_message_post_without_csrf_is_400(client):
    log_in(client, add_user("anna"))
    mid = add_message()
    response = client.post(f"/verwaltung/{mid}", data={"csrf": "falsch", "status": "erledigt"})
    assert response.status_code == 400
    assert get_message(mid)["status"] == "neu"


def test_school_reply_visible_to_student_without_name(client):
    """Whole flow: admin answers -> student sees it as 'Schule', not as the username."""
    code = new_code()
    mid = add_message(code=code)
    log_in(client, add_user("frau.huber"))
    client.post(f"/verwaltung/{mid}", data={"csrf": "csrf", "status": "neu", "antwort": "Wir melden uns."})
    with client.session_transaction() as s:
        s.clear()
    html = html_of(client.post("/status", data={"code": code}))
    assert "Wir melden uns." in html
    assert "Schule" in html
    assert "huber" not in html
