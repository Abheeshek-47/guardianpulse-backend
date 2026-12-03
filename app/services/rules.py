"""Rule-based reply classifier. Always available, no model needed.

It is used (1) as the fallback when the local model is off, slow or returns bad output, and
(2) as a safety net: if the words clearly ask for help, we never let the model downgrade that.

Labels:
    reassuring  - wearer says they are fine ("I'm okay", "theek hoon")
    concerning  - pain, injury or distress words ("my hip hurts", "dard")
    ambiguous   - something was said but it is unclear
help_requested is True for explicit help words or clear distress ("help", "can't get up", "bachao").

English plus common Hindi/Hinglish words are included (assumption: users in India).
"""
import re
from dataclasses import dataclass, field

# Phrases that contain a help/ok word but mean the opposite. Checked first and removed.
NEGATED_HELP = [
    r"(?:i )?(?:do not|don't|dont) need (?:any )?help",
    r"no help (?:is )?needed",
    r"no need (?:for|of) help",
    r"no need to (?:call|worry)",
    r"(?:do not|don't|dont) call (?:anyone|anybody|an ambulance|the ambulance)",
    r"madad (?:ki )?(?:zarurat|zaroorat) nahi",
]
NEGATED_OK = [
    r"not (?:ok|okay|fine|alright|all right|good|well)",
    r"(?:theek|thik) nahi",
    r"(?:theek|thik) nahin",
]

# Explicit help or clear distress -> urgent.
HELP = [
    r"help", r"emergency", r"ambulance", r"save me", r"call (?:112|108|911|someone|somebody|my \w+)",
    r"(?:can't|cant|cannot|can not) (?:get up|stand|move|breathe)",
    r"unable to (?:get up|stand|move|breathe)", r"bleeding a lot",
    r"bachao", r"madad", r"sahayata", r"utha nahi", r"uth nahi",
]
CONCERNING = [
    r"pain", r"painful", r"hurt", r"hurts", r"hurting", r"injur\w*", r"bleed\w*", r"blood",
    r"dizzy", r"faint\w*", r"broke", r"broken", r"ouch", r"ow", r"aah", r"no",
    r"i fell", r"fell down", r"head", r"hip", r"chest",
    r"dard", r"chot", r"chakkar", r"khoon", r"nahi", r"nahin",
]
REASSURING = [
    r"ok", r"okay", r"o k", r"fine", r"alright", r"all right", r"i'm good", r"im good", r"i am good",
    r"no problem", r"false alarm", r"yes", r"yeah", r"yep", r"safe", r"nothing happened",
    r"theek", r"thik", r"haan", r"ha ji", r"sab badhiya", r"koi baat nahi",
]


def _rx(words: list[str]) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b")


RX_NEG_HELP, RX_NEG_OK = _rx(NEGATED_HELP), _rx(NEGATED_OK)
RX_HELP, RX_CONCERN, RX_OK = _rx(HELP), _rx(CONCERNING), _rx(REASSURING)


@dataclass
class RuleResult:
    label: str  # reassuring | concerning | ambiguous | no_reply
    help_requested: bool
    matched: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return "rules matched: " + (", ".join(self.matched) if self.matched else "nothing")


def normalise(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def classify_rules(transcript: str | None) -> RuleResult:
    text = normalise(transcript or "")
    if not text:
        return RuleResult("no_reply", False)

    matched: list[str] = []
    neg_ok = RX_NEG_OK.findall(text)
    neg_help = RX_NEG_HELP.findall(text)
    matched += [f"not-ok:'{m}'" for m in neg_ok] + [f"no-help-needed:'{m}'" for m in neg_help]
    # Remove the negated phrases so "not okay" does not count as "okay", etc.
    text = RX_NEG_OK.sub(" ", RX_NEG_HELP.sub(" ", text))
    # "koi baat nahi" / "no problem" are reassuring: match them before the bare "no"/"nahi" words.
    ok_hits = RX_OK.findall(text)
    text_wo_ok_phrases = re.sub(r"\b(?:no problem|koi baat nahi)\b", " ", text)

    help_hits = RX_HELP.findall(text_wo_ok_phrases)
    concern_hits = RX_CONCERN.findall(text_wo_ok_phrases)
    matched += [f"help:'{m}'" for m in help_hits] + [f"concern:'{m}'" for m in concern_hits]
    matched += [f"ok:'{m}'" for m in ok_hits]

    if help_hits:
        return RuleResult("concerning", True, matched)
    if neg_ok or concern_hits:
        # Cautious: "I'm okay but my hip hurts" is concerning, not reassuring.
        return RuleResult("concerning", False, matched)
    if ok_hits or neg_help:
        return RuleResult("reassuring", False, matched)
    return RuleResult("ambiguous", False, matched)
