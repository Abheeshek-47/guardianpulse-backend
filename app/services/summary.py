"""Weekly summary: numbers computed by code, a short paragraph written by the model (template fallback)."""
from collections import Counter
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FallEvent, LocationPoint, User
from app.services import llm
from app.services.geo import haversine_m
from app.timeutil import as_utc, utcnow

MAX_SEGMENT_GAP_S = 300  # do not join points more than 5 min apart
MAX_ACCURACY_M = 50      # skip poor GPS fixes when measuring distance


def compute_stats(db: Session, wearer_id: int, days: int = 7) -> dict:
    since = utcnow() - timedelta(days=days)
    events = db.scalars(select(FallEvent).where(FallEvent.wearer_id == wearer_id, FallEvent.detected_at >= since,
                                               FallEvent.trigger != "test")).all()
    decisions = Counter(e.decision for e in events)
    feedback = Counter(e.feedback_label or "no_feedback" for e in events)
    replies = Counter(e.response_type for e in events)

    pts = db.scalars(select(LocationPoint).where(LocationPoint.wearer_id == wearer_id, LocationPoint.recorded_at >= since)
                     .order_by(LocationPoint.recorded_at)).all()
    pts = [p for p in pts if p.accuracy_m is None or p.accuracy_m <= MAX_ACCURACY_M]
    walk_m, active_s = 0.0, 0.0
    for a, b in zip(pts, pts[1:]):
        gap = (as_utc(b.recorded_at) - as_utc(a.recorded_at)).total_seconds()
        if 0 < gap <= MAX_SEGMENT_GAP_S and b.motion_state == "walking":
            walk_m += haversine_m(a.lat, a.lng, b.lat, b.lng)
            active_s += gap

    labelled = feedback.get("real_fall", 0) + feedback.get("false_alarm", 0)
    return {
        "days": days,
        "fall_alerts": len(events),
        "stand_down": decisions.get("STAND_DOWN", 0),
        "notify": decisions.get("NOTIFY", 0),
        "urgent": decisions.get("ESCALATE_URGENT", 0),
        "confirmed_real_falls": feedback.get("real_fall", 0),
        "confirmed_false_alarms": feedback.get("false_alarm", 0),
        "events_without_feedback": feedback.get("no_feedback", 0),
        "false_alarm_share_of_labelled": round(feedback.get("false_alarm", 0) / labelled, 2) if labelled else None,
        "no_reply_count": replies.get("none", 0),
        "average_confidence": round(sum(e.confidence for e in events) / len(events), 2) if events else None,
        "walking_distance_km": round(walk_m / 1000, 2),
        "walking_minutes": round(active_s / 60),
        "location_points": len(pts),
    }


class LLMSummary(BaseModel):
    summary: str = Field(min_length=20, max_length=800)


SYSTEM = (
    "You write a short weekly wellbeing note (3 to 5 sentences) for the family caregiver of an "
    "elderly person who wears a fall-detection band. Use only the numbers given; do not invent any. "
    "Be warm and plain. Mention falls, false alarms and walking activity, and give one gentle "
    "suggestion. This is not medical advice. Reply with JSON only."
)


def template_summary(name: str, s: dict) -> str:
    parts = [f"In the last {s['days']} days, {name} had {s['fall_alerts']} fall alert(s)"]
    if s["fall_alerts"]:
        parts[0] += (f": {s['urgent']} urgent, {s['notify']} reported to caregivers and "
                     f"{s['stand_down']} cancelled because {name} said they were okay")
    parts[0] += "."
    if s["confirmed_real_falls"] or s["confirmed_false_alarms"]:
        parts.append(f"Caregivers confirmed {s['confirmed_real_falls']} real fall(s) and "
                     f"{s['confirmed_false_alarms']} false alarm(s).")
    if s["events_without_feedback"]:
        parts.append(f"{s['events_without_feedback']} event(s) still need feedback (real fall or false alarm).")
    parts.append(f"Walking: about {s['walking_distance_km']} km over {s['walking_minutes']} minutes (from phone GPS).")
    return " ".join(parts)


def weekly_summary(db: Session, wearer: User, days: int = 7) -> dict:
    stats = compute_stats(db, wearer.id, days)
    out, err = llm.chat_json(SYSTEM, f"Person: {wearer.name}\nNumbers: {stats}", LLMSummary, timeout=30)
    if out is not None:
        text, source = out.summary.strip(), "llm"
    else:
        text, source = template_summary(wearer.name, stats), "template"
    return {"wearer_id": wearer.id, "wearer_name": wearer.name, "stats": stats, "summary": text,
            "summary_source": source, "generated_at": utcnow().isoformat()}
