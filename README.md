# autotyper

A small Python script that types the words of a browser typing test for you,
at the exact speed you choose.

It reads the words straight out of the page and sends real keystrokes through
a real browser (via [Playwright](https://playwright.dev/python/)). It doesn't
need a blinking cursor or a screenshot: it keeps track of where it is by itself,
even on tests that scroll the text as you type.

## Features

- **Works on embedded tests.** Finds the words when the test sits inside an
  `<iframe>` (including cross-origin ones), inside a web component (shadow DOM),
  or under a transparent layer that covers the words.
- **Exact pacing.** Spreads keystrokes evenly over the test length (30 s by
  default), starting at the first keystroke, so the site's result lands on the
  WPM you asked for.
- **Two WPM formulas.** Standard "5 characters = 1 word", or "1 typed word =
  1 word" for sites that count words.
- **Keeps up with scrolling text.** Keeps its own copy of the word stream, so
  tests that drop typed lines and add new words don't throw it off.
- **Leaves the browser open** when it's done, so you can read your result.
- **Remembers logins.** Uses a persistent browser profile, so you only sign in
  to a site once.

## Install

You need Python 3.9 or newer.

```bash
git clone https://github.com/ahmedsalhi55/autotyper.git
cd autotyper
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium        # or: playwright install firefox
```

## Usage

```bash
python autotyper.py https://some-typing-site.com --wpm 70
```

1. A browser window opens. Go to the test (log in etc. if needed).
2. Press **Enter** in the terminal.
3. Click once on the block of words in the browser. A yellow box shows what
   will be picked as you move the mouse.
4. It counts down 3 seconds and starts typing.
5. When it's done, the browser stays open. Close the window when you're
   finished, or press **Ctrl+C** in the terminal.

After the click, the script prints a `--selector` you can pass next time to
skip the click step.

### Options

| Option | Default | What it does |
|---|---|---|
| `url` | none | Page to open at start (optional). |
| `--wpm N` | `100` | Target speed in words per minute. |
| `--seconds N` | `30` | Length of the test. Typing is spread evenly over exactly this long. `0` = no limit (type until the words run out). |
| `--count MODE` | `chars` | How the site turns typing into WPM: `chars` or `words` (see below). |
| `--browser` | `chromium` | `chromium` or `firefox`. |
| `--selector CSS` | none | Words box to use, so you can skip the click. Shadow-root hops are written as `>>>`. |
| `--profile DIR` | `.autotyper-profile` | Folder that keeps the browser's cookies and logins between runs. |

### Matching the site's WPM

Typing tests compute WPM in one of two ways, and `--count` lets you match it:

- **`chars` (default, the standard):** every 5 characters typed, spaces
  included, count as one word. At `--wpm 60` the script types 300 characters a
  minute.
- **`words`:** every word counts as one, however long it is. At `--wpm 60`
  each word (plus its space) takes exactly one second.

At the end the script prints the result you should expect under both formulas.
If the site's number is a little higher or lower than your target, try the
other mode. Most sites don't count a half-typed last word, so the result can
come out a few WPM under the target, more so on short tests.

## Try it on the demo page

The `demo/` folder has a small typing test you can run on your own computer.
The words are inside an iframe and a shadow-DOM component, with a transparent
layer on top, which are the hard cases.

```bash
python -m http.server 8000 --directory demo
```

Then, in a second terminal:

```bash
python autotyper.py http://localhost:8000 --wpm 80
```

The demo shows its own WPM score when its 30 seconds are up.

## Running the test

`tests/test_demo.py` drives the demo page in a headless browser and checks that
the words are found, typed without mistakes, and scored at the target WPM. It
takes about 35 seconds.

```bash
python tests/test_demo.py
```

## Troubleshooting

- **"Couldn't find any words there."** Click right on the words, not on the
  empty space around them. If the words are drawn as a picture or on a
  `<canvas>`, there is no text to read, so this script can't work on that test.
- **Nothing gets typed in the box.** Click the words (or the test's input box)
  so it has keyboard focus before the countdown ends.
- **It stops early.** The script stops when the page stops showing new words
  for 1.5 seconds, or when the test's frame reloads (for example, to show your
  results).

## Responsible use

This is meant for practice sites, for testing your own typing tests, and for
seeing how such tests behave. Don't use it to pass off a score as your own on
an assessment that is meant to measure *your* typing, such as a job application
or an exam, and check the rules of any site you use it on.

> **Privacy note:** the `.autotyper-profile/` folder holds the cookies and
> saved logins of the browser the script opens. It's listed in `.gitignore`.
> Don't share or commit it.

## License

[MIT](LICENSE)
