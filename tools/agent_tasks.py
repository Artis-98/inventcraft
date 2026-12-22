"""Score AI agents on a fixed set of design tasks (idea 260).

So a change to a guide or a tool can be told from a guess: run the same
tasks before and after, and compare.

    python tools/agent_tasks.py list
    python tools/agent_tasks.py run --out runs/a --agent "claude -p {prompt} --mcp-config mcp.json --allowedTools mcp__inventcraft"
    python tools/agent_tasks.py score runs/a
    python tools/agent_tasks.py compare runs/a runs/b

``run`` starts the agent once a task, each in a folder of its own, and
scores what it saved. {prompt}, {folder} and {id} are filled in; nothing
goes through a shell. It uses the agent's own account and costs what those
tasks cost there. ``score`` only reads files, so any agent, or a person,
can be scored: put each answer in <folder>/<task id>/.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "agent_tasks"))

import score as scoring                                            # noqa: E402
import tasks as design                                             # noqa: E402

ORDER = ("Use InventCraft's tools to do this, start to finish, without "
         "asking anything back. Save the result as %s.\n\n%s")


def chosen(only: str):
    if not only:
        return list(design.TASKS)
    out = []
    for name in only.replace(",", " ").split():
        if name not in design.BY_ID:
            raise SystemExit("no task %r; they are %s" % (
                name, ", ".join(design.BY_ID)))
        out.append(design.BY_ID[name])
    return out


def prompt(task, folder: str) -> str:
    return ORDER % (os.path.join(folder, task.id
                                 + scoring.EXT[task.kind]), task.words)


def run(args) -> int:
    out = os.path.abspath(args.out)
    for task in chosen(args.only):
        folder = os.path.join(out, task.id)
        if os.path.isdir(folder) and os.listdir(folder):
            raise SystemExit("%s is not empty: an old answer would be "
                             "scored. Give a new --out." % folder)
        os.makedirs(folder, exist_ok=True)
        fill = {"{prompt}": prompt(task, folder), "{folder}": folder,
                "{id}": task.id}
        words = shlex.split(args.agent, posix=os.name != "nt")
        command = []
        for w in words:
            w = w.strip('"') if os.name == "nt" else w
            for k, v in fill.items():
                w = w.replace(k, v)
            command.append(w)
        command[0] = shutil.which(command[0]) or command[0]
        print("%-10s " % task.id, end="", flush=True)
        start = time.time()
        with open(os.path.join(folder, "agent.log"), "w",
                  encoding="utf-8") as log:
            try:
                code = subprocess.run(
                    command, stdout=log, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, cwd=folder,
                    timeout=args.timeout).returncode
            except subprocess.TimeoutExpired:
                code = "stopped after %d s" % args.timeout
        with open(os.path.join(folder, "run.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"seconds": round(time.time() - start, 1),
                       "exit": code}, f)
        got = scoring.score(task, folder)
        print("%5.1f   %.0f s" % (got["score"], time.time() - start),
              flush=True)
    return report(out, args.only)


def score_all(folder: str, only: str = "") -> dict:
    rows = []
    for task in chosen(only):
        place = os.path.join(folder, task.id)
        if not os.path.isdir(place):
            continue
        got = scoring.score(task, place)
        try:
            with open(os.path.join(place, "run.json"),
                      encoding="utf-8") as f:
                got.update(json.load(f))
        except (OSError, ValueError):
            pass
        rows.append(got)
    mean = sum(r["score"] for r in rows) / len(rows) if rows else 0.0
    result = {"tasks": rows, "score": round(mean, 1)}
    with open(os.path.join(folder, "scores.json"), "w",
              encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    return result


def report(folder: str, only: str = "") -> int:
    got = score_all(folder, only)
    if not got["tasks"]:
        print("no answers in %s: each goes in a folder named after its "
              "task" % folder)
        return 1
    for r in got["tasks"]:
        lost = ["%s %g/%g%s" % (c["check"], c["points"], c["most"],
                                " (%s)" % c["note"] if c["note"] else "")
                for c in r["checks"] if c["points"] < c["most"]
                or not c["most"]]
        print("%-10s %5.1f  %s" % (r["task"], r["score"], "; ".join(lost)))
    print("%-10s %5.1f  over %d task(s)" % ("all", got["score"],
                                            len(got["tasks"])))
    return 0


def compare(a: str, b: str) -> int:
    held = []
    for folder in (a, b):
        path = os.path.join(folder, "scores.json")
        if not os.path.isfile(path):
            score_all(folder)
        with open(path, encoding="utf-8") as f:
            held.append({r["task"]: r for r in json.load(f)["tasks"]})
    both = [t for t in held[0] if t in held[1]]
    if not both:
        print("they have no task in common")
        return 1
    for t in both:
        x, y = held[0][t]["score"], held[1][t]["score"]
        print("%-10s %5.1f  %5.1f  %+.1f" % (t, x, y, y - x))
    x, y = (sum(h[t]["score"] for t in both) / len(both) for h in held)
    print("%-10s %5.1f  %5.1f  %+.1f" % ("all", x, y, y - x))
    print("One run each: an agent's answers differ from run to run, so a "
          "few points either way say nothing yet.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score agents on design tasks")
    sub = ap.add_subparsers(dest="do", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("--agent", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--only", default="")
    r.add_argument("--timeout", type=int, default=900)
    s = sub.add_parser("score")
    s.add_argument("folder")
    s.add_argument("--only", default="")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    args = ap.parse_args(argv)
    if args.do == "list":
        for t in design.TASKS:
            print("%-10s level %d  %s\n" % (t.id, t.level, t.words))
        return 0
    if args.do == "run":
        return run(args)
    if args.do == "score":
        return report(os.path.abspath(args.folder), args.only)
    return compare(args.a, args.b)


if __name__ == "__main__":
    sys.exit(main())
