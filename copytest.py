"""The rig test for local copies (design: Rig tests before release).

`Smart Explorer --copy-test STEP [FOLDER]` writes a test screen, "Copy test.png", into FOLDER the
way Smart Explorer writes ProPresenter's local copies, one step at a time, so a tech can watch
what ProPresenter does with each. FOLDER defaults to ~/ProPresenter Media/Copy test.

  new        screen A arrives as a new file: copied as "Copy test.png.part", then renamed.
             ProPresenter's smart playlist should list it, and never the .part file.
  overwrite  screen B written over the same file, in place (same file, new contents).
  swap       screen C swapped in under the same name: a .part file, then one os.replace.
             This is how Smart Explorer updates a copy today, and how loop videos go in.
  look       finds ProPresenter's port by itself and says which playlists show "Copy test".

After overwrite and after swap: does the run sheet entry still work (no "?"), and does it show
the new screen? It says how each step went in a notification and in copy-test.log, as the app
has no window then. It never asks ProPresenter to change anything.
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

import config
import loops
import mirror
import notify
import propresenter
from looptest import _font

NAME = "Copy test"
STEPS = {  # step: (letter, colour, what happened to the file)
    "new": ("A", (79, 70, 229), "A new file"),
    "overwrite": ("B", (6, 118, 71), "Written over in place"),
    "swap": ("C", (180, 83, 9), "Swapped in"),
}
HOW = "Run it with one of: new, overwrite, swap, look."


def _screen(path: Path, step: str) -> Path:
    letter, colour, what = STEPS[step]
    img = Image.new("RGB", (loops.W, loops.H), colour)
    draw = ImageDraw.Draw(img)
    for text, size, y in (("Copy test", 90, 250), (letter, 320, 520), (what, 70, 800),
                          (datetime.now().strftime("%a %H:%M:%S"), 50, 900)):
        draw.text((loops.W // 2, y), text, font=_font(size), fill="white", anchor="mm")
    img.save(path)
    return path


def _overwrite(src: Path, final: Path) -> None:
    """The same file, new contents: opened as it is, written from the start, cut to length."""
    data = src.read_bytes()
    with open(final, "r+b") as f:
        f.write(data)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def _log(line: str) -> None:
    try:
        with open(config.CONFIG_DIR / "copy-test.log", "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), line))
    except OSError:
        pass


def _done(say, code: int, text: str) -> int:
    _log(text)
    say(text)
    return code


def _folder(folder: str | None) -> Path | None:
    """The test folder: the one given, which must be there, or ~/ProPresenter Media/Copy test, made if needed."""
    if folder:
        folder = config.clean_folder(folder)
        return Path(folder) if folder and os.path.isdir(folder) else None
    path = config.default_copy_folder(NAME)
    path.mkdir(parents=True, exist_ok=True)
    return path


def look(get=None, locate=None) -> tuple[int, str]:
    """Where ProPresenter answers, and which of its playlists show "Copy test". Only reads."""
    found = (locate or propresenter.locate)(config.watch_settings()["propresenter_port"], get=get)
    if not found["port"]:
        return 1, "Copy test: %s%s" % (found["text"], "" if found["text"].endswith("?") else ".")
    base, key = propresenter.base_url(found["port"]), NAME.casefold()
    try:
        bins = [p for p, names in propresenter.media_bin(base, get).items() if key in {n.casefold() for n in names}]
        sheets = sorted({u["playlist"] for u in propresenter.playlist_media(base, get) if u["item"].casefold() == key})
    except (propresenter.Unavailable, propresenter.Unreadable) as e:
        return 1, "Copy test: %s, but its playlists couldn't be read: %s" % (found["text"], e)
    in_bin = ("'Copy test' is in the media playlist %s" % ", ".join(bins) if bins
              else "'Copy test' isn't in any media playlist yet")
    in_sheet = "The playlist %s uses it" % ", ".join(sheets) if sheets else "No playlist uses it yet"
    return (0 if bins else 1), "Copy test: %s. %s. %s." % (found["text"], in_bin, in_sheet)


def main(step: str = "", folder: str | None = None, say=notify.notify, get=None) -> int:
    """Returns 0 when the step did what it says, else 1."""
    step = (step or "").strip().lower()
    if step == "look":
        code, text = look(get)
        return _done(say, code, text)
    if step not in STEPS:
        return _done(say, 1, "Copy test: %s" % HOW)
    where = _folder(folder)
    if where is None:
        return _done(say, 1, "Copy test: can't find the folder %s." % folder)
    final = where / (NAME + ".png")
    work = loops.fresh(config.CONFIG_DIR / "copytest")
    src = _screen(work / "screen.png", step)
    letter = STEPS[step][0]
    try:
        if step == "new":
            mirror._put(src, final, replace=False, beat=lambda: None)  # the very code that adds a copy
        elif not final.exists():
            return _done(say, 1, "Copy test: there's no %s in %s yet. Run the new step first." % (final.name, where))
        elif step == "overwrite":
            _overwrite(src, final)
        else:
            mirror._put(src, final, replace=True, beat=lambda: None)  # the very code that updates a copy
    except FileExistsError:
        return _done(say, 1, "Copy test: %s is already in %s. Delete it to test a new file again, or run "
                             "overwrite or swap." % (final.name, where))
    except PermissionError:
        return _done(say, 1, "Copy test: screen %s couldn't go in, %s is in use. Take it off screen in "
                             "ProPresenter and run the step again." % (letter, final.name))
    except OSError as e:
        return _done(say, 1, "Copy test: screen %s couldn't go in: %s" % (letter, e))
    check = {"new": "Check ProPresenter's smart playlist lists it (and no .part file), then add it to a test playlist.",
             "overwrite": "Does the test playlist still show it (no \"?\"), as screen B?",
             "swap": "Does the test playlist still show it (no \"?\"), as screen C?"}[step]
    return _done(say, 0, "Copy test: screen %s is in %s as %s (%s). %s"
                 % (letter, where, final.name, STEPS[step][2].lower(), check))


if __name__ == "__main__":  # python copytest.py STEP [FOLDER], from a source checkout
    import sys
    raise SystemExit(main(*sys.argv[1:3]))
