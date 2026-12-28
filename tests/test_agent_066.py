"""What agents asked for next: overlapping shapes, names that stay, rounds
that fit, names on pictures, a request sent twice, short answers (ideas
233, 235, 258, 262, 263, 266)."""
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops                               # noqa: E402
from inventcraft.bridge.errors import BridgeError                # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import kernel                              # noqa: E402
from inventcraft.mcp import safety                               # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def rect(x, y, w, h):
    return {"rect": {"size": [w, h], "corner": [x, y]}}


def circle(x, y, d):
    return {"circle": {"d": d, "center": [x, y]}}


def part(entities, name="Plate", **more):
    ws = Workspace()
    ops.call(ws, "new_document", {})
    out = ops.call(ws, "build", {"ops": [
        {"op": "sketch", "id": "s", "name": name, "entities": entities},
        dict({"op": "extrude", "id": "e", "name": name, "sketch": "$s",
              "distance": 10}, **more)]})
    return ws, out


def near(a, b, off=1e-3):
    return abs(a - b) <= off * max(1.0, abs(b))


def test_overlaps():
    print("shapes that overlap in one sketch")
    for what, entities, area, solids in (
            ("a cross", [rect(0, 0, 100, 20), rect(40, -40, 20, 100)],
             3600, 1),
            ("two corners", [rect(0, 0, 40, 40), rect(20, 20, 40, 40)],
             2800, 1),
            ("a boss over the edge", [rect(0, 0, 40, 40),
                                      circle(40, 20, 20)], 1757.0796, 1),
            ("a hole in where two meet", [circle(0, 0, 40), circle(20, 0, 40),
                                          circle(10, 0, 6)], 1993.6519, 1),
            ("two holes that meet", [rect(0, 0, 60, 40), circle(25, 20, 20),
                                     circle(35, 20, 20)], 1894.5184, 1),
            ("side by side, one edge shared", [rect(0, 0, 40, 40),
                                               rect(40, 0, 40, 40)], 3200, 1),
            ("a plate with a hole, as ever", [rect(0, 0, 40, 40),
                                              circle(20, 20, 10)],
             1521.4602, 1),
            ("an island in a hole", [circle(0, 0, 60), circle(0, 0, 40),
                                     circle(0, 0, 20)], 1884.9556, 2)):
        _ws, out = part(entities)
        after = out["after"]
        check(what, out["ok"] and near(after["volume"], area * 10)
              and after["solids"] == solids, out["summary"])
    _ws, out = part([rect(0, 0, 40, 40), rect(20, 20, 40, 40)])
    check("it is said that they overlap",
          any("overlap" in n for n in out["notes"]), out["notes"])
    _ws, out = part([rect(0, 0, 40, 40), circle(20, 20, 10)])
    check("and not said of a hole",
          not any("overlap" in n for n in out["notes"]), out["notes"])
    _ws, out = part([rect(0, 0, 40, 40), rect(20, 20, 40, 40)],
                    profiles=[{"at": [5, 5]}])
    check("one region can still be asked for",
          near(out["after"]["volume"], 12000), out["summary"])


def test_names():
    print("a sketch and its feature of one name")
    ws, out = part([rect(0, 0, 40, 40)])
    names = [c["name"] for c in out["created"]]
    check("the feature has it, the sketch says it is the sketch",
          names == ["Plate sketch", "Plate"], names)
    check("and it is said", any("Plate sketch" in n for n in out["notes"]))
    out = ops.call(ws, "build", {"ops": [
        {"op": "edit", "feature": "Plate", "set": {"distance": 20}}]})
    check("Plate now means the plate", out["ok"]
          and near(out["after"]["volume"], 32000), out["summary"])
    out = ops.call(ws, "build", {"ops": [
        {"op": "extrude", "name": "Plate", "sketch": "Plate sketch",
         "distance": 30}]})
    check("a name taken by another feature is said",
          out["created"][0]["name"] == "Plate1"
          and any("taken" in n for n in out["notes"]), out["notes"])


