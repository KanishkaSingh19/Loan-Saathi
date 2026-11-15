"""The README's demo GIF (docs/screenshots/demo.gif, recorded by scripts/record_demo_gif.py).

Under 5 MB so GitHub shows it inline, 20 to 30 seconds long, and placed at the top of the README where the
"add a demo GIF" placeholder was. The length is read from the file itself (GIF frame delays), no image library
needed.

Run with `python -m pytest tests/test_demo_gif.py`.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIF = ROOT / "docs" / "screenshots" / "demo.gif"


def gif_info(data):
    """(width, height, frames, seconds) from a GIF's bytes."""
    assert data[:6] in (b"GIF87a", b"GIF89a")
    width, height = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    i = 13 + (3 * 2 ** ((data[10] & 7) + 1) if data[10] & 0x80 else 0)
    frames, hundredths = 0, 0

    def skip_blocks(i):
        while data[i]:
            i += data[i] + 1
        return i + 1

    while i < len(data):
        block = data[i]
        if block == 0x3B:                                  # trailer
            break
        if block == 0x21:                                  # extension
            if data[i + 1] == 0xF9:                        # graphic control: the delay of the next frame
                hundredths += int.from_bytes(data[i + 4:i + 6], "little")
            i = skip_blocks(i + 2)
        elif block == 0x2C:                                # image
            frames += 1
            packed = data[i + 9]
            i += 10 + (3 * 2 ** ((packed & 7) + 1) if packed & 0x80 else 0) + 1
            i = skip_blocks(i)
        else:
            raise AssertionError(f"unexpected GIF block {block:#x} at {i}")
    return width, height, frames, hundredths / 100


def test_the_gif_is_small_enough_and_the_right_length():
    data = GIF.read_bytes()
    assert len(data) < 5 * 1024 * 1024, f"{len(data) / 1e6:.2f} MB"
    width, height, frames, seconds = gif_info(data)
    assert 20 <= seconds <= 30, seconds
    assert frames >= 15 and width >= 800 and height >= 500, (frames, width, height)


def test_the_readme_shows_it_at_the_top_and_the_placeholder_is_gone():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Add 20–30 second demo GIF" not in readme
    at = readme.index("](docs/screenshots/demo.gif)")
    assert at < readme.index("\n## "), "the GIF belongs above the first section"
    assert readme[:at].rstrip().rsplit("\n", 1)[-1].startswith("![")       # shown as an image, with alt text
    recorder = (ROOT / "scripts" / "record_demo_gif.py").read_text(encoding="utf-8")
    assert "GROQ_DISABLED" in recorder and "127.0.0.1" in recorder          # recorded locally, no live LLM
