"""What the tests leave in the temporary folder is taken away, and nothing
else is.  Tried in a folder made up here, never in the real one.

    python tests/test_test_folders.py
"""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import test_folders as folders                          # noqa: E402

top = tempfile.mkdtemp(prefix="ic_triad_")
temp, outside = os.path.join(top, "temp"), os.path.join(top, "outside")
os.makedirs(temp)
os.makedirs(outside)
with open(os.path.join(outside, "keep.txt"), "w") as fp:
    fp.write("somebody's")


def put(name, days):
    path = os.path.join(temp, name)
    os.makedirs(os.path.join(path, "in"))
    with open(os.path.join(path, "in", "a.txt"), "w") as fp:
        fp.write("x")
    when = time.time() - days * 86400
    os.utime(path, (when, when))
    return path


ours = folders.prefixes()
assert {"ic_triad_", "ic-run-", "ic_suite_"} <= ours
assert not ours & {"ic_study_", "ic_motion_", "ic_family_", "ic_live_"}, \
    "the program's own"
gone = [put("ic_triad_ab12cd_4", 3), put("ic-run-abcdefgh", 2.1)]
kept = [put("ic_triad_zz12cd_4", 1),            # a run of today's
        put("ic_study_abcdefgh", 9),            # the program's own
        put("ic_triad_my notes", 9),            # not a name mkdtemp gives
        put("ic_triad_ab12cd_4x", 9), put("xic_triad_ab12cd_4", 9),
        put("ic_unknown_abcdefgh", 9), put("tmpabcdefgh", 9),
        put("Photos", 900)]
with open(os.path.join(temp, "ic_triad_afile123"), "w") as fp:
    fp.write("a file")
os.utime(fp.name, (1e9, 1e9))
kept.append(fp.name)
if sys.platform == "win32":
    # a way into another folder, inside one that goes and as one itself
    for link in (os.path.join(gone[0], "way"),
                 os.path.join(temp, "ic_triad_junction")):
        subprocess.run(["cmd", "/c", "mklink", "/J", link, outside],
                       check=True, capture_output=True)
    when = time.time() - 3 * 86400
    os.utime(gone[0], (when, when))

marker = os.path.join(temp, folders.KEEP)
with open(marker, "w"):
    pass
assert folders.clear_old(temp) == 0 and all(map(os.path.exists, gone))
print("PASS the file that keeps them keeps them")
os.remove(marker)

assert folders.clear_old(temp) == 2
assert not any(map(os.path.exists, gone))
assert all(map(os.path.exists, kept)), \
    [p for p in kept if not os.path.exists(p)]
assert os.path.exists(os.path.join(outside, "keep.txt"))
print("PASS the tests' folders of two days ago go, and nothing else")
assert folders.clear_old(temp) == 0

one = put("ic-run-failed12", 0)
log = os.path.join(one, "test_x.log")
with open(log, "w"):
    pass
folders.clear(one, log)
assert os.listdir(one) == ["test_x.log"]
folders.clear(one)
assert not os.path.exists(one)
print("PASS a script's own folder goes, but for a failed one's log")
