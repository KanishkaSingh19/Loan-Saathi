"""Implausible counts are read back, never stored silently.

"27" to "how many loans are running?" is far more likely a speech-to-text slip than 27 loans. Above
config/policy.yaml's counts.read_back_above (15), Saathi asks "I heard 27, is that right?" and stores the number
only on a yes. Up to the limit nothing changes.

Run with `python -m pytest tests/test_counts.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "counts-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import converse as cv  # noqa: E402
import policy  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def test_the_threshold_comes_from_the_policy_file():
    assert cv.COUNT_READ_BACK == policy.POLICY["count_read_back_above"] == 15


@pytest.mark.parametrize("field", ["other_loans_count", "past_loans"])
@pytest.mark.parametrize("said, verdict", [
    ("15", ("ok", 15)), ("3", ("ok", 3)), ("koi nahi", ("ok", 0)),
    ("16", ("confirm", 16, "number")), ("27", ("confirm", 27, "number")),
    ("27 loans", ("confirm", 27, "number")), ("27 loan hain", ("confirm", 27, "number")),
    ("27 लोन हैं", ("confirm", 27, "number")), ("40", ("confirm", 40, "number")),
])
def test_counts_above_the_threshold_need_a_read_back(field, said, verdict):
    s, _ = cv.start("hi")
    assert cv.check(s, field, said, said) == verdict


@pytest.fixture
def call(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}

    def new(lang):
        first = c.post("/v1/converse", headers=h, json={"language": lang}).json()

        def say(text="", action=""):
            return c.post("/v1/converse", headers=h, json={"session_id": first["session_id"], "text": text,
                                                           "action": action}).json()
        return say
    return new


@pytest.mark.parametrize("lang, answers, count, yes, no", [
    ("hi", ["2 lakh", "2 saal", "40 hazaar"], "27", "haan", "nahi"),
    ("en", ["2 lakh", "2 years", "40 thousand"], "27 loans", "yes", "no"),
    ("hi", ["2 लाख", "2 साल", "40 हज़ार"], "27 लोन हैं", "हाँ", "नहीं"),
], ids=["hinglish", "english", "devanagari"])
def test_a_large_loan_count_is_read_back_in_the_call(call, lang, answers, count, yes, no):
    say = call(lang)
    for a in answers:
        t = say(a)
    assert t["asking"] == "other_loans_count", t
    t = say(count)
    assert "other_loans_count" not in t["answers"] and t["pending"], t   # not stored yet
    assert "27" in t["reply"], t["reply"]
    stored = say(yes)
    assert stored["answers"]["other_loans_count"] == 27, stored

    say = call(lang)                                                     # the same call, answering "no"
    for a in answers:
        say(a)
    say(count)
    t = say(no)
    assert "other_loans_count" not in t["answers"] and t["asking"] == "other_loans_count", t
    t = say("2")
    assert t["answers"]["other_loans_count"] == 2, t


def test_an_ordinary_count_is_stored_without_a_read_back(call):
    say = call("hi")
    for a in ["2 lakh", "2 saal", "40 hazaar"]:
        say(a)
    t = say("3")
    assert t["answers"]["other_loans_count"] == 3 and not t["pending"], t
