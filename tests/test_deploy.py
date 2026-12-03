"""Settings used when the backend runs online (Render + hosted Postgres)."""
import json

from app.config import get_settings
from app.db import normalize_db_url
from app.services import notify


def test_hosted_postgres_urls_get_the_psycopg_driver():
    assert normalize_db_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_db_url("postgresql://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_db_url("postgresql+psycopg://u@h/db") == "postgresql+psycopg://u@h/db"
    assert normalize_db_url("sqlite:///./x.db") == "sqlite:///./x.db"


def test_health_reports_database(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["database"]["status"] == "ok"
    assert body["database"]["kind"] in ("sqlite", "postgresql")


def test_fcm_reads_pasted_service_account_json(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "notify_dry_run", False)
    monkeypatch.setattr(s, "fcm_service_account_file", "")
    monkeypatch.setattr(s, "fcm_project_id", "")
    monkeypatch.setattr(s, "fcm_service_account_json", json.dumps({"type": "service_account", "project_id": "demo-proj"}))
    assert notify.fcm_project_id() == "demo-proj"
    assert notify.fcm_configured()

    monkeypatch.setattr(s, "fcm_service_account_json", "{not json")
    assert not notify.fcm_configured()  # broken JSON falls back to dry-run instead of crashing