def test_rounds():
    print("a round that fits")
    # the search gives up after two seconds, which a busy computer takes
    # for the first few sizes: what is tested is what it finds
    look = kernel.largest_that_fits
    assert look.__defaults__[-1] == 2.0
    look.__defaults__ = look.__defaults__[:-1] + (float(
        os.environ.get("IC_FIT_SECONDS", "120")),)
    ws, _out = part([rect(0, 0, 60, 40)], distance=12)
    for op, size, edges, fits in (
            ("fillet", 25, {"along": "z"}, 20), ("fillet", 8, "all", 6),
            ("chamfer", 25, {"along": "z"}, 19.9)):
        out = ops.call(ws, "build", {"ops": [
            {"op": op, "radius" if op == "fillet" else "distance": size,
             "edges": edges}]})
        error = out.get("error") or {}
        check("%s of %g offers %g" % (op, size, fits), not out["ok"]
              and near(error.get("largest_mm", 0), fits, 6e-3)
              and "largest that fits" in error["message"], error)
        out = ops.call(ws, "build", {"dry_run": True, "ops": [
            {"op": op, "radius" if op == "fillet" else "distance":
             error.get("largest_mm", 1), "edges": edges}]})
        check("and that one goes on", out["ok"]
              and out["after"]["solids"] == 1, out["summary"])
    d = ws.get("").document
    shape = d.shape
    try:
        kernel.fillet(shape, kernel.edges(shape), 8)
        said = "built"
    except kernel.KernelError as exc:
        said = str(exc)
    check("loose faces are never passed off as a round",
          "too large" in said, said)


def test_labels():
    print("names on a picture")
    ws, _out = part([rect(0, 0, 60, 40)])
    ops.call(ws, "build", {"ops": [
        {"op": "sketch", "id": "h", "entities": [circle(20, 20, 10)]},
        {"op": "extrude", "sketch": "$h", "distance": 10, "operation": "cut",
         "name": "Bore"},
        {"op": "sketch", "id": "p", "entities": [circle(45, 20, 8)]},
        {"op": "extrude", "sketch": "$p", "distance": 3, "operation": "cut",
         "name": "Pocket under"}]})
    plain = ops.call(ws, "render_view", {"style": "shaded_edges"})
    got = ops.call(ws, "render_view", {"labels": True})
    names = {t["name"] for t in got["labels"]}
    check("a part's features are named", {"Plate", "Bore"} <= names, names)
    check("what cannot be seen is said",
          got["not_seen_from_here"] == ["Pocket under"],
          got["not_seen_from_here"])
    check("the picture is another one",
          got["png_base64"] != plain["png_base64"]
          and base64.b64decode(got["png_base64"])[:4] == b"\x89PNG")
    below = ops.call(ws, "render_view", {"labels": True, "view": "bottom"})
    check("from below it is seen",
          "Pocket under" in {t["name"] for t in below["labels"]})
    at = next(t["at"] for t in got["labels"] if t["name"] == "Bore")
    check("and is pointed at inside the picture",
          0 < at[0] < 800 and 0 < at[1] < 600, at)
    got = ops.call(ws, "render_view", {"labels": "numbers"})
    check("numbers with a list", got["labels"][0]["label"] == "1",
          got["labels"][:1])
    got = ops.call(ws, "render_view", {"labels": ["Bore", "Plate.end"]})
    check("only what was asked for", [t["name"] for t in got["labels"]]
          == ["Bore", "Plate.end"], got["labels"])
    try:
        ops.call(ws, "render_view", {"labels": "loud"})
        check("a wrong word is refused", False)
    except BridgeError as exc:
        check("a wrong word is refused", exc.kind == "BAD_VALUE")


def test_again():
    print("a request sent twice")
    ws, _out = part([rect(0, 0, 40, 40)])
    doc = ws.active
    entry = ws.get(doc)
    ask = {"doc": doc, "ops": [
        {"op": "sketch", "id": "b", "entities": [circle(20, 20, 10)]},
        {"op": "extrude", "sketch": "$b", "distance": 30, "name": "Boss"}]}
    base = entry.revision
    first = ops.call(ws, "build", dict(ask, expected_revision=base))
    count = len(entry.document.features)
    second = ops.call(ws, "build", dict(ask, expected_revision=base))
    check("its answer again, nothing twice", second.get("repeated")
          and second["created"] == first["created"]
          and len(entry.document.features) == count, second["summary"])
    second = ops.call(ws, "build", dict(ask))
    check("also when the revision was seen", second.get("repeated"))
    entry.document.undo()
    entry.touch()
    third = ops.call(ws, "build", dict(ask))
    check("after an undo it is built again", not third.get("repeated")
          and third["ok"], third["summary"])
    again = ops.call(ws, "build", {"doc": doc, "ops": [
        dict(ask["ops"][0]), dict(ask["ops"][1], name="Boss 2")]})
    check("another name is another request", not again.get("repeated")
          and len(entry.document.features) == count + 2)
    more = {"doc": doc, "request_id": "r1", "ops": [
        {"op": "parameter", "name": "w", "value": 5}]}
    ops.call(ws, "build", dict(more))
    ops.call(ws, "build", {"doc": doc, "ops": [
        {"op": "parameter", "name": "h", "value": 7}]})
    got = ops.call(ws, "build", dict(more))
    check("a request_id is known later too", got.get("repeated")
          and got["revision"] == entry.revision, got.get("summary"))
    try:
        ops.call(ws, "build", {"doc": doc, "request_id": "r1", "ops": [
            {"op": "parameter", "name": "q", "value": 5}]})
        check("and is not taken for something else", False)
    except BridgeError as exc:
        check("and is not taken for something else", exc.kind == "BAD_VALUE")
    dry = dict(ask, dry_run=True)
    ops.call(ws, "build", dict(dry))
    check("a dry run is always run", not ops.call(
        ws, "build", dict(dry)).get("repeated"))


