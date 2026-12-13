# Route to Mouse

Moves NVDA's browse mode cursor to the text under the mouse pointer and reads from there.
This is the NVDA equivalent of "Route PC cursor to JAWS cursor" in JAWS.

It is for anyone who uses the mouse and NVDA together.
For example, a low vision user might point at a paragraph and have NVDA continue reading from it,
or a sighted colleague might point at something on the page.
NVDA can already follow clicks on links and form fields, but not on plain text.
This add-on fills that gap ([nvaccess/nvda#4896](https://github.com/nvaccess/nvda/issues/4896)).

**Status: early test release.**
Please report what works and what doesn't (see "Reporting problems" below).

## Installing

1. Download the `.nvda-addon` file from the [latest release](https://github.com/RyanMcCleary/route-to-mouse/releases/latest).
Test releases are marked "Pre-release".
1. Open the downloaded file, by pressing `enter` on it in File Explorer or your browser's downloads list.
1. NVDA asks whether to install the add-on.
Choose Yes, then restart NVDA when asked.

Requires NVDA 2026.1 or later.
To update, install a newer release the same way.
To remove the add-on, use NVDA menu, Tools, Add-on store, Installed add-ons.

## Using it

Open a web page in browse mode, put the mouse pointer over some text, and press `NVDA+numpadPlus`.
In the laptop layout, press `NVDA+control+shift+m`.
The browse mode cursor moves to the word under the mouse, and NVDA reads from there.
You can then use the usual browse mode keys (arrows, say all, quick navigation) from that point.

If you were in focus mode, NVDA switches to browse mode first.

| Command | Desktop layout | Laptop layout |
| --- | --- | --- |
| Move the browse mode cursor to the mouse and read | `NVDA+numpadPlus` | `NVDA+control+shift+m` |
| Change what is read afterwards (word, line or sentence) | `NVDA+control+numpadPlus` | None |
| Copy a diagnostic report for a bug report | `NVDA+shift+numpadPlus` | None |

All commands can be reassigned in NVDA menu, Preferences, Input gestures, under "Browse mode".
In the laptop layout, the last two commands have no keys by default; assign them there if you need them.

### Settings

These are in NVDA menu, Preferences, Settings, Route to Mouse.

* **After routing to the mouse, read:** what NVDA reads after moving the cursor.
  * From the word under the mouse to the end of the line (the default).
  * The whole line.
  * The sentence under the mouse.
  The cursor moves to the start of that sentence.
* **Move to the start of the word under the mouse:** on by default.
When off, the cursor lands on the exact character under the mouse.

## What to test

The most useful feedback right now covers:

* Firefox, Chrome and Edge.
* Pointing at plain text in the middle of a paragraph, at links in the middle of a sentence, in tables, inside iframes, and at form fields.
* Starting from focus mode as well as browse mode.
* NVDA's mouse tracking turned off (`NVDA+m`).
* Other browse mode documents: Electron apps, Word in browse mode, and Adobe Reader.

Known limitations:

* Routing is precise, down to the word, in Firefox and Chromium-based browsers.
Elsewhere it moves to the start of the element under the mouse.
* Holding NVDA and clicking (`NVDA+click`) to route is planned, but not in this release.

## Reporting problems

If routing goes to the wrong place, says the wrong thing, or refuses:

1. Leave the mouse where it is.
1. Press `NVDA+shift+numpadPlus`.
In the laptop layout, first assign keys to "Copies a report about the mouse and the last routing attempt" in Input gestures.
This copies a report to the clipboard describing the mouse position and your last routing attempt.
It changes nothing.
1. [Open an issue](https://github.com/RyanMcCleary/route-to-mouse/issues/new/choose) and paste the report into it, along with what you expected to happen.
Please mention the page if it's public.

The report contains the text of the element under the mouse and the names of nearby elements.
Check it before posting if the page is private.

## License

GPL v2 or later.
See [COPYING.txt](COPYING.txt).
