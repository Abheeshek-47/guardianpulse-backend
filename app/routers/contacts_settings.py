from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import current_user, resolve_wearer
from app.db import get_db
from app.models import EmergencyContact, User
from app.routers.events import wearer_settings
from app.schemas import ContactIn, ContactOut, SettingsIO, SettingsPatch

router = APIRouter(tags=["contacts & settings"])
MAX_CONTACTS = 2  # project decision: 1 or 2 extra SMS contacts


def contact_out(c: EmergencyContact) -> ContactOut:
    return ContactOut(id=c.id, name=c.name, phone=c.phone, relation=c.relation)


def _own_contact(db: Session, user: User, contact_id: int) -> EmergencyContact:
    c = db.get(EmergencyContact, contact_id)
    if c is None:
        raise HTTPException(404, "Contact not found")
    try:
        resolve_wearer(db, user, c.wearer_id)
    except HTTPException:
        raise HTTPException(404, "Contact not found")
    return c


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(wearer_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wid = resolve_wearer(db, user, wearer_id)
    return [contact_out(c) for c in db.scalars(select(EmergencyContact).where(EmergencyContact.wearer_id == wid))]


@router.post("/contacts", response_model=ContactOut, status_code=201)
def add_contact(body: ContactIn, wearer_id: int | None = None, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """The wearer, or a paired caregiver (many elderly users find typing hard), adds an SMS contact."""
    wid = resolve_wearer(db, user, wearer_id)
    n = db.scalar(select(func.count()).select_from(EmergencyContact).where(EmergencyContact.wearer_id == wid))
    if n >= MAX_CONTACTS:
        raise HTTPException(400, f"At most {MAX_CONTACTS} emergency contacts")
    c = EmergencyContact(wearer_id=wid, **body.model_dump())
    db.add(c)
    db.commit()
    return contact_out(c)


@router.put("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: int, body: ContactIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _own_contact(db, user, contact_id)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return contact_out(c)


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(contact_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _own_contact(db, user, contact_id)
    db.delete(c)
    db.commit()


def settings_out(s) -> SettingsIO:
    return SettingsIO(checkin_seconds=s.checkin_seconds, high_confidence=s.high_confidence,
                      location_interval_seconds=s.location_interval_seconds, sms_enabled=s.sms_enabled,
                      language=s.language)


@router.get("/settings", response_model=SettingsIO)
def get_wearer_settings(wearer_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    wid = resolve_wearer(db, user, wearer_id)
    s = wearer_settings(db, wid)
    db.commit()
    return settings_out(s)


@router.patch("/settings", response_model=SettingsIO)
def patch_wearer_settings(body: SettingsPatch, wearer_id: int | None = None, user: User = Depends(current_user),
                          db: Session = Depends(get_db)):
    """The wearer, or a paired caregiver, can change the wearer's settings."""
    wid = resolve_wearer(db, user, wearer_id)
    s = wearer_settings(db, wid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(s, k, v)
    db.commit()
    return settings_out(s)
