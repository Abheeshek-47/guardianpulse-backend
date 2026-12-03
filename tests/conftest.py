"""Tests run with no Ollama, no FCM and no Telegram: everything falls back or runs in dry-run."""
import os
import tempfile

_tmp = tempfile.mkdtemp()
# Set TEST_DATABASE_URL to run the same tests against PostgreSQL (all tables are wiped there!).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"  # nothing listens here -> model "down"
os.environ["LLM_TIMEOUT_SECONDS"] = "0.5"
os.environ["NOTIFY_DRY_RUN"] = "true"
os.environ["FCM_SERVICE_ACCOUNT_FILE"] = ""
os.environ["FCM_SERVICE_ACCOUNT_JSON"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register(client, name, role, fcm_token=None):
    r = client.post("/auth/register", json={"name": name, "role": role, "fcm_token": fcm_token})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]


@pytest.fixture
def pair(client):
    """A wearer (Asha) paired with a caregiver (Ravi) who has a phone push token."""
    w_h, w = register(client, "Asha", "wearer")
    c_h, c = register(client, "Ravi", "caregiver", fcm_token="fake-fcm-token-123456")
    code = client.post("/pairing/code", headers=w_h).json()["code"]
    assert client.post("/pairing/join", headers=c_h, json={"code": code}).status_code == 200
    return {"w_h": w_h, "w": w, "c_h": c_h, "c": c}
