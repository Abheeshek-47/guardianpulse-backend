from app.services import llm
from app.services.classifier import Classification, LLMClassification, classify_reply
from app.services.decision import NOTIFY, STAND_DOWN, URGENT, decide


def C(label, help_=False):
    return Classification(label, help_, "test", "")


def test_decision_matrix():
    assert decide(0.6, C("no_reply")).action == URGENT
    assert decide(0.6, C("concerning", True)).action == URGENT
    assert decide(0.99, C("concerning")).action == NOTIFY
    assert decide(0.6, C("ambiguous")).action == NOTIFY
    assert decide(0.95, C("reassuring")).action == NOTIFY
    assert decide(0.80, C("reassuring")).action == STAND_DOWN
    assert decide(0.80, C("reassuring"), high_confidence=0.75).action == NOTIFY


def test_taps_and_timeout_skip_the_model():
    assert classify_reply("tap_ok", None).label == "reassuring"
    t = classify_reply("tap_help", None)
    assert t.label == "concerning" and t.help_requested
    assert classify_reply("none", None).label == "no_reply"
    assert classify_reply("voice", "").label == "no_reply"


def test_model_down_falls_back_to_rules():
    c = classify_reply("voice", "I'm fine thanks")
    assert c.source == "rules" and c.label == "reassuring" and c.llm_error


def test_model_used_when_available(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: (
        LLMClassification(label="ambiguous", help_requested=False, reason="unclear"), None))
    c = classify_reply("voice", "the cat is on the sofa")
    assert c.source == "llm" and c.label == "ambiguous"


def test_model_cannot_downgrade_rule_concern(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: (
        LLMClassification(label="reassuring", help_requested=False, reason="says okay"), None))
    c = classify_reply("voice", "I'm okay but my head hurts")
    assert c.label == "concerning"


def test_help_words_never_reach_model(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("model should not be called")
    monkeypatch.setattr(llm, "chat_json", boom)
    c = classify_reply("voice", "help me please")
    assert c.help_requested and c.source == "rules"


def test_invalid_model_json_is_rejected(monkeypatch):
    """Simulate Ollama answering with JSON that breaks the schema."""
    import httpx

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": '{"label": "maybe", "help_requested": "x"}'}}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: R())
    c = classify_reply("voice", "I'm fine")
    assert c.source == "rules" and c.llm_error == "llm output failed validation"
