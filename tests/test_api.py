"""End-to-end API tests through FastAPI's TestClient (no server, no external services)."""
from datetime import datetime, timedelta, timezone

from app.services import notify
from tests.conftest import register


def test_health_reports_dry_run(client):
    h = client.get("/health").json()
    assert h["fcm"] == "dry_run" and h["telegram"] == "dry_run" and h["llm"]["reachable"] is False


def test_auth_required_and_roles(client, pair):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/me", headers=pair["w_h"]).json()["role"] == "wearer"
    # caregiver cannot post a fall or a location
    assert client.post("/location", headers=pair["c_h"], json={"lat": 1, "lng": 1}).status_code == 403
    # wearer cannot join a pairing
    assert client.post("/pairing/join", headers=pair["w_h"], json={"code": "ABCDEF"}).status_code == 403


def test_pairing(client, pair):
    assert [u["name"] for u in client.get("/pairing", headers=pair["c_h"]).json()] == ["Asha"]
    assert [u["name"] for u in client.get("/pairing", headers=pair["w_h"]).json()] == ["Ravi"]
    assert client.post("/pairing/join", headers=pair["c_h"], json={"code": "ZZZZZZ"}).status_code == 400
    # a stranger caregiver cannot see Asha's data
    s_h, _ = register(client, "Stranger", "caregiver")
    assert client.get(f"/events?wearer_id={pair['w']['id']}", headers=s_h).status_code == 403


def test_code_single_use(client, pair):
    w_h = pair["w_h"]
    code = client.post("/pairing/code", headers=w_h).json()["code"]
    c2, _ = register(client, "Meera", "caregiver")
    c3, _ = register(client, "Arjun", "caregiver")
    assert client.post("/pairing/join", headers=c2, json={"code": code.lower()}).status_code == 200
    assert client.post("/pairing/join", headers=c3, json={"code": code}).status_code == 400


def test_location_speed_and_state(client, pair):
    w_h, c_h = pair["w_h"], pair["c_h"]
    t0 = datetime.now(timezone.utc) - timedelta(seconds=60)
    lat, lng = 30.4164, 77.9668
    # still: tiny jitter
    client.post("/location", headers=w_h, json={"lat": lat, "lng": lng, "accuracy_m": 8, "recorded_at": t0.isoformat()})
    r = client.post("/location", headers=w_h, json={"lat": lat + 0.00003, "lng": lng, "accuracy_m": 8,
                                                    "recorded_at": (t0 + timedelta(seconds=10)).isoformat()})
    assert r.json()["motion_state"] == "still"
    # walking: ~40 m in 20 s from the first point (~1.6 m/s after the jitter allowance)
    r = client.post("/location", headers=w_h, json={"lat": lat + 0.00045, "lng": lng, "accuracy_m": 5,
                                                    "recorded_at": (t0 + timedelta(seconds=20)).isoformat()})
    assert r.json()["motion_state"] == "walking", r.json()
    # vehicle: phone reports speed directly
    r = client.post("/location", headers=w_h, json={"lat": lat + 0.003, "lng": lng, "speed_mps": 12,
                                                    "recorded_at": (t0 + timedelta(seconds=30)).isoformat()})
    assert r.json()["motion_state"] == "vehicle" and r.json()["speed_kmh"] == 43.2
    latest = client.get("/location/latest", headers=c_h).json()
    assert latest["speed_mps"] == 12 and latest["maps_link"].startswith("https://www.google.com/maps?q=")
    assert len(client.get("/location/track?minutes=5", headers=c_h).json()) == 4


def test_fall_no_reply_escalates_with_sms(client, pair):
    w_h = pair["w_h"]
    client.post("/contacts", headers=w_h, json={"name": "Neighbour", "phone": "+91 98765 43210"})
    client.post("/location", headers=w_h, json={"lat": 30.4164, "lng": 77.9668, "accuracy_m": 6})
    r = client.post("/events/fall", headers=w_h, json={"confidence": 0.83, "response_type": "none"})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["decision"] == "ESCALATE_URGENT" and j["classification"] == "no_reply"
    assert j["sms"]["send"] and j["sms"]["recipients"][0]["phone"] == "+91 98765 43210"
    assert "maps?q=30.416400,77.966800" in j["sms"]["text"]
    assert j["links"]["hospitals"].endswith(",14z")
    assert j["emergency_numbers"] == {"national_emergency": "112", "ambulance": "108"}
    assert "did not answer" in j["caregiver_message"]
    assert j["location_age_seconds"] is not None and j["location_age_seconds"] < 60
    # urgent: push AND Telegram would be tried; here caregiver only has push -> one dry-run push
    assert [d["status"] for d in j["deliveries"]] == ["dry_run"]


def test_fall_help_voice(client, pair):
    j = client.post("/events/fall", headers=pair["w_h"], json={
        "confidence": 0.7, "response_type": "voice", "transcript": "help I can't get up"}).json()
    assert j["decision"] == "ESCALATE_URGENT" and j["help_requested"] and j["classifier_source"] == "rules"
    assert j["sms"]["send"] is False  # no contacts saved
    assert j["sms"]["text"]          # text still returned


