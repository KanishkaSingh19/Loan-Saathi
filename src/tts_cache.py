"""Saathi's voice without waiting for the speech service every time.

Two stores of raw audio (16-bit mono PCM), both looked up by a hash of exactly what would be sent to the speech
service (the text as spoken, language, voice, model, speed, sample rate):

1. Pre-generated clips (`audio/pregenerated/`, written once by scripts/pregenerate_audio.py): every fixed line
   Saathi can say (greetings, questions, re-asks, confirmations, next steps). A manifest lists them by exact
   text and language.
2. A run-time cache of live output: in memory for every line (bounded), and on disk only for lines with no
   digits. A line with a number in it is about one caller (their amounts), so it is never written to disk.

A reply is played from a store only when the text matches exactly; anything else is synthesised live and then
cached. A changed voice, model, speed or wording is a different hash, so a stale clip can't be played.
"""
import hashlib
import json
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREGENERATED_DIR = Path(os.environ.get("TTS_PREGENERATED_DIR") or ROOT / "audio" / "pregenerated")
MANIFEST_NAME = "manifest.json"
CACHE_DIR = Path(os.environ.get("TTS_CACHE_DIR") or ROOT / "data" / "tts_cache")
MEMORY_LIMIT_BYTES = int(os.environ.get("TTS_CACHE_MEMORY_MB") or 48) * 1024 * 1024
DISK_LIMIT_BYTES = int(os.environ.get("TTS_CACHE_DISK_MB") or 200) * 1024 * 1024
ENABLED = os.environ.get("TTS_CACHE", "1").strip() != "0"
HAS_DIGIT = re.compile(r"[0-9०-९]")

_lock = threading.Lock()
_memory = OrderedDict()          # key -> pcm bytes, least recently used first
_memory_bytes = 0
_manifest = None                 # key -> file name, loaded once
_disk_bytes = None
STATS = {"pregenerated": 0, "memory": 0, "disk": 0, "miss": 0, "stored": 0}


def key(text, language, voice, model, speed=1.0, rate=24000):
    """One hash for one exact utterance. Any change in wording or voice settings changes it."""
    raw = json.dumps([str(text), str(language), str(voice), str(model), round(float(speed), 3), int(rate)],
                     ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def cacheable_on_disk(text):
    """Only lines without digits: a line with a number is about one caller's amounts."""
    return not HAS_DIGIT.search(text or "")


def load_manifest(directory=None):
    """{key: entry} for the pre-generated clips whose files exist. A missing or broken manifest means none."""
    directory = Path(directory or PREGENERATED_DIR)
    try:
        data = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {e["key"]: e for e in data.get("clips", []) if e.get("key") and (directory / e.get("file", "")).is_file()}


def _clips():
    global _manifest
    if _manifest is None:
        _manifest = load_manifest()
    return _manifest


def reset():
    """Forget everything held in memory (tests, and after pre-generating)."""
    global _manifest, _memory_bytes, _disk_bytes
    with _lock:
        _memory.clear()
        _memory_bytes, _manifest, _disk_bytes = 0, None, None
        for k in STATS:
            STATS[k] = 0


def _remember(k, pcm):
    global _memory_bytes
    if len(pcm) > MEMORY_LIMIT_BYTES:
        return
    if k in _memory:
        _memory_bytes -= len(_memory.pop(k))
    _memory[k] = pcm
    _memory_bytes += len(pcm)
    while _memory_bytes > MEMORY_LIMIT_BYTES and _memory:
        _, old = _memory.popitem(last=False)
        _memory_bytes -= len(old)


def lookup(k):
    """(pcm, where) for a cached utterance, or (None, "miss"). `where` is pregenerated, memory or disk."""
    if not ENABLED:
        return None, "miss"
    with _lock:
        if k in _memory:
            _memory.move_to_end(k)
            STATS["memory"] += 1
            return _memory[k], "memory"
        entry = _clips().get(k)
        for where, path in (("pregenerated", PREGENERATED_DIR / entry["file"] if entry else None),
                            ("disk", CACHE_DIR / f"{k}.pcm")):
            if path is None:
                continue
            try:
                pcm = path.read_bytes()
            except OSError:
                continue
            if pcm:
                _remember(k, pcm)
                STATS[where] += 1
                return pcm, where
        STATS["miss"] += 1
        return None, "miss"


def _disk_usage():
    global _disk_bytes
    if _disk_bytes is None:
        try:
            _disk_bytes = sum(f.stat().st_size for f in CACHE_DIR.glob("*.pcm"))
        except OSError:
            _disk_bytes = 0
    return _disk_bytes


def store(k, pcm, text):
    """Keep live output: in memory always, on disk only for digit-free lines and while under the size limit.
    Returns where it was kept: "disk", "memory" or "" (too large or caching is off)."""
    global _disk_bytes
    if not ENABLED or not pcm or len(pcm) % 2:
        return ""
    with _lock:
        _remember(k, pcm)
        STATS["stored"] += 1
        if not cacheable_on_disk(text) or _disk_usage() + len(pcm) > DISK_LIMIT_BYTES:
            return "memory"
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_DIR / f"{k}.tmp"
            tmp.write_bytes(pcm)
            tmp.replace(CACHE_DIR / f"{k}.pcm")
            _disk_bytes = _disk_usage() + len(pcm)
        except OSError as e:
            print(f"[tts cache] could not write to disk: {e}", flush=True)
            return "memory"
        return "disk"


def write_manifest(entries, directory=None):
    """Write the pre-generated clips' manifest: one entry per exact text and language, sorted for stable diffs."""
    directory = Path(directory or PREGENERATED_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    clips = sorted(entries, key=lambda e: (e["language"], e["text"]))
    data = {"about": "Pre-generated Saathi lines (16-bit mono PCM). Written by scripts/pregenerate_audio.py; a clip "
                     "is played only when the text, language, voice, model, speed and rate all match its key.",
            "clips": clips}
    (directory / MANIFEST_NAME).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                           newline="\n")
    return len(clips)


def speech_text(text, language):
    """The text as it is sent to the speech service: numbers spelled out for the language ("hi-en", "en-IN")."""
    import spoken
    return spoken.speakable(text, "en" if str(language).lower().startswith("en") else "hi")
