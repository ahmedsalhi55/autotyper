#!/usr/bin/env python3
"""
autotyper.py - types the words of a browser typing test for you.

It doesn't need a blinking cursor: it reads the words straight out of the
page and sends real keystrokes, keeping track of where it is by itself.
It also finds the words when the test is embedded in an <iframe> or built as
a web component (shadow DOM), or when a transparent layer covers the words.

Setup (once):
    pip install playwright
    playwright install chromium        # or: playwright install firefox

Use:
    python autotyper.py https://some-typing-site.com --wpm 60

    1. A browser window opens. Go to the test (log in etc. if needed).
    2. Press Enter in the terminal.
    3. Click once on the block of words in the browser.
    4. It counts down 3 seconds and starts typing.
    5. When it's done the browser stays open. Close it yourself when you're
       finished (or press Ctrl+C in the terminal).

Options:
    --wpm N         target speed (default 100)
    --seconds N     length of the test (default 30). Typing is spread evenly
                    over exactly this long, starting at the first keystroke,
                    so the site's result lands on --wpm. 0 = no time limit.
    --count MODE    how the site turns typing into WPM:
                      chars  standard: every 5 characters (spaces included)
                             is one word (default)
                      words  every typed word is one word, whatever its length
    --browser       chromium (default) or firefox
    --selector CSS  skip the click step if you already know the words box
                    (the script prints it after you click, so you can reuse it)
Stop any time with Ctrl+C (this also closes the browser).
"""

import argparse
import time

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

# Helpers shared by every snippet below. They walk into shadow roots, which
# plain querySelector / innerText / parentElement don't do.
SHARED_JS = r"""
const __atSkip = el => /^(STYLE|SCRIPT|TEMPLATE|NOSCRIPT|LINK|META)$/.test(el.tagName);
const __atKids = el => el.shadowRoot ? [...el.shadowRoot.children, ...el.children] : [...el.children];
const __atUp = el => el.parentElement || (el.parentNode && el.parentNode.host) || null;
function __atText(el) {
  if (__atSkip(el)) return '';
  if (el.tagName === 'SLOT') return el.assignedElements({flatten: true}).map(__atText).join(' ');
  if (el.shadowRoot) return [...el.shadowRoot.children].map(__atText).join(' ');
  return el.getClientRects().length ? (el.innerText || '') : '';
}

// Reads the words inside `box`. Handles the common layouts:
//  - one element per word (often with one element per letter inside)
//  - plain text separated by spaces
function __atGetWords(box) {
  const visible = el => el.getClientRects().length > 0;
  const isWord = t => t && !/\s/.test(t);
  const wordOf = el => (el.shadowRoot ? __atText(el) : el.textContent).trim();
  let best = null, bestCount = 0;
  const stack = [box];
  while (stack.length) {                      // document-order walk, into shadow roots too
    const el = stack.pop();
    if (__atSkip(el)) continue;
    const kids = __atKids(el);
    let n = 0;
    for (const c of kids) if (!__atSkip(c) && isWord(wordOf(c))) n++;
    if (n > bestCount) { bestCount = n; best = el; }
    for (let i = kids.length - 1; i >= 0; i--) stack.push(kids[i]);
  }
  if (best && bestCount >= 3) {
    const words = __atKids(best).filter(c => !__atSkip(c) && visible(c)).map(wordOf).filter(isWord);
    const avg = words.reduce((s, w) => s + w.length, 0) / Math.max(words.length, 1);
    if (avg >= 2) return words;              // avg < 2 means these were letters, not words
  }
  return __atText(box).split(/\s+/).filter(Boolean);
}

// CSS selector for `el`. Each shadow-root hop is written as " >>> ".
function __atPath(el) {
  const segs = [];
  let cur = [], n = el;
  while (n && n.nodeType === 1) {
    const parent = n.parentNode;
    if (n.id) cur.unshift('#' + CSS.escape(n.id));
    else {
      let i = 1;
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling)
        if (s.tagName === n.tagName) i++;
      cur.unshift(n.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
    }
    if (n.id || !parent || parent === document || parent.host) {
      segs.unshift(cur.join(' > '));
      cur = [];
      n = n.getRootNode().host || null;      // continue in the tree that hosts this shadow root
    } else n = parent;
  }
  return segs.join(' >>> ');
}

function __atFind(sel) {
  let root = document, el = null;
  for (const part of sel.split('>>>')) {
    el = root.querySelector(part.trim());
    if (!el) return null;
    root = el.shadowRoot || el;
  }
  return el;
}
"""

