"""``recognize_threads``: a STEP file's modelled threads read, and turned
into Thread features (idea 265). The work is core/threadfind.py's."""
from __future__ import annotations

from typing import Any, Dict, Optional

from ..core import threadfind, threads
from ..core.kernel import KernelError
from . import ops
from .errors import BridgeError
from .workspace import Workspace


@ops.op
def recognize_threads(ws: Workspace, doc: str = "",
                      body: Optional[str] = None, apply: bool = False,
                      holes: Any = None,
                      expected_revision: Optional[int] = None
                      ) -> Dict[str, Any]:
    entry = ws.get(doc)
    d = ops._need_part(entry)
    ops._check_revision(entry, expected_revision)
    if not d.bodies:
        raise BridgeError("NO_BODY", "the part is empty")
    if body and body not in [b.name for b in d.bodies]:
        raise BridgeError("BAD_REF", "no solid %r" % body,
                          ["Solids: %s" % ", ".join(
                              b.name for b in d.bodies)])
    found = threadfind.in_document(d, body or None)
    drilled = []
    for b in d.bodies:
        if b.valid and (not body or b.name == body):
            drilled += threadfind.drilled(b.shape)
    # a hole that carries a thread already, and a found thread's own
    # crest, are not holes that want one
    have = [m for m in threads.marks_of(d)]
    drilled = [h for h in drilled if not any(
        m.internal and abs(2 * m.radius - h["diameter"]) < 1e-3
        and sum((a - c) ** 2 for a, c in zip(m.origin, h["origin"]))
        <= (m.length + h["length"]) ** 2
        and threadfind._radii(threadfind.np.array([h["origin"]], float),
                              threadfind.np.array(m.origin, float),
                              threadfind.np.array(m.axis, float)
                              )[0][0] < 1e-3 for m in have)
        and not any(t.internal and abs(2 * t.inner - h["diameter"]) < 1e-3
                    for _s, t in found)]
    several = len(d.bodies) > 1
    out: Dict[str, Any] = {
        "threads": [dict(t.to_dict(), **({"solid": s} if several else {}))
                    for s, t in found],
        "likely_tapped": [
            {"n": i + 1, "size": h["size"].designation,
             "hole_mm": round(h["diameter"], 3),
             "length": round(h["length"], 3),
             "at": [round(float(c), 3) for c in h["origin"]]}
            for i, h in enumerate(drilled)][:40]}
    say = "%d modelled thread(s)%s" % (len(found), "" if not found else ": "
                                       + ", ".join(t.designation
                                                   for _s, t in found[:8]))
    if drilled:
        say += " | %d hole(s) of a tap drill's size" % len(drilled)
    if apply:
        want = []
        if holes is True:
            want = drilled
        elif holes:
            numbers = holes if isinstance(holes, (list, tuple)) else [holes]
            for n in numbers:
                if not isinstance(n, int) or not 1 <= n <= len(drilled):
                    raise BridgeError("BAD_VALUE", "holes are numbered 1 to "
                                      "%d" % len(drilled))
                want.append(drilled[n - 1])
        if not found and not want:
            raise BridgeError("BAD_VALUE", "no modelled thread to turn into "
                              "a feature", ["holes=true takes the tap drill "
                                            "sized holes too."])
        faces = len(threadfind.kernel.faces(d.shape))
        d.push_undo()
        try:
            got = threadfind.turn_into_features(d, found, want)
        except KernelError as exc:
            d.undo_last_mark()
            raise BridgeError("FEATURE_FAILED", str(exc), [
                "The part is as it was: its threads stay modelled."
            ]) from exc
        entry.touch()
        out["features"] = [f.name for f in got["made"]]
        out["faces"] = [faces, len(threadfind.kernel.faces(d.shape))]
        if got["left"]:
            out["left_modelled"] = [
                dict(t.to_dict(), why="something is cut through it")
                for t in got["left"]]
        say = "%d thread(s) now features | faces %d to %d" % (
            got["threads"], *out["faces"])
    return dict(out, summary=say, doc=entry.handle, revision=entry.revision)
