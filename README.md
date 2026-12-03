# GuardianPulse Backend

Backend for **GuardianPulse**, the wrist fall detector (B.Tech CSE final phase, UPES).
Built with **FastAPI** (a Python web framework) and **SQLite** (a single-file database).

```
Arduino Nano 33 BLE Sense ──BLE (Bluetooth Low Energy)──► Wearer's phone (Flutter) ──HTTPS──► this backend ──► Caregiver's phone
 "FALL conf=0.830 t=12.34"                                 30 s check-in, GPS, SMS              decide + alert       FCM push / Telegram
```

The backend never talks to the board. The phone reads the BLE text, runs the 30-second
"Are you okay?" check-in, then posts one fall event here. The backend decides what to do,
alerts the caregivers, and tells the phone whether to send SMS from its own SIM.

---

## Quick start (no Docker, about 5 minutes)

Needs Python 3.10 or newer.

```bash
cd guardianpulse-backend
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env        # Mac/Linux: cp .env.example .env   (optional; defaults work)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

* Open **http://localhost:8000/docs** for interactive API (Application Programming Interface) docs where you can try every endpoint.
* Open **http://localhost:8000/health** to see which optional parts are live.
* In a second terminal, `python scripts/demo.py` runs the full story: register, pair, GPS, three falls, feedback, weekly summary.
* Run the tests: `pytest` (53 tests, about 5 seconds). Against PostgreSQL: set `TEST_DATABASE_URL` (wipes that database).
* **Put it online for free (Render + Neon PostgreSQL): see [DEPLOY.md](DEPLOY.md).**

**Testing from a real phone:** start with `--host 0.0.0.0`, find the laptop's Wi-Fi IP (`ipconfig` on Windows), and use `http://<that-ip>:8000` in the Flutter app. Both devices must be on the same Wi-Fi. Allow Python through the Windows firewall if asked.

With nothing configured, the backend still runs fully: the model part falls back to rules and templates, and alerts are printed in the terminal as `[DRY-RUN FCM]` / `[DRY-RUN TELEGRAM]` instead of being sent.

---

## Optional: turn on the three external parts

### 1. Local language model (Ollama, free)
1. Install Ollama from https://ollama.com/download.
2. `ollama pull qwen2.5:3b` (about 2 GB download).
3. Keep Ollama running (it listens on `http://localhost:11434`). `/health` should show `"reachable": true, "model_pulled": true`.

**Why Qwen2.5 3B:** it is free, runs on a normal laptop CPU (8 GB RAM is enough), follows JSON
instructions well for its size, and understands some Hindi. `llama3.2:3b` also works: set
`OLLAMA_MODEL=llama3.2:3b`. A 1B model is faster but noticeably worse at following the format.
On a CPU-only laptop a reply can take 2 to 8 seconds; the timeout (`LLM_TIMEOUT_SECONDS=8`) makes
sure a slow model never blocks an alert.

### 2. FCM push (Firebase Cloud Messaging, free)
1. Create a Firebase project at https://console.firebase.google.com and add your Android app (the Flutter app also needs `firebase_messaging`).
2. Project settings > Service accounts > **Generate new private key**. Save the JSON file next to the code (it is git-ignored if named `firebase-service-account*.json`).
3. In `.env`: `FCM_SERVICE_ACCOUNT_FILE=firebase-service-account.json` and `FCM_PROJECT_ID=<your project id>`.
4. The caregiver app sends its FCM token at registration or with `PATCH /me {"fcm_token": "..."}`.
5. Create Android notification channels `fall_alerts` and `fall_alerts_urgent` in the app (urgent one with max importance and sound).

### 3. Telegram bot (free, backup channel)
1. In Telegram, message **@BotFather**, send `/newbot`, copy the token.
2. In `.env`: `TELEGRAM_BOT_TOKEN=<token>` and `TELEGRAM_BOT_USERNAME=<bot name without @>`.
3. Caregiver app calls `GET /me/telegram-link`, opens the link, presses **Start** in Telegram, then the app calls `POST /telegram/sync`. (Or type a chat id with `PATCH /me {"telegram_chat_id": "..."}`.)

---

## How a fall is handled

