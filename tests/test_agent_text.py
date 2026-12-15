"""An agent writes text in a sketch (font, size, bold, italic, angle) and
embosses it on a part; an Inventor file with its plugin switched off is
refused with what to ask the user, not as a broken InventCraft file."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_agtext_")
import harness  # noqa: E402,F401

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


ws = Workspace()
doc = ops.call(ws, "new_document", {})["doc"]
got = ops.call(ws, "build", {"doc": doc, "ops": [
    {"op": "primitive", "kind": "box", "a": 80, "b": 30, "c": 10},
    {"op": "sketch", "id": "s", "plane": {"origin": [0, 0, 10],
                                          "normal": [0, 0, 1],
                                          "x": [1, 0, 0]},
     "entities": [{"text": {"text": "IITEG", "at": [5, 8], "size": 12,
                            "font": "Arial", "bold": True}, "id": "t"}]},
    {"op": "emboss", "sketch": "$s", "profiles": "all", "depth": 1,
     "mode": "emboss"}]})
check("the build takes a text and embosses it", got.get("ok") is not False,
      got.get("error"))
d = ws.get(doc).document
texts = [t for f in d.features if getattr(f, "sketch", None) is not None
         for t in f.sketch.texts.values()]
check("the sketch keeps the text as written",
      len(texts) == 1 and texts[0].text == "IITEG" and texts[0].bold
      and texts[0].font == "Arial" and abs(texts[0].size - 12) < 1e-9,
      [(t.text, t.font, t.size, t.bold) for t in texts])
check("the letters stand on the part", got.get("after", {}).get("volume", 0)
      > 80 * 30 * 10 + 1, got.get("after"))

bad = ops.call(ws, "build", {"doc": doc, "ops": [
    {"op": "sketch", "plane": "XY", "entities": [{"text": {"at": [0, 0]}}]}]})
check("a text with no words is refused, saying how to write one",
      bad.get("ok") is False and "words" in bad["error"]["message"]
      and "IITEG" in str(bad["error"]["hints"]), bad.get("error"))

ipt = os.path.join(tempfile.mkdtemp(), "bracket.ipt")
open(ipt, "wb").write(b"not really")
try:
    ops.call(ws, "open_document", {"path": ipt})
    check("an .ipt with its plugin off says so", False)
except BridgeError as exc:
    check("an .ipt with its plugin off says so, and what to ask",
          exc.kind == "PLUGIN_OFF" and "Manage Plugins" in str(exc.hints),
          (exc.kind, exc))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
