"""A project under git with each document kept as text (ideas 4 and 203):
a change read as a diff, two people's work merged, a pull opened."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft import batch  # noqa: E402
from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import fileformat, gitcheck, gittree, project  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:900]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


work = tempfile.mkdtemp(prefix="ic_git_")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t.test",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t.test"}


def git(where, *args, ok=True):
    r = subprocess.run(["git", "-C", where, "-c", "commit.gpgsign=false"]
                       + list(args), capture_output=True, text=True,
                       encoding="utf-8", env=ENV)
    if ok and r.returncode:
        raise RuntimeError("git %s: %s%s" % (args, r.stdout, r.stderr))
    return r.stdout


print("the text")
odd = {"a": [1, 2.5, 1e-17, None, True], "code": "x = 1\n\nif x:\n    y()\n",
       "points": [[i * 0.1, 2.0, 3.0] for i in range(40)], "e": {}, "n": [],
       "name": "Ø20 šķīvis", "deep": {"k": {"j": ["a\nb", "c"]}}}
text = gittree.dumps(odd)
check("comes back the same", gittree._joined(json.loads(text)) == odd)
check("points a line each, short lists on one",
      "\n  [0.0, 2.0, 3.0],\n" in text
      and '"a": [1, 2.5, 1e-17, null, true]' in text, text[:400])
check("code as its lines", '"if x:"' in text)

print("a project switched on")
ours = os.path.join(work, "ours")
os.makedirs(ours)
git(work, "init", "-q", "-b", "main", ours)
proj = project.Project.create("Cart", ours)
ws = Workspace()
O = ops.OPS


def part(name):
    h = O["new_document"](ws, type="part")["doc"]
    O["properties"](ws, doc=h, parameters={"W": "40"})
    O["build"](ws, doc=h, ops=[
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": ["W", 20]}}]},
        {"op": "extrude", "id": "Plate", "sketch": "$s", "distance": 10}])
    return h, ws.get(h).document.save(os.path.join(ours, name + ".icpart"))


h, path = part("Bracket")
check("off: no folder", not os.path.exists(path + ".src"))
proj.remember(path)
lines = project.keep_for_git(proj)
src = path + ".src"
check("on: every file has its folder", os.path.isfile(
    os.path.join(src, "model.json")), lines)
features = os.listdir(os.path.join(src, "features"))
check("a file a feature", len(features) == 2
      and any(f.endswith("-extrude.json") for f in features), features)
check("the documents are left out of git",
      "*.icpart" in open(os.path.join(ours, ".gitignore")).read())
kept = json.load(open(proj.path, encoding="utf-8"))
check("and so is this machine's own", "recent" not in kept
      and "folder" not in kept and project.Project.load(
          proj.path).recent[0]["path"] == path, kept)
again = gittree.load(src)
check("the folder is the document", again[1] == fileformat.read(
    path).geometry)
git(ours, "add", "-A")
git(ours, "commit", "-qm", "first")
files = git(ours, "ls-files")
check("what is committed", "Bracket.icpart.src/model.json" in files
      and "Bracket.icpart\n" not in files and "local.json" not in files,
      files)

print("a save, as a change to read")
d = ws.get(h).document
d.save(path)
check("saved again as it was: nothing to commit",
      git(ours, "status", "--porcelain") == "", git(ours, "diff"))
O["properties"](ws, doc=h, parameters={"W": "55"}, material="Steel, Mild")
d.save(path)
diff = git(ours, "diff")
check("the parameter in the diff", '"55"' in diff, diff)
page = open(os.path.join(src, "README.md"), encoding="utf-8").read()
check("the page says what it is", "| W | 55 |" in page
      and "Steel, Mild" in page and "| Size | 55 x 20 x 10 mm |" in page
      and "| Mass | " in page and "2. " in page, page)
git(ours, "commit", "-qam", "wider")

print("somebody else")
theirs = os.path.join(work, "theirs")
git(work, "clone", "-q", ours, theirs)
their = os.path.join(theirs, "Bracket.icpart")
check("a clone has the text alone", not os.path.exists(their)
      and os.path.isdir(their + ".src"))


class Store(dict):
    def set(self, k, v):
        self[k] = v


manager = project.ProjectManager(Store(), home=work)
manager.activate(os.path.join(theirs, "Cart.icproj"))
check("opening the project makes the files", os.path.isfile(their))
td = Document.load(their)
check("the same part", abs(td.mass_properties()["volume_mm3"] - 11000) < 1e-3)
check("and nothing to commit for it",
      git(theirs, "status", "--porcelain") == "",
      git(theirs, "status", "--porcelain"))

print("both at once, merged by git")
td.features[1].name = "Base plate"
td.modified = True
td.save(their)
git(theirs, "commit", "-qam", "named")
O["properties"](ws, doc=h, parameters={"W": "60"})
d.save(path)
git(ours, "commit", "-qam", "wider still")
git(ours, "remote", "add", "them", theirs)
time.sleep(0.05)
out = git(ours, "pull", "-q", "--no-rebase", "--no-edit", "them", "main",
          ok=False)
state = git(ours, "status", "--porcelain")
stuck = [k for k in state.splitlines() if k[:2] in ("UU", "AA")]
check("only the page can be in both", all("README" in k for k in stuck),
      state)
if stuck:
    git(ours, "checkout", "--ours", "Bracket.icpart.src/README.md")
    git(ours, "add", "-A")
    git(ours, "commit", "-qm", "merged")
both = Document.load(path)
check("both changes in the file", both.features[1].name == "Base plate"
      and abs(both.mass_properties()["volume_mm3"] - 12000) < 1e-3,
      (both.features[1].name, both.mass_properties()))

print("a conflict")
feature = os.path.join(src, "features", [f for f in features if
                                         "extrude" in f][0])
good = open(feature, encoding="utf-8").read()
with open(feature, "w", encoding="utf-8") as f:
    f.write("<<<<<<< HEAD\n" + good + "=======\n" + good + ">>>>>>> x\n")
os.utime(feature, (time.time() + 2,) * 2)
try:
    fileformat.read(path)
    check("said, with the file to settle", False)
except fileformat.FileFormatError as exc:
    check("said, with the file to settle", "merge conflict" in str(exc)
          and "extrude" in str(exc), exc)
both.save(path)
check("a save keeps its hands off it",
      open(feature, encoding="utf-8").read().startswith("<<<<<<<"))
out = io.StringIO()
check("sync says so and fails", gittree.sync(ours).stuck != []
      and gittree.main([ours]) == 1)
with open(feature, "w", encoding="utf-8", newline="\r\n") as f:
    f.write(good)
check("settled, with git's own line ends", gittree.sync(ours).stuck == []
      and Document.load(path).features[1].name == both.features[1].name)

print("deleted")
h2, extra = part("Extra")
check("a new file has its text at once", os.path.isdir(extra + ".src"))
os.remove(extra)
got = gittree.sync(ours)
check("deleted here is not made again", got.deleted_here == ["Extra.icpart"]
      and not os.path.exists(extra), got)
shutil.rmtree(extra + ".src")
h3, extra = part("Extra")
shutil.rmtree(extra + ".src")
got = gittree.sync(ours)
check("deleted by others is not written again",
      got.deleted_there == ["Extra.icpart"]
      and not os.path.exists(extra + ".src") and os.path.exists(extra), got)
os.remove(extra)

print("on a build machine")
ci = os.path.join(work, "ci")
git(work, "clone", "-q", ours, ci)
out = io.StringIO()
check("a bare clone is built and checked", batch.check(ci, stream=out) == 0
      and "1 of 1 documents pass" in out.getvalue(), out.getvalue())

summary = os.path.join(work, "summary.md")
os.environ.update(GITHUB_ACTIONS="true", GITHUB_STEP_SUMMARY=summary,
                  GITHUB_WORKSPACE=ci)
body = os.path.join(ci, "Bracket.icpart.src", "model.json")
text = open(body, encoding="utf-8").read()
with open(body, "w", encoding="utf-8") as f:
    f.write(text.replace('"60"', '"61"'))
os.utime(body, (time.time() + 2,) * 2)
out = io.StringIO()
check("text changed by hand: its page no longer agrees",
      batch.check(ci, stream=out) == 1 and "its page says 60 x" in
      out.getvalue(), out.getvalue())
check("only a warning when asked", batch.check(
    ci, stream=io.StringIO(), warn=True) == 0)
with open(body, "w", encoding="utf-8") as f:
    f.write(text.replace('"60"', '"nonsense("'))
os.utime(body, (time.time() + 4,) * 2)
held, sys.stdout = sys.stdout, io.StringIO()
code = batch.check(ci, stream=out, warn=True)
marks, sys.stdout = sys.stdout.getvalue(), held
check("a model that no longer builds fails the check", code == 1
      and "::error file=Bracket.icpart.src/model.json::" in marks, marks)
with open(body, "w", encoding="utf-8") as f:
    f.write("<<<<<<< a\n")
os.utime(body, (time.time() + 6,) * 2)
out = io.StringIO()
check("nor is one in a conflict passed over", batch.check(
    ci, stream=out, warn=True) == 1 and "0 of 1" in out.getvalue(),
    out.getvalue())
page = open(summary, encoding="utf-8").read()
check("a table on the run's page", "| ❌ | Bracket.icpart |" in page
      and "| ⚠️ | Bracket.icpart |" in page, page)
for k in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_WORKSPACE"):
    del os.environ[k]
flow = gitcheck.write(ours, "9.9.9")
said = open(flow, encoding="utf-8").read()
check("the workflow, in the repository", flow == os.path.join(
    gitcheck.top_of(ours), ".github", "workflows", "inventcraft.yml")
      and '"9.9.9"' in said and '--check "." --warn' in said, flow)
try:
    gitcheck.write(ours)
    check("one that is there is left alone", False)
except ValueError:
    check("one that is there is left alone", True)

print("the switch in the window")
from PySide6 import QtWidgets  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.projects import ProjectEditDialog  # noqa: E402
dialog = ProjectEditDialog(project.Project.load(proj.path))
check("it shows as on", dialog.git_text.isChecked())
if os.environ.get("IC_SHOT"):
    dialog.show()
    app.processEvents()
    dialog.grab().save(os.environ["IC_SHOT"])

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
