"""The landing page's example call is a recorded run of the real conversation code.

dashboard/src/exampleCall.json must be exactly what scripts/build_example_call.py produces today, so the example
can never show a line or a number Saathi would not actually say. It is labelled, it is a whole call (questions,
read-back, result, explanation, what-if), and replaying it needs no server: the dashboard imports the file.

Run with `python -m pytest tests/test_example_call.py`.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "dashboard" / "src" / "exampleCall.json").read_text(encoding="utf-8"))
COMPONENT = (ROOT / "dashboard" / "src" / "components" / "ExampleCall.jsx").read_text(encoding="utf-8")


def test_the_committed_example_is_what_the_code_produces_now():
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", "-W", "ignore", "scripts/build_example_call.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-400:] + r.stderr[-800:]


def test_it_is_labelled_and_is_a_whole_call():
    assert DATA["label"] == "Example — not your result"
    states = [t.get("state") for t in DATA["turns"] if t["who"] == "saathi"]
    assert states[0] == "COLLECTING_PROFILE" and "VERIFYING_INFORMATION" in states and "SHOWING_RESULT" in states
    assert any(t.get("simulation") for t in DATA["turns"]) and "not a lender offer" in DATA["what_if"]["label"]
    why = DATA["result"]["assessment"]["why"]
    assert all(i["basis"] for i in why["helping"] + why["risk"])
    assert DATA["result"]["assessment"]["numbers_check"]["passed"] is True
    # Nothing in the example was assessed before the caller confirmed.
    confirm = next(i for i, t in enumerate(DATA["turns"]) if t.get("state") == "VERIFYING_INFORMATION")
    assert not any(t.get("result") for t in DATA["turns"][:confirm + 1])


def test_it_never_claims_an_approval():
    spoken = " ".join(t["text"] for t in DATA["turns"]).lower()
    for word in ("approved", "sanctioned", "guaranteed", "manzoor"):
        assert word not in spoken, word
    assert "final approval nahi" in spoken


def test_replaying_it_calls_no_server():
    assert 'import data from "../exampleCall.json"' in COMPONENT
    for banned in ("fetch(", "converse(", "speak(", "transcribe(", "apiKey", "WebSocket"):
        assert banned not in COMPONENT, banned
    assert "example />" in COMPONENT          # the assessment is rendered in example mode: no Listen button
    assert COMPONENT.count("EXAMPLE_LABEL") >= 4   # the banner, the result card and the assessment are labelled
