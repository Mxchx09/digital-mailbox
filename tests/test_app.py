"""Tests for src/app.py: Postfach wiring and Flask setup."""

import os

from flask import request

from conftest import pf

# ---------- Postfach / Flask setup ----------

def test_app_has_no_x_for_in_proxy_fix():
    # Anonymity: the app must never see a client IP. ProxyFix defaults to x_for=1, so it must be set to 0.
    proxy = pf.app.wsgi_app
    assert (proxy.x_for, proxy.x_prefix, proxy.x_proto) == (0, 1, 1)


def test_forwarded_client_ip_is_ignored(client, monkeypatch):
    # Real request through the ProxyFix middleware: X-Forwarded-For must not become remote_addr.
    seen = []
    hooks = [*pf.app.before_request_funcs.get(None, []), lambda: seen.append(request.remote_addr)]
    monkeypatch.setitem(pf.app.before_request_funcs, None, hooks)
    client.get("/", headers={"X-Forwarded-For": "10.1.2.3"})
    assert len(seen) == 1 and seen[0] != "10.1.2.3"


def test_app_uses_shared_templates_and_static(client):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert pf.app.template_folder == os.path.join(root, "templates")
    assert client.get("/static/style.css").status_code == 200


def test_parts_share_one_database_and_config():
    assert pf.web.db is pf.db and pf.cli.db is pf.db and pf.notifier.db is pf.db
    assert pf.mailer.config is pf.config and pf.notifier.config is pf.config
