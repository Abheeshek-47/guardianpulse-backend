import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.auth import current_user, require_caregiver, require_wearer
from app.config import get_settings
from app.db import get_db
from app.models import Pairing, PairingCode, User
from app.schemas import PairedUser, PairingCodeOut, PairJoinIn
from app.timeutil import as_utc, utcnow

router = APIRouter(prefix="/pairing", tags=["pairing"])
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: easy to read aloud


@router.post("/code", response_model=PairingCodeOut)
def create_code(user: User = Depends(require_wearer), db: Session = Depends(get_db)):
    """Wearer gets a 6-character code (valid 10 minutes) to show or read to the caregiver."""
    db.execute(delete(PairingCode).where(PairingCode.wearer_id == user.id))
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if not db.scalar(select(PairingCode).where(PairingCode.code == code)):
            break
    pc = PairingCode(wearer_id=user.id, code=code,
                     expires_at=utcnow() + timedelta(minutes=get_settings().pairing_code_minutes))
    db.add(pc)
    db.commit()
    return PairingCodeOut(code=code, expires_at=pc.expires_at)


@router.post("/join", response_model=PairedUser)
def join(body: PairJoinIn, user: User = Depends(require_caregiver), db: Session = Depends(get_db)):
    """Caregiver enters the code and is paired with that wearer."""
    pc = db.scalar(select(PairingCode).where(PairingCode.code == body.code.strip().upper()))
    if pc is None or pc.used or as_utc(pc.expires_at) < utcnow():
        raise HTTPException(400, "Code is invalid or expired")
    pc.used = True
    exists = db.scalar(select(Pairing).where(Pairing.wearer_id == pc.wearer_id, Pairing.caregiver_id == user.id))
    if not exists:
        db.add(Pairing(wearer_id=pc.wearer_id, caregiver_id=user.id))
    db.commit()
    w = db.get(User, pc.wearer_id)
    return PairedUser(id=w.id, name=w.name, role=w.role, phone=w.phone)


@router.get("", response_model=list[PairedUser])
def list_paired(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Wearer: their caregivers. Caregiver: their wearers."""
    if user.role == "wearer":
        ids = select(Pairing.caregiver_id).where(Pairing.wearer_id == user.id)
    else:
        ids = select(Pairing.wearer_id).where(Pairing.caregiver_id == user.id)
    return [PairedUser(id=u.id, name=u.name, role=u.role, phone=u.phone)
            for u in db.scalars(select(User).where(User.id.in_(ids)))]


@router.delete("/{other_user_id}", status_code=204)
def unpair(other_user_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    res = db.execute(delete(Pairing).where(or_(
        (Pairing.wearer_id == user.id) & (Pairing.caregiver_id == other_user_id),
        (Pairing.caregiver_id == user.id) & (Pairing.wearer_id == other_user_id),
    )))
    db.commit()
    if res.rowcount == 0:
        raise HTTPException(404, "Not paired")
