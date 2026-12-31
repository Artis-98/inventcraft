"""The Linux build attaches what it has made before it goes on, and the
window tests have a job and a time of their own.

0.7.0 went without its AppImage for x86_64: the window tests ate the build
job's time, and it was cut off in the upload at its very end.

    python tests/test_linux_workflow.py
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, ".github", "workflows", "linux.yml"),
          encoding="utf-8") as fp:
    TEXT = fp.read()

assert "\t" not in TEXT
jobs = dict(re.findall(r"^  ([\w-]+):\n((?:(?:    .*)?\n)+)",
                       TEXT[TEXT.index("\njobs:\n") + 7:], re.M))
assert set(jobs) == {"diagnose", "linux", "window-tests"}, set(jobs)


def steps(job):
    """The job's steps in order, each as its lines."""
    return re.split(r"^      - ", jobs[job].split("    steps:\n")[1],
                    flags=re.M)[1:]


def limit(text):
    return int(re.search(r"^    timeout-minutes: (\d+)", text, re.M).group(1))


def at(*words):
    found = [i for i, step in enumerate(steps("linux"))
             if all(w in step for w in words)]
    assert len(found) == 1, (words, found)
    return found[0]


archive = at("gh release upload", "steps.pack.outputs.name")
appimage = at("id: appimage")
picture = at("gh release upload", "steps.appimage.outputs.name")
assert at("id: pack") < archive < appimage < picture, \
    "each file is attached right after it is made"
print("PASS each file is attached right after it is made")

everything = re.compile(r"python tests/run\.py -j")
assert not any(everything.search(s) for s in steps("linux"))
assert sum(bool(everything.search(s)) for s in steps("window-tests")) == 1
assert "continue-on-error: true" in jobs["window-tests"]
assert "needs:" not in jobs["linux"]
print("PASS the window tests are a job of their own the build never waits for")

assert limit(jobs["linux"]) >= 150 and limit(jobs["window-tests"]) >= 120
print("PASS both have time enough")
