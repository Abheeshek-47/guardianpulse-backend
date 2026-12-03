"""Band connection and phone battery, so the caregiver can see the setup is working."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import current_user, require_wearer, resolve_wearer
from app.db import get_db
from app.models import DeviceStatus, User
from app.schemas import DeviceStatusIn, DeviceStatusOut
from app.timeutil import as_utc, utcnow

router = APIRouter(prefix="/device", tags=["device status"])


def to_out(s: DeviceStatus) -> DeviceStatusOut:
    t = as_utc(s.updated_at)
    return DeviceStatusOut(band_connected=s.band_connected, band_last_seen=as_utc(s.band_last_seen),
                           phone_battery_pct=s.phone_battery_pct, charging=s.charging, app_version=s.app_version,
                           updated_at=t, age_seconds=round((utcnow() - t).total_seconds(), 1))


@router.post("/status", response_model=DeviceStatusOut)
def post_status(body: DeviceStatusIn, user: User = Depends(require_wearer), db: Session = Depends(get_db)):
    """Wearer's phone sends this about once a minute and whenever the band connects or disconnects."""
    s = db.get(DeviceStatus, user.id) or DeviceStatus(wearer_id=user.id)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    s.updated_at = utcnow()
    db.add(s)
    db.commit()
    return to_out(s)


@router.get("/status", response_model=DeviceStatusOut)
def get_status(wearer_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wid = resolve_wearer(db, user, wearer_id)
    s = db.get(DeviceStatus, wid)
    if s is None:
        raise HTTPException(404, "No device status yet")
    return to_out(s)
