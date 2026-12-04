"""Alert delivery: FCM (Firebase Cloud Messaging) push first, Telegram bot as backup.

Dry-run: if NOTIFY_DRY_RUN=true, or the credentials for a channel are missing, nothing is sent;
the message is printed to the console and recorded as status "dry_run". This keeps the whole
backend runnable on a laptop without any accounts.

Policy (per caregiver):
  * push to every phone of the caregiver that has registered an FCM token;
  * Telegram as well if the alert is urgent (two channels for safety), or if no push got through.
"""

import json
import logging
import threading
import time

import httpx

from app.config import get_settings

log = logging.getLogger("guardianpulse.notify")

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_fcm_lock = threading.Lock()
_fcm_creds = None


def _dry(channel: str, target: str, title: str, body: str, reason: str) -> dict:
    print(f"\n[DRY-RUN {channel.upper()}] to={target} ({reason})\n  {title}\n  " + body.replace("\n", "\n  "))
    return {"channel": channel, "target": target, "status": "dry_run", "detail": reason}


def _service_account_info() -> dict | None:
    """The Firebase service account as a dict, from FCM_SERVICE_ACCOUNT_JSON or the file. None if unusable."""
    s = get_settings()
    try:
        if s.fcm_service_account_file:
            with open(s.fcm_service_account_file, encoding="utf-8") as f:
                return json.load(f)
        if s.fcm_service_account_json.strip():
            return json.loads(s.fcm_service_account_json)
    except (OSError, ValueError) as e:
        log.warning("Firebase service account could not be read: %s", type(e).__name__)
    return None


def fcm_project_id() -> str:
    s = get_settings()
    if s.fcm_project_id:
        return s.fcm_project_id
    info = _service_account_info()
    return (info or {}).get("project_id", "")


def fcm_configured() -> bool:
    s = get_settings()
    if s.notify_dry_run or not (s.fcm_service_account_file or s.fcm_service_account_json.strip()):
        return False
    return bool(_service_account_info() and fcm_project_id())


def telegram_configured() -> bool:
    s = get_settings()
    return bool(s.telegram_bot_token) and not s.notify_dry_run


def _fcm_access_token() -> str:
    """OAuth2 access token from the Firebase service account file (google-auth library)."""
    global _fcm_creds
    from google.auth.transport.requests import Request  # imported lazily: only needed for real sends
    from google.oauth2 import service_account

    with _fcm_lock:
        if _fcm_creds is None:
            _fcm_creds = service_account.Credentials.from_service_account_info(
                _service_account_info(), scopes=[FCM_SCOPE]
            )
        if not _fcm_creds.valid:
            _fcm_creds.refresh(Request())
        return _fcm_creds.token


def build_fcm_message(fcm_token: str, title: str, body: str, data: dict, urgent: bool) -> dict:
    str_data = {k: str(v) for k, v in data.items()}  # FCM data values must be strings
    if urgent:
        # Dec 4: URGENT = "data only" message (no "notification" part). Then Android does not
        # show its own quiet notification; the app's background handler wakes up instead and
        # rings the loud looping alarm with the full-screen alert. Title and body travel in the
        # data. "priority: high" wakes the phone from sleep (Doze) at once; ttl 1 h = do not ring
        # for a fall that is more than an hour old (Telegram still has it).
        # NEEDS an app whose FCM background handler shows the alarm; otherwise nothing appears.
        return {"message": {"token": fcm_token, "data": {**str_data, "title": title, "body": body},
                            "android": {"priority": "high", "ttl": "3600s"}}}
    return {
        "message": {
            "token": fcm_token,
            "notification": {"title": title, "body": body},
            "data": str_data,
            "android": {"priority": "high", "notification": {"channel_id": "fall_alerts"}},
        }
    }


def send_fcm(fcm_token: str, title: str, body: str, data: dict, urgent: bool) -> dict:
    target = f"fcm:{fcm_token[:12]}..."
    if not fcm_configured():
        return _dry("fcm", target, title, body, "dry-run mode or FCM not configured")
    message = build_fcm_message(fcm_token, title, body, data, urgent)
    try:
        r = httpx.post(
            f"https://fcm.googleapis.com/v1/projects/{fcm_project_id()}/messages:send",
            json=message,
            headers={"Authorization": f"Bearer {_fcm_access_token()}"},
            timeout=5,
        )
        if r.status_code == 200:
            log.info("FCM sent to %s (urgent=%s)", target, urgent)
            return {"channel": "fcm", "target": target, "status": "sent"}
        log.warning("FCM refused %s: HTTP %s %s", target, r.status_code, r.text[:200])
        return {"channel": "fcm", "target": target, "status": "failed", "detail": f"HTTP {r.status_code}: {r.text[:200]}"}
    except Exception as e:  # network error, bad service-account file, ...
        log.warning("FCM send failed: %s", e)
        return {"channel": "fcm", "target": target, "status": "failed", "detail": type(e).__name__}


