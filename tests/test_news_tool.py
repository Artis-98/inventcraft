"""tools/news.py says what is wrong with a notices file before it goes
out: the starter it writes is clean; a repeated id, an unknown kind, a
question with one answer and a picture from elsewhere are each named."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import news as tool                                          # noqa: E402
from inventcraft.core import news                            # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def found(raw):
    return tool.problems(raw, news.parse(json.dumps({"notices": raw}).encode()))


check("the starter is clean", not found(tool.STARTER["notices"]),
      found(tool.STARTER["notices"]))
check("the starter is a project notice with the loading screen",
      tool.STARTER["notices"][0]["kind"] == "project"
      and tool.STARTER["notices"][0]["image"] == "app:splash")
bad = [{"id": "a", "kind": "info", "title": "One"},
       {"id": "a", "kind": "poll", "title": "Two"},
       {"id": "b", "kind": "question", "title": "Three", "choices": ["x"]},
       {"id": "c", "kind": "info", "title": "Four",
        "image": "https://example.com/x.png", "start": "5 Jan"},
       {"kind": "info"}]
said = " / ".join(found(bad))
check("a repeated id is named", "used twice" in said, said)
check("an unknown kind is named", "'poll'" in said, said)
check("a question with one answer is named", "two choices" in said, said)
check("a picture from elsewhere is named", "example.com" in said, said)
check("a date that is not YYYY-MM-DD is named", "5 Jan" in said, said)
check("a notice without an id or title is named",
      "needs an id" in said and "no title" in said, said)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
