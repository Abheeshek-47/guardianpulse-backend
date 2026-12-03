from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import current_user, require_wearer, resolve_wearer
from app.db import get_db
from app.models import LocationPoint, User
from app.schemas import LocationIn, LocationOut
from app.services.geo import haversine_m, maps_link, motion_state
from app.timeutil import as_utc, utcnow

router = APIRouter(prefix="/location", tags=["location"])

SPEED_WINDOW_S = 30  # compare with a point about 30 s back, so GPS jitter averages out
MAX_GAP_S = 120      # older than this, do not compute a speed


def estimate_speed(db: Session, wearer_id: int, body: LocationIn, t) -> float | None:
    if body.speed_mps is not None:
        return body.speed_mps
    recent = db.scalars(
        select(LocationPoint).where(LocationPoint.wearer_id == wearer_id,
                                    LocationPoint.recorded_at >= t - timedelta(seconds=MAX_GAP_S),
                                    LocationPoint.recorded_at < t)
        .order_by(LocationPoint.recorded_at)
    ).all()
    if not recent:
        return None
    in_window = [p for p in recent if (t - as_utc(p.recorded_at)).total_seconds() <= SPEED_WINDOW_S]
    ref = in_window[0] if in_window else recent[-1]
    dt = (t - as_utc(ref.recorded_at)).total_seconds()
    if dt <= 0:
        return None
    dist = haversine_m(ref.lat, ref.lng, body.lat, body.lng)
    # Dead band: movement smaller than the GPS accuracy is treated as noise.
    jitter = min(20.0, max(body.accuracy_m or 0, ref.accuracy_m or 0, 5.0))
    return max(0.0, dist - jitter) / dt


def to_out(p: LocationPoint) -> LocationOut:
    t = as_utc(p.recorded_at)
    return LocationOut(lat=p.lat, lng=p.lng, accuracy_m=p.accuracy_m, speed_mps=p.speed_mps,
                       speed_kmh=round(p.speed_mps * 3.6, 1) if p.speed_mps is not None else None,
                       motion_state=p.motion_state, recorded_at=t,
                       age_seconds=round((utcnow() - t).total_seconds(), 1), maps_link=maps_link(p.lat, p.lng))


@router.post("", response_model=LocationOut, status_code=201)
def post_location(body: LocationIn, user: User = Depends(require_wearer), db: Session = Depends(get_db)):
    """Wearer's phone posts its GPS position every 5 to 10 s."""
    if user.sharing_paused:
        raise HTTPException(409, "Location sharing is paused by the wearer")
    t = as_utc(body.recorded_at) if body.recorded_at else utcnow()
    speed = estimate_speed(db, user.id, body, t)
    p = LocationPoint(wearer_id=user.id, lat=body.lat, lng=body.lng, accuracy_m=body.accuracy_m,
                      speed_mps=round(speed, 2) if speed is not None else None,
                      motion_state=motion_state(speed), recorded_at=t)
    db.add(p)
    db.commit()
    return to_out(p)


def latest_point(db: Session, wearer_id: int) -> LocationPoint | None:
    return db.scalar(select(LocationPoint).where(LocationPoint.wearer_id == wearer_id)
                     .order_by(LocationPoint.recorded_at.desc()).limit(1))


@router.get("/latest", response_model=LocationOut)
def get_latest(wearer_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Caregiver's live view: poll this every few seconds. age_seconds says how fresh it is."""
    wid = resolve_wearer(db, user, wearer_id)
    if db.get(User, wid).sharing_paused:
        raise HTTPException(409, "Location sharing is paused by the wearer")
    p = latest_point(db, wid)
    if p is None:
        raise HTTPException(404, "No location yet")
    return to_out(p)


@router.get("/track", response_model=list[LocationOut])
def get_track(wearer_id: int | None = None, minutes: int = Query(60, ge=1, le=1440),
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Recent path, oldest first, for drawing a line on the map."""
    wid = resolve_wearer(db, user, wearer_id)
    if db.get(User, wid).sharing_paused:
        return []  # paused: no live path (fall events still carry the place of the fall)
    since = utcnow() - timedelta(minutes=minutes)
    pts = db.scalars(select(LocationPoint).where(LocationPoint.wearer_id == wid, LocationPoint.recorded_at >= since)
                     .order_by(LocationPoint.recorded_at)).all()
    return [to_out(p) for p in pts]