def send_telegram(chat_id: str, text: str, retries: int = 2) -> dict:
    target = f"telegram:{chat_id}"
    if not telegram_configured():
        return _dry("telegram", target, "", text, "dry-run mode or Telegram not configured")
    url = f"https://api.telegram.org/bot{get_settings().telegram_bot_token}/sendMessage"
    last = ""
    for attempt in range(retries + 1):
        try:
            r = httpx.post(url, json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True}, timeout=5)
            if r.status_code == 200 and r.json().get("ok"):
                return {"channel": "telegram", "target": target, "status": "sent"}
            last = f"HTTP {r.status_code}"
            if 400 <= r.status_code < 500 and r.status_code != 429:
                break  # bad chat id etc.; retrying will not help
        except httpx.HTTPError as e:
            last = type(e).__name__
        time.sleep(0.5 * (attempt + 1))
    return {"channel": "telegram", "target": target, "status": "failed", "detail": last}


def deliver_to_caregivers(caregivers: list[dict], title: str, body: str, data: dict, urgent: bool) -> list[dict]:
    """caregivers: [{"user_id", "name", "fcm_tokens": [...], "telegram_chat_id"}]"""
    results: list[dict] = []
    for cg in caregivers:
        cg_results = [send_fcm(t, title, body, data, urgent) for t in cg["fcm_tokens"]]
        pushed = any(r["status"] in ("sent", "dry_run") for r in cg_results)
        if cg.get("telegram_chat_id") and (urgent or not pushed):
            cg_results.append(send_telegram(cg["telegram_chat_id"], f"{title}\n{body}"))
        if not cg_results:
            cg_results.append({"channel": "none", "target": f"user:{cg['user_id']}", "status": "no_channel",
                               "detail": "caregiver has no FCM token and no Telegram chat linked"})
        for r in cg_results:
            r["caregiver_id"] = cg["user_id"]
        results += cg_results
    return results


def telegram_get_updates() -> list[dict]:
    """Fetch recent messages sent to the bot (used to link a caregiver's Telegram chat)."""
    if not telegram_configured():
        return []
    r = httpx.get(f"https://api.telegram.org/bot{get_settings().telegram_bot_token}/getUpdates", timeout=10)
    r.raise_for_status()
    return r.json().get("result", [])

# """Alert delivery: FCM (Firebase Cloud Messaging) push first, Telegram bot as backup.

# Dry-run: if NOTIFY_DRY_RUN=true, or the credentials for a channel are missing, nothing is sent;
# the message is printed to the console and recorded as status "dry_run". This keeps the whole
# backend runnable on a laptop without any accounts.

# Policy (per caregiver):
#   * push to every phone of the caregiver that has registered an FCM token;
#   * Telegram as well if the alert is urgent (two channels for safety), or if no push got through.
# """
# import json
# import logging
# import threading
# import time

# import httpx

# from app.config import get_settings

# log = logging.getLogger("guardianpulse.notify")

# FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
# _fcm_lock = threading.Lock()
# _fcm_creds = None


# def _dry(channel: str, target: str, title: str, body: str, reason: str) -> dict:
#     print(f"\n[DRY-RUN {channel.upper()}] to={target} ({reason})\n  {title}\n  " + body.replace("\n", "\n  "))
#     return {"channel": channel, "target": target, "status": "dry_run", "detail": reason}


# def _service_account_info() -> dict | None:
#     """The Firebase service account as a dict, from FCM_SERVICE_ACCOUNT_JSON or the file. None if unusable."""
#     s = get_settings()
#     try:
#         if s.fcm_service_account_file:
#             with open(s.fcm_service_account_file, encoding="utf-8") as f:
#                 return json.load(f)
#         if s.fcm_service_account_json.strip():
#             return json.loads(s.fcm_service_account_json)
#     except (OSError, ValueError) as e:
#         log.warning("Firebase service account could not be read: %s", type(e).__name__)
#     return None


# def fcm_project_id() -> str:
#     s = get_settings()
#     if s.fcm_project_id:
#         return s.fcm_project_id
#     info = _service_account_info()
#     return (info or {}).get("project_id", "")


# def fcm_configured() -> bool:
#     s = get_settings()
#     if s.notify_dry_run or not (s.fcm_service_account_file or s.fcm_service_account_json.strip()):
#         return False
#     return bool(_service_account_info() and fcm_project_id())


