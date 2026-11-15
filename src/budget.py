"""Spend limits for a web call, and today's usage per provider.

Per call: speech-to-text, text-to-speech and language-model calls are each capped at CALL_BUDGET (default 60, the
environment variable of that name changes it). A normal call needs about 13 of each, so the cap only stops a call
that has gone wrong (a loop, a stuck microphone, someone leaning on the button). When any cap is reached Saathi
ends the call politely and offers a loan advisor (server.run_turn, converse.end_for_budget).

Per day: a count of calls made to each provider, for the staff-only GET /v1/budget. Kept in memory, so it restarts
with the server; it is a running tally to spot a spike, not a billing record.
"""
import os
import threading
import time

CALL_BUDGET = max(1, int(os.environ.get("CALL_BUDGET") or 60))
KINDS = ("stt", "tts", "llm")

_lock = threading.Lock()
_today = {"date": "", "providers": {}, "calls_ended_for_budget": 0, "calls_refunded": 0}


def _roll():
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if _today["date"] != day:
        _today.update(date=day, providers={}, calls_ended_for_budget=0, calls_refunded=0)


def record(provider, n=1):
    """Count `n` calls to a provider today ("gnani_stt", "gnani_tts", "groq", "gemini", "tts_cache")."""
    with _lock:
        _roll()
        _today["providers"][provider] = _today["providers"].get(provider, 0) + n


def note(event):
    """Count a call that ended for its budget, or one given back to the caller's daily limit."""
    with _lock:
        _roll()
        _today[event] = _today.get(event, 0) + 1


def usage_today():
    with _lock:
        _roll()
        return {"date": _today["date"], "providers": dict(sorted(_today["providers"].items())),
                "calls_ended_for_budget": _today["calls_ended_for_budget"], "calls_refunded": _today["calls_refunded"]}


def used(s):
    """{"stt": n, "tts": n, "llm": n} for one call."""
    u = s.setdefault("usage", {})
    return {k: int(u.get(k, 0)) for k in KINDS}


def spend(s, kind):
    """Count one call of `kind` against this call's budget. False (and nothing counted) when it is used up."""
    u = s.setdefault("usage", {})
    if int(u.get(kind, 0)) >= CALL_BUDGET:
        return False
    u[kind] = int(u.get(kind, 0)) + 1
    return True


def exhausted(s):
    """The first kind whose budget this call has used up, or None."""
    u = used(s)
    return next((k for k in KINDS if u[k] >= CALL_BUDGET), None)


def reset():
    """Forget today's tally (tests)."""
    with _lock:
        _today.update(date="", providers={}, calls_ended_for_budget=0, calls_refunded=0)
