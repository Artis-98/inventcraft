"""No scheme shows a colour of another one.

    python tests/test_theme_colours.py

The strip over an assembly's tree kept the old gold line in every scheme:
its style was filled in while the module loaded, before a scheme is chosen.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.ui import theme  # noqa: E402

FAILS = []
for name in theme.THEMES:
    theme.set_theme(name)
    css = theme.stylesheet().lower()
    other = theme.LIGHT["accent"].lower()
    good = theme.C.accent.lower() in css and (
        theme.C.accent.lower() == other or other not in css)
    print(("  PASS  " if good else "  FAIL  ") + name)
    if not good:
        FAILS.append(name)
print("ALL PASSED" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.exit(1 if FAILS else 0)