# def telegram_configured() -> bool:
#     s = get_settings()
#     return bool(s.telegram_bot_token) and not s.notify_dry_run


# def _fcm_access_token() -> str:
#     """OAuth2 access token from the Firebase service account file (google-auth library)."""
#     global _fcm_creds
#     from google.auth.transport.requests import Request  # imported lazily: only needed for real sends
#     from google.oauth2 import service_account

#     with _fcm_lock:
#         if _fcm_creds is None:
#             _fcm_creds = service_account.Credentials.from_service_account_info(
#                 _service_account_info(), scopes=[FCM_SCOPE]
#             )
#         if not _fcm_creds.valid:
#             _fcm_creds.refresh(Request())
#         return _fcm_creds.token


# def send_fcm(fcm_token: str, title: str, body: str, data: dict, urgent: bool) -> dict:
#     target = f"fcm:{fcm_token[:12]}..."
#     if not fcm_configured():
#         return _dry("fcm", target, title, body, "dry-run mode or FCM not configured")
#     message = {
#         "message": {
#             "token": fcm_token,
#             "notification": {"title": title, "body": body},
#             "data": {k: str(v) for k, v in data.items()},  # FCM data values must be strings
#             "android": {
#                 "priority": "high",
#                 "notification": {"channel_id": "fall_alerts_urgent" if urgent else "fall_alerts"},
#             },
#         }
#     }
#     try:
#         r = httpx.post(
#             f"https://fcm.googleapis.com/v1/projects/{fcm_project_id()}/messages:send",
#             json=message,
#             headers={"Authorization": f"Bearer {_fcm_access_token()}"},
#             timeout=5,
#         )
#         if r.status_code == 200:
#             return {"channel": "fcm", "target": target, "status": "sent"}
#         return {"channel": "fcm", "target": target, "status": "failed", "detail": f"HTTP {r.status_code}: {r.text[:200]}"}
#     except Exception as e:  # network error, bad service-account file, ...
#         log.warning("FCM send failed: %s", e)
#         return {"channel": "fcm", "target": target, "status": "failed", "detail": type(e).__name__}


# def send_telegram(chat_id: str, text: str, retries: int = 2) -> dict:
#     target = f"telegram:{chat_id}"
#     if not telegram_configured():
#         return _dry("telegram", target, "", text, "dry-run mode or Telegram not configured")
#     url = f"https://api.telegram.org/bot{get_settings().telegram_bot_token}/sendMessage"
#     last = ""
#     for attempt in range(retries + 1):
#         try:
#             r = httpx.post(url, json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True}, timeout=5)
#             if r.status_code == 200 and r.json().get("ok"):
#                 return {"channel": "telegram", "target": target, "status": "sent"}
#             last = f"HTTP {r.status_code}"
#             if 400 <= r.status_code < 500 and r.status_code != 429:
#                 break  # bad chat id etc.; retrying will not help
#         except httpx.HTTPError as e:
#             last = type(e).__name__
#         time.sleep(0.5 * (attempt + 1))
#     return {"channel": "telegram", "target": target, "status": "failed", "detail": last}


# def deliver_to_caregivers(caregivers: list[dict], title: str, body: str, data: dict, urgent: bool) -> list[dict]:
#     """caregivers: [{"user_id", "name", "fcm_tokens": [...], "telegram_chat_id"}]"""
#     results: list[dict] = []
#     for cg in caregivers:
#         cg_results = [send_fcm(t, title, body, data, urgent) for t in cg["fcm_tokens"]]
#         pushed = any(r["status"] in ("sent", "dry_run") for r in cg_results)
#         if cg.get("telegram_chat_id") and (urgent or not pushed):
#             cg_results.append(send_telegram(cg["telegram_chat_id"], f"{title}\n{body}"))
#         if not cg_results:
#             cg_results.append({"channel": "none", "target": f"user:{cg['user_id']}", "status": "no_channel",
#                                "detail": "caregiver has no FCM token and no Telegram chat linked"})
#         for r in cg_results:
#             r["caregiver_id"] = cg["user_id"]
#         results += cg_results
#     return results


# def telegram_get_updates() -> list[dict]:
#     """Fetch recent messages sent to the bot (used to link a caregiver's Telegram chat)."""
#     if not telegram_configured():
#         return []
#     r = httpx.get(f"https://api.telegram.org/bot{get_settings().telegram_bot_token}/getUpdates", timeout=10)
#     r.raise_for_status()
#     return r.json().get("result", [])
