"""Walk through the whole flow against a running server (good for a demo or viva).

    uvicorn app.main:app            # terminal 1
    python scripts/demo.py          # terminal 2   (optional: --base http://192.168.1.5:8000)
"""
import argparse
import json

import httpx

p = argparse.ArgumentParser()
p.add_argument("--base", default="http://127.0.0.1:8000")
base = p.parse_args().base
c = httpx.Client(base_url=base, timeout=60)


def show(title, r):
    print(f"\n=== {title}  [{r.status_code}]")
    print(json.dumps(r.json(), indent=2)[:1500] if r.content else "")
    return r.json() if r.content else None


print("Health:", c.get("/health").json())
w = show("Register wearer", c.post("/auth/register", json={"name": "Asha", "role": "wearer", "phone": "+919800000001"}))
cg = show("Register caregiver", c.post("/auth/register", json={"name": "Ravi", "role": "caregiver", "fcm_token": "demo-fcm-token"}))
W = {"Authorization": f"Bearer {w['token']}"}
C = {"Authorization": f"Bearer {cg['token']}"}
code = show("Wearer gets pairing code", c.post("/pairing/code", headers=W))["code"]
show("Caregiver joins with code", c.post("/pairing/join", headers=C, json={"code": code}))
show("Add emergency SMS contact", c.post("/contacts", headers=W, json={"name": "Neighbour", "phone": "+919800000002"}))
show("Post GPS position", c.post("/location", headers=W, json={"lat": 30.4164, "lng": 77.9668, "accuracy_m": 6}))

# Board sent 'FALL conf=0.830 t=12.34' -> phone ran the 30 s check-in -> these are the possible outcomes
show("Fall, wearer said 'I'm fine'", c.post("/events/fall", headers=W, json={
    "confidence": 0.83, "board_time_s": 12.34, "response_type": "voice", "transcript": "I'm fine, just sat down"}))
show("Fall, wearer said 'my knee hurts'", c.post("/events/fall", headers=W, json={
    "confidence": 0.83, "response_type": "voice", "transcript": "my knee hurts a bit"}))
ev = show("Fall, no reply", c.post("/events/fall", headers=W, json={"confidence": 0.91, "response_type": "none"}))
show("Caregiver acknowledges", c.post(f"/events/{ev['event_id']}/ack", headers=C))
show("Caregiver marks it a real fall", c.post(f"/events/{ev['event_id']}/feedback", headers=C, json={"label": "real_fall"}))
show("Weekly summary", c.get("/summary/weekly", headers=C))