def test_short():
    print("short answers")
    tree = {"doc": "d1", "occurrences": [
        {"name": "Wheel:1", "path": "C:\\cars\\Wheel.icpart"},
        {"name": "Wheel:2", "path": "C:\\cars\\Wheel.icpart"},
        {"name": "Axle:1", "path": "C:\\cars\\Axle.icpart"}],
        "constraints": [{"name": "Mate1", "kind": "mate"},
                        {"name": "Insert1", "kind": "insert"},
                        {"name": "Insert2", "kind": "insert"}]}
    keys = ("occurrences", "constraints")
    got = safety.narrow(tree, keys, count_only=True)
    check("only counts", got["counts"]["occurrences"]["count"] == 3
          and got["counts"]["constraints"]["by_type"] == {
              "insert": 2, "mate": 1} and "occurrences" not in got, got)
    got = safety.narrow(tree, keys, "wheel")
    check("only what matches", [o["name"] for o in got["occurrences"]]
          == ["Wheel:1", "Wheel:2"] and got["counts"]["occurrences"]
          == {"count": 2, "of": 3}, got)
    got = safety.narrow(tree, keys, "A*1")
    check("a pattern", [o["name"] for o in got["occurrences"]] == ["Axle:1"],
          got)
    check("the folder is not what matches",
          not safety.narrow(tree, keys, "cars")["occurrences"])
    check("nothing asked, nothing changed",
          safety.narrow(tree, keys) is tree)


def test_impact():
    print("what would this change?")
    ws, _out = part([rect(0, 0, 60, 40)])
    ops.call(ws, "build", {"ops": [
        {"op": "parameter", "name": "t", "value": 12},
        {"op": "edit", "feature": "Plate", "set": {"distance": "t"}},
        {"op": "workplane", "name": "Mid", "base": "XY", "offset": "t/2"},
        {"op": "sketch", "id": "h", "plane": "Plate.end",
         "entities": [circle(20, 20, 10)]},
        {"op": "extrude", "sketch": "$h", "distance": 12, "name": "Boss"},
        {"op": "fillet", "radius": 2, "edges": ["Boss.end"], "name": "Rim"},
        {"op": "sketch", "id": "m", "plane": "Mid", "name": "Low",
         "entities": [circle(50, 20, 4)]}]})
    entry = ws.get("")
    rev, state = entry.revision, entry.document.snapshot()

    def ask(**more):
        return ops.call(ws, "impact", more)
    got = ask(of="Plate")
    kids = {c["name"]: c["how"] for c in got["children"]}
    check("children, and why", kids.get("Boss") == "sketch"
          and kids.get("Rim") == "picks" and "Low" not in kids, kids)
    check("a plane and what lies on it",
          ask(of="Mid")["children"][0]["name"] == "Low")
    got = ask(of="t")
    check("a parameter's readers", {c["name"] for c in got["children"]}
          == {"Plate", "Mid"}, got["children"])
    got = ask(of="Boss", remove=True)["if_done"]
    check("what deleting breaks", [b["name"] for b in got["breaks"]]
          == ["Rim"] and got["size_mm"][1][2] == 12, got)
    got = ask(of="t", to=30)["if_done"]
    check("what a value does", not got["breaks"]
          and got["size_mm"][1][2] == 42, got)
    got = ask(of="Rim", to={"radius": 9})["if_done"]
    check("what a field does", got["breaks"][0]["name"] == "Rim", got)
    check("asking changes nothing", entry.revision == rev
          and entry.document.snapshot() == state)
    for wrong in ({"of": "Nobody"}, {"of": "t", "to": 3, "remove": True}):
        try:
            ask(**wrong)
            check("refused: %s" % wrong, False)
        except BridgeError as exc:
            check("refused: %s" % exc.kind,
                  exc.kind in ("BAD_REF", "BAD_VALUE"))


if __name__ == "__main__":
    for test in (test_overlaps, test_names, test_rounds, test_labels,
                 test_again, test_short, test_impact):
        test()
    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
