"""Record the README's demo GIF: docs/screenshots/demo.gif.

A typed call by the demo applicant "Demo: kirana owner" (src/call_scripts.py) on a LOCAL server, from the landing
page through the questions, the read-back, the result and one what-if. No live LLM or speech service is used.

1. Start a local server without LLM or speech keys (PowerShell):
       $env:GROQ_DISABLED='1'; $env:GEMINI_API_KEY=' '; $env:GNANI_API_KEY=' '; $env:DATABASE_URL=' '
       $env:PORT='8011'; $env:DB_PATH="$env:TEMP\\demo.db"; python -I -X utf8 src/server.py
2. In an environment with Playwright and Pillow (not project dependencies: `pip install playwright pillow`;
   it drives the installed Chrome, so no browser download is needed):
       python scripts/record_demo_gif.py                 # http://127.0.0.1:8011 by default
       python scripts/record_demo_gif.py http://127.0.0.1:8000

The GIF must stay under 5 MB and 20 to 30 seconds long (tests/test_demo_gif.py checks the committed file).
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots" / "demo.gif"
SIZE = {"width": 960, "height": 600}
FRAME_MS = 650
ANSWERS = {"Loan for": "dukaan ke liye", "Loan amount": "50,000", "Repay in": "1 saal", "Monthly income": "30 hazaar",
           "Work": "kirana ki dukaan", "Years in work": "15 saal", "Other loans": "koi loan nahi",
           "Loans taken before": "koi nahi", "Ever refused": "nahi", "Ever paid an EMI late": "nahi",
           "Housing": "apna ghar", "Age": "45"}
WHAT_IF_AMOUNT = "100000"


def capture(base, folder):
    from playwright.sync_api import sync_playwright

    count = [0]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport=SIZE)

        def frame(times=1):
            for _ in range(times):
                count[0] += 1
                page.screenshot(path=str(folder / f"f{count[0]:04d}.png"))

        page.goto(base.rstrip("/") + "/dashboard/", wait_until="networkidle")
        page.wait_for_timeout(1200)
        frame(3)
        page.get_by_role("button", name="or type instead").click()
        page.get_by_placeholder("type your answer").wait_for()
        try:
            page.get_by_role("button", name="No thanks").click(timeout=4000)
            page.wait_for_timeout(700)
        except Exception:  # noqa: BLE001  (the save prompt is not always shown)
            pass
        page.evaluate("window.scrollTo(0,0)")
        frame(2)
        for _ in range(22):
            lines = [x.strip() for x in page.inner_text("body").split("\n") if x.strip()]
            asking = next((lines[j - 1] for j, x in enumerate(lines) if x.startswith("asking")), None)
            if asking not in ANSWERS:
                break
            box = page.get_by_placeholder("type your answer")
            box.fill(ANSWERS[asking])
            frame(1)
            box.press("Enter")
            page.wait_for_timeout(350)
            send = page.locator(".review-bar button", has_text="Send")
            if send.count():  # an answer with a number is shown before it is sent: capture it, then send
                frame(1)
                send.first.click()
            page.wait_for_timeout(900)
            page.evaluate("window.scrollTo(0,0)")
            frame(1)
        page.get_by_role("button", name="Everything looks correct").wait_for()
        page.evaluate("window.scrollTo(0,0)")
        page.wait_for_timeout(500)
        frame(4)
        page.get_by_role("button", name="Everything looks correct").click()
        page.get_by_text("EMI you can afford").first.wait_for(timeout=30000)
        page.wait_for_timeout(1200)
        page.evaluate("window.scrollTo(0,0)")
        frame(5)
        y = page.evaluate("[...document.querySelectorAll('h3')].find(e => e.innerText.startsWith('Explore'))"
                          ".getBoundingClientRect().top + scrollY")
        page.evaluate(f"window.scrollTo(0,{int(y) - 80})")
        page.wait_for_timeout(900)
        frame(2)
        box = page.locator("input[inputmode=numeric]").first
        box.fill(WHAT_IF_AMOUNT)
        box.press("Enter")
        box.blur()
        page.wait_for_timeout(2500)
        frame(6)
        browser.close()
    return count[0]


def assemble(folder, out):
    from PIL import Image

    frames, durations, previous = [], [], None
    for f in sorted(folder.glob("f*.png")):
        image = Image.open(f).convert("RGB")
        data = image.tobytes()
        if data == previous:  # an unchanged screen is one frame shown for longer
            durations[-1] += FRAME_MS
            continue
        previous = data
        frames.append(image.quantize(colors=96, method=Image.MEDIANCUT, dither=Image.NONE))
        durations.append(FRAME_MS)
    durations[0] = max(durations[0], 1500)
    durations[-1] = max(durations[-1], 3500)
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True,
                   disposal=1)
    return len(frames), sum(durations) / 1000


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8011"
    with tempfile.TemporaryDirectory() as tmp:
        shots = capture(base, Path(tmp))
        kept, seconds = assemble(Path(tmp), OUT)
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size / 1e6:.2f} MB, {kept} frames from {shots} screenshots, "
          f"{seconds:.1f} s")
