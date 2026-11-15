"""Generate every fixed line Saathi says, once, with Gnani TTS: audio/pregenerated/ + manifest.json.

    python -I -X utf8 scripts/pregenerate_audio.py --dry-run      # how many lines, how much speech; no API calls
    python -I -X utf8 scripts/pregenerate_audio.py                # generate what is missing (needs a Gnani key)
    python -I -X utf8 scripts/pregenerate_audio.py --lang hi --limit 20

Each line (src/converse/fixed.py) is sent exactly as the server would send it (same number spelling, voice,
model, speed, 24 kHz 16-bit mono) and saved under the hash the server looks up, so a reply whose text matches is
played from the clip with no call to the speech service. Runs are resumable: a clip that exists is skipped.
Gnani allows one request at a time per key, so lines go one by one.
"""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

LANGUAGES = {"hi": "hi-en", "en": "en-IN"}   # converse language -> the language code the call screen sends
RATE = 24000
SSE_URL = "https://api.vachana.ai/api/v1/tts/sse"


def settings():
    """Voice, model and speed exactly as the server defaults (server.SpeechRequest), without starting it."""
    text = (ROOT / "src" / "server.py").read_text(encoding="utf-8")
    block = text[text.index("class SpeechRequest"):text.index("class LatencyReport")]
    import re
    return {"voice": re.search(r'voice: str = "([^"]+)"', block).group(1),
            "model": re.search(r'model: str = "([^"]+)"', block).group(1), "speed": 1.0}


def gnani_synth(api_key):
    """A function (spoken text, language code, voice settings) -> PCM bytes, using Gnani's streaming TTS."""
    import httpx

    def synth(spoken_text, language, cfg):
        payload = {"text": spoken_text, "voice": cfg["voice"], "model": cfg["model"], "language": language,
                   "speed": cfg["speed"], "audio_config": {"sample_rate": RATE, "num_channels": 1, "sample_width": 2,
                                                           "encoding": "linear_pcm", "container": "raw"}}
        out, event = b"", None
        with httpx.Client(timeout=httpx.Timeout(65.0, connect=10.0)) as client:
            with client.stream("POST", SSE_URL, headers={"X-API-Key-ID": api_key}, json=payload) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"Gnani TTS returned HTTP {r.status_code}")
                for line in r.iter_lines():
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        try:
                            data = json.loads(line[5:])
                        except ValueError:
                            continue
                        if event == "error":
                            raise RuntimeError(f"Gnani TTS error: {data.get('message', '')}")
                        out += base64.b64decode(data.get("audio") or "")
                        if data.get("is_final"):
                            break
        return out[:len(out) - len(out) % 2]
    return synth


def plan(langs):
    """[(converse language, language code, line, text as spoken, key)] for every fixed line."""
    import converse
    import tts_cache
    cfg = settings()
    rows = []
    for lang in langs:
        code = LANGUAGES[lang]
        for line in converse.fixed_lines(lang):
            said = tts_cache.speech_text(line, code)
            rows.append((lang, code, line, said, tts_cache.key(said, code, cfg["voice"], cfg["model"], cfg["speed"],
                                                               RATE)))
    return rows, cfg


def run(synth, langs=("hi", "en"), limit=None, directory=None, log=print):
    """Generate the missing clips with `synth` and rewrite the manifest. Returns (made, skipped, failed)."""
    import tts_cache
    directory = Path(directory or tts_cache.PREGENERATED_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    rows, cfg = plan(langs)
    made = skipped = failed = 0
    entries = []
    for lang, code, line, said, k in rows:
        path = directory / f"{k}.pcm"
        if not path.is_file() or not path.stat().st_size:
            if limit is not None and made >= limit:
                continue
            try:
                pcm = synth(said, code, cfg)
                if not pcm:
                    raise RuntimeError("empty audio")
            except Exception as e:  # noqa: BLE001  (one failed line must not lose the rest)
                failed += 1
                log(f"FAILED [{lang}] {line[:60]!r}: {type(e).__name__}: {e}")
                continue
            path.write_bytes(pcm)
            made += 1
            log(f"made [{lang}] {len(pcm) / 2 / RATE:5.1f} s  {line[:70]}")
        else:
            skipped += 1
        size = path.stat().st_size
        entries.append({"text": line, "spoken": said, "language": code, "voice": cfg["voice"], "model": cfg["model"],
                        "speed": cfg["speed"], "rate": RATE, "key": k, "file": path.name, "bytes": size,
                        "seconds": round(size / 2 / RATE, 2)})
    tts_cache.write_manifest(entries, directory)
    tts_cache.reset()
    return made, skipped, failed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="list what would be generated; no API calls")
    ap.add_argument("--lang", choices=sorted(LANGUAGES), action="append", help="only this language (repeatable)")
    ap.add_argument("--limit", type=int, default=None, help="generate at most this many new clips")
    args = ap.parse_args()
    langs = tuple(args.lang or LANGUAGES)
    if args.dry_run:
        import tts_cache
        rows, cfg = plan(langs)
        have = sum(1 for *_, k in rows if (tts_cache.PREGENERATED_DIR / f"{k}.pcm").is_file())
        chars = sum(len(said) for _, _, _, said, _ in rows)
        print(f"{len(rows)} fixed lines ({', '.join(f'{sum(1 for r in rows if r[0] == x)} {x}' for x in langs)}), "
              f"{chars:,} characters as spoken; {have} clips already exist, {len(rows) - have} to generate.")
        print(f"voice {cfg['voice']}, model {cfg['model']}, {RATE} Hz. Nothing was sent.")
        return
    from dotenv import dotenv_values
    env = {**dotenv_values(ROOT / ".env"), **os.environ}
    api_key = (env.get("GNANI_TTS_API_KEY") or env.get("GNANI_API_KEY") or "").strip()
    if not api_key:
        raise SystemExit("No Gnani key: set GNANI_TTS_API_KEY (or GNANI_API_KEY) in .env, then run this again.")
    t0 = time.time()
    made, skipped, failed = run(gnani_synth(api_key), langs, args.limit)
    print(f"done in {time.time() - t0:.0f} s: {made} generated, {skipped} already there, {failed} failed.")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
