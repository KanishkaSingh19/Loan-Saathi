"""Question N of M, and "just two more questions".

M is what the state machine still expects for this caller: it can shrink as answers make questions unnecessary,
and N never passes it. Saathi says "Bas do sawaal aur" / "Just two more questions" once, when this question and
one more remain; the final question gets "last question" instead.

Run with `python -m pytest tests/test_progress.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "progress-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import call_scripts  # noqa: E402
import converse as cv  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

TWO = ("Bas do sawaal aur", "Just two more questions")
CALLERS = {**call_scripts.DEMO, **call_scripts.PERSONAS}


def run(monkeypatch, answers, short, lang="hi"):
    """Every question turn of one call: (field, reply, progress)."""
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "ASK_HISTORY", True)
    monkeypatch.setattr(cv, "SHORT_CALL", short)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
    t = c.post("/v1/converse", headers=h, json={"language": lang}).json()
    sid, turns = t["session_id"], []
    for _ in range(60):
        if t["state"] != cv.COLLECTING:
            break
        if t.get("pending"):
            say, action = "Haan", "yes"
        else:
            turns.append((t["asking"], t["reply"], t["progress"]))
            say, action = answers.get(t["asking"]) or call_scripts.DEFAULTS.get(t["asking"], "nahi"), ""
        t = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": say, "action": action}).json()
    assert t["state"] == cv.VERIFYING and t["progress"] is None, t   # no counter once the questions are over
    return turns


@pytest.mark.parametrize("name", sorted(CALLERS))
@pytest.mark.parametrize("short", [False, True], ids=["full", "short"])
def test_the_counter_counts_up_and_the_total_only_shrinks(monkeypatch, name, short):
    turns = run(monkeypatch, CALLERS[name], short)
    numbers = [p["number"] for _, _, p in turns]
    totals = [p["total"] for _, _, p in turns]
    assert numbers[0] == 1 and numbers == sorted(numbers) and len(set(numbers)) == len(numbers), numbers
    assert all(n <= m for n, m in zip(numbers, totals)), (numbers, totals)
    assert totals == sorted(totals, reverse=True), totals              # it never grows for these callers
    if not short:
        assert numbers[-1] == totals[-1]                               # the final question is "N of N"
    assert all(p["remaining"] == p["total"] - p["number"] + 1 for _, _, p in turns)


@pytest.mark.parametrize("name", sorted(CALLERS))
@pytest.mark.parametrize("short", [False, True], ids=["full", "short"])
def test_two_more_is_said_once_and_only_when_two_remain(monkeypatch, name, short):
    turns = run(monkeypatch, CALLERS[name], short)
    said = [i for i, (_, reply, _) in enumerate(turns) if any(x in reply for x in TWO)]
    assert len(said) <= 1, said
    for i in said:
        assert turns[i][2]["remaining"] == 2 and len(turns) - i <= 2, (name, turns[i], len(turns) - i)
    # Whenever a question was asked with exactly two remaining, that is where it was said.
    at_two = [i for i, (_, _, p) in enumerate(turns) if p["remaining"] == 2]
    assert said == at_two[:1], (name, said, at_two)


def test_the_full_order_says_two_more_then_last(monkeypatch):
    turns = run(monkeypatch, call_scripts.PERSONAS["P01"], False)
    assert turns[-2][0] == "housing" and turns[-2][1].startswith("Bas do sawaal aur. "), turns[-2]
    assert turns[-1][0] == "age" and "aakhri sawaal" in turns[-1][1], turns[-1]


def test_two_more_is_said_in_english(monkeypatch):
    turns = run(monkeypatch, call_scripts.PERSONAS["P03"], False, lang="en")
    assert turns[-2][1].startswith("Just two more questions. "), turns[-2]
    assert turns[0][2] == {"number": 1, "total": turns[0][2]["total"], "remaining": turns[0][2]["total"]}


def test_a_re_ask_does_not_say_two_more_again(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", False)
    s, _ = cv.start("hi")
    for k, v in {"loan_amount": 100000, "tenure_months": 24, "monthly_income": 30000, "work": "driver",
                 "years_in_work": 5, "other_loans_count": 0, "past_loans": 0, "ever_refused": 0}.items():
        cv._set(s, k, v, str(v))
    s["asking"] = "housing"
    assert cv._question(s, "housing").startswith("Bas do sawaal aur. ")
    assert not cv._question(s, "housing").startswith("Bas do sawaal aur. ")   # asked again: said only once
