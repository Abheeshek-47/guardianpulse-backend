"""Message writer for caregiver alerts and the SMS text for extra contacts.

Design choice: the model only writes the friendly sentence. Links, numbers, times and the
location are always added by code, so the model can never drop or garble them.
Urgent alerts always use the template: no waiting for a model, nothing invented.
"""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.config import get_settings
from app.services import llm
from app.services.decision import URGENT
from app.services.geo import describe_age, hospitals_link, maps_link

EMERGENCY_NUMBERS = {"national_emergency": "112", "ambulance": "108"}


@dataclass
class AlertFacts:
    wearer_name: str
    decision: str
    classification: str
    help_requested: bool
    response_type: str
    transcript: str | None
    confidence: float
    detected_at: datetime
    lat: float | None
    lng: float | None
    location_age_s: float | None
    motion_state: str | None


def local_time(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo(get_settings().display_timezone)).strftime("%d %b %I:%M %p")


def links(lat: float | None, lng: float | None) -> dict:
    if lat is None or lng is None:
        return {"location": None, "hospitals": None}
    return {"location": maps_link(lat, lng), "hospitals": hospitals_link(lat, lng)}


def facts_block(f: AlertFacts) -> str:
    lk = links(f.lat, f.lng)
    lines = [f"Time: {local_time(f.detected_at)} | Fall confidence: {f.confidence:.0%}"]
    if lk["location"]:
        lines.append(f"Last location ({describe_age(f.location_age_s)}): {lk['location']}")
        lines.append(f"Nearby hospitals: {lk['hospitals']}")
    else:
        lines.append("Location: not available")
    lines.append("Emergency: 112 | Ambulance: 108")
    return "\n".join(lines)


def template_sentence(f: AlertFacts) -> str:
    n = f.wearer_name
    if f.decision == URGENT:
        if f.response_type == "none" or f.classification == "no_reply":
            return f"URGENT: {n} may have fallen and did not answer the check-in. Please call or go to them now."
        said = f' They said: "{f.transcript.strip()}".' if f.transcript else ""
        return f"URGENT: {n} may have fallen and asked for help.{said} Please call or go to them now."
    if f.classification == "reassuring":
        return f"{n} had a hard fall detected but says they are okay. You may want to check in with them."
    said = f' Their reply: "{f.transcript.strip()}".' if f.transcript else ""
    return f"{n} may have fallen.{said} Please check on them."


class LLMAlert(BaseModel):
    message: str = Field(min_length=10, max_length=400)


WRITER_SYSTEM = (
    "Write one or two short, calm sentences to a family caregiver about a possible fall of the "
    "person they look after. Use the person's name. Say what the person replied, if anything, and "
    "what the caregiver should do. Do not include links, phone numbers, times or locations; those "
    "are added separately. Do not invent facts. Reply with JSON only."
)


def caregiver_message(f: AlertFacts) -> tuple[str, str]:
    """Returns (full message, source) where source is 'llm' or 'template'."""
    sentence, source = None, "template"
    if f.decision != URGENT:
        prompt = (
            f"Person: {f.wearer_name}\nAssessment: {f.classification}\n"
            f"Reply type: {f.response_type}\nReply: {f.transcript or '(none)'}\n"
            f"Moving state before the fall: {f.motion_state or 'unknown'}"
        )
        out, _ = llm.chat_json(WRITER_SYSTEM, prompt, LLMAlert)
        if out is not None and "http" not in out.message:
            sentence, source = out.message.strip(), "llm"
    if sentence is None:
        sentence = template_sentence(f)
    return f"{sentence}\n{facts_block(f)}", source


def sms_text(f: AlertFacts) -> str:
    """Short text the wearer's phone sends from its own SIM to the extra contacts."""
    lk = links(f.lat, f.lng)
    loc = f" Location ({describe_age(f.location_age_s)}): {lk['location']}" if lk["location"] else ""
    return f"GuardianPulse ALERT: {f.wearer_name} may have fallen and needs help.{loc} Please call them, or 112 / 108."
