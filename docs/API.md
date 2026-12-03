# GuardianPulse API guide (for the Flutter app)

Base URL: `http://<laptop-ip>:8000` during development. Full interactive docs: `/docs`.

* All bodies are JSON. Times are ISO 8601 (International Organization for Standardization date format) in UTC, e.g. `2026-11-29T14:40:00Z`.
* Every call except `/auth/register` and `/health` needs the header
  `Authorization: Bearer <token>`. Keep the token in `flutter_secure_storage`.
* Errors: `{"detail": "..."}` with 400 (bad input), 401 (no/invalid token), 403 (wrong role or not paired), 404, 422 (validation; `detail` is a list).
* Caregiver endpoints that read a wearer's data take `?wearer_id=<id>`. It can be left out if the caregiver is paired with exactly one wearer.

---

## 1. Register and profile

### `POST /auth/register`
```json
{"name": "Asha", "role": "wearer", "device_name": "Redmi Note 12", "phone": "+919800000001", "fcm_token": null}
```
`role` is `wearer` or `caregiver`. A caregiver should send `fcm_token` (from `FirebaseMessaging.instance.getToken()`).

Response 201:
```json
{"token": "q8Zk...43 chars...", "user": {"id": 1, "name": "Asha", "role": "wearer", "phone": "+919800000001", "telegram_linked": false}}
```
The token is shown **only once**. Save it.

### `GET /me` and `PATCH /me`
```json
PATCH /me
{"fcm_token": "new-token-after-refresh", "telegram_chat_id": null, "name": null, "phone": null}
```
Send only fields you want to change. Call this from `FirebaseMessaging.instance.onTokenRefresh`.

### `POST /auth/logout` → 204. Revokes this phone's token.

### Telegram linking (caregiver, optional)
`GET /me/telegram-link` → `{"link": "https://t.me/YourBot?start=1a2b3c4d", "code": "1a2b3c4d", "telegram_configured": true}`.
Open the link with `url_launcher`, user presses Start, then call `POST /telegram/sync` → `{"linked": 1}`.

---

## 2. Pairing

| Who | Call | Result |
|---|---|---|
| Wearer | `POST /pairing/code` | `{"code": "K7MP2Q", "expires_at": "..."}` valid 10 min, single use |
| Caregiver | `POST /pairing/join` `{"code": "K7MP2Q"}` | `{"id": 1, "name": "Asha", "role": "wearer", "phone": "..."}` |
| Both | `GET /pairing` | list of the other side |
| Both | `DELETE /pairing/{other_user_id}` | 204 |

Codes avoid 0/O and 1/I. Lower case is accepted.

---

## 3. Location (wearer posts, caregiver reads)

