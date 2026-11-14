"""How long a call is, and whether the short call changes any decision.

    python -I -X utf8 src/bench_call_length.py            # demo applicants + personas + a seeded random sweep

Each applicant answers whatever Saathi asks, one field per turn, through the real /v1/converse (parser only,
no LLM), and confirms the read-back. The same applicant runs twice: the full fixed question order
(SHORT_CALL off) and the short call (rule questions first; model-only questions only while an answer could
still move the risk band). Counted: caller turns until the result, including the confirmation. Compared:
decision, risk band and offer. Results go to reports/call_length.json.

Question order: the short call also runs with the purpose asked first and with the amount asked first (purpose
second), for callers who answer what is asked and for callers who open with the amount whatever is asked
("3 lakh chahiye"). Reported under "question_order"; the order changes only if one is shorter with every
decision, band and offer unchanged.
"""
import json
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.update(WEBHOOK_KEY="len-key", DATABASE_URL="", DB_PATH=str(Path(tempfile.mkdtemp()) / "len.db"),
                  GEMINI_API_KEY="", GROQ_DISABLED="1", ADVISOR_WEBHOOK_URL="")

import converse as cv  # noqa: E402
from call_scripts import DEFAULTS, DEMO, PERSONAS  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

OUT = ROOT / "reports" / "call_length.json"
H = {"X-Webhook-Key": "len-key"}

# The scripted callers (demo applicants and study personas) live in src/call_scripts.py.


def random_applicants(n, seed=7):
    rng = random.Random(seed)
    out = {}
    for i in range(n):
        income = rng.choice([8000, 12000, 15000, 20000, 25000, 30000, 40000, 55000, 80000, 120000])
        loans = rng.choice([0, 0, 0, 1, 1, 2, 3])
        a = {"loan_purpose": rng.choice(["bike ke liye", "padhai", "dukaan ke liye", "ghar ki marammat", "shaadi"]),
             "loan_amount": str(rng.choice([25000, 50000, 100000, 150000, 200000, 300000, 500000, 800000])),
             "tenure_months": rng.choice(["1 saal", "2 saal", "3 saal", "5 saal"]),
             "monthly_income": str(income), "other_loans_count": str(loans),
             "work": rng.choice(cv.PROBES["work"]), "years_in_work": rng.choice(cv.PROBES["years_in_work"]),
             "housing": rng.choice(cv.PROBES["housing"]), "age": rng.choice(["22", "28", "35", "44", "55", "62"])}
        if loans:
            a["other_loans_emi"] = str(int(income * rng.choice([0.05, 0.15, 0.3, 0.45])))
            a["other_loans_outstanding"] = str(int(income * rng.choice([1, 4, 10, 20, 30])))
            a["past_loans"] = str(loans + rng.choice([0, 1, 3]))
        else:
            a["past_loans"] = rng.choice(["0", "0", "1", "3"])
        for k in ("ever_refused", "ever_late", "late_last_year", "late_over_month", "overdue_now"):
            a[k] = rng.choice(["nahi", "nahi", "nahi", "haan"])
        out[f"R{i:03d}"] = a
    return out


def run_call(c, answers, short, purpose_first=True, opens_with_amount=False):
    cv.SHORT_CALL = short
    cv.PURPOSE_FIRST = purpose_first
    t = c.post("/v1/converse", headers=H, json={"language": "hi"}).json()
    sid, turns, asked = t["session_id"], 0, []
    while turns < 60:
        if t["state"] == cv.RESULT or t["done"]:
            break
        if t["state"] == cv.VERIFYING:
            say, action = "Haan, sab sahi hai", "confirm"
        elif t.get("pending"):
            say, action = "Haan", "yes"
        else:
            k = t["asking"]
            asked.append(k)
            say, action = answers.get(k) or DEFAULTS.get(k, "nahi"), ""
            if opens_with_amount and turns == 0:
                say = f"{answers['loan_amount']} chahiye"  # the caller's first words, whatever was asked
        t = c.post("/v1/converse", headers=H, json={"session_id": sid, "text": say, "action": action}).json()
        turns += 1
    r = t.get("result") or {}
    return {"turns": turns, "asked": asked, "not_needed": t.get("not_needed", []), "state": t["state"],
            "decision": r.get("decision"), "band": r.get("risk_band"), "offer": r.get("offer_amount"),
            "risk_percent": r.get("risk_percent")}


def main():
    c = TestClient(server.app)
    groups = {"demo": DEMO, "personas": PERSONAS, "random": random_applicants(200)}
    rows, summary = [], {}
    for group, people in groups.items():
        full_t, short_t, same_dec, same_band, same_offer = [], [], 0, 0, 0
        for name, answers in people.items():
            full, short = run_call(c, answers, False), run_call(c, answers, True)
            full_t.append(full["turns"])
            short_t.append(short["turns"])
            same_dec += full["decision"] == short["decision"]
            same_band += full["band"] == short["band"]
            same_offer += full["offer"] == short["offer"]
            rows.append({"group": group, "name": name, "full": full, "short": short})
        n = len(people)
        summary[group] = {"applicants": n, "full_turns_median": statistics.median(full_t),
                          "short_turns_median": statistics.median(short_t),
                          "full_turns_mean": round(statistics.mean(full_t), 2),
                          "short_turns_mean": round(statistics.mean(short_t), 2),
                          "same_decision": same_dec, "same_band": same_band, "same_offer": same_offer}
        print(f"{group:9} n={n:3}  turns full {statistics.median(full_t)} -> short {statistics.median(short_t)} "
              f"(mean {statistics.mean(full_t):.1f} -> {statistics.mean(short_t):.1f}); same decision {same_dec}/{n}, "
              f"band {same_band}/{n}, offer {same_offer}/{n}", flush=True)
    # Purpose first vs amount first, short call, two kinds of caller.
    order = {}
    everyone = {name: a for people in groups.values() for name, a in people.items()}
    for style, opens in (("answers_what_is_asked", False), ("opens_with_the_amount", True)):
        first_t, second_t, same = [], [], 0
        for answers in everyone.values():
            a = run_call(c, answers, True, purpose_first=True, opens_with_amount=opens)
            b = run_call(c, answers, True, purpose_first=False, opens_with_amount=opens)
            first_t.append(a["turns"])
            second_t.append(b["turns"])
            same += (a["decision"], a["band"], a["offer"]) == (b["decision"], b["band"], b["offer"])
        order[style] = {"applicants": len(everyone), "purpose_first_turns_mean": round(statistics.mean(first_t), 2),
                        "amount_first_turns_mean": round(statistics.mean(second_t), 2),
                        "same_decision_band_offer": same}
        print(f"order / {style}: purpose first {statistics.mean(first_t):.2f} turns, amount first "
              f"{statistics.mean(second_t):.2f}; same decision, band and offer {same}/{len(everyone)}", flush=True)
    cv.SHORT_CALL = True
    cv.PURPOSE_FIRST = True
    diffs = [r for r in rows if r["full"]["decision"] != r["short"]["decision"]]
    for r in diffs[:10]:
        print("DIFF", r["name"], r["full"]["decision"], "->", r["short"]["decision"], "not asked:",
              r["short"]["not_needed"])
    OUT.write_text(json.dumps({"ts": time.time(), "method": __doc__.strip().split("\n\n")[1], "summary": summary,
                               "question_order": order, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