1. **Phone** gets `FALL conf=0.830 t=12.34` over BLE, asks "Are you okay?" for 30 s, then posts `POST /events/fall` with the confidence, the reply (`voice` + transcript, `tap_ok`, `tap_help`, or `none`) and its location.
2. **Classify the reply** as *reassuring*, *concerning* or *ambiguous*, plus a `help_requested` flag:
   * Taps and "no reply" need no model.
   * Clear help words ("help", "can't get up", "bachao", "ambulance") are caught by rules and **skip the model** (faster, cannot be downgraded).
   * Otherwise the local model classifies it, with its output forced to a JSON schema and then validated. If Ollama is off, slow, or returns bad JSON, the **rule-based classifier** is used instead.
   * Safety net: if the rules found pain or distress words, the model's answer can only be raised, never lowered.
3. **Decide**:

| Reply | Fall confidence | Decision |
|---|---|---|
| No reply in 30 s | any | **ESCALATE_URGENT** |
| Help asked / cannot get up | any | **ESCALATE_URGENT** |
| Concerning (pain, dizzy) | any | NOTIFY |
| Ambiguous | any | NOTIFY |
| Reassuring ("I'm okay") | ≥ 0.90 (setting) | NOTIFY (for information) |
| Reassuring | < 0.90 | STAND_DOWN (logged, nobody alerted) |

   *Why confidence only matters for "reassuring":* if the sensor is very sure it was a hard fall, family should still know even when the person says "I'm fine" (people often play it down). Below that, "I'm okay" ends the alert so caregivers are not flooded with false alarms.
4. **Write the caregiver message.** NOTIFY: the model writes one or two friendly sentences, template if it fails. URGENT: always the template, so there is no model delay and nothing invented. In both cases **the code, not the model, adds** the time, confidence, Google Maps link with location age, nearby-hospitals link, and 112 / 108. So the model can never drop or garble a link.
5. **Deliver.** FCM push to every caregiver phone. Telegram is added when the alert is urgent (two channels for safety) or when no push could be sent.
6. **SMS plan.** For URGENT, the response contains `sms.send`, `sms.text` and `sms.recipients` (the 1 or 2 extra contacts). The **phone sends the SMS from its own SIM** (Android), so no paid SMS service is needed.

---

## What changed in v1.1 (for the Flutter app)

Six gaps found while planning the app, now added. **Delete your old `guardianpulse.db`** before
starting v1.1, because new columns were added (the file is recreated on start).

| # | Change | Why |
|---|---|---|
| 1 | `POST /events/fall` takes `trigger`: `board` (default), `help_button`, `test`. Confidence is optional for the Help button (stored as 1.0). | The Help button and "Test the alarm" need their own path. |
| 2 | `trigger: "test"` runs the decision but sends **no** push, Telegram or SMS and stores no caregiver message. Tests are hidden from `GET /events` (add `include_tests=true`) and from the weekly summary. | Testing the alarm must never alarm the family. |
| 3 | New `POST /events/{id}/resolve` (wearer): "I'm fine now". Sets `resolved_at` and sends one calm push to caregivers. | Lets the family stand down after an urgent alert. |
| 4 | New `POST /device/status` (wearer, every 60 s) and `GET /device/status?wearer_id=` (caregiver): band connected, band last seen, phone battery, charging, app version. | Caregiver home shows "Band not connected" or low battery. |
| 5 | `PATCH /me` takes `consent_location` (records the time) and `sharing_paused`. While paused, `POST /location` and `GET /location/latest` return **409**. Fall events still carry the place of the fall. | Location consent and a visible pause switch. |
| 6 | A paired caregiver can add, edit and remove the wearer's SMS contacts (`?wearer_id=` on POST). Strangers get 404. | Many elderly users find typing numbers hard. |

Tests: 7 new tests in `tests/test_v11_additions.py`; **50 of 50 pass**.

## What was tested, and what was not