### `POST /location` (wearer, every 5 to 10 s while the app runs)
```json
{"lat": 30.4164, "lng": 77.9668, "accuracy_m": 6.5, "speed_mps": 1.2, "recorded_at": "2026-11-29T14:40:00Z"}
```
`accuracy_m`, `speed_mps` (from `geolocator`'s `Position.speed`) and `recorded_at` are optional. If `speed_mps` is missing, the server works it out from earlier points.

Response 201 (same shape as below).

### `GET /location/latest?wearer_id=1` (caregiver live view, poll every 5 to 10 s)
```json
{"lat": 30.4164, "lng": 77.9668, "accuracy_m": 6.5, "speed_mps": 1.2, "speed_kmh": 4.3,
 "motion_state": "walking", "recorded_at": "2026-11-29T14:40:00Z", "age_seconds": 4.2,
 "maps_link": "https://www.google.com/maps?q=30.416400,77.966800"}
```
`motion_state`: `still`, `walking`, `vehicle`, or `unknown`. Show "updated 4 s ago" from `age_seconds`, and grey the marker if it is old (for example over 60 s). 404 if no location yet.

### `GET /location/track?wearer_id=1&minutes=60` → list of the same objects, oldest first (draw a polyline in `flutter_map`).

---

## 4. Fall event (the main call)

### Phone side, before the call
```dart
// BLE text from the board: "idle" or "FALL conf=0.830 t=12.34"
final m = RegExp(r'^FALL conf=([0-9.]+) t=([0-9.]+)').firstMatch(text.trim());
if (m != null) {
  final conf = double.parse(m.group(1)!);
  final boardT = double.parse(m.group(2)!);
  // show the 30 s check-in screen: "I'm okay", "Help", microphone
}
```

### `POST /events/fall` (wearer, once the 30 s check-in ends)
```json
{
  "confidence": 0.83,
  "detected_at": "2026-11-29T14:41:05Z",
  "board_time_s": 12.34,
  "response_type": "voice",
  "transcript": "my knee hurts a bit",
  "location": {"lat": 30.4164, "lng": 77.9668, "accuracy_m": 6.5, "recorded_at": "2026-11-29T14:41:00Z"}
}
```
| `response_type` | When | `transcript` |
|---|---|---|
| `voice` | wearer spoke | the speech-to-text result |
| `tap_ok` | tapped "I'm okay" | null |
| `tap_help` | tapped "Help" | null |
| `none` | 30 s passed, nothing | null |

`detected_at`, `board_time_s` and `location` are optional (without `location` the last posted point is used and its age reported).

Response 201:
```json
{
  "event_id": 7,
  "decision": "ESCALATE_URGENT",
  "decision_reason": "No reply to the check-in, so we assume the wearer cannot respond.",
  "classification": "no_reply",
  "help_requested": false,
  "classifier_source": "none",
  "caregiver_message": "URGENT: Asha may have fallen and did not answer the check-in. Please call or go to them now.\nTime: 29 Nov 08:11 PM | Fall confidence: 83%\nLast location (5 s ago): https://www.google.com/maps?q=30.416400,77.966800\nNearby hospitals: https://www.google.com/maps/search/hospitals/@30.416400,77.966800,14z\nEmergency: 112 | Ambulance: 108",
  "sms": {
    "send": true,
    "text": "GuardianPulse ALERT: Asha may have fallen and needs help. Location (5 s ago): https://www.google.com/maps?q=30.416400,77.966800 Please call them, or 112 / 108.",
    "recipients": [{"name": "Neighbour", "phone": "+919800000002"}]
  },
  "links": {"location": "https://www.google.com/maps?q=30.416400,77.966800",
            "hospitals": "https://www.google.com/maps/search/hospitals/@30.416400,77.966800,14z"},
  "location_age_seconds": 5.0,
  "emergency_numbers": {"national_emergency": "112", "ambulance": "108"},
  "deliveries": [{"channel": "fcm", "target": "fcm:dQw4w9WgXcQ...", "status": "sent", "caregiver_id": 2}]
}
```

What the wearer app does with it:
* `decision == "STAND_DOWN"`: show "Okay, glad you're fine".
* `NOTIFY`: show "Your caregiver has been told".
* `ESCALATE_URGENT`: show "Help is being called", the **112** and **108** call buttons (`url_launcher` `tel:`), and if `sms.send` is true, send `sms.text` to each `sms.recipients[].phone` from the phone's SIM (for example the `another_telephony` / `telephony` package on Android, needs `SEND_SMS` permission).
* **If the request fails** (no internet) and the check-in had no reply or "help": still send the SMS yourself with a local template. The SMS must not depend on the server.

`deliveries[].status`: `sent`, `failed`, `dry_run` (server has no credentials), or `no_channel` (caregiver has no push token and no Telegram).

### What the caregiver phone receives (FCM)
Notification title `URGENT: Possible fall - Asha` (or without `URGENT:`), body = `caregiver_message`, Android channel `fall_alerts_urgent` or `fall_alerts`, and `data`:
```json
{"type": "fall", "event_id": "7", "decision": "ESCALATE_URGENT", "wearer_id": "1", "lat": "30.4164", "lng": "77.9668"}
```
All data values are strings. On tap, open the event screen with `GET /events/{event_id}`.

---

## 5. Event history and feedback

* `GET /events?wearer_id=1&decision=ESCALATE_URGENT&limit=50` → newest first.
* `GET /events/{id}` → one event:
```json
{"id": 7, "wearer_id": 1, "detected_at": "...", "confidence": 0.83, "response_type": "none", "transcript": null,
 "classification": "no_reply", "help_requested": false, "classifier_source": "none",
 "decision": "ESCALATE_URGENT", "decision_reason": "...", "lat": 30.4164, "lng": 77.9668, "location_age_s": 5.0,
 "motion_state": "still", "caregiver_message": "...", "message_source": "template",
 "acknowledged_at": null, "feedback_label": null, "feedback_note": null, "deliveries": [...]}
```
* `POST /events/{id}/ack` (caregiver "I'm on it") → event with `acknowledged_at` set.
* `POST /events/{id}/feedback` `{"label": "false_alarm", "note": "dropped on bed"}` → `label` is `real_fall` or `false_alarm`.

---

## 6. Emergency contacts (extra SMS contacts, max 2)

* `GET /contacts?wearer_id=1` (both roles)
* `POST /contacts` (wearer) `{"name": "Neighbour", "phone": "+91 98000 00002", "relation": "neighbour"}` → 201 `{"id": 3, ...}`
* `PUT /contacts/{id}` (wearer, same body), `DELETE /contacts/{id}` → 204

Phone must look like `+91 98xxxxxxxx` (digits, spaces, dashes, optional +).

## 7. Settings (wearer, or a paired caregiver)

`GET /settings?wearer_id=1` →
```json
{"checkin_seconds": 30, "high_confidence": 0.9, "location_interval_seconds": 10, "sms_enabled": true, "language": "en"}
```
`PATCH /settings?wearer_id=1` with any subset, e.g. `{"high_confidence": 0.85}`. The wearer app should read `checkin_seconds` and `location_interval_seconds` at start-up.

## 8. Weekly summary

`GET /summary/weekly?wearer_id=1&days=7` →
```json
{"wearer_id": 1, "wearer_name": "Asha",
 "stats": {"days": 7, "fall_alerts": 3, "stand_down": 1, "notify": 1, "urgent": 1,
           "confirmed_real_falls": 1, "confirmed_false_alarms": 0, "events_without_feedback": 2,
           "false_alarm_share_of_labelled": 0.0, "no_reply_count": 1, "average_confidence": 0.86,
           "walking_distance_km": 1.4, "walking_minutes": 25, "location_points": 812},
 "summary": "In the last 7 days, Asha had 3 fall alert(s): ...",
 "summary_source": "template", "generated_at": "..."}
```
`summary_source` is `llm` when Ollama wrote it. Can take up to 30 s with a slow model, so show a spinner.

## 9. `GET /health` (no auth)
```json
{"status": "ok", "llm": {"enabled": true, "reachable": true, "model": "qwen2.5:3b", "model_pulled": true},
 "fcm": "configured", "telegram": "dry_run"}
```


---

## 10. Added in v1.1

### `POST /events/fall` — new field `trigger`
`"board"` (default, `confidence` required), `"help_button"` (confidence optional, stored as 1.0),
`"test"` (decision only: no push, no Telegram, `sms.send` is always false, hidden from history and summary).
The response also echoes `trigger`. `GET /events` adds `trigger` and `resolved_at` to each item;
pass `include_tests=true` to see test runs.

### `POST /events/{id}/resolve` (wearer) → the event, with `resolved_at`
"I'm fine now". Sends one non-urgent push to caregivers with data
`{"type": "resolved", "event_id": "12", ...}`. Calling it twice is harmless.

### `POST /device/status` (wearer, about every 60 s)
```json
{"band_connected": true, "band_last_seen": "2026-11-29T10:00:00Z", "phone_battery_pct": 64, "charging": false, "app_version": "1.0.0"}
```
→ the saved status (same shape as GET). `GET /device/status?wearer_id=1` (caregiver, or the wearer) returns the same fields plus
`updated_at` and `age_seconds`; **404** if the phone has never reported.

### `PATCH /me` — new fields
`consent_location: true` stores `consent_location_at` (shown in `GET /me`); `false` clears it.
`sharing_paused: true|false`. While paused, `POST /location` and `GET /location/latest` return
**409** `{"detail": "Location sharing is paused by the wearer"}`; `GET /location/track` returns `[]`.

### Contacts by a caregiver
`POST /contacts?wearer_id=1`, `PUT /contacts/{id}`, `DELETE /contacts/{id}` now work for a paired
caregiver too. Anyone not paired gets 404. The limit of 2 contacts still applies.
