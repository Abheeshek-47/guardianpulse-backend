"""Simple device-bound token authentication.

On registration the server creates a random token (32 bytes, URL-safe) for that phone and
returns it once. The phone keeps it in secure storage and sends `Authorization: Bearer <token>`.
Only the SHA-256 hash is stored, so a leaked database does not leak usable tokens.
"""
import hashlib
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Device, Pairing, User
from app.timeutil import utcnow

bearer = HTTPBearer(auto_error=False)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_device(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Device:
    if creds is None or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    device = db.scalar(select(Device).where(Device.token_hash == hash_token(creds.credentials)))
    if device is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    device.last_seen = utcnow()
    db.commit()
    return device


def current_user(device: Device = Depends(current_device)) -> User:
    return device.user


def require_wearer(user: User = Depends(current_user)) -> User:
    if user.role != "wearer":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a wearer can do this")
    return user


def require_caregiver(user: User = Depends(current_user)) -> User:
    if user.role != "caregiver":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a caregiver can do this")
    return user


def caregiver_ids_for(db: Session, wearer_id: int) -> list[int]:
    return list(db.scalars(select(Pairing.caregiver_id).where(Pairing.wearer_id == wearer_id)))


def resolve_wearer(db: Session, user: User, wearer_id: int | None) -> int:
    """A wearer always sees their own data. A caregiver must name a wearer they are paired with
    (or may omit it if paired with exactly one)."""
    if user.role == "wearer":
        if wearer_id not in (None, user.id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "A wearer can only see their own data")
        return user.id
    paired = list(db.scalars(select(Pairing.wearer_id).where(Pairing.caregiver_id == user.id)))
    if wearer_id is None:
        if len(paired) == 1:
            return paired[0]
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pass wearer_id (you are paired with %d wearers)" % len(paired))
    if wearer_id not in paired:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not paired with this wearer")
    return wearer_id
