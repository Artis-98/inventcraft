"""Netgen's built files once more, for processors without AVX2 (GitHub #179).

    python tools/netgen_plain.py take <wheel or site-packages> <folder>
    python tools/netgen_plain.py check <folder>
    python tools/netgen_plain.py compare <folder>
    python tools/netgen_plain.py old <folder>

``take`` puts the built files of a Netgen wheel into a folder as
inventcraft/simulation/mesher.py looks for them.  ``check`` reads every
instruction in them and says which need more than such a processor has.
``compare`` meshes some shapes with it and with the installed Netgen, and
``old`` does on a processor of 2008, played by QEMU, where the installed one
has to fail.  The wheel is made by .github/workflows/netgen_plain.yml from Netgen's own source,
the version InventCraft uses, with its setting NETGEN_ARCH left out.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

NOT = ("nggui", "togl")         # Netgen's own window, which nothing opens


def _built(path):
    name = os.path.basename(path)
    return (name.endswith((".dll", ".pyd")) or ".so" in name) \
        and not any(n in name for n in NOT) \
        and not name.startswith(("TK", "libTK", "msvcp"))


def take(source, folder):
    """The built files of a wheel, or of the folder it is installed in."""
    if os.path.isfile(source):
        with tempfile.TemporaryDirectory() as there:
            with zipfile.ZipFile(source) as wheel:
                wheel.extractall(there)
            return take(there, folder)
    made = []
    for top in ("netgen", "pyngcore", "netgen_mesher.libs"):
        for base, _dirs, files in os.walk(os.path.join(source, top)):
            for name in files:
                if _built(name):
                    to = os.path.join(folder, os.path.relpath(
                        os.path.join(base, name), source))
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    shutil.copy2(os.path.join(base, name), to)
                    made.append(to)
    if len(made) < 4:
        raise SystemExit("this is no Netgen: %s" % source)
    return made


# the wide registers, and the instructions AVX brought for the narrow ones
WIDE = re.compile(r"\b[yz]mm\d+|\sv[a-z0-9]+\s+.*\bxmm\d+", re.I)


def needs(path):
    """How many instructions of a file need AVX or more."""
    tool = ["dumpbin", "/nologo", "/disasm:nobytes", path] \
        if sys.platform == "win32" else ["objdump", "-d", "-M", "intel",
                                         "--no-show-raw-insn", path]
    count = 0
    with subprocess.Popen(tool, stdout=subprocess.PIPE, text=True,
                          errors="replace") as said:
        for line in said.stdout:
            count += bool(WIDE.search(line))
    if said.returncode:
        raise SystemExit("%s could not read %s" % (tool[0], path))
    return count


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# three shapes: a block with a hole, a ball on a plate, a
# block bored along
SHAPES = """
import sys
from netgen.occ import Box, Cylinder, Pnt, Sphere, X, Z
box = Box(Pnt(0, 0, 0), Pnt(40, 30, 10))
made = [box - Cylinder(Pnt(20, 15, -5), Z, r=6, h=40),
        Box(Pnt(0, 0, 0), Pnt(60, 60, 5)) + Sphere(Pnt(30, 30, 12), 10),
        box - Cylinder(Pnt(-5, 15, 5), X, r=3, h=60)]
for n, shape in enumerate(made):
    shape.WriteBrep(sys.argv[1] + "/%d.brep" % n)
"""
MESH = """
import json, os, shutil, sys
import numpy as np
from inventcraft.simulation import mesher, solver
mesher.has_avx2 = lambda: sys.argv[2] == "fast"
said = []
for n in range(3):
    there = os.path.join(sys.argv[1], "%s%d" % (sys.argv[2], n))
    os.makedirs(there, exist_ok=True)
    shutil.copy(os.path.join(sys.argv[1], "%d.brep" % n),
                os.path.join(there, "shape.brep"))
    m = solver.make_mesh(there, {"size": 5.0})
    c = m["x"][m["tets"][:, :4]]
    volume = np.abs(np.einsum("ei,ei->e", np.cross(
        c[:, 1] - c[:, 0], c[:, 2] - c[:, 0]), c[:, 3] - c[:, 0])).sum() / 6
    said.append([len(m["tets"]), len(m["x"]), round(float(volume), 3)])
assert mesher.prepare() == (sys.argv[2] != "fast"), "the wrong build"
print("MESHED" + json.dumps(said), flush=True)
"""


def _meshed(work, which, folder, before=()):
    env = dict(os.environ, PYTHONPATH=ROOT,
               INVENTCRAFT_NETGEN_PLAIN=os.path.abspath(folder))
    got = subprocess.run([*before, sys.executable, "-c", MESH, work, which],
                         env=env, capture_output=True, text=True,
                         errors="replace")
    said = [t for t in got.stdout.splitlines() if t.startswith("MESHED")]
    print("%-6s %s" % (which, said[0][6:] if said else "ended with %s: %s" % (
        got.returncode, got.stderr.strip()[-400:])), flush=True)
    return json.loads(said[0][6:]) if said else None


def alike(a, b):
    """The same shapes, and about as many elements: the last digit is
    rounded another way with AVX2, and a mesher goes by it."""
    return bool(a and b) and all(
        abs(p[2] - q[2]) < 2e-3 * p[2] and abs(p[0] - q[0]) < 0.1 * p[0]
        for p, q in zip(a, b))


def compare(folder, old=False):
    with tempfile.TemporaryDirectory() as work:
        subprocess.run([sys.executable, "-c", SHAPES, work], check=True)
        fast = _meshed(work, "fast", folder)
        plain = _meshed(work, "plain", folder)
        good = alike(fast, plain)
        print("the same mesh" if fast == plain else
              "alike" if good else "NOT ALIKE", flush=True)
        if old:
            player = ("qemu-x86_64", "-cpu", "Nehalem")
            print("on a processor without AVX2:", flush=True)
            there = _meshed(work, "plain", folder, player)
            good = good and alike(plain, there)
            if _meshed(work, "fast", folder, player) is not None:
                print("the ready-made one ran too: this proves nothing")
                good = False
    print("good" if good else "NOT GOOD")
    return 0 if good else 1


def main(argv):
    if len(argv) == 2 and argv[0] in ("compare", "old"):
        return compare(argv[1], argv[0] == "old")
    if len(argv) == 3 and argv[0] == "take":
        for path in take(argv[1], argv[2]):
            print(path)
        return 0
    if len(argv) == 2 and argv[0] == "check":
        bad = 0
        for base, _dirs, files in os.walk(argv[1]):
            for name in filter(_built, sorted(files)):
                many = needs(os.path.join(base, name))
                print("%7d  %s" % (many, name))
                bad += many
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
