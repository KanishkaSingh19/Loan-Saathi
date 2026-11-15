"""Build the landing page's example call: dashboard/src/exampleCall.json.

    python -I -X utf8 scripts/build_example_call.py            # write the file
    python -I -X utf8 scripts/build_example_call.py --check    # exit 1 if the committed file is out of date

One demo applicant (src/call_scripts.py) goes through the real conversation code, with no LLM and no speech
service: every question, the read-back, the result with its explanation, and one what-if from the simulator. The
dashboard bundles the file and replays it, so "Hear an example call" needs no API, no keys and no network.
Everything in it is what Saathi's own code said and calculated for this made-up caller; nothing is hand-written.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.update(WEBHOOK_KEY="example-call-key", DATABASE_URL="", GEMINI_API_KEY="", GROQ_DISABLED="1",
                  ADVISOR_WEBHOOK_URL="", DB_PATH=str(Path(tempfile.mkdtemp()) / "example.db"),
                  ASK_LOAN_PURPOSE="1", SHORT_CALL="1", PURPOSE_FIRST="1")

OUT = ROOT / "dashboard" / "src" / "exampleCall.json"
CALLER = "Demo: asks too much"
WHAT_IF = "agar 1 lakh loon toh?"
LABEL = "Example — not your result"


def build():
    import call_scripts
    import converse as cv
    import server
    from fastapi.testclient import TestClient

    cv.ASK_LOAN_PURPOSE = cv.SHORT_CALL = cv.PURPOSE_FIRST = cv.ASK_HISTORY = True
    server.GEMINI_API_KEY = server.GROQ_API_KEY = ""
    answers = call_scripts.DEMO[CALLER]
    c = TestClient(server.app)
    h = {"X-Webhook-Key": "example-call-key"}
    t = c.post("/v1/converse", headers=h, json={"language": "hi", "consent": False}).json()
    sid = t["session_id"]

    def snapshot(t):
        return {"fields": {k: {"value": f["value"], "status": f["status"]} for k, f in t["fields"].items()},
                "asking": t["asking"], "progress": t["progress"], "state": t["state"], "stage": t["stage"]}

    turns = [{"who": "saathi", "text": t["reply"], **snapshot(t)}]
    for _ in range(60):
        if t["state"] == cv.RESULT or t["done"]:
            break
        if t["state"] == cv.VERIFYING:
            say, action = "Haan, sab sahi hai", "confirm"
        elif t.get("pending"):
            say, action = "Haan", "yes"
        else:
            say, action = answers.get(t["asking"]) or call_scripts.DEFAULTS.get(t["asking"], "nahi"), ""
        turns.append({"who": "caller", "text": say})
        t = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": say, "action": action}).json()
        turns.append({"who": "saathi", "text": t["reply"], **snapshot(t)})
    if t["state"] != cv.RESULT:
        raise SystemExit(f"the example call did not reach a result: {t['state']}")
    result = t["result"]
    turns[-1]["result"] = True
    turns.append({"who": "caller", "text": WHAT_IF})
    w = c.post("/v1/converse", headers=h, json={"session_id": sid, "text": WHAT_IF}).json()
    if not w.get("simulation"):
        raise SystemExit("the example what-if did not produce a simulation")
    turns.append({"who": "saathi", "text": w["reply"], **snapshot(w), "simulation": True})
    sim = w["simulation"]["simulation"]
    keep = ("decision", "risk_band", "offer_amount", "offer_amount_text", "offer_emi_range_text", "tenure_months",
            "documents", "documents_note", "assessment")
    return {
        "label": LABEL, "language": "hi", "caller": CALLER,
        "note": "A made-up caller. Every line and number below was produced by Saathi's own code for these answers.",
        "turns": turns,
        "result": {k: result[k] for k in keep},
        "what_if": {"asked": WHAT_IF, "label": sim["label"], "loan_amount_text": sim["loan_amount"]["text"],
                    "tenure_text": sim["tenure"]["text"], "emi_text": sim["emi"]["text"],
                    "status_text": sim["status_text"], "emi_share": sim.get("emi_share"),
                    "risk_text": (sim.get("risk") or {}).get("text")},
    }


def render(data):
    return json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    text = render(build())
    if "--check" in sys.argv:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("exampleCall.json is up to date" if same else "exampleCall.json is OUT OF DATE: run this script")
        raise SystemExit(0 if same else 1)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(text):,} bytes")
