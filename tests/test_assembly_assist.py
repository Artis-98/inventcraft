"""Exercise the same plans an agent receives, including stale and partial results."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import harness  # noqa: E402,F401
from inventcraft.bridge.host import InProcessHost
from inventcraft.bridge.errors import BridgeError
from inventcraft.core import content
from inventcraft.core.document import Document


def exercise(root):
    host = InProcessHost()
    doc = host.call("new_document", {"type": "assembly"})["doc"]
    host.call("save_document", {"doc": doc, "path": str(root / "Example.icasm")})
    for name in ("Base", "Peg"):
        part = Document()
        builder = content._Part(part)
        if name == "Base":
            builder.polygon("Plate", 0, [(0, 0), (60, 0), (60, 40), (0, 40)], 8,
                            holes=[((x, 20), 5.5) for x in (15, 45)])
        else:
            builder.disc("Pin", 0, 5, 20)
            builder.disc("Head", 20, 9, 2)
        part.rebuild()
        path = str(root / (name + ".icpart"))
        part.save(path)
        host.call("place_component", {"file": path, "doc": doc})

    def call(action, **args):
        return host.call("assembly_tool", dict(action=action, doc=doc, **args))

    def replay(request):
        return call(request["action"], dry_run=request.get("dry_run", False),
                    **request["args"])

    state = call("overview", issues_only=True)
    assert state["component_count"] == 1 and state["components"][0]["name"] == "Peg:1"
    files = set(root.rglob("*"))
    plan = call("bolt_plan", component="Base", limit=1)
    assert plan["mouths"][0]["plan"]["size"] == "M5"
    assert replay(plan["resume"])["mouths"] != plan["mouths"]
    assert files == set(root.rglob("*"))
    assert not call("suggest", component="Peg", slack=0)["candidates"]
    pairs = call("suggest", component="Peg", onto="Base", limit=1)
    first = pairs["candidates"][0]["preview"]
    assert first["dry_run"] and replay(pairs["resume"])["candidates"] != pairs["candidates"]
    trial = replay(first)
    assert trial["motion"]["dof_before"] == 6 and trial["motion"]["dof_after"] == 1
    assert "components" not in trial and trial["interference"]["complete"]
    assert trial["interference"]["count"] == 0
    assert state == call("overview", issues_only=True)
    applied = replay(dict(first, dry_run=False))
    assert applied["motion"] == trial["motion"]
    peg = call("overview", component="Peg", motions=True)["component"]
    assert peg["links"][0]["kind"] == "insert"
    assert len(peg["motions"]) == 1 and "turns about" in peg["motions"][0]
    for stale in (first, pairs["resume"], plan["mouths"][0]["placement"]):
        try:
            replay(stale)
        except BridgeError as exc:
            assert exc.kind == "STALE_REVISION"
        else:
            raise AssertionError("a stale plan must not run")
    for _ in range(2):
        host.call("place_component", {"file": str(root / "Base.icpart"), "doc": doc})
    assert call("overview")["repeated"][0]["quantity"] == 3
    assert call("suggest", component="Base:2", onto="Base:1", align_bores=True
                )["candidates"][0]["kind"] == "align bores"
    suggestions = call("suggest", component="Base:2", onto="Base:1", align_bores=True)
    pattern = next(c["pattern_preview"] for c in suggestions["candidates"] if "pattern_preview" in c)
    placed = replay(pattern)
    assert len(placed["constraints"]) == 2 and placed["motion"]["dof_after"] == 7, placed
    assert placed["interference"]["count"] >= 1  # two original bases still overlap
    assert not call("overview", component="Base:2")["component"]["links"]
    page = call("verify", limit=1)
    hits = []
    while True:
        hits.extend((p["a"], p["b"]) for p in page["pairs"])
        if page["complete"]:
            break
        assert page["pairs_tested"] == 1
        page = replay(page["resume"])
    assert len(set(hits)) == len(hits) == 3, hits
    assert call("verify", component="Base:1")["count"] == 2
    assert call("verify", component="Base:3")["count"] == 2
    assert call("verify", component="Base:2")["count"] == 2
    invalid = dict(pattern["args"], second_port="missing")
    try:
        call("locate", **invalid)
    except BridgeError as exc:
        assert exc.kind == "NO_FIT"
    else:
        raise AssertionError("an invalid second datum must not connect the first")
    assert not call("overview", component="Base:2")["component"]["links"]



def follow_mount(root):
    def plate(name, height, shift):
        part = Document()
        content._Part(part).polygon("Plate", 0, [(0, 0), (60, 0), (60, 40), (0, 40)],
                                    height, holes=[((x + shift, 20), 5.5) for x in (15, 45)])
        part.rebuild()
        path = str(root / (name + ".icpart"))
        part.save(path)
        return path

    host = InProcessHost()
    doc = host.call("new_document", {"type": "assembly"})["doc"]
    path = str(root / "Mount.icasm")
    for name, z in (("Support", 0), ("Fan", 8)):
        host.call("place_component", dict(doc=doc, file=plate(name, 8, 0), grounded=True,
                                          transform=dict(position=[0, 0, z])))
    d = host.workspace.get(doc).document
    request = dict(doc=doc, action="adopt_mount", component="Fan", onto="Support")

    def rejected(args, kind):
        try:
            host.call("assembly_tool", args)
        except BridgeError as exc:
            assert exc.kind == kind, exc
        else:
            raise AssertionError("Unexpectedly accepted a mount")

    rejected(request, "BAD_VALUE")
    trial = host.call("assembly_tool", dict(request, dry_run=True))
    assert trial["mount"]["pitch_mm"] == 30 and trial["motion"]["changed_count"] == 0
    assert d.occurrences[1].grounded and not d.constraints
    apply = dict(request, **{k: v for k, v in trial["apply"]["args"].items()
                             if k in ("revision", "datums")})
    rejected(dict(apply, datums=[]), "BAD_VALUE")
    host.call("assembly_tool", apply)
    assert not d.occurrences[1].grounded and len(d.constraints) == 2
    rejected(apply, "STALE_REVISION")
    host.call("save_document", dict(doc=doc, path=path))
    plate("Support", 11, 3)
    other = InProcessHost()
    reopened = other.call("open_document", dict(path=path))["doc"]
    model = other.workspace.get(reopened).document
    model.rebuild()
    assert not model.last_report.errors
    position = model.occurrences[1].placement.position
    assert all(abs(a - b) < 1e-5 for a, b in zip(position, [3, 0, 11])), position


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(work))
        follow_mount(Path(work))
    print("PASS agent assembly plans")
