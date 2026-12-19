"""``plugins``: what the installed plugins add, running their builders and
commands, and writing a new plugin.

A builder answers with build steps (a part) or parts (an assembly), so
running one is building those.  Trusting a plugin of the user's own, an
agent-written one included, is the user's to do in the window, never an
agent's: one an agent creates waits until they do.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from . import ops
from .errors import BridgeError
from .workspace import Workspace

op = ops.op

ACTIONS = ("list", "plan", "steps", "run", "command", "guide", "create", "reload")


@op
def plugins(ws: Workspace, action: str = "list", builder: str = "",
            values: Optional[Dict[str, Any]] = None, doc: str = "",
            folder: str = "", command: str = "", name: str = "",
            description: str = "", plugin_id: str = "", source: str = "",
            icon_svg: str = "", overwrite: bool = False,
            dry_run: bool = False,
            expected_revision: Optional[int] = None) -> Dict[str, Any]:
    from ..core import plugins as core_plugins
    if action not in ACTIONS:
        raise BridgeError("BAD_VALUE", "action is one of %s"
                          % ", ".join(ACTIONS))
    if action == "guide":
        return {"guide": core_plugins.guide()}
    if action == "reload":
        reg = core_plugins.reload()
        return {"plugins": [p.to_dict() for p in reg.plugins.values()]}
    if action == "create":
        if not (name or plugin_id):
            raise BridgeError("BAD_VALUE", "name: what the plugin is called")
        if source:
            try:
                compile(source, "plugin.py", "exec")
            except SyntaxError as exc:
                raise BridgeError("BAD_CODE", "plugin.py line %d: %s" % (
                    exc.lineno or 0, exc.msg))
        try:
            made = core_plugins.create(name or plugin_id, description,
                                       plugin_id, source, icon_svg,
                                       trusted=False, overwrite=overwrite)
        except FileExistsError as exc:
            raise BridgeError("WOULD_OVERWRITE", str(exc),
                              ["overwrite=true writes it again."])
        return {"plugin": made.to_dict(),
                "note": "written, waiting for the user to trust it: "
                        "Plugins tab > Manage Plugins > Trust and Load. "
                        "Until then it is listed but does not run."}
    reg = core_plugins.registry()
    if action == "list":
        return {"plugins": [p.to_dict() for p in reg.plugins.values()],
                "builders": [b.to_dict() for b in reg.builders.values()],
                "commands": [c.to_dict() for c in reg.commands.values()],
                "folder": core_plugins.user_folder(),
                "note": "a plugin of the user's own that is not trusted is "
                        "listed but not loaded; trusting it is theirs to "
                        "do, in Manage Plugins"}
    try:
        if action in ("plan", "steps"):
            found = reg.builder(builder)
            made = found.result(values)
            if action == "steps":
                return {"builder": found.id, "made": made}
            result = {"builder": found.id, "settings": found.values(values)}
            if isinstance(made, list):
                result.update(kind="part", operations=len(made))
            else:
                result.update(kind="assembly", occurrences=len(made["parts"]))
                for key in ("name", "schedule", "layout", "patterns", "note", "require_empty_folder"):
                    if key in made:
                        result[key] = made[key]
            return result
        if action == "command":
            return core_plugins.run_command(ws, command, doc, values, folder)
        if doc and expected_revision is not None:
            ops._check_revision(ws.get(doc), expected_revision)
        return core_plugins.run(ws, builder, values, doc, folder, dry_run)
    except (KeyError, ValueError) as exc:
        raise BridgeError("BAD_VALUE", str(exc).strip("'\""))
