"""Tests for src/constants.py: Config."""

from src.constants import Config

# ---------- Config ----------

def test_config_defaults():
    cfg = Config(env={})
    assert cfg.db_path == "postfach.db"
    assert cfg.smtp_port == 587 and cfg.smtp_security == "starttls"
    assert cfg.base_url == "http://localhost:8000"
    assert cfg.notify_at == "" and cfg.notify_tz == "Europe/Vienna"
    assert cfg.https is False and cfg.cookie_path == "/"
    assert len(cfg.secret_key) == 64  # random if not set


def test_config_reads_environment():
    cfg = Config(env={"DB_PATH": "/data/x.db", "SMTP_PORT": "465", "BASE_URL": "https://schule.test/postfach/",
                      "HTTPS": "1", "SECRET_KEY": "s", "SMTP_HOST": "h", "SMTP_FROM": "f"})
    assert cfg.db_path == "/data/x.db"
    assert cfg.smtp_port == 465
    assert cfg.base_url == "https://schule.test/postfach"  # no trailing slash
    assert cfg.https is True and cfg.secret_key == "s"
    assert cfg.smtp_ready is True


def test_config_smtp_ready_needs_host_and_from():
    assert Config(env={"SMTP_HOST": "h"}).smtp_ready is False
    assert Config(env={"SMTP_FROM": "f"}).smtp_ready is False
