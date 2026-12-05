"""``plugins``: what the installed plugins add, and running a builder.

A builder answers with build steps, so running one is a ``build`` of
those steps: into the part given, or a new part.  Trusting a plugin of
your own is the user's to do in the window, never an agent's.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from . import ops
from .errors import BridgeError
from .workspace import Workspace

op = ops.op


@op
def plugins(ws: Workspace, action: str = "list", builder: str = "",
            values: Optional[Dict[str, Any]] = None, doc: str = "",
            dry_run: bool = False,
            expected_revision: Optional[int] = None) -> Dict[str, Any]:
    from ..core import plugins as core_plugins
    reg = core_plugins.registry()
    if action == "list":
        return {"plugins": [p.to_dict() for p in reg.plugins.values()],
                "builders": [b.to_dict() for b in reg.builders.values()],
                "note": "a plugin of the user's own that is not trusted is "
                        "listed but not loaded; trusting it is theirs to "
                        "do, in Manage Plugins"}
    if action == "steps" or action == "run":
        try:
            found = reg.builder(builder)
            steps = found.steps(values)
        except (KeyError, ValueError) as exc:
            raise BridgeError("BAD_VALUE", str(exc).strip("'\""))
        if action == "steps":
            return {"builder": found.id, "steps": steps}
        if not doc:
            doc = ops.call(ws, "new_document", {})["doc"]
        out = ops.call(ws, "build", {
            "doc": doc, "ops": steps, "dry_run": dry_run,
            "expected_revision": expected_revision})
        out["builder"] = found.id
        out["doc"] = doc
        return out
    raise BridgeError("BAD_VALUE", "action is list, steps or run")
