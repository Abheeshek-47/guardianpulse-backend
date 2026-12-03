import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import caregiver_ids_for, current_user, require_caregiver, require_wearer, resolve_wearer
from app.db import get_db
from app.models import Device, EmergencyContact, FallEvent, Pairing, User, WearerSettings
from app.routers.location import latest_point
from app.schemas import EventOut, FallEventIn, FallEventOut, FeedbackIn, SmsPlan
from app.services import notify
from app.services.classifier import classify_reply
from app.services.decision import STAND_DOWN, URGENT, decide
from app.services.messages import EMERGENCY_NUMBERS, AlertFacts, caregiver_message, links, sms_text
from app.timeutil import as_utc, utcnow

router = APIRouter(prefix="/events", tags=["fall events"])


def wearer_settings(db: Session, wearer_id: int) -> WearerSettings:
    s = db.get(WearerSettings, wearer_id)
    if s is None:
        s = WearerSettings(wearer_id=wearer_id)
        db.add(s)
        db.flush()
    return s


def caregiver_targets(db: Session, wearer_id: int) -> list[dict]:
    out = []
    for cid in caregiver_ids_for(db, wearer_id):
        cg = db.get(User, cid)
        tokens = [d.fcm_token for d in db.scalars(select(Device).where(Device.user_id == cid)) if d.fcm_token]
        out.append({"user_id": cid, "name": cg.name, "fcm_tokens": tokens, "telegram_chat_id": cg.telegram_chat_id})
    return out


@router.post("/fall", response_model=FallEventOut, status_code=201)
def report_fall(body: FallEventIn, user: User = Depends(require_wearer), db: Session = Depends(get_db)):
    """Called by the wearer's phone after the 30 s check-in ends (reply, tap, or timeout),
    or right after the wearer presses Help (trigger=help_button), or for an alarm test (trigger=test).
    A test runs the same decision logic but tells nobody and sends no SMS."""
    settings = wearer_settings(db, user.id)
    is_test = body.trigger == "test"
    confidence = body.confidence if body.confidence is not None else 1.0  # Help button: no model score
    detected_at = as_utc(body.detected_at) if body.detected_at else utcnow()

    # 1. Location: the one sent with the event, otherwise the last one we have.
    lat = lng = age = None
    state = None
    last = latest_point(db, user.id)
    if body.location:
        lat, lng = body.location.lat, body.location.lng
        t = as_utc(body.location.recorded_at) if body.location.recorded_at else detected_at
        age = max(0.0, (utcnow() - t).total_seconds())
    elif last:
        lat, lng = last.lat, last.lng
        age = max(0.0, (utcnow() - as_utc(last.recorded_at)).total_seconds())
    if last:
        state = last.motion_state  # motion just before the fall (still / walking / vehicle)

    # 2. Classify the reply, 3. decide.
    c = classify_reply(body.response_type, body.transcript)
    d = decide(confidence, c, settings.high_confidence)

    facts = AlertFacts(wearer_name=user.name, decision=d.action, classification=c.label,
                       help_requested=c.help_requested, response_type=body.response_type,
                       transcript=body.transcript, confidence=confidence, detected_at=detected_at,
                       lat=lat, lng=lng, location_age_s=age, motion_state=state)

    ev = FallEvent(wearer_id=user.id, detected_at=detected_at, confidence=confidence, trigger=body.trigger,
                   board_time_s=body.board_time_s, response_type=body.response_type, transcript=body.transcript,
                   classification=c.label, help_requested=c.help_requested, classifier_source=c.source,
                   classifier_reason=c.reason + (f" [{c.llm_error}]" if c.llm_error else ""),
                   decision=d.action, decision_reason=d.reason, lat=lat, lng=lng,
                   location_age_s=round(age, 1) if age is not None else None, motion_state=state)
    db.add(ev)
    db.flush()

    # 4. Message + 5. delivery (nothing is sent on STAND_DOWN; it is only logged).
    deliveries: list[dict] = []
    if d.action != STAND_DOWN and not is_test:
        msg, source = caregiver_message(facts)
        ev.caregiver_message, ev.message_source = msg, source
        urgent = d.action == URGENT
        title = f"{'URGENT: ' if urgent else ''}Possible fall - {user.name}"
        data = {"type": "fall", "event_id": ev.id, "decision": d.action, "wearer_id": user.id,
                "lat": lat if lat is not None else "", "lng": lng if lng is not None else ""}
        deliveries = notify.deliver_to_caregivers(caregiver_targets(db, user.id), title, msg, data, urgent)

    # SMS from the wearer's own SIM, only when urgent.
    contacts = db.scalars(select(EmergencyContact).where(EmergencyContact.wearer_id == user.id)).all()
    send_sms = d.action == URGENT and settings.sms_enabled and bool(contacts) and not is_test
    sms = SmsPlan(send=send_sms, text=sms_text(facts) if d.action == URGENT else None,
                  recipients=[{"name": x.name, "phone": x.phone} for x in contacts] if send_sms else [])
    ev.sms_text = sms.text
    ev.delivery_log = json.dumps(deliveries)
    db.commit()

    return FallEventOut(event_id=ev.id, trigger=body.trigger, decision=d.action, decision_reason=d.reason, classification=c.label,
                        help_requested=c.help_requested, classifier_source=c.source,
                        caregiver_message=ev.caregiver_message, sms=sms, links=links(lat, lng),
                        location_age_seconds=ev.location_age_s, emergency_numbers=EMERGENCY_NUMBERS,
                        deliveries=deliveries)


