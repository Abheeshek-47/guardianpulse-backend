import pytest

from app.services.rules import classify_rules


@pytest.mark.parametrize("text,label,help_", [
    ("I'm okay", "reassuring", False),
    ("yes I am fine, just dropped my phone", "reassuring", False),
    ("haan main theek hoon", "reassuring", False),
    ("no problem, false alarm", "reassuring", False),
    ("I don't need help, I'm fine", "reassuring", False),
    ("help", "concerning", True),
    ("please help me", "concerning", True),
    ("I can't get up", "concerning", True),
    ("bachao", "concerning", True),
    ("call my son", "concerning", True),
    ("I'm not okay", "concerning", False),
    ("I'm okay but my hip hurts", "concerning", False),
    ("bahut dard ho raha hai", "concerning", False),
    ("main theek nahi hoon", "concerning", False),
    ("the television is loud", "ambiguous", False),
    ("", "no_reply", False),
    ("   ", "no_reply", False),
])
def test_rules(text, label, help_):
    r = classify_rules(text)
    assert (r.label, r.help_requested) == (label, help_), r.reason
