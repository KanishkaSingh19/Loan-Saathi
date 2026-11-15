"""Pre-generated and cached audio. The speech service is a fake throughout: no network.

- A fixed line is played from its pre-generated clip only when the text matches exactly (and the language,
  voice, model, speed and rate): no call to the speech service, even without a speech key.
- Live output is kept by hash and played again for the same line; a line with digits (a caller's amounts) is
  kept in memory only, never written to disk; an utterance cut short is not kept at all.
- scripts/pregenerate_audio.py writes one clip per fixed line under the key the server looks up, with a
  manifest, and a second run generates nothing.

Run with `python -m pytest tests/test_tts_cache.py`.
"""
import base64
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("WEBHOOK_KEY", "tts-cache-test-key")
os.environ.setdefault("DB_PATH", str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["DATABASE_URL"] = ""

import converse as cv  # noqa: E402
import server  # noqa: E402
import tts_cache  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

H = {"X-Webhook-Key": os.environ["WEBHOOK_KEY"]}
spec = importlib.util.spec_from_file_location("pregenerate_audio", ROOT / "scripts" / "pregenerate_audio.py")
pregenerate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pregenerate)


def pcm_for(text):
    """Deterministic fake audio for a text: an even number of bytes, different for every text."""
    return (text.encode("utf-8") * 3 + b"\x00")[: 2 * (len(text.encode("utf-8")) + 4)]


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setattr(tts_cache, "PREGENERATED_DIR", tmp_path / "pregenerated")
    monkeypatch.setattr(tts_cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(tts_cache, "ENABLED", True)
    tts_cache.reset()
    yield tmp_path
    tts_cache.reset()


@pytest.fixture
def gnani(monkeypatch):
    """A fake Gnani streaming TTS behind server.httpx.AsyncClient. `calls` lists the texts it was asked for;
    set `cut_short` to end a stream before its final chunk."""
    state = {"calls": [], "cut_short": False}

    class Upstream:
        is_success, status_code = True, 200

        def __init__(self, text):
            self.text = text

        async def aiter_lines(self):
            audio = pcm_for(self.text)
            half = len(audio) // 2 // 2 * 2
            yield "event: audio"
            yield "data: " + json.dumps({"audio": base64.b64encode(audio[:half]).decode()})
            if state["cut_short"]:
                yield "event: error"
                yield "data: " + json.dumps({"message": "stream dropped"})
                return
            yield "event: audio"
            yield "data: " + json.dumps({"audio": base64.b64encode(audio[half:]).decode(), "is_final": True})

        async def aclose(self):
            pass

    class Client:
        def __init__(self, *a, **k):
            pass

        def build_request(self, method, url, headers=None, json=None):
            return json

        async def send(self, payload, stream=False):
            state["calls"].append(payload["text"])
            return Upstream(payload["text"])

        async def aclose(self):
            pass

    monkeypatch.setattr(server.httpx, "AsyncClient", Client)
    monkeypatch.setattr(server, "GNANI_TTS_API_KEY", "fake-gnani-key")
    return state


def say(text, language="hi-en", **extra):
    return TestClient(server.app).post("/v1/tts/stream", headers=H, json={"text": text, "language": language, **extra})


# ---- the key ----
def test_the_key_changes_with_anything_that_changes_the_audio():
    base = tts_cache.key("Aapko kitne ka loan chahiye?", "hi-en", "Nalini", "timbre-v2.5", 1.0, 24000)
    assert base == tts_cache.key("Aapko kitne ka loan chahiye?", "hi-en", "Nalini", "timbre-v2.5", 1.0, 24000)
    for other in [("Aapko kitne ka loan chahiye", "hi-en", "Nalini", "timbre-v2.5", 1.0, 24000),   # one character
                  ("Aapko kitne ka loan chahiye?", "en-IN", "Nalini", "timbre-v2.5", 1.0, 24000),
                  ("Aapko kitne ka loan chahiye?", "hi-en", "Other", "timbre-v2.5", 1.0, 24000),
                  ("Aapko kitne ka loan chahiye?", "hi-en", "Nalini", "timbre-v3", 1.0, 24000),
                  ("Aapko kitne ka loan chahiye?", "hi-en", "Nalini", "timbre-v2.5", 1.1, 24000),
                  ("Aapko kitne ka loan chahiye?", "hi-en", "Nalini", "timbre-v2.5", 1.0, 16000)]:
        assert tts_cache.key(*other) != base, other


# ---- live output is cached ----
def test_a_line_is_synthesised_once_then_played_from_the_cache(stores, gnani):
    line = "Aap kya kaam karte hain?"
    first = say(line)
    assert first.status_code == 200 and first.headers["X-TTS-Cache"] == "miss" and first.content == pcm_for(line)
    again = say(line)
    assert again.headers["X-TTS-Cache"] == "memory" and again.content == first.content
    assert again.headers["X-Sample-Rate"] == "24000"
    assert gnani["calls"] == [line]                              # the speech service was asked once
    tts_cache._memory.clear()                                     # a restart: memory is gone, the disk copy is not
    assert say(line).headers["X-TTS-Cache"] == "disk" and gnani["calls"] == [line]
    say("Aap kya kaam karte hain")                                # one character different: not a match
    assert len(gnani["calls"]) == 2


def test_a_line_with_a_callers_numbers_never_reaches_the_disk(stores, gnani):
    line = "Maine yeh samjha: loan ₹80,000, 24 mahine mein. Kya yeh sahi hai?"
    assert not tts_cache.cacheable_on_disk(line) and tts_cache.cacheable_on_disk("Aap kya kaam karte hain?")
    say(line, spell_numbers=False)
    assert say(line, spell_numbers=False).headers["X-TTS-Cache"] == "memory"
    assert not list((stores / "cache").glob("*.pcm"))
    tts_cache._memory.clear()
    assert say(line, spell_numbers=False).headers["X-TTS-Cache"] == "miss"   # after a restart it is synthesised again


def test_an_utterance_cut_short_is_not_kept(stores, gnani):
    gnani["cut_short"] = True
    line = "Kya abhi koi aur loan chal raha hai?"
    assert say(line).headers["X-TTS-Cache"] == "miss"
    gnani["cut_short"] = False
    assert say(line).headers["X-TTS-Cache"] == "miss" and len(gnani["calls"]) == 2


def test_the_cache_can_be_switched_off(stores, gnani, monkeypatch):
    monkeypatch.setattr(tts_cache, "ENABLED", False)
    say("Aap kya kaam karte hain?")
    assert say("Aap kya kaam karte hain?").headers["X-TTS-Cache"] == "miss" and len(gnani["calls"]) == 2


def test_memory_is_bounded(stores, monkeypatch):
    monkeypatch.setattr(tts_cache, "MEMORY_LIMIT_BYTES", 100)
    for i in range(10):
        tts_cache.store(f"k{i}", b"\x00" * 40, "1 2 3")           # digits: memory only
    assert tts_cache._memory_bytes <= 100 and "k9" in tts_cache._memory and "k0" not in tts_cache._memory


# ---- pre-generated clips ----
def fake_synth(calls):
    def synth(spoken_text, language, cfg):
        calls.append((spoken_text, language))
        return pcm_for(spoken_text)
    return synth


def test_every_fixed_line_gets_a_clip_under_the_key_the_server_looks_up(stores):
    calls = []
    made, skipped, failed = pregenerate.run(fake_synth(calls), directory=stores / "pregenerated", log=lambda *_: None)
    lines = {lang: cv.fixed_lines(lang) for lang in ("hi", "en")}
    assert made == len(lines["hi"]) + len(lines["en"]) == len(calls) and skipped == failed == 0
    manifest = json.loads((stores / "pregenerated" / "manifest.json").read_text(encoding="utf-8"))["clips"]
    assert len(manifest) == made and len({c["key"] for c in manifest}) == made
    cfg = pregenerate.settings()
    for c in manifest:
        assert c["key"] == tts_cache.key(c["spoken"], c["language"], cfg["voice"], cfg["model"], cfg["speed"], 24000)
        assert (stores / "pregenerated" / c["file"]).stat().st_size == c["bytes"] > 0
    assert {c["text"] for c in manifest if c["language"] == "hi-en"} == set(lines["hi"])
    again = []
    assert pregenerate.run(fake_synth(again), directory=stores / "pregenerated", log=lambda *_: None) == (0, made, 0)
    assert again == []                                            # resumable: nothing is generated twice


def test_a_fixed_reply_is_played_from_its_clip_with_no_speech_key(stores, gnani, monkeypatch):
    pregenerate.run(fake_synth([]), directory=stores / "pregenerated", log=lambda *_: None)
    monkeypatch.setattr(server, "GNANI_TTS_API_KEY", "")           # no key: a live line would be refused
    s, opening = cv.start("hi", consent=False)                     # the real opening reply of a call
    r = say(opening)
    assert r.status_code == 200 and r.headers["X-TTS-Cache"] == "pregenerated", r.text[:200]
    assert r.content == pcm_for(tts_cache.speech_text(opening, "hi-en"))
    assert say(cv.BY_KEY["monthly_income"]["en"], "en-IN").headers["X-TTS-Cache"] == "pregenerated"
    assert gnani["calls"] == []
    assert say("Yeh line kisi clip mein nahi hai.").status_code == 503   # not fixed, and no key to synthesise it


def test_the_fixed_lines_are_the_replies_a_call_really_gives(monkeypatch):
    monkeypatch.setattr(cv, "ASK_LOAN_PURPOSE", True)
    monkeypatch.setattr(cv, "SHORT_CALL", False)
    for lang in ("hi", "en"):
        fixed = set(cv.fixed_lines(lang))
        assert len(fixed) > 100 and not any("{" in line for line in fixed)
        s, opening = cv.start(lang)
        assert opening in fixed
        for k, v in {"loan_purpose": "bike ke liye", "loan_amount": 100000, "tenure_months": 24, "monthly_income": 30000,
                     "work": "driver", "years_in_work": 5, "other_loans_count": 0, "past_loans": 0, "ever_refused": 0}.items():
            cv._set(s, k, v, str(v))
        assert cv._question(s, "housing") in fixed                 # "Just two more questions. ..."
        cv._set(s, "housing", "rent", "rent")
        assert cv._question(s, "age") in fixed                     # "And lastly, ..."
        assert cv.FILLERS[lang] in fixed
    screen = (ROOT / "dashboard" / "src" / "components" / "CallScreen.jsx").read_text(encoding="utf-8")
    assert f'hi: "{cv.FILLERS["hi"]}", en: "{cv.FILLERS["en"]}"' in screen   # the call screen's filler lines


def test_a_missing_or_broken_manifest_means_no_clips(stores):
    assert tts_cache.load_manifest(stores / "nowhere") == {}
    (stores / "pregenerated").mkdir()
    (stores / "pregenerated" / "manifest.json").write_text("{not json", encoding="utf-8")
    assert tts_cache.load_manifest(stores / "pregenerated") == {}
    assert tts_cache.lookup("anything") == (None, "miss")


# ---- the measured effect, as quoted in docs/decisions.md ----
def test_the_quoted_latency_figures_match_the_report():
    report = json.loads((ROOT / "reports" / "tts_cache_benchmark.json").read_text(encoding="utf-8"))
    before, after = report["before"], report["after"]
    assert before["audio_from"] == {"miss": before["turns"]} and before["turns"] == after["turns"]
    b, a = before["summary"], after["summary"]
    doc = (ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    assert (f"reply to\nfirst audio {b['reply_to_first_audio_ms']['median']} ms -> "
            f"{a['reply_to_first_audio_ms']['median']} ms (median)") in doc
    assert (f"{b['speech_end_to_first_audio_ms']['median']:,} ms -> {a['speech_end_to_first_audio_ms']['median']} ms "
            f"(median), {b['speech_end_to_first_audio_ms']['p90']:,} ms -> "
            f"{a['speech_end_to_first_audio_ms']['p90']:,} ms\n(P90)") in doc
    assert f"{after['audio_from']['pregenerated']} of {after['turns']} replies came from clips" in doc
    assert a["reply_to_first_audio_ms"]["median"] < b["reply_to_first_audio_ms"]["median"]
