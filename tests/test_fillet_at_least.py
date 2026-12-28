"""A size found by a search that ran out of time is offered as one that
fits, never as the largest: a slow computer offered 4.1 for the largest
round where 6 went on.  Asked again, it is no surer than it was.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    ChamferFeature, FilletFeature, PrimitiveFeature)
from inventcraft.ui import i18n  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the search")


def slow(limit, wait):
    def attempt(size):
        time.sleep(wait)
        if size > limit:
            raise kernel.KernelError("no")
    return attempt


size, sure = kernel.largest_that_fits(slow(6.0, 0.0), 8.0)
check("with time enough it is sure", sure and abs(size - 6) < 0.05,
      (size, sure))
size, sure = kernel.largest_that_fits(slow(6.0, 0.02), 8.0, seconds=0.05)
check("cut short it is not", size and not sure, (size, sure))
size, sure = kernel.largest_that_fits(slow(0.0, 0.0), 8.0)
check("nothing fits", size is None, size)

look = kernel.largest_that_fits
FULL = look.__defaults__


def failed(kind, seconds):
    """A round or chamfer far too big, with that long to search."""
    look.__defaults__ = FULL[:-1] + (seconds,)
    d = Document()
    d.add_feature(PrimitiveFeature(kind="box", a="60", b="40", c="12"))
    f = kind(all_edges=True)
    setattr(f, "radius" if kind is FilletFeature else "distance", "30")
    d.add_feature(f)
    d.rebuild()
    look.__defaults__ = FULL
    return d, d.features[1]


print("what a feature says")
for kind in (FilletFeature, ChamferFeature):
    kernel._FITS.clear()
    d, f = failed(kind, 0.0)
    check("cut short: at least", "At least %g fits" % (f.largest or 0)
          in f.error and "largest" not in f.error, f.error)
    d.rebuild()
    check("built again it says the same", "At least" in f.error
          and "largest" not in f.error, f.error)
    kernel._FITS.clear()
    d, f = failed(kind, 120.0)
    check("searched to the end: the largest", "The largest that fits is"
          in f.error, f.error)

print("the window")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
for seconds, words in ((0.0, "at least this fits"),
                       (120.0, "the largest that fits")):
    kernel._FITS.clear()
    d, f = failed(FilletFeature, seconds)
    win.new_document(prompt=False)
    win.document.load_dict(json.loads(d.snapshot()))
    look.__defaults__ = FULL[:-1] + (seconds,)
    win.rebuild()
    win.edit_feature(win.document.features[1].id)
    dialog = win._active_dialog
    dialog.preview()
    button = dialog.use_largest
    check("its button: " + words, words in button.text(), button.text())
    check("and what it tells about itself", (
        "larger one may" in button.toolTip()) == (seconds == 0.0),
        button.toolTip())
    dialog.reject()
    look.__defaults__ = FULL

print("the size offered is the one in the message, back and forth too")
kernel._FITS.clear()
look.__defaults__ = FULL[:-1] + (120.0,)
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="60", b="40", c="12"))
d.add_feature(FilletFeature(all_edges=True, radius="30"))
d.rebuild()
small = d.features[1].largest
d.features[0].c = "20"
d.rebuild()
large = d.features[1].largest
check("a thicker part takes a larger one", large > small, (small, large))
d.features[0].c = "12"
d.rebuild()
f = d.features[1]
check("back to the thin one, the size is its own again",
      f.largest == small and "is %g" % small in f.error,
      (f.largest, f.error))
d.load_dict(json.loads(d.snapshot()))
d.rebuild()
f = d.features[1]
check("and after an undo there is still one to offer",
      getattr(f, "largest", None) == small, f.error)
look.__defaults__ = FULL

print("in every language")
LANG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "inventcraft", "ui", "assets", "lang")
for name in sorted(os.listdir(LANG)):
    if not name.endswith(".json"):
        continue
    with open(os.path.join(LANG, name), encoding="utf-8") as f:
        text = f.read()
    check(name, all('"%s"' % key in text for key in (
        "Use %s, at least this fits",
        "This size works on these edges; a larger one may too")))
    i18n.load(name[:-5])
    for ends in ("The largest that fits is 6", "At least 4.1 fits"):
        for it in ("fillet failed - radius 8.000", "chamfer failed - "
                   "distance 8.000"):
            said = "Rib: %s is probably too large. %s" % (it, ends)
            check("%s: %s" % (name, ends), i18n.tr(said) != said
                  and ends not in i18n.tr(said)
                  and ends.strip(" fits").split()[-1] in i18n.tr(said),
                  i18n.tr(said))

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