# Installs a click-picker in a frame (once) and reports whether the user has
# clicked in it yet. Python polls this in every frame of every tab, so it
# doesn't matter which iframe the words live in.
PICK_JS = r"""
() => {
  if (window.__atPicked) return true;
  if (window.__atPickOn) return false;
  window.__atPickOn = true;
  const hl = document.createElement('div');
  Object.assign(hl.style, {position: 'fixed', pointerEvents: 'none', zIndex: 2147483647,
    outline: '2px solid #f0b400', background: 'rgba(240,180,0,.10)', left: '-9999px'});
  (document.body || document.documentElement).appendChild(hl);

  const hasText = el => el && el.nodeType === 1 && !/^(INPUT|TEXTAREA|HTML|BODY)$/.test(el.tagName)
    && (el.textContent || '').trim().length > 0;
  // The element really under the mouse: look inside shadow roots, and look
  // underneath transparent overlays / hidden inputs that sit on top of the words.
  const deepAt = (root, x, y, seen) => {      // top-most element with text, through shadow roots
    for (const el of root.elementsFromPoint(x, y)) {
      if (el === hl || seen.has(el)) continue;
      seen.add(el);
      if (el.shadowRoot) {
        const inner = deepAt(el.shadowRoot, x, y, seen);
        if (inner) return inner;
      }
      if (hasText(el)) return el;
    }
    return null;
  };
  const under = e => {
    const t = (e.composedPath ? e.composedPath() : []).find(n => n.nodeType === 1) || e.target;
    if (hasText(t)) return t;
    return deepAt(document, e.clientX, e.clientY, new Set()) || t;
  };
  const move = e => {
    const r = under(e).getBoundingClientRect();
    Object.assign(hl.style, {left: r.left + 'px', top: r.top + 'px',
      width: r.width + 'px', height: r.height + 'px'});
  };
  const pick = e => {
    window.__atTarget = under(e);
    window.__atPicked = true;
    stop();
  };
  const stop = () => {
    window.removeEventListener('mousemove', move, true);
    window.removeEventListener('pointerdown', pick, true);
    hl.remove();
    window.__atPickOn = false;
  };
  window.__atPickStop = stop;
  window.addEventListener('mousemove', move, true);
  window.addEventListener('pointerdown', pick, true);
  return false;
}
"""

RESET_PICK_JS = "() => { window.__atPicked = false; window.__atTarget = null; }"
STOP_PICK_JS = "() => { if (window.__atPickStop) window.__atPickStop(); }"

# From the clicked element, climb up to the element that holds the whole word
# list, and remember it (plus a CSS path, in case the site re-renders it).
LOCK_BOX_JS = r"""
(sel) => {
  """ + SHARED_JS + r"""
  let el = sel ? __atFind(sel) : window.__atTarget;
  if (!el) return null;
  if (!sel) {
    while (__atUp(el) && el !== document.body && __atGetWords(el).length < 10)
      el = __atUp(el);
  }
  window.__atBox = el;
  window.__atSel = sel || __atPath(el);
  const words = __atGetWords(el);
  return {selector: window.__atSel, count: words.length, preview: words.slice(0, 12).join(' ')};
}
"""

READ_JS = r"""
() => {
  """ + SHARED_JS + r"""
  let box = window.__atBox;
  if (!box || !box.isConnected) box = window.__atSel ? __atFind(window.__atSel) : null;
  if (!box) return null;
  window.__atBox = box;
  return __atGetWords(box);
}
"""


class BrowserClosed(Exception):
    pass


class Tracker:
    """Keeps its own copy of the whole word stream, so it never loses its place.

    Sites show a window of the stream: they drop typed lines from the top and
    add new words at the bottom. Each time we read the page, we find where that
    window sits in our copy and append any new words to the end.
    """

    def __init__(self):
        self.stream = []    # every word seen so far, in order
        self.start = 0      # where the page's first word sits in self.stream

    def update(self, page_words):
        s = self.stream
        for a in range(self.start, len(s) + 1):
            m = min(len(page_words), len(s) - a)
            if page_words[:m] == s[a:a + m]:
                self.start = a
                s.extend(page_words[m:])
                return


def all_frames(ctx):
    """Every frame of every tab - the test may sit inside an iframe."""
    frames = []
    for pg in list(ctx.pages):
        try:
            frames.extend(pg.frames)
        except PWError:
            pass
    return frames


def run_everywhere(ctx, js):
    for fr in all_frames(ctx):
        try:
            fr.evaluate(js)
        except PWError:
            pass


def pick_frame(ctx):
    """Wait for the user to click in the browser; return the frame they clicked in."""
    run_everywhere(ctx, RESET_PICK_JS)
    print("Click once on the block of words in the browser window...")
    while ctx.pages:
        for fr in all_frames(ctx):       # re-listed each round, so late-loading iframes work too
            try:
                if fr.evaluate(PICK_JS):
                    run_everywhere(ctx, STOP_PICK_JS)
                    return fr
            except PWError:
                pass                     # frame is navigating or went away
        time.sleep(0.1)
    raise BrowserClosed


def report(info, fr):
    where = "" if fr.parent_frame is None else f" (inside an iframe: {fr.url})"
    print(f"Found {info['count']} words{where}: {info['preview']} ...")
    print(f"(next time you can skip the click with:  --selector \"{info['selector']}\")")


