"""Tests for the v1.1 additions requested by the app plan (device status, trigger, resolve,
caregiver contacts, location consent / pause, alarm tests)."""
from tests.conftest import register


def fall(client, h, **kw):
    body = {"confidence": 0.83, "response_type": "none", "location": {"lat": 30.41, "lng": 77.96}}
    body.update(kw)
    return client.post("/events/fall", headers=h, json=body)


def test_device_status_roundtrip(client, pair):
    assert client.get("/device/status", headers=pair["c_h"]).status_code == 404
    r = client.post("/device/status", headers=pair["w_h"],
                    json={"band_connected": True, "phone_battery_pct": 64, "charging": False, "app_version": "1.0.0"})
    assert r.status_code == 200, r.text
    g = client.get("/device/status", headers=pair["c_h"]).json()
    assert g["band_connected"] is True and g["phone_battery_pct"] == 64 and g["age_seconds"] < 5
    # caregiver cannot post, battery must be 0..100
    assert client.post("/device/status", headers=pair["c_h"], json={"band_connected": True}).status_code == 403
    assert client.post("/device/status", headers=pair["w_h"],
                       json={"band_connected": True, "phone_battery_pct": 150}).status_code == 422


def test_board_trigger_needs_confidence(client, pair):
    r = client.post("/events/fall", headers=pair["w_h"], json={"response_type": "none"})
    assert r.status_code == 422


def test_help_button_is_urgent_without_confidence(client, pair):
    r = client.post("/events/fall", headers=pair["w_h"], json={"trigger": "help_button", "response_type": "tap_help"})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["decision"] == "ESCALATE_URGENT" and j["trigger"] == "help_button"
    ev = client.get(f"/events/{j['event_id']}", headers=pair["c_h"]).json()
    assert ev["trigger"] == "help_button" and ev["confidence"] == 1.0


def test_alarm_test_tells_nobody_and_is_hidden(client, pair):
    client.post("/contacts", headers=pair["w_h"], json={"name": "Neighbour", "phone": "+91 98000 00002"})
    r = fall(client, pair["w_h"], trigger="test")
    j = r.json()
    assert r.status_code == 201 and j["decision"] == "ESCALATE_URGENT"
    assert j["deliveries"] == [] and j["sms"]["send"] is False and j["caregiver_message"] is None
    assert client.get("/events", headers=pair["c_h"]).json() == []
    assert len(client.get("/events?include_tests=true", headers=pair["c_h"]).json()) == 1
    assert client.get("/summary/weekly", headers=pair["c_h"]).json()["stats"]["fall_alerts"] == 0


def test_wearer_resolve_notifies_caregiver_once(client, pair):
    eid = fall(client, pair["w_h"]).json()["event_id"]
    r = client.post(f"/events/{eid}/resolve", headers=pair["w_h"])
    assert r.status_code == 200 and r.json()["resolved_at"] is not None
    kinds = [d.get("kind") for d in r.json()["deliveries"]]
    assert kinds.count("resolved") == 1
    again = client.post(f"/events/{eid}/resolve", headers=pair["w_h"]).json()
    assert [d.get("kind") for d in again["deliveries"]].count("resolved") == 1
    assert client.post(f"/events/{eid}/resolve", headers=pair["c_h"]).status_code == 403


def test_caregiver_can_manage_contacts(client, pair):
    r = client.post("/contacts", headers=pair["c_h"], json={"name": "Priya", "phone": "+91 98000 00003"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert [c["name"] for c in client.get("/contacts", headers=pair["w_h"]).json()] == ["Priya"]
    assert client.put(f"/contacts/{cid}", headers=pair["c_h"],
                      json={"name": "Priya S", "phone": "+91 98000 00003"}).json()["name"] == "Priya S"
    s_h, _ = register(client, "Stranger", "caregiver")
    assert client.delete(f"/contacts/{cid}", headers=s_h).status_code == 404
    assert client.delete(f"/contacts/{cid}", headers=pair["c_h"]).status_code == 204


def test_consent_and_pause(client, pair):
    w_h, c_h = pair["w_h"], pair["c_h"]
    me = client.patch("/me", headers=w_h, json={"consent_location": True}).json()
    assert me["consent_location_at"] is not None and me["sharing_paused"] is False
    assert client.post("/location", headers=w_h, json={"lat": 30.41, "lng": 77.96}).status_code == 201
    client.patch("/me", headers=w_h, json={"sharing_paused": True})
    assert client.post("/location", headers=w_h, json={"lat": 30.41, "lng": 77.96}).status_code == 409
    assert client.get("/location/latest", headers=c_h).status_code == 409
    assert client.get("/location/track", headers=c_h).json() == []
    client.patch("/me", headers=w_h, json={"sharing_paused": False})
    assert client.get("/location/latest", headers=c_h).status_code == 200
