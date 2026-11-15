"""Seeded speech-to-text errors (tests/seeded_errors.json, src/bench_seeded_errors.py).

The case file keeps a dev half and a held-out half of every kind; the committed report is exactly what the scorer
produces today; the figures quoted in docs/decisions.md are the report's; and each check added for these mistakes
does what it says without touching ordinary answers.

Run with `python -m pytest tests/test_seeded_errors.py`.
"""
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "seeded-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import converse as cv  # noqa: E402
import policy  # noqa: E402

DATA = json.loads((ROOT / "tests" / "seeded_errors.json").read_text(encoding="utf-8"))
REPORT = json.loads((ROOT / "reports" / "seeded_errors.json").read_text(encoding="utf-8"))
KINDS = ("teen_ty", "hindi_soundalike", "lakh_hazaar", "dropped_zero", "split_number")


def test_every_kind_has_a_dev_half_and_a_held_out_half():
    cases = DATA["cases"]
    assert len({c["id"] for c in cases}) == len(cases) == 80
    for kind in KINDS + ("control",):
        split = Counter(c["split"] for c in cases if c["kind"] == kind)
        assert split["dev"] == split["heldout"] > 0, (kind, split)
    for c in cases:
        if c["kind"] == "control":
            assert c["heard"] == c["meant"], c["id"]
        else:
            assert c["heard"] != c["meant"] and c["kind"] in KINDS, c["id"]
    assert "never used to tune" in DATA["split"]


def test_the_committed_report_is_what_the_scorer_produces_now(monkeypatch):
    import bench_seeded_errors as bench
    for name in ("ASK_LOAN_PURPOSE", "SHORT_CALL", "ASK_HISTORY"):   # the scorer sets these; put them back after
        monkeypatch.setattr(cv, name, getattr(cv, name))
    now = bench.score()
    assert now["splits"] == REPORT["splits"]
    assert [(r["id"], r["outcome"]) for r in now["rows"]] == [(r["id"], r["outcome"]) for r in REPORT["rows"]]


def test_the_figures_in_the_decisions_doc_are_the_reports():
    doc = (ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    dev, held = REPORT["splits"]["dev"], REPORT["splits"]["heldout"]
    assert f"after, {dev['detected']}/{dev['error_cases']} on dev\nand {held['detected']}/{held['error_cases']} on held-out" in doc
    assert (f"Clean answers questioned: {dev['false_flags']}/{dev['controls']} on dev, "
            f"{held['false_flags']}/{held['controls']} on held-out") in doc
    assert held["detected"] > 9 and dev["wrong"] == held["wrong"] == 0   # better than the baseline; no control misread


def session(**answers):
    s, _ = cv.start("hi")
    for k, v in answers.items():
        cv._set(s, k, v, str(v))
    return s


@pytest.mark.parametrize("field, said, verdict", [
    # sound-alike Hindi numbers are read back, like the English -teen / -ty words
    ("monthly_income", "pachaas hazaar", ("confirm", 50000, "number")),
    ("loan_amount", "saat hazaar", ("confirm", 7000, "number")),
    ("monthly_income", "पचास हज़ार", ("confirm", 50000, "number")),
    ("tenure_months", "pandrah mahine", ("confirm", 15, "number")),
    ("tenure_months", "thirteen months", ("confirm", 13, "number")),
    ("age", "nineteen", ("confirm", 19, "number")),
    ("age", "pachees saal", ("confirm", 25, "number")),
    # a figure heard in pieces is put back together and read back
    ("loan_amount", "1 50,000", ("confirm", 150000, "number")),
    ("loan_amount", "2 50 000 chahiye", ("confirm", 250000, "number")),
    ("other_loans_emi", "4 500", ("confirm", 4500, "number")),
    # an amount too small to be likely
    ("loan_amount", "5000", ("confirm", 5000, "number")),
    ("monthly_income", "2500", ("confirm", 2500, "number")),
    ("other_loans_emi", "EMI 250 hai", ("confirm", 250, "number")),
    # ordinary answers are stored as before
    ("loan_amount", "2 lakh", ("ok", 200000)), ("loan_amount", "10000", ("ok", 10000)),
    ("monthly_income", "30 hazaar", ("ok", 30000)), ("monthly_income", "5000", ("ok", 5000)),
    ("other_loans_emi", "3000", ("ok", 3000)), ("other_loans_emi", "500", ("ok", 500)),
    ("tenure_months", "2 saal", ("ok", 24)), ("tenure_months", "18 mahine", ("ok", 18)),
    ("loan_amount", "1 lakh 50 hazaar", ("ok", 150000)), ("loan_amount", "2 saal ke liye 3 lakh", ("ok", 300000)),
])
def test_what_is_read_back_and_what_is_not(field, said, verdict):
    s = session(loan_amount=100000) if field != "loan_amount" else session()
    assert cv.check(s, field, said, said) == verdict


def test_a_debt_smaller_than_one_emi_is_read_back():
    s = session(loan_amount=100000, monthly_income=30000, other_loans_count=1, other_loans_emi=4000)
    assert cv.check(s, "other_loans_outstanding", "2 hazaar baaki hai", "2 hazaar baaki hai") == ("confirm", 2000, "number")
    assert cv.check(s, "other_loans_outstanding", "40 hazaar", "40 hazaar") == ("ok", 40000)


def test_the_low_thresholds_come_from_the_policy_file():
    assert cv.READ_BACK_BELOW == policy.POLICY["read_back_below"] == {
        "loan_amount": 10000, "monthly_income": 5000, "other_loans_emi": 500, "other_loans_outstanding": None}


def test_the_evaluation_lab_gets_both_halves():
    import evaluation
    seeded = evaluation.measurements()["seeded_errors"]
    assert seeded["source"] == "reports/seeded_errors.json" and set(seeded["splits"]) == {"dev", "heldout"}
    assert seeded["splits"]["heldout"]["detected"] == REPORT["splits"]["heldout"]["detected"]
