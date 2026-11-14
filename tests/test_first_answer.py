"""The first answer. Saathi opens with "what is the loan for?", but callers usually start with the amount.

- A message that fills any field is never answered with "I couldn't understand": Saathi says what it understood
  and asks the open question again.
- loan_purpose is stored only from words that name or describe a purpose, whoever read them (our parser or an
  LLM's quote), never from a message about other fields.
- A purpose given later, even to another question, is accepted and replaces a stored value that names none.
- The re-ask gives its examples once.

Hinglish, Hindi (Devanagari) and English; the parser path and the LLM path (the LLM is a fake).
Run with `python -m pytest tests/test_first_answer.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "first-answer-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import converse as cv  # noqa: E402
import normalize as norm  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

APOLOGY = ("samajh nahi", "couldn't understand")
# (language, the caller's first words, the purpose said afterwards, how the acknowledgement starts)
OPENINGS = [
    ("hi", "mujhe dedh lakh chahiye 2 saal ke liye, meri salary 35 hazaar hai", "dukaan ka maal lene ke liye",
     "Theek hai, "),
    ("hi", "मुझे डेढ़ लाख चाहिए 2 साल के लिए, मेरी सैलरी 35 हज़ार है", "दुकान का माल लेने के लिए", "Theek hai, "),
    ("en", "I need 1.5 lakh for 2 years, my salary is 35 thousand", "to buy stock for my shop", "Okay, "),
]
IDS = ["hinglish", "devanagari", "english"]


def A(field, value, quote):
    return {"field": field, "value": value, "quote": quote}


def start(monkeypatch, lang, script=None):
    """A call with the purpose question on. `script` is the fake LLM's replies, one per turn; None means no LLM."""
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(cv, "PURPOSE_FIRST", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "fake-key" if script is not None else "")
    if script is not None:
        async def fake(api_key, model, system, user, schema):
            return script.pop(0)
        monkeypatch.setattr(cv, "_gemini", fake)
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
    first = c.post("/v1/converse", headers=h, json={"language": lang}).json()

    def say(text="", action=""):
        return c.post("/v1/converse", headers=h, json={"session_id": first["session_id"], "text": text,
                                                       "action": action}).json()
    say.first = first
    say.session = cv.SESSIONS[first["session_id"]]
    return say


def understood(t, ack):
    a = t["answers"]
    assert (a.get("loan_amount"), a.get("tenure_months"), a.get("monthly_income")) == (150000, 24, 35000), a
    assert "loan_purpose" not in a, a  # the sentence is about other fields: it names no purpose
    assert t["asking"] == "loan_purpose"
    assert not any(x in t["reply"] for x in APOLOGY), t["reply"]
    assert t["reply"].startswith(ack) and "₹1,50,000" in t["reply"] and "₹35,000" in t["reply"], t["reply"]


@pytest.mark.parametrize("lang, opening, purpose, ack", OPENINGS, ids=IDS)
def test_parser_acknowledges_the_fields_it_filled_then_takes_the_purpose(monkeypatch, lang, opening, purpose, ack):
    say = start(monkeypatch, lang)
    assert say.first["asking"] == "loan_purpose"
    understood(say(opening), ack)
    t = say(purpose)
    assert norm.loan_purpose(t["answers"]["loan_purpose"]) == "business", t["answers"]
    assert t["asking"] == "other_loans_count" and not any(x in t["reply"] for x in APOLOGY), t["reply"]


@pytest.mark.parametrize("lang, opening, purpose, ack", OPENINGS, ids=IDS)
def test_llm_cannot_store_the_whole_sentence_as_the_purpose(monkeypatch, lang, opening, purpose, ack):
    # The LLM returns the whole message as loan_purpose (value and quote), as it did live; the quote is real, so
    # only the purpose check can stop it. Then it reads the purpose correctly.
    say = start(monkeypatch, lang, [
        {"answers": [A("loan_purpose", opening, opening)], "asking": "loan_purpose", "reply": "Sorry?"},
        {"answers": [A("loan_purpose", "shop stock", purpose)], "asking": "other_loans_count", "reply": ""},
    ])
    understood(say(opening), ack)
    t = say(purpose)
    assert norm.loan_purpose(t["answers"]["loan_purpose"]) == "business", t["answers"]
    assert t["asking"] == "other_loans_count" and not any(x in t["reply"] for x in APOLOGY), t["reply"]


