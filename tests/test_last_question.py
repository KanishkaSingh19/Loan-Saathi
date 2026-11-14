""""Last question" is said only when it is one.

"Aur aakhri sawaal" / "And lastly" used to be part of the age question, but under the short call four or five
questions can follow it. Saathi now says it only when the state machine expects no further question: nothing
else is open, and the answer can't open a follow-up.

Checked on the three demo applicants (src/demo_applicants.py), the dashboard's demo callers and the twelve
study personas (src/call_scripts.py), in the full order and the short call, with the purpose question on.

Run with `python -m pytest tests/test_last_question.py`.
"""
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "last-question-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import call_scripts  # noqa: E402
import converse as cv  # noqa: E402
import demo_applicants  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

LAST = re.compile(r"aakhri|lastly|last question", re.I)
WORK = {"Sales staff": "private company me sales", "Laborers": "construction mazdoor", None: "kirana ki dukaan"}
HOUSING = {"House / apartment": "apna ghar", "Rented apartment": "kiraye pe"}


def spoken(case):
    """A src/demo_applicants.py case (model inputs) as the answers a caller would give."""
    a = {"loan_purpose": "personal zaroorat", "loan_amount": str(case["loan_amount"]),
         "tenure_months": f"{case['tenure_months']} mahine", "monthly_income": str(case["monthly_income"]),
         "work": WORK[case.get("occupation")], "years_in_work": f"{case['years_employed']} saal",
         "other_loans_count": str(case.get("active_loans", 0)), "housing": HOUSING[case["housing"]],
         "age": str(case["age"])}
    if case.get("active_loans"):
        a.update(other_loans_emi="2000", other_loans_outstanding=str(case["active_loans_outstanding"]),
                 past_loans=str(case["active_loans"] + 1))
    return a


CALLERS = {**{f"scored: {k}": spoken(v) for k, v in demo_applicants.CASES.items()},
           **call_scripts.DEMO, **call_scripts.PERSONAS}


def questions(monkeypatch, answers, short, lang="hi"):
    """[(field asked, Saathi's question)] for one whole call, to the read-back."""
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "ASK_HISTORY", True)
    monkeypatch.setattr(cv, "SHORT_CALL", short)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
    t = c.post("/v1/converse", headers=h, json={"language": lang}).json()
    sid, asked = t["session_id"], []
    for _ in range(60):
        if t["state"] != cv.COLLECTING:
            break
        if t.get("pending"):
            say, action = "Haan", "yes"
        else:
            asked.append((t["asking"], t["reply"]))
            say, action = answers.get(t["asking"]) or call_scripts.DEFAULTS.get(t["asking"], "nahi"), ""
        t = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": say, "action": action}).json()
    assert t["state"] == cv.VERIFYING, t
    return asked


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_last_is_said_only_for_the_final_question(monkeypatch, name):
    for short in (False, True):
        asked = questions(monkeypatch, CALLERS[name], short)
        said_last = [i for i, (_, reply) in enumerate(asked) if LAST.search(reply)]
        assert all(i == len(asked) - 1 for i in said_last), (name, short, [asked[i] for i in said_last])
        if not short:  # the full order always ends on the age question, with nothing left to ask
            assert asked[-1][0] == "age" and said_last == [len(asked) - 1], (name, asked[-1])


def test_the_short_call_asks_age_before_other_questions_without_calling_it_last(monkeypatch):
    # The bug: under the short call the age question can come early, and it used to say "aakhri sawaal".
    early = 0
    for name, answers in CALLERS.items():
        asked = questions(monkeypatch, answers, True)
        fields = [k for k, _ in asked]
        if "age" in fields and fields.index("age") < len(fields) - 1:
            early += 1
            assert not LAST.search(asked[fields.index("age")][1]), (name, asked[fields.index("age")])
    assert early, "no caller here gets the age question early; the regression isn't exercised"


def test_last_is_said_in_english_too(monkeypatch):
    asked = questions(monkeypatch, call_scripts.PERSONAS["P03"], False, lang="en")
    assert asked[-1][0] == "age" and asked[-1][1].startswith("And lastly, "), asked[-1]
    assert not any(LAST.search(reply) for _, reply in asked[:-1])


def test_a_question_that_can_open_a_follow_up_is_never_called_last(monkeypatch):
    # "How many loans have you taken?" can lead to the lateness questions, so it is not the last even when it is
    # the only one open.
    s, _ = cv.start("hi")
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", False)
    for k, v in {"loan_amount": 100000, "tenure_months": 24, "monthly_income": 30000, "work": "driver",
                 "years_in_work": 5, "other_loans_count": 0, "ever_refused": 0, "housing": "rent", "age": 30}.items():
        cv._set(s, k, v, str(v))
    assert cv.next_field(s) == "past_loans" and not cv.is_last_question(s, "past_loans")
    assert not LAST.search(cv._question(s, "past_loans"))
    cv._set(s, "past_loans", 0, "0")
    cv._unset(s, "age")
    assert cv.next_field(s) == "age" and cv.is_last_question(s, "age")
    assert cv._question(s, "age") == "Aur aakhri sawaal, aapki umar kitni hai?"


def test_an_llm_question_that_says_last_too_early_is_not_used(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", False)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "fake-key")

    async def fake(api_key, model, system, user, schema):
        return {"answers": [{"field": "loan_amount", "value": "200000", "quote": "2 lakh"}],
                "asking": "tenure_months", "reply": "Aur aakhri sawaal, yeh loan kitne mahine mein chukayenge?"}
    monkeypatch.setattr(cv, "_gemini", fake)
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
    sid = c.post("/v1/converse", headers=h, json={"language": "hi"}).json()["session_id"]
    t = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": "2 lakh chahiye"}).json()
    assert t["asking"] == "tenure_months" and not LAST.search(t["reply"]), t["reply"]
