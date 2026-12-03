"""Decide what to do with a fall: STAND_DOWN, NOTIFY or ESCALATE_URGENT.

Inputs are the motion model's confidence (0..1) and the classified reply.

| Reply                              | Confidence           | Decision         |
|------------------------------------|----------------------|------------------|
| no reply                           | any                  | ESCALATE_URGENT  |
| help asked / clear distress        | any                  | ESCALATE_URGENT  |
| concerning (pain, dizzy ...)       | any                  | NOTIFY           |
| ambiguous                          | any                  | NOTIFY           |
| reassuring                         | >= high_confidence   | NOTIFY (info)    |
| reassuring                         | <  high_confidence   | STAND_DOWN       |

Why confidence matters only for "reassuring": when the sensor is very sure of a hard fall,
a caregiver should still hear about it even if the person says they are fine (people often
play it down). Below that, an "I'm okay" ends the alert so caregivers are not flooded.
"""
from dataclasses import dataclass

from app.services.classifier import Classification

STAND_DOWN, NOTIFY, URGENT = "STAND_DOWN", "NOTIFY", "ESCALATE_URGENT"


@dataclass
class Decision:
    action: str
    reason: str


def decide(confidence: float, c: Classification, high_confidence: float = 0.90) -> Decision:
    if c.label == "no_reply":
        return Decision(URGENT, "No reply to the check-in, so we assume the wearer cannot respond.")
    if c.help_requested:
        return Decision(URGENT, "The wearer asked for help or said they cannot get up.")
    if c.label == "concerning":
        return Decision(NOTIFY, "The reply mentions pain or distress, so a caregiver should check.")
    if c.label == "ambiguous":
        return Decision(NOTIFY, "The reply is unclear, so a caregiver should check.")
    if confidence >= high_confidence:
        return Decision(
            NOTIFY,
            f"The wearer says they are okay, but the fall confidence {confidence:.2f} is high "
            f"(>= {high_confidence:.2f}), so caregivers are informed.",
        )
    return Decision(STAND_DOWN, f"The wearer says they are okay and confidence {confidence:.2f} is below {high_confidence:.2f}.")
