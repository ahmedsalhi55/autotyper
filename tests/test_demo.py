#!/usr/bin/env python3
"""
End-to-end check of autotyper.py against demo/ in a headless browser.

The demo test is loaded from a second origin, so this covers a cross-origin
iframe, a shadow-DOM component, and a transparent layer over the words.

Run:  python tests/test_demo.py      (takes about 35 seconds)
"""

import functools
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import autotyper as at  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# Stands in for the user's click: a pointerdown on the transparent layer that
# covers the words, at the position of the third word.
CLICK_COVER = """() => setTimeout(() => {
  const root = document.querySelector('typing-test').shadowRoot;
  const r = root.querySelectorAll('.w')[2].getBoundingClientRect();
  root.querySelector('.cover').dispatchEvent(new PointerEvent('pointerdown',
    {bubbles: true, composed: true, clientX: r.left + 5, clientY: r.top + r.height / 2}));
}, 500)"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(directory):
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def run(browser, wpm, seconds, count):
    page_origin, frame_origin = serve(ROOT / "demo"), serve(ROOT / "demo")
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(f"{page_origin}/index.html?t={seconds:g}&frame={frame_origin}/typing-test.html")
    page.wait_for_function("document.getElementById('test').contentDocument === null")  # cross-origin
    frame = page.frame_locator("#test").locator("typing-test").element_handle().owner_frame()

    frame.evaluate(CLICK_COVER)
    assert at.lock_box(ctx) == frame, "picked the wrong frame"
    selector = frame.evaluate("() => window.__atSel")
    assert at.lock_box(ctx, selector) == frame, "printed --selector doesn't work"

    page.frame_locator("#test").locator(".cover").click()   # real click: focus the input
    began = time.perf_counter()
    at.type_test(frame, wpm, seconds, count, countdown=0)
    page.wait_for_timeout(int((seconds - (time.perf_counter() - began)) * 1000) + 800)
    result = frame.evaluate("() => window.typingResult")
    ctx.close()
    return result


def check(name, result, key, target, tolerance):
    ok = result and result["wrongWords"] == 0 and abs(result[key] - target) <= tolerance
    print(f"{'PASS' if ok else 'FAIL'}  {name}: site scored {result}")
    return ok


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        results = [
            # A half-typed last word isn't scored, so allow a few WPM under the target.
            check("chars mode, 90 WPM over 20 s",
                  run(browser, 90, 20, "chars"), "wpmChars", 90, 6),
            check("words mode, 60 WPM over 10 s",
                  run(browser, 60, 10, "words"), "wpmWords", 60, 0),
        ]
        browser.close()
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
