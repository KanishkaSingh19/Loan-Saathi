"""Evidence on the result.

Each reason under "Why did I get this result?" carries the rule or model factor behind it and, in a web call, the
words the caller actually said for the answers it used. "All N numbers checked" is a real check: every figure the
result shows is recomputed from the applicant inputs and the policy and compared, and N is the number of
comparisons made. A wrong figure fails the check, and the screen then says nothing.

Run with `python -m pytest tests/test_evidence.py`.
"""
import copy
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "evidence-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import assessment  # noqa: E402
import call_scripts  # noqa: E402
import converse as cv  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

CALLERS = {**call_scripts.DEMO, **call_scripts.PERSONAS}


def finish(monkeypatch, answers, lang="hi"):
    """One whole call to the result: (the last turn, the session)."""
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "ASK_HISTORY", True)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    c = TestClient(server.app)
    h = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
    t = c.post("/v1/converse", headers=h, json={"language": lang}).json()
    sid = t["session_id"]
    for _ in range(60):
        if t["state"] == cv.RESULT or t["done"]:
            break
        if t["state"] == cv.VERIFYING:
            say, action = "Haan, sab sahi hai", "confirm"
        elif t.get("pending"):
            say, action = "Haan", "yes"
        else:
            say, action = answers.get(t["asking"]) or call_scripts.DEFAULTS.get(t["asking"], "nahi"), ""
        t = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": say, "action": action}).json()
    assert t["state"] == cv.RESULT and t["result"]["assessment"], t["state"]
    return t, cv.SESSIONS[sid]


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_every_reason_names_its_rule_or_factor_and_quotes_the_caller(monkeypatch, name):
    t, s = finish(monkeypatch, CALLERS[name])
    why = t["result"]["assessment"]["why"]
    items = why["helping"] + why["risk"]
    assert items
    for item in items:
        assert item["basis"].startswith(("Affordability rule:", "Debt rule:", "Risk model factor:")), item
        assert (item["source"] == "model") == item["basis"].startswith("Risk model factor:"), item
        for q in item["quotes"]:
            # A quote is the caller's own words for an answer they confirmed, never invented text.
            assert q["field"] in item["uses"] and q["said"] == s["said"][q["field"]], q
            assert s["status"][q["field"]] == "confirmed" and q["label"] == cv.TITLES[q["field"]], q
        if item["source"] == "rules":
            assert "monthly_income" in {q["field"] for q in item["quotes"]}, item   # both rules use income
    rule = next(i for i in items if i["basis"].startswith("Affordability rule:"))
    assert "within 50% of your monthly income" in rule["basis"]


@pytest.mark.parametrize("name", sorted(CALLERS))
def test_the_number_check_passes_and_counts_what_it_compared(monkeypatch, name):
    t, s = finish(monkeypatch, CALLERS[name])
    check = t["result"]["assessment"]["numbers_check"]
    assert check["passed"] and check["mismatches"] == [] and check["against_answers"], check
    assert check["checked"] >= 11, check   # nine rule figures and at least income and loan against the answers
    again = assessment.check_numbers(t["result"], s["applicant"], s["answers"])
    assert again == check


def test_a_wrong_figure_fails_the_check(monkeypatch):
    t, s = finish(monkeypatch, CALLERS["P02"])
    for path, name in ((("picture", "new_emi", "value"), "New EMI"),
                       (("picture", "remaining_income", "value"), "Income left"),
                       (("affordability", "value"), "Room for a new EMI"),
                       (("picture", "monthly_income", "value"), "Monthly income")):
        result = copy.deepcopy(t["result"])
        node = result["assessment"]
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] += 7
        check = assessment.check_numbers(result, s["applicant"], s["answers"])
        assert not check["passed"] and name in " ".join(check["mismatches"]), (name, check)
    result = copy.deepcopy(t["result"])                      # an answer the figures no longer match
    check = assessment.check_numbers(result, s["applicant"], {**s["answers"], "monthly_income": 99000})
    assert not check["passed"] and "Monthly income (your answer)" in check["mismatches"], check


def test_the_webhook_result_is_checked_against_the_rules_only():
    c = TestClient(server.app)
    r = c.post("/v1/prescreen", headers={"X-Webhook-Key": os.environ["WEBHOOK_KEY"]},
               json={"loan_amount": "1 lakh", "monthly_income": "40000", "tenure_months": "24"}).json()
    check = r["assessment"]["numbers_check"]
    assert check["passed"] and not check["against_answers"] and check["checked"] >= 9, check
    for item in r["assessment"]["why"]["helping"] + r["assessment"]["why"]["risk"]:
        assert item["basis"] and "quotes" not in item   # no call, so no caller's words to quote


def test_a_result_without_figures_is_never_reported_as_checked():
    assert assessment.check_numbers({"assessment": None}, {})["passed"] is False
    assert assessment.check_numbers({"assessment": {"status": "paused"}}, {})["checked"] == 0
