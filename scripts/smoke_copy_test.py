"""Check the built app runs the local-copy rig test: --copy-test new, overwrite and swap on a
throwaway home folder, each leaving a 1920x1080 "Copy test.png" with new contents and no .part
file; new a second time refused; look saying ProPresenter isn't open (there's none on CI).
On Windows the overwrite in place keeps the file's identity, and the swap gives a new one.

    python scripts/smoke_copy_test.py "dist/Smart Explorer/Smart Explorer.exe"
    python scripts/smoke_copy_test.py .venv/bin/python desktop.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image


def main(cmd):
    home = Path(tempfile.mkdtemp(prefix="se-copy-"))
    folder = home / "ProPresenter Media" / "Copy test"
    screen = folder / "Copy test.png"
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))

    def run(step):
        return subprocess.run(cmd + ["--copy-test", step], env=env, timeout=120).returncode

    def log():
        try:
            return (home / ".smart-explorer" / "copy-test.log").read_text("utf-8")
        except OSError:
            return "(no copy-test.log)"

    seen = []
    for step in ("new", "overwrite", "swap"):
        if run(step) != 0 or not screen.is_file():
            print("%s didn't put the screen in\n%s" % (step, log()))
            return 1
        with Image.open(screen) as img:
            if img.size != (1920, 1080):
                print("%s made a %s screen, not 1920x1080" % (step, img.size))
                return 1
        data, ident = screen.read_bytes(), os.stat(screen).st_ino
        if any(data == d for d, _ in seen):
            print("%s didn't change the screen\n%s" % (step, log()))
            return 1
        seen.append((data, ident))
        left = sorted(p.name for p in folder.iterdir())
        if left != [screen.name]:
            print("after %s the folder holds %s" % (step, left))
            return 1
    if sys.platform == "win32" and seen[0][1]:  # NTFS file ids: the same file, then a new one
        if seen[1][1] != seen[0][1] or seen[2][1] == seen[1][1]:
            print("overwrite should keep the file and swap replace it: %s" % [i for _, i in seen])
            return 1
    if run("new") != 1 or "already in" not in log():
        print("a second new wasn't refused\n" + log())
        return 1
    if run("look") != 1 or "ProPresenter isn't open" not in log() and "Can't find ProPresenter" not in log():
        print("look didn't say ProPresenter isn't open\n" + log())
        return 1
    print("copy test: new, overwrite and swap in place\n" + log())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
