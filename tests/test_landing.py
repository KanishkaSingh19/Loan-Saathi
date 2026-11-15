"""The landing page's starter chips and its claims.

A chip ("Driver", "₹1 lakh") starts the call with its words as the caller's first answer. Those words go through
the same validation as speech, are stored "to confirm" (validated, never confirmed) and are read back with
everything else: a chip can't skip the confirmation or bypass a limit. Every chip the dashboard offers is
checked here, in both languages. The landing page's claims are checked against the code and the reports.

Run with `python -m pytest tests/test_landing.py`.
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "landing-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import converse as cv  # noqa: E402
import normalize as norm  # noqa: E402
import scoring  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

CONSTANTS = (ROOT / "dashboard" / "src" / "constants.js").read_text(encoding="utf-8")
SCREEN = (ROOT / "dashboard" / "src" / "components" / "CallScreen.jsx").read_text(encoding="utf-8")
H = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}


def chips():
    """[(field, label, hi words, en words)] exactly as the dashboard defines them."""
    block = CONSTANTS[CONSTANTS.index("export const START_CHIPS"):CONSTANTS.index("export function chipStart")]
    out, field = [], None
    for line in block.splitlines():
        m = re.match(r"\s*(work|loan_amount): \[", line)
        if m:
            field = m.group(1)
        c = re.search(r'label: "([^"]+)", hi: "([^"]+)", en: "([^"]+)"', line)
        if c:
            out.append((field, *c.groups()))
    return out


CHIPS = chips()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    c = TestClient(server.app)

    def post(**body):
        return c.post("/v1/converse", headers=H, json=body).json()
    return post


def test_the_dashboard_offers_the_chips_asked_for():
    assert [c[1] for c in CHIPS if c[0] == "work"] == ["Shop owner", "Driver", "Farmer", "Salaried", "Daily-wage"]
    assert [c[1] for c in CHIPS if c[0] == "loan_amount"] == ["₹50,000", "₹1 lakh", "₹3 lakh"]


@pytest.mark.parametrize("field, label, hi, en", CHIPS, ids=[c[1] for c in CHIPS])
@pytest.mark.parametrize("lang", ["hi", "en"])
def test_a_chip_is_stored_to_confirm_and_the_call_starts_as_usual(api, field, label, hi, en, lang):
    words = en if lang == "en" else hi
    t = api(language=lang, text=words, action=f"prefill:{field}")
    assert list(t["answers"]) == [field], t["answers"]
    assert t["fields"][field]["status"] == "validated" and t["fields"][field]["said"] == words, t["fields"]
    assert t["state"] == cv.COLLECTING and t["asking"] == "loan_purpose"          # the first question is still asked
    assert t["reply"].startswith(("Namaste!", "Hello!")) and "kis cheez ke liye" in t["reply"] or \
        "What is the loan for?" in t["reply"], t["reply"]
    if field == "loan_amount":
        expected = {"₹50,000": 50000, "₹1 lakh": 100000, "₹3 lakh": 300000}[label]
        assert t["answers"]["loan_amount"] == expected and scoring.inr(expected) in t["reply"]
    else:
        category = {"Shop owner": "self_employed", "Driver": "driver", "Farmer": "farmer", "Salaried": "salaried",
                    "Daily-wage": "daily"}[label]
        assert category in norm.work_category(t["answers"]["work"]).lower(), norm.work_category(t["answers"]["work"])


def test_a_chip_value_is_read_back_and_only_the_callers_yes_confirms_it(api):
    t = api(language="hi", text="Driver hoon", action="prefill:work")
    sid = t["session_id"]
    for said in ["bike ke liye", "80 hazaar", "2 saal", "35 hazaar", "koi loan nahi"]:
        t = api(session_id=sid, text=said)
    for _ in range(12):   # whatever else the short call asks
        if t["state"] != cv.COLLECTING:
            break
        t = api(session_id=sid, text={"years_in_work": "6 saal", "past_loans": "koi nahi", "housing": "kiraye pe",
                                      "age": "32"}.get(t["asking"], "nahi"))
    assert t["state"] == cv.VERIFYING and "Driver" in t["reply"], t["reply"]      # the chip's value is in the read-back
    assert t["fields"]["work"]["status"] == "validated"                           # still not confirmed
    t = api(session_id=sid, text="haan sab sahi hai", action="confirm")
    assert t["fields"]["work"]["status"] == "confirmed" and t["result"]


@pytest.mark.parametrize("field, words", [
    ("monthly_income", "40 hazaar"),       # not a chip field
    ("age", "30"),
    ("loan_amount", "500 crore"),          # refused by the same limit as speech
    ("loan_amount", "hmm"),
    ("work", "haan"),
    ("work", ""),
])
def test_a_chip_cannot_fill_other_fields_or_bypass_validation(api, field, words):
    t = api(language="hi", text=words, action=f"prefill:{field}")
    assert t["answers"] == {} and not t["pending"] and t["asking"] == "loan_purpose", t
    assert t["reply"].startswith("Namaste!") and t["reply"].endswith(cv.BY_KEY["loan_purpose"]["hi"])


def test_a_chip_amount_that_needs_a_second_look_is_read_back_first(api):
    t = api(language="hi", text="60 lakh", action="prefill:loan_amount")   # above the read-back threshold
    assert "loan_amount" not in t["answers"] and t["pending"]["field"] == "loan_amount", t
    assert "₹60,00,000" in t["reply"], t["reply"]


# ---- what the landing page says ----
def test_the_number_of_short_answers_comes_from_the_call_length_report():
    mean = json.loads((ROOT / "reports" / "call_length.json").read_text(encoding="utf-8"))["summary"]["random"][
        "short_turns_mean"]
    assert f"in about {round(mean)} short answers" in SCREEN


def test_the_trust_line_says_only_what_is_true():
    assert "Free · No sign-up · Your answers go to no one unless you ask for a loan advisor" in " ".join(SCREEN.split())
    assert "Nothing is shared with lenders" not in SCREEN      # an advisor case can be sent on (ADVISOR_WEBHOOK_URL)
    assert "const consent = false;" in SCREEN                  # nothing is stored until the caller says yes
    assert "minutes" not in SCREEN[SCREEN.index("hero-concrete"):SCREEN.index("landing-cta")]   # no unmeasured time


# ---- no borrower screen shows an empty section ----
def test_the_simulator_shows_a_hint_not_an_empty_card_before_a_what_if():
    # Found by rendering every borrower screen of a local call and listing sections with a heading and no body:
    # the simulator's "Alternative" card (383 px tall, empty) was the only one.
    sim = (ROOT / "dashboard" / "src" / "components" / "Simulator.jsx").read_text(encoding="utf-8")
    assert "alternative empty" not in sim and 'className="sim-hint"' in sim
