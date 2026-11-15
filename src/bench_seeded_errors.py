"""Seeded speech-to-text errors: are wrong values caught, and are clean answers left alone?

    python -I -X utf8 src/bench_seeded_errors.py             # score tests/seeded_errors.json -> reports/

Each case is one answer to one question, through the real /v1/converse (parser only, no LLM), with the earlier
answers the case names already given. What Saathi HEARD is typed in; what the caller MEANT is the truth.

An error case ends one of three ways:
    caught     Saathi did not store the wrong value on its own: it read the number back, asked which of two
               amounts was meant, or refused it with a reason and asked again.
    recovered  the value stored is what the caller meant (the parser read the garbled form correctly).
    silent     the wrong value was stored without a question. The caller would only see it on the final
               "here's what I understood" card.
Detection rate = (caught + recovered) / error cases.
A clean control is a false flag when Saathi questions or refuses it, and wrong when it stores another value.

Reported for the dev half and the held-out half separately (the held-out half is never tuned on).
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
# setdefault, not update: a test may import this after the server is configured with its own key and database.
os.environ.setdefault("WEBHOOK_KEY", "seeded-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "seeded.db"))
os.environ.update(DATABASE_URL="", GEMINI_API_KEY="", GROQ_DISABLED="1", ADVISOR_WEBHOOK_URL="", TTS_CACHE="0")

CASES = ROOT / "tests" / "seeded_errors.json"
OUT = ROOT / "reports" / "seeded_errors.json"


def run_case(client, cv, case, H):
    """One case -> "caught" | "recovered" | "silent" (errors), "clean" | "false_flag" | "wrong" (controls)."""
    t = client.post("/v1/converse", headers=H, json={"language": "hi", "consent": False}).json()
    s = cv.SESSIONS[t["session_id"]]
    for k, v in case["context"].items():
        cv._set(s, k, v, str(v))
    s["asking"] = case["field"]
    s["changed"] = set()
    t = client.post("/v1/converse", headers=H, json={"session_id": t["session_id"], "text": case["heard"]}).json()
    stored = t["answers"].get(case["field"])
    questioned = bool(t["pending"]) or stored is None
    right = stored is not None and abs(float(stored) - float(case["meant_value"])) <= 0.5
    if case["kind"] == "control":
        return "false_flag" if questioned else "clean" if right else "wrong"
    return "caught" if questioned else "recovered" if right else "silent"


def score(cases=None):
    """The report dict (no timestamp): per split, per kind, and every case's outcome."""
    import converse as cv
    import server
    from fastapi.testclient import TestClient

    cv.ASK_LOAN_PURPOSE, cv.SHORT_CALL, cv.ASK_HISTORY = False, False, True
    server.GEMINI_API_KEY = server.GROQ_API_KEY = ""
    data = json.loads(CASES.read_text(encoding="utf-8"))
    cases = cases or data["cases"]
    client = TestClient(server.app)
    key = {"X-Webhook-Key": server.WEBHOOK_KEY}
    rows = [{**{k: c[k] for k in ("id", "kind", "split", "field", "meant", "heard")},
             "outcome": run_case(client, cv, c, key)}
            for c in cases]
    out = {"method": __doc__.strip().split("\n\n")[1], "source": "tests/seeded_errors.json", "splits": {}}
    for split in ("dev", "heldout"):
        part = [r for r in rows if r["split"] == split]
        errors = [r for r in part if r["kind"] != "control"]
        controls = [r for r in part if r["kind"] == "control"]

        def count(group, outcome):
            return sum(1 for r in group if r["outcome"] == outcome)
        by_kind = {}
        for kind in sorted({r["kind"] for r in errors}):
            g = [r for r in errors if r["kind"] == kind]
            by_kind[kind] = {"cases": len(g), "caught": count(g, "caught"), "recovered": count(g, "recovered"),
                             "silent": count(g, "silent")}
        detected = count(errors, "caught") + count(errors, "recovered")
        out["splits"][split] = {
            "error_cases": len(errors), "caught": count(errors, "caught"), "recovered": count(errors, "recovered"),
            "silent": count(errors, "silent"), "detected": detected,
            "detection_rate": round(detected / len(errors), 3) if errors else None,
            "controls": len(controls), "false_flags": count(controls, "false_flag"), "wrong": count(controls, "wrong"),
            "false_flag_rate": round(count(controls, "false_flag") / len(controls), 3) if controls else None,
            "by_kind": by_kind,
        }
    out["rows"] = rows
    return out


def main():
    report = {"ts": time.time(), **score()}
    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for split, r in report["splits"].items():
        print(f"{split:8} detected {r['detected']}/{r['error_cases']} ({r['detection_rate']:.0%}): caught "
              f"{r['caught']}, recovered {r['recovered']}, silent {r['silent']} | false flags {r['false_flags']}/"
              f"{r['controls']} ({r['false_flag_rate']:.0%}), wrong controls {r['wrong']}")
        for kind, k in r["by_kind"].items():
            print(f"    {kind:17} caught {k['caught']}, recovered {k['recovered']}, silent {k['silent']} of {k['cases']}")


if __name__ == "__main__":
    main()