def test_fall_reassuring_low_conf_stands_down(client, pair):
    j = client.post("/events/fall", headers=pair["w_h"], json={
        "confidence": 0.72, "response_type": "voice", "transcript": "I'm fine, I just sat down"}).json()
    assert j["decision"] == "STAND_DOWN" and j["deliveries"] == [] and j["caregiver_message"] is None


def test_fall_reassuring_high_conf_notifies(client, pair):
    j = client.post("/events/fall", headers=pair["w_h"], json={"confidence": 0.97, "response_type": "tap_ok"}).json()
    assert j["decision"] == "NOTIFY" and "says they are okay" in j["caregiver_message"]
    assert j["sms"]["text"] is None


def test_telegram_used_as_backup_when_no_push(client, pair, monkeypatch):
    # caregiver removes push token, links Telegram
    client.patch("/me", headers=pair["c_h"], json={"fcm_token": "", "telegram_chat_id": "555"})
    j = client.post("/events/fall", headers=pair["w_h"], json={
        "confidence": 0.8, "response_type": "voice", "transcript": "my knee hurts"}).json()
    assert j["decision"] == "NOTIFY"
    assert [(d["channel"], d["status"]) for d in j["deliveries"]] == [("telegram", "dry_run")]


def test_urgent_uses_both_channels(client, pair):
    client.patch("/me", headers=pair["c_h"], json={"telegram_chat_id": "555"})
    j = client.post("/events/fall", headers=pair["w_h"], json={"confidence": 0.9, "response_type": "tap_help"}).json()
    assert sorted(d["channel"] for d in j["deliveries"]) == ["fcm", "telegram"]


def test_real_send_paths_are_called_when_configured(client, pair, monkeypatch):
    """Pretend credentials exist and check the FCM request shape without network."""
    import httpx
    sent = {}

    class R:
        status_code = 200
        text = "{}"
        def json(self): return {"ok": True}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent[url] = json
        return R()

    monkeypatch.setattr(notify, "fcm_configured", lambda: True)
    monkeypatch.setattr(notify, "_fcm_access_token", lambda: "test-access-token")
    monkeypatch.setattr(httpx, "post", fake_post)
    j = client.post("/events/fall", headers=pair["w_h"], json={"confidence": 0.9, "response_type": "none"}).json()
    assert j["deliveries"][0]["status"] == "sent"
    msg = next(v for k, v in sent.items() if "fcm.googleapis.com" in k)["message"]
    assert msg["token"] == "fake-fcm-token-123456" and msg["android"]["priority"] == "high"
    assert all(isinstance(v, str) for v in msg["data"].values())


def test_history_ack_feedback(client, pair):
    w_h, c_h = pair["w_h"], pair["c_h"]
    eid = client.post("/events/fall", headers=w_h, json={"confidence": 0.9, "response_type": "none"}).json()["event_id"]
    client.post("/events/fall", headers=w_h, json={"confidence": 0.6, "response_type": "tap_ok"})
    evs = client.get("/events", headers=c_h).json()
    assert len(evs) == 2
    assert client.post(f"/events/{eid}/ack", headers=c_h).json()["acknowledged_at"]
    e = client.post(f"/events/{eid}/feedback", headers=c_h, json={"label": "false_alarm", "note": "dropped on bed"}).json()
    assert e["feedback_label"] == "false_alarm"
    assert len(client.get("/events?decision=ESCALATE_URGENT", headers=c_h).json()) == 1


def test_weekly_summary_template(client, pair):
    w_h, c_h = pair["w_h"], pair["c_h"]
    eid = client.post("/events/fall", headers=w_h, json={"confidence": 0.9, "response_type": "none"}).json()["event_id"]
    client.post(f"/events/{eid}/feedback", headers=c_h, json={"label": "real_fall"})
    s = client.get("/summary/weekly", headers=c_h).json()
    assert s["summary_source"] == "template"
    assert s["stats"]["fall_alerts"] == 1 and s["stats"]["confirmed_real_falls"] == 1
    assert "Asha" in s["summary"]


def test_contacts_and_settings(client, pair):
    w_h, c_h = pair["w_h"], pair["c_h"]
    a = client.post("/contacts", headers=w_h, json={"name": "A", "phone": "+919876543210"})
    client.post("/contacts", headers=w_h, json={"name": "B", "phone": "+919876543211"})
    assert client.post("/contacts", headers=w_h, json={"name": "C", "phone": "+919876543212"}).status_code == 400
    assert client.post("/contacts", headers=w_h, json={"name": "D", "phone": "call me"}).status_code == 422
    assert len(client.get("/contacts", headers=c_h).json()) == 2
    assert client.delete(f"/contacts/{a.json()['id']}", headers=w_h).status_code == 204
    assert client.get("/settings", headers=w_h).json()["checkin_seconds"] == 30
    assert client.patch("/settings", headers=c_h, json={"high_confidence": 0.8}).json()["high_confidence"] == 0.8
    # setting is used by the decision
    j = client.post("/events/fall", headers=w_h, json={"confidence": 0.85, "response_type": "tap_ok"}).json()
    assert j["decision"] == "NOTIFY"


def test_logout_revokes_token(client, pair):
    assert client.post("/auth/logout", headers=pair["w_h"]).status_code == 204
    assert client.get("/me", headers=pair["w_h"]).status_code == 401