def event_out(e: FallEvent) -> EventOut:
    return EventOut(id=e.id, wearer_id=e.wearer_id, detected_at=as_utc(e.detected_at), confidence=e.confidence,
                    response_type=e.response_type, transcript=e.transcript, classification=e.classification,
                    help_requested=e.help_requested, classifier_source=e.classifier_source, decision=e.decision,
                    decision_reason=e.decision_reason, lat=e.lat, lng=e.lng, location_age_s=e.location_age_s,
                    motion_state=e.motion_state, caregiver_message=e.caregiver_message,
                    message_source=e.message_source, acknowledged_at=as_utc(e.acknowledged_at),
                    feedback_label=e.feedback_label, feedback_note=e.feedback_note,
                    deliveries=json.loads(e.delivery_log or "[]"), trigger=e.trigger or "board",
                    resolved_at=as_utc(e.resolved_at))


def load_event(db: Session, user: User, event_id: int) -> FallEvent:
    e = db.get(FallEvent, event_id)
    if e is None:
        raise HTTPException(404, "Event not found")
    resolve_wearer(db, user, e.wearer_id)  # raises 403 if not allowed
    return e


@router.get("", response_model=list[EventOut])
def list_events(wearer_id: int | None = None, decision: str | None = None, include_tests: bool = False,
                limit: int = Query(50, ge=1, le=500), user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """Event history, newest first. Alarm tests are hidden unless include_tests=true."""
    wid = resolve_wearer(db, user, wearer_id)
    q = select(FallEvent).where(FallEvent.wearer_id == wid)
    if not include_tests:
        q = q.where(FallEvent.trigger != "test")
    if decision:
        q = q.where(FallEvent.decision == decision)
    return [event_out(e) for e in db.scalars(q.order_by(FallEvent.detected_at.desc()).limit(limit))]


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return event_out(load_event(db, user, event_id))


@router.post("/{event_id}/ack", response_model=EventOut)
def acknowledge(event_id: int, user: User = Depends(require_caregiver), db: Session = Depends(get_db)):
    """Caregiver taps 'I'm on it'."""
    e = load_event(db, user, event_id)
    if e.acknowledged_at is None:
        e.acknowledged_by, e.acknowledged_at = user.id, utcnow()
        db.commit()
    return event_out(e)


@router.post("/{event_id}/feedback", response_model=EventOut)
def feedback(event_id: int, body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Caregiver (or wearer) marks the event as a real fall or a false alarm.
    These labels are useful later for measuring false alarms and retraining."""
    e = load_event(db, user, event_id)
    e.feedback_label, e.feedback_note, e.feedback_by = body.label, body.note, user.id
    db.commit()
    return event_out(e)


@router.post("/{event_id}/resolve", response_model=EventOut)
def resolve(event_id: int, user: User = Depends(require_wearer), db: Session = Depends(get_db)):
    """Wearer taps "I'm fine now" after an alert. Caregivers who were told get a follow-up push."""
    e = load_event(db, user, event_id)
    if e.resolved_at is None:
        e.resolved_at = utcnow()
        if e.decision != STAND_DOWN and e.trigger != "test":
            msg = f"{user.name} says they are fine now (alert at {as_utc(e.detected_at):%H:%M} UTC). You may still want to call."
            data = {"type": "resolved", "event_id": e.id, "decision": e.decision, "wearer_id": user.id, "lat": "", "lng": ""}
            sent = notify.deliver_to_caregivers(caregiver_targets(db, user.id), f"{user.name} is okay", msg, data, False)
            log = json.loads(e.delivery_log or "[]") + [dict(r, kind="resolved") for r in sent]
            e.delivery_log = json.dumps(log)
        db.commit()
    return event_out(e)