def lock_box(ctx, selector=None):
    """Find the words box and return the frame it lives in."""
    if selector:
        for fr in all_frames(ctx):
            try:
                info = fr.evaluate(LOCK_BOX_JS, selector)
            except PWError:
                continue
            if info and info["count"]:
                report(info, fr)
                return fr
        print(f"Couldn't find {selector!r} in the page; click on the words instead.")
    while True:
        fr = pick_frame(ctx)
        try:
            info = fr.evaluate(LOCK_BOX_JS, None)
        except PWError:
            info = None
        if info and info["count"]:
            report(info, fr)
            return fr
        print("Couldn't find any words there. Try clicking right on the words.\n"
              "(If the words are drawn as a picture/canvas there is no text to read.)")


def type_test(frame, wpm, seconds=30, count="chars", countdown=3):
    keyboard = frame.page.keyboard
    if countdown:
        for n in range(countdown, 0, -1):
            print(f"Typing in {n}...", end="\r", flush=True)
            time.sleep(1)
        print(" " * 20, end="\r")

    char_step = 60.0 / (wpm * 5)          # "chars": 1 word = 5 characters
    word_time = 60.0 / wpm                # "words": each word gets the same time
    tracker, typed, chars = Tracker(), [], 0
    start = next_t = last_key = None      # the clock starts at the first keystroke,
    idle_since = None                     # which is when typing tests start theirs
    out_of_time = False

    while not out_of_time:
        try:
            words = frame.evaluate(READ_JS)
        except PWError:
            break                         # frame changed (results screen, reload...)
        if not words:
            break
        tracker.update(words)
        if len(typed) >= len(tracker.stream):   # nothing new yet; give the site a moment
            idle_since = idle_since or time.perf_counter()
            if time.perf_counter() - idle_since > 1.5:
                break
            time.sleep(0.05)
            continue
        idle_since = None

        word = tracker.stream[len(typed)]
        keys = word + " "
        step = word_time / len(keys) if count == "words" else char_step
        for ch in keys:
            if start is None:
                start = next_t = time.perf_counter()
            if seconds and next_t - start >= seconds - 1e-3:
                out_of_time = True        # the next key would land after the test ends
                break
            wait = next_t - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            keyboard.type(ch)
            last_key = time.perf_counter()
            next_t += step                # fixed schedule: short hiccups are caught up
            chars += 1
        else:
            typed.append(word)

    if start is None:
        print("Nothing was typed.")
        return typed
    elapsed = max(last_key - start, 1e-6)
    minutes = (seconds or elapsed) / 60
    print(f"Typed {len(typed)} words ({chars} characters) in {elapsed:.1f}s.")
    print(f"Expected result over {seconds or elapsed:.0f}s: "
          f"~{chars / 5 / minutes:.0f} WPM by characters, ~{len(typed) / minutes:.0f} WPM by words.")
    return typed


def wait_until_closed(ctx):
    """Keep the script (and so the browser) alive until the user closes the window."""
    closed = []
    ctx.on("close", lambda *_: closed.append(True))
    while not closed and ctx.pages:
        try:
            ctx.pages[0].wait_for_timeout(500)   # lets Playwright notice closed tabs
        except PWError:
            time.sleep(0.1)


def main():
    ap = argparse.ArgumentParser(description="Auto-typer for browser typing tests.")
    ap.add_argument("url", nargs="?", help="page to open (optional)")
    ap.add_argument("--wpm", type=float, default=100)
    ap.add_argument("--seconds", type=float, default=30,
                    help="test length in seconds; 0 = no limit (default 30)")
    ap.add_argument("--count", choices=["chars", "words"], default="chars",
                    help="how the site counts WPM (default chars = 5 characters per word)")
    ap.add_argument("--browser", choices=["chromium", "firefox"], default="chromium")
    ap.add_argument("--selector", default=None)
    ap.add_argument("--profile", default=".autotyper-profile",
                    help="folder that keeps the browser's logins between runs")
    args = ap.parse_args()
    if args.wpm <= 0:
        ap.error("--wpm must be more than 0")

    with sync_playwright() as p:
        ctx = getattr(p, args.browser).launch_persistent_context(
            args.profile, headless=False, no_viewport=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            if args.url:
                page.goto(args.url)
            try:
                input("Open the typing test in the browser, then press Enter here... ")
            except EOFError:
                pass
            frame = lock_box(ctx, args.selector)
            type_test(frame, args.wpm, args.seconds, args.count)
            print("\nDone. The browser stays open - close its window when you're finished "
                  "(or press Ctrl+C here).")
            wait_until_closed(ctx)
        except KeyboardInterrupt:
            print("\nStopped.")
        except BrowserClosed:
            print("The browser was closed.")
        except PWError as e:
            # Don't take the browser down with us: report and let the user look.
            print(f"\nBrowser error: {e}\nThe browser stays open - close it when you're done.")
            try:
                wait_until_closed(ctx)
            except KeyboardInterrupt:
                pass
        finally:
            try:
                ctx.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