@pytest.mark.parametrize("lang, opening, purpose, ack", OPENINGS, ids=IDS)
def test_a_purpose_said_later_replaces_a_stored_value_that_names_none(monkeypatch, lang, opening, purpose, ack):
    say = start(monkeypatch, lang)
    say(opening)
    s = say.session
    # A value stored before this check existed (the whole sentence), and the call has moved on.
    cv._set(s, "loan_purpose", opening, opening)
    s["asking"] = cv.next_field(s)
    assert s["asking"] == "other_loans_count"
    t = say(purpose)  # said in answer to "any other loans?"
    assert t["answers"]["loan_purpose"] == purpose and t["asking"] == "other_loans_count"
    assert not any(x in t["reply"] for x in APOLOGY), t["reply"]
    assert norm.loan_purpose_label(purpose, lang) in t["reply"], t["reply"]  # acknowledged, then the question again


def test_a_purpose_already_named_is_not_replaced_by_a_side_mention(monkeypatch):
    say = start(monkeypatch, "hi")
    say("bike ke liye")
    say("80 hazaar")
    t = say("dukaan ke liye")  # said to "over how long?"
    assert norm.loan_purpose(t["answers"]["loan_purpose"]) == "vehicle", t["answers"]


@pytest.mark.parametrize("lang, said, word", [("hi", "hmm", "Jaise"), ("en", "hmm", "For example"),
                                              ("hi", "हम्म", "Jaise")], ids=IDS)
def test_the_re_ask_gives_its_examples_once(monkeypatch, lang, said, word):
    say = start(monkeypatch, lang)
    t = say(said)
    assert t["asking"] == "loan_purpose" and any(x in t["reply"] for x in APOLOGY)
    assert t["reply"].count(word) == 1, t["reply"]


def test_a_purpose_said_with_an_amount_keeps_only_the_purpose_words(monkeypatch):
    say = start(monkeypatch, "hi")
    t = say("bike ke liye 80 hazaar")
    assert t["answers"]["loan_purpose"] == "bike ke liye" and t["answers"]["loan_amount"] == 80000, t["answers"]


@pytest.mark.parametrize("text, plain_ok, expected", [
    ("bike ke liye", False, "bike ke liye"),
    ("बेटी की पढ़ाई के लिए", False, "बेटी की पढ़ाई के लिए"),
    ("for my daughter's education", False, "for my daughter's education"),
    ("career growth", True, "career growth"),            # any description, as a plain answer to the question
    ("career growth", False, None),                      # ...but not as a side mention
    ("mujhe dedh lakh chahiye 2 saal ke liye, meri salary 35 hazaar hai", True, None),
    ("मुझे डेढ़ लाख चाहिए 2 साल के लिए, मेरी सैलरी 35 हज़ार है", True, None),
    ("I need 1.5 lakh for 2 years, my salary is 35 thousand", True, None),
    ("mujhe loan chahiye", True, None),                  # wants a loan, doesn't say what for
    ("I want a loan", True, None),
    ("35 hazaar kamata hoon", True, None),
    ("", True, None),
])
def test_what_counts_as_a_purpose(text, plain_ok, expected):
    assert cv.purpose_phrase(text, plain_ok) == expected


# ---- which comes first, the purpose or the amount (measured by src/bench_call_length.py) ----
def test_the_amount_can_be_asked_first_and_the_purpose_second(monkeypatch):
    say = start(monkeypatch, "hi")
    monkeypatch.setattr(cv, "PURPOSE_FIRST", False)
    s = say.session
    assert cv.next_field(s) == "loan_amount"
    s["asking"] = "loan_amount"
    t = say("80 hazaar")
    assert t["answers"] == {"loan_amount": 80000} and t["asking"] == "loan_purpose", t


def test_the_order_in_use_is_the_one_the_benchmark_supports():
    import json
    order = json.loads((ROOT / "reports" / "call_length.json").read_text(encoding="utf-8"))["question_order"]
    assert set(order) == {"answers_what_is_asked", "opens_with_the_amount"}
    for style, r in order.items():
        assert r["same_decision_band_offer"] == r["applicants"] >= 200, style
    # Amount-first replaces purpose-first only if it is shorter for some callers and never longer.
    shorter = any(r["amount_first_turns_mean"] < r["purpose_first_turns_mean"] for r in order.values()) and \
        all(r["amount_first_turns_mean"] <= r["purpose_first_turns_mean"] for r in order.values())
    default_purpose_first = "PURPOSE_FIRST\", \"1\"" in (ROOT / "src" / "converse" / "settings.py").read_text(
        encoding="utf-8")
    assert default_purpose_first == (not shorter)


def test_the_past_loans_re_ask_says_none_once(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", False)
    s, _ = cv.start("hi")
    for k, v in {"loan_amount": 100000, "tenure_months": 24, "monthly_income": 30000, "work": "driver",
                 "years_in_work": 5, "other_loans_count": 0}.items():
        cv._set(s, k, v, str(v))
    s["asking"] = "past_loans"
    assert cv._question(s, "past_loans").count("koi nahi") == 1
    again = cv._question(s, "past_loans", brief=True) + " " + cv.HELP["past_loans"]["hi"]
    assert again.count("koi nahi") == 1, again
