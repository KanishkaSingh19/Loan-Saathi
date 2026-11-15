"""The result on WhatsApp, and the link back to it.

Only a caller who agreed to save their answers can send it. The message is a short summary with no approval
wording; the link opens the saved result and its simulator and stops working when the saved call is purged. The
phone number is never stored or logged: a salted hash limits repeats. WhatsApp itself is a fake here.

Run with `python -m pytest tests/test_result_share.py`.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "share-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import call_scripts  # noqa: E402
import converse as cv  # noqa: E402
import result_share  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PHONE = "98765 43210"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    monkeypatch.setattr(server, "PUBLIC_CALLS", True)
    monkeypatch.setattr(server, "PUBLIC_DASHBOARD_URL", "https://saathi.example")
    monkeypatch.setattr(server, "WHATSAPP_TOKEN", "")
    monkeypatch.setattr(server, "WHATSAPP_PHONE_NUMBER_ID", "")
    server._HITS.clear()
    yield
    server._HITS.clear()


def finished_call(client, consent=True, lang="hi", who="P02"):
    """A public call taken to its result: (session, the headers that prove this browser owns it)."""
    answers = call_scripts.PERSONAS[who]
    t = client.post("/v1/converse", json={"language": lang, "consent": consent}).json()
    mine = {"X-Call-Session": t["session_id"], "X-Call-Token": t["call_token"]}
    for _ in range(60):
        if t["state"] == cv.RESULT or t["done"]:
            break
        if t["state"] == cv.VERIFYING:
            say, action = "Haan, sab sahi hai", "confirm"
        elif t.get("pending"):
            say, action = "Haan", "yes"
        else:
            say, action = answers.get(t["asking"]) or call_scripts.DEFAULTS.get(t["asking"], "nahi"), ""
        t = client.post("/v1/converse", headers=mine, json={"session_id": t["session_id"], "text": say,
                                                            "action": action}).json()
    assert t["state"] == cv.RESULT, t["state"]
    return cv.SESSIONS[t["session_id"]], mine


@pytest.fixture
def whatsapp(monkeypatch):
    sent = []

    async def fake_send(client, body):
        sent.append(body)
        return True
    monkeypatch.setattr(server, "WHATSAPP_TOKEN", "fake-token")
    monkeypatch.setattr(server, "WHATSAPP_PHONE_NUMBER_ID", "1234567890")
    monkeypatch.setattr(server, "_wa_send", fake_send)
    return sent


# ---- the number ----
@pytest.mark.parametrize("raw, wa_id", [
    ("9876543210", "919876543210"), ("+91 98765 43210", "919876543210"), ("098765-43210", "919876543210"),
    ("91 9876543210", "919876543210"), ("6000000000", "916000000000"),
    ("12345", None), ("5876543210", None), ("98765432101", None), ("", None), ("phone", None),
])
def test_only_an_indian_mobile_number_is_accepted(raw, wa_id):
    assert result_share.normalize_phone(raw) == wa_id


# ---- the message ----
@pytest.mark.parametrize("who", ["P01", "P02", "P05", "P07"])
@pytest.mark.parametrize("lang", ["hi", "en"])
def test_the_message_is_a_short_summary_with_no_approval_wording(who, lang):
    c = TestClient(server.app)
    s, _ = finished_call(c, lang=lang, who=who)
    text = result_share.message(s["result"], "https://saathi.example/?result=abc", lang, 30)
    assert len(text) < 900 and text.count("\n") <= 6
    assert not result_share.BANNED.search(text)
    assert ("lender ka faisla nahi" in text) or ("not a lender's decision" in text)
    assert s["result"]["assessment"]["outcome"]["title"] in text                      # the status
    assert "https://saathi.example/?result=abc" in text and "30" in text              # the link and how long it lasts
    if s["result"]["assessment"]["affordability"]["value"] > 0:
        assert s["result"]["assessment"]["affordability"]["text"] in text             # the EMI they can afford
    if s["result"].get("offer_amount"):
        assert s["result"]["offer_emi_range_text"] in text                            # a range, never one figure


def test_a_message_that_would_claim_an_approval_is_refused():
    result = {"decision": "pre_approved", "assessment": {"outcome": {"title": "Loan approved"}}}
    with pytest.raises(ValueError):
        result_share.message(result, "https://x/?result=t", "en")


# ---- sending ----
def test_a_saved_result_is_sent_with_a_link_that_opens_it(whatsapp):
    c = TestClient(server.app)
    s, mine = finished_call(c)
    r = c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sent"] and out["configured"] and out["link"].startswith("https://saathi.example/?result=")
    assert 1 <= out["valid_days"] <= server.RETENTION_DAYS
    assert len(whatsapp) == 1 and whatsapp[0]["to"] == "919876543210"
    assert out["link"] in whatsapp[0]["text"]["body"] and not result_share.BANNED.search(whatsapp[0]["text"]["body"])
    token = out["link"].split("result=")[1]
    shared = c.get(f"/v1/shared/{token}")
    assert shared.status_code == 200, shared.text
    body = shared.json()
    assert body["result"]["assessment"]["outcome"] == s["result"]["assessment"]["outcome"]
    assert body["expires"] > time.time() and "Not a lender's decision" in body["label"]
    assert "details" not in body["result"] and "reply_hint" not in body["result"]     # nothing internal
    sim = c.post(f"/v1/shared/{token}/simulate", json={"loan_amount": 60000})
    assert sim.status_code == 200 and sim.json()["simulation"]["loan_amount"]["value"] == 60000
    assert "not a lender offer" in sim.json()["simulation"]["label"]


def test_the_phone_number_is_never_stored_or_logged(whatsapp, capsys):
    c = TestClient(server.app)
    s, mine = finished_call(c)
    out = c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE}).json()
    stored = json.dumps(server._run("SELECT id, payload FROM result_links", fetch=True))
    session = json.dumps(cv.export_session(s), ensure_ascii=False)
    for secret in ("9876543210", "919876543210", out["link"].split("result=")[1]):
        assert secret not in stored and secret not in session and secret not in capsys.readouterr().out
    assert result_share.phone_hash("919876543210", server.WEBHOOK_KEY) in stored      # only the salted hash
    assert result_share.phone_hash("919876543210", "another-salt") not in stored


def test_without_consent_to_save_nothing_is_sent(whatsapp):
    c = TestClient(server.app)
    s, mine = finished_call(c, consent=False)
    r = c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE})
    assert r.status_code == 409 and "saved" in r.json()["detail"] and whatsapp == []
    assert server._run("SELECT COUNT(*) FROM result_links WHERE payload LIKE ?", (f"%{s['prescreen_id']}%",),
                       fetch=True)[0][0] == 0


def test_it_needs_a_result_a_valid_number_and_the_callers_own_call(whatsapp):
    c = TestClient(server.app)
    t = c.post("/v1/converse", json={"language": "hi", "consent": True}).json()
    mine = {"X-Call-Session": t["session_id"], "X-Call-Token": t["call_token"]}
    assert c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE}).status_code == 409      # no result yet
    s, mine = finished_call(c)
    assert c.post("/v1/result/whatsapp", headers=mine, json={"phone": "12345678"}).status_code == 422
    assert c.post("/v1/result/whatsapp", json={"phone": PHONE}).status_code == 401                    # no call
    assert c.post("/v1/result/whatsapp", headers={"X-Webhook-Key": os.environ["WEBHOOK_KEY"]},
                  json={"phone": PHONE}).status_code == 400                                            # staff have no call
    assert whatsapp == []


def test_a_number_can_be_sent_a_result_only_a_few_times_a_day(whatsapp):
    c = TestClient(server.app)
    s, mine = finished_call(c)
    codes = [c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429] and len(whatsapp) == 3


def test_when_whatsapp_is_not_set_up_the_caller_gets_the_link_and_is_told():
    c = TestClient(server.app)
    s, mine = finished_call(c)
    out = c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE}).json()
    assert out["sent"] is False and out["configured"] is False and "nothing was sent" in out["note"]
    assert c.get(f"/v1/shared/{out['link'].split('result=')[1]}").status_code == 200


# ---- the link ----
def test_a_link_stops_working_when_the_saved_result_expires(whatsapp):
    c = TestClient(server.app)
    s, mine = finished_call(c)
    token = c.post("/v1/result/whatsapp", headers=mine, json={"phone": PHONE}).json()["link"].split("result=")[1]
    assert c.get(f"/v1/shared/{token}").status_code == 200
    old = time.time() - (server.RETENTION_DAYS + 1) * 86400
    server._run("UPDATE result_links SET ts = ? WHERE id = ?", (old, result_share.token_id(token)))
    server._run("UPDATE prescreens SET ts = ? WHERE id = ?", (old, s["prescreen_id"]))
    assert c.get(f"/v1/shared/{token}").status_code == 404
    assert c.post(f"/v1/shared/{token}/simulate", json={"loan_amount": 60000}).status_code == 404
    purged = server.purge_expired()
    assert purged["result_links"] >= 1 and purged["prescreens"] >= 1
    assert c.get(f"/v1/shared/{token}").status_code == 404


def test_a_made_up_token_opens_nothing():
    c = TestClient(server.app)
    assert c.get("/v1/shared/not-a-real-token").status_code == 404
    assert c.post("/v1/shared/not-a-real-token/simulate", json={}).status_code == 404