| Part | Status |
|---|---|
| All endpoints, auth, pairing, roles, decision logic, rules (English + Hindi/Hinglish), location speed/state, history, feedback, summary, contacts, settings | ✅ 50 automated tests pass (`pytest`), including the 7 for v1.1 |
| Model fallback (Ollama down, invalid JSON, schema-breaking JSON) | ✅ tested |
| Request to Ollama `/api/chat` with a JSON schema in `format` | ✅ tested against a **stand-in server** that mimics Ollama's API. ⚠️ **Not tested with a real Qwen/Llama model** (could not download Ollama in the build environment). Run `ollama pull qwen2.5:3b` and try `scripts/demo.py`. |
| FCM request shape (token, high priority, string-only data) | ✅ tested with the network mocked. ⚠️ **Real delivery not tested** (needs your Firebase project). |
| Telegram sending and `/start` linking | ⚠️ Logic written, dry-run tested. **Real sending not tested** (needs your bot token). |
| Real phone + board end to end | ⚠️ Not tested. The Flutter app now exists (`guardianpulse_app`) but was not run on a phone in the build environment. |
| Load / security review | ❌ Not done. Fine for a demo; see "Before real-world use". |

## Assumptions (please check)

* **A1.** The phone posts **one** fall event, after the check-in ends. (If you want caregivers alerted *during* the 30 s, add a second "pending" call; not built.)
* **A2.** "Help said" also includes clear distress like "can't get up / can't breathe", treated as urgent.
* **A3.** Speech-to-text runs on the phone (for example the `speech_to_text` Flutter package). An empty transcript is treated as **no reply** (urgent), the cautious choice.
* **A4.** Motion state thresholds: still < 0.5 m/s, walking 0.5 to 3 m/s, vehicle > 3 m/s (about 10.8 km/h). Speed is compared against a point about 30 s back, and movement smaller than the GPS accuracy is ignored, so GPS jitter does not show as walking. Phone-reported GPS speed is used when sent.
* **A5.** At most **2** extra SMS contacts (from your earlier decision).
* **A6.** No password: the token given at registration **is** the login for that phone. If the app is uninstalled the user registers again. Fine for the project; see below.
* **A7.** Times in messages use India time (`DISPLAY_TIMEZONE=Asia/Kolkata`); the API itself uses UTC (ISO 8601).

## Design choices and why

* **FastAPI** over Flask/Django: automatic `/docs` page your Flutter teammates can test from, request validation built in, and it is quick to write. Django is heavier than this project needs.
* **SQLite** for now: zero setup, one file. The code uses SQLAlchemy (a database toolkit), so moving to **PostgreSQL** in production is a one-line `DATABASE_URL` change (plus `pip install psycopg[binary]`).
* **Device-bound random token** instead of username/password or JWT (JSON Web Token): elderly wearers should not have to remember passwords, and a random token stored as a SHA-256 hash is simple and revocable (`/auth/logout`).
* **Local model + rules** instead of a paid cloud model: free, private (speech never leaves the laptop), and the rules make sure an alert never depends on the model.
* **Caregiver polls `/location/latest`** every 5 to 10 s rather than WebSockets: simpler to build and debug in Flutter, and good enough for a few users.
* **Alerts sent inside the request** (with 5 s timeouts) so the phone learns immediately whether caregivers were reached (`deliveries`). The phone should still send SMS for urgent events regardless.

## Before real-world use (not needed for the demo)

HTTPS (for example behind Caddy or nginx, or a free Cloudflare tunnel), PostgreSQL with Alembic migrations, rate limiting on `/auth/register` and `/pairing/join`, a way to move an account to a new phone, deleting old location points (privacy), and running Ollama on a server that is always on.

## Project layout

```
app/
  main.py            app, /health
  config.py          settings from .env
  models.py          database tables
  schemas.py         request/response shapes
  auth.py            token login, role and pairing checks
  routers/           users, pairing, location, events, contacts_settings, summary
  services/
    rules.py         keyword classifier (English + Hindi/Hinglish)
    llm.py           Ollama client (JSON schema, validated, never raises)
    classifier.py    model first, rules fallback + safety net
    decision.py      STAND_DOWN / NOTIFY / ESCALATE_URGENT
    messages.py      caregiver message + SMS text, links added by code
    notify.py        FCM + Telegram, dry-run
    geo.py           distance, speed, motion state, map links
    summary.py       weekly stats + paragraph
tests/               43 tests, no external services needed
scripts/demo.py      end-to-end walkthrough
docs/API.md          endpoint guide for the Flutter app
docs/openapi.json    machine-readable API description
```
