"""Per-call spend budget, today's usage, and calls that don't count when we fail them.

- Each web call may make CALL_BUDGET speech-to-text, text-to-speech and language-model calls. At the cap the
  call ends politely and offers a loan advisor; nothing is assessed and no advisor is called for the caller.
- GET /v1/budget (staff only) shows today's calls per provider.
- A public call that fails because of a speech provider or our own server is given back to the network's daily
  limit, once, and the caller is told.

The speech provider and the LLM are fakes: no network. Run with `python -m pytest tests/test_budget.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "budget-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import budget  # noqa: E402
import converse as cv  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

STAFF = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", False)
    monkeypatch.setattr(cv, "SHORT_CALL", True)
    monkeypatch.setattr(server, "GROQ_API_KEY", "")
    monkeypatch.setattr(server, "GEMINI_API_KEY", "")
    monkeypatch.setattr(server, "PUBLIC_CALLS", True)
    server._HITS.clear()
    budget.reset()
    yield
    server._HITS.clear()
    budget.reset()


@pytest.fixture
def gnani(monkeypatch):
    """A fake Gnani TTS behind server.httpx.AsyncClient (the non-streaming route). `fail` makes it fail."""
    state = {"calls": 0, "fail": None}

    class Reply:
        is_success, status_code, content, headers = True, 200, b"RIFFfake-audio", {"content-type": "audio/wav"}

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **k):
            state["calls"] += 1
            if state["fail"] == "network":
                raise httpx.ConnectError("no route")
            reply = Reply()
            if state["fail"] == "http":
                reply.is_success, reply.status_code = False, 500
            return reply

    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    monkeypatch.setattr(server, "GNANI_TTS_API_KEY", "fake-gnani-key")
    return state


def public_call(client):
    """A call started without the staff key: (session, the headers that prove this browser owns it)."""
    t = client.post("/v1/converse", json={"language": "hi", "consent": False}).json()
    return cv.SESSIONS[t["session_id"]], {"X-Call-Session": t["session_id"], "X-Call-Token": t["call_token"]}


def calls_counted(who="testclient"):
    return len(server._HITS.get(("call", who), ())), len(server._HITS.get(("call_total", "all"), ()))


# ---- the budget itself ----
def test_a_call_can_spend_up_to_the_budget_and_no_more(monkeypatch):
    monkeypatch.setattr(budget, "CALL_BUDGET", 3)
    s = {}
    assert [budget.spend(s, "tts") for _ in range(4)] == [True, True, True, False]
    assert budget.used(s) == {"stt": 0, "tts": 3, "llm": 0} and budget.exhausted(s) == "tts"
    assert budget.spend(s, "stt") and budget.exhausted({"usage": {"stt": 2}}) is None


def test_the_default_is_sixty_and_far_above_a_normal_call():
    assert budget.CALL_BUDGET == int(os.environ.get("CALL_BUDGET") or 60)
    import json
    turns = json.loads((ROOT / "reports" / "call_length.json").read_text(encoding="utf-8"))["summary"]["random"]
    assert budget.CALL_BUDGET > 3 * turns["full_turns_mean"]


# ---- the call ends politely at the cap ----
@pytest.mark.parametrize("kind", ["stt", "tts", "llm"])
@pytest.mark.parametrize("lang, says", [("hi", "yahin rok raha hoon"), ("en", "I'll stop it here")])
def test_at_the_cap_the_call_ends_and_offers_an_advisor(monkeypatch, kind, lang, says):
    monkeypatch.setattr(budget, "CALL_BUDGET", 5)
    c = TestClient(server.app)
    t = c.post("/v1/converse", headers=STAFF, json={"language": lang}).json()
    s = cv.SESSIONS[t["session_id"]]
    t = c.post("/v1/converse", headers=STAFF, json={"session_id": s["id"], "text": "2 lakh"}).json()
    assert t["state"] == cv.COLLECTING
    s["usage"] = {kind: 5}
    t = c.post("/v1/converse", headers=STAFF, json={"session_id": s["id"], "text": "2 saal"}).json()
    assert t["state"] == cv.COMPLETED and t["done"] and says in t["reply"], t["reply"]
    assert "advisor" in t["reply"].lower() and t["result"] is None      # an offer; nothing was assessed
    assert "tenure_months" not in t["answers"] and not t["advisor_case"]  # the turn was not processed, nobody called
    assert any(b["action"] == "handoff" for b in t["buttons"]), t["buttons"]
    assert budget.usage_today()["calls_ended_for_budget"] == 1
    again = c.post("/v1/converse", headers=STAFF, json={"session_id": s["id"], "text": "hello"}).json()
    assert again["state"] == cv.COMPLETED and budget.usage_today()["calls_ended_for_budget"] == 1   # ended once


def test_the_llm_stops_being_called_at_its_cap(monkeypatch):
    monkeypatch.setattr(budget, "CALL_BUDGET", 2)
    monkeypatch.setattr(server, "GEMINI_API_KEY", "fake-key")
    calls = []

    async def fake(api_key, model, system, user, schema):
        calls.append(1)
        return {"answers": [], "asking": "", "reply": ""}
    monkeypatch.setattr(cv, "_gemini", fake)
    c = TestClient(server.app)
    t = c.post("/v1/converse", headers=STAFF, json={"language": "hi"}).json()
    sid = t["session_id"]
    for said in ("2 lakh", "2 saal"):
        c.post("/v1/converse", headers=STAFF, json={"session_id": sid, "text": said})
    assert len(calls) == 2 and budget.used(cv.SESSIONS[sid])["llm"] == 2
    t = c.post("/v1/converse", headers=STAFF, json={"session_id": sid, "text": "40 hazaar"}).json()
    assert len(calls) == 2 and t["state"] == cv.COMPLETED                # no third LLM call; the call ended
    assert budget.usage_today()["providers"].get("gemini") == 2


def test_speech_is_refused_at_the_cap_for_a_callers_own_call_only(monkeypatch, gnani):
    monkeypatch.setattr(budget, "CALL_BUDGET", 2)
    c = TestClient(server.app)
    s, mine = public_call(c)
    body = {"text": "Aap kya kaam karte hain?", "language": "hi-en"}
    assert [c.post("/v1/tts", headers=mine, json=body).status_code for _ in range(3)] == [200, 200, 429]
    assert gnani["calls"] == 2 and budget.used(s)["tts"] == 2            # the provider was not called a third time
    assert [c.post("/v1/tts", headers=STAFF, json=body).status_code for _ in range(3)] == [200, 200, 200]  # staff tools


# ---- a call we fail is not counted ----
@pytest.mark.parametrize("how", ["network", "http"])
def test_a_speech_provider_failure_gives_the_call_back_once(gnani, how):
    c = TestClient(server.app)
    s, mine = public_call(c)
    assert calls_counted() == (1, 1)
    gnani["fail"] = how
    r = c.post("/v1/tts", headers=mine, json={"text": "Namaste", "language": "hi-en"})
    assert r.status_code == 502 and "won't count against today's limit" in r.json()["detail"], r.text
    assert calls_counted() == (0, 0) and s["refunded"]
    r = c.post("/v1/tts", headers=mine, json={"text": "Namaste", "language": "hi-en"})
    assert r.status_code == 502 and "won't count" in r.json()["detail"] and calls_counted() == (0, 0)   # only once
    assert budget.usage_today()["calls_refunded"] == 1


def test_a_staff_tool_failure_refunds_nothing(gnani):
    gnani["fail"] = "http"
    r = TestClient(server.app).post("/v1/tts", headers=STAFF, json={"text": "Namaste", "language": "hi-en"})
    assert r.status_code == 502 and "won't count" not in r.json()["detail"]
    assert budget.usage_today()["calls_refunded"] == 0


@pytest.mark.parametrize("lang, note", [("hi", "limit mein nahi gini jaayegi"), ("en", "won't count against today's limit")])
def test_our_own_server_error_gives_the_call_back_and_says_so(monkeypatch, lang, note):
    c = TestClient(server.app)
    t = c.post("/v1/converse", json={"language": lang, "consent": False}).json()
    mine = {"X-Call-Session": t["session_id"], "X-Call-Token": t["call_token"]}
    assert calls_counted() == (1, 1)

    async def broken(*a, **k):
        raise RuntimeError("database on fire")
    monkeypatch.setattr(server.converse, "turn", broken)
    t = c.post("/v1/converse", headers=mine, json={"session_id": t["session_id"], "text": "2 lakh"}).json()
    assert note in t["reply"] and calls_counted() == (0, 0), t["reply"]
    assert "database" not in t["reply"]                                   # never the error itself


def test_an_ordinary_call_is_counted():
    c = TestClient(server.app)
    s, mine = public_call(c)
    c.post("/v1/converse", headers=mine, json={"session_id": s["id"], "text": "2 lakh"})
    assert calls_counted() == (1, 1) and not s.get("refunded")


# ---- the staff view ----
def test_budget_endpoint_is_staff_only_and_shows_todays_usage(gnani):
    c = TestClient(server.app)
    assert c.get("/v1/budget").status_code == 401
    s, mine = public_call(c)
    c.post("/v1/tts", headers=mine, json={"text": "Namaste", "language": "hi-en"})
    budget.record("groq", 3)
    b = c.get("/v1/budget", headers=STAFF).json()
    assert b["call_budget"]["per_call"] == budget.CALL_BUDGET and b["call_budget"]["applies_to"] == ["stt", "tts", "llm"]
    assert b["today"]["providers"] == {"gnani_tts": 1, "groq": 3}
    assert b["public_limits"]["calls_counted_today"] == 1 and b["public_limits"]["calls_per_network_per_day"] >= 1
    assert "X-Webhook-Key" not in str(b) and os.environ["WEBHOOK_KEY"] not in str(b)


def test_usage_is_kept_with_the_call_but_the_callers_address_is_not():
    c = TestClient(server.app)
    s, mine = public_call(c)
    budget.spend(s, "tts")
    stored = cv.export_session(s)
    assert stored["usage"] == {"tts": 1} and "_ip" not in stored and "testclient" not in str(stored)
