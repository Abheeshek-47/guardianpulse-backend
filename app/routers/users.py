import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import current_device, current_user, hash_token, new_token
from app.config import get_settings
from app.db import get_db
from app.models import Device, User, WearerSettings
from app.schemas import MeUpdate, RegisterIn, RegisterOut, UserOut
from app.services import notify
from app.timeutil import as_utc, utcnow

router = APIRouter(tags=["users"])


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, name=u.name, role=u.role, phone=u.phone, telegram_linked=bool(u.telegram_chat_id),
                   consent_location_at=as_utc(u.consent_location_at), sharing_paused=bool(u.sharing_paused))


@router.post("/auth/register", response_model=RegisterOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """Create a user and bind a token to this phone. No password: the token IS the login."""
    user = User(name=body.name, role=body.role, phone=body.phone)
    db.add(user)
    db.flush()
    token = new_token()
    db.add(Device(user_id=user.id, device_name=body.device_name, token_hash=hash_token(token), fcm_token=body.fcm_token))
    if body.role == "wearer":
        db.add(WearerSettings(wearer_id=user.id))
    db.commit()
    return RegisterOut(token=token, user=user_out(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user_out(user)


@router.patch("/me", response_model=UserOut)
def update_me(body: MeUpdate, device: Device = Depends(current_device), db: Session = Depends(get_db)):
    user = device.user
    if body.name is not None:
        user.name = body.name
    if body.phone is not None:
        user.phone = body.phone
    if body.telegram_chat_id is not None:
        user.telegram_chat_id = body.telegram_chat_id or None
    if body.fcm_token is not None:
        device.fcm_token = body.fcm_token or None
    if body.consent_location is not None:
        user.consent_location_at = utcnow() if body.consent_location else None
    if body.sharing_paused is not None:
        user.sharing_paused = body.sharing_paused
    db.commit()
    return user_out(user)


@router.post("/auth/logout", status_code=204)
def logout(device: Device = Depends(current_device), db: Session = Depends(get_db)):
    """Revoke this phone's token."""
    db.delete(device)
    db.commit()


@router.get("/me/telegram-link")
def telegram_link(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Give the caregiver a t.me link. Opening it and pressing Start sends '/start CODE' to the bot;
    then POST /telegram/sync (or wait for the app to call it) links the chat."""
    user.telegram_link_code = secrets.token_hex(4)
    db.commit()
    bot = get_settings().telegram_bot_username or "YOUR_BOT_USERNAME"
    return {"link": f"https://t.me/{bot}?start={user.telegram_link_code}", "code": user.telegram_link_code,
            "telegram_configured": notify.telegram_configured()}


@router.post("/telegram/sync")
def telegram_sync(_: User = Depends(current_user), db: Session = Depends(get_db)):
    """Read recent bot messages and link any '/start CODE' to the matching user."""
    if not notify.telegram_configured():
        raise HTTPException(503, "Telegram bot is not configured (TELEGRAM_BOT_TOKEN)")
    linked = 0
    for upd in notify.telegram_get_updates():
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        if not text.startswith("/start "):
            continue
        code = text.split(maxsplit=1)[1]
        u = db.scalar(select(User).where(User.telegram_link_code == code))
        if u:
            u.telegram_chat_id = str(msg["chat"]["id"])
            u.telegram_link_code = None
            linked += 1
    db.commit()
    return {"linked": linked}
