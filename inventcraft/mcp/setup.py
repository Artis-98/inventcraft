"""Project-local agent onboarding. Never execute a project's existing command."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib

from . import selftest

CLIENTS = {
    "opencode": "opencode.json",
    "opencode-legacy": "opencode.json",
    "claude": ".mcp.json",
    "cursor": ".cursor/mcp.json",
    "codex": ".codex/config.toml",
}


def entry(client, project, live=False):
    exe, args = selftest._command()
    args += ["--host", "gui" if live else "headless", "--tools", "all",
             "--allow-dir", str(project)]
    env = {}
    if not getattr(sys, "frozen", False):
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        args.insert(0, "-P")  # avoid importing a project-local inventcraft
    if client.startswith("opencode"):
        result = {"type": "local", "command": [exe, *args]}
        if env:
            result["environment"] = env
    else:
        result = {"command": exe, "args": args}
        if env:
            result["env"] = env
    return result


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate config key {key!r}. Resolve it first.")
        result[key] = value
    return result


def updated(client, original, item):
    if client == "codex":
        data = tomllib.loads(original)
        servers = data.get("mcp_servers", {})
        lines = ["", "[mcp_servers.inventcraft]"]
        for key, val in item.items():
            if key == "env":
                lines.append("env.PYTHONPATH = " + json.dumps(val["PYTHONPATH"], ensure_ascii=False))
            else:
                lines.append(f"{key} = " + json.dumps(val, ensure_ascii=False))
        text = original + "\n".join(lines) + "\n"
    else:
        data = json.loads(original or "{}", object_pairs_hook=unique)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        if client.startswith("opencode"):
            servers = data.setdefault("mcp", {})
            if client == "opencode":
                if isinstance(servers, dict) and any(
                        isinstance(v, dict) and "type" in v for v in servers.values()):
                    raise ValueError("Legacy OpenCode format. Choose opencode-legacy.")
                if isinstance(servers, dict):
                    servers = servers.setdefault("servers", {})
            elif isinstance(servers, dict) and "servers" in servers:
                raise ValueError("Choose opencode for this configuration.")
        else:
            servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("Expected an MCP server table.")
    if "inventcraft" in servers:
        if servers["inventcraft"] == item:
            return original
        raise ValueError("Existing InventCraft entry differs. Review it before replacing.")
    if client == "codex":
        tomllib.loads(text)
        return text
    servers["inventcraft"] = item
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def configure(client, folder, live=False, preview=False):
    project = Path(folder).resolve(strict=True)
    if not project.is_dir() or project == project.parent:
        raise ValueError("Choose a dedicated project directory.")
    path = project / CLIENTS[client]
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError("Linked configuration paths are not supported.")
    if client.startswith("opencode") and path.with_suffix(".jsonc").exists():
        raise ValueError("Existing opencode.jsonc detected. Merge the server manually.")
    old = path.read_bytes() if path.exists() else None
    original = old.decode("utf-8-sig") if old is not None else ""
    text = updated(client, original, entry(client, project, live))
    if preview:
        return str(path) + "\n" + json.dumps(entry(client, project, live), indent=2)
    log = []
    if selftest.run(log.append):
        raise RuntimeError("\n".join(log[-3:]))
    if text != original:
        path.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(text.encode("utf-8"))
        try:
            if old is None:
                os.link(tmp, path)  # exclusive creation
            else:
                if path.is_symlink() or path.read_bytes() != old:
                    raise ValueError("Config changed during test. Retry.")
                with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".",
                                                 suffix=".bak", delete=False) as backup:
                    backup.write(old)
                os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return (f"Headless CAD test passed. Configured {path}.\n"
            + ("Enable Allow agents and keep InventCraft open for live mode.\n" if live else "")
            + "Reopen this folder in your client, approve the server and check status.")


def main(argv):
    parser = argparse.ArgumentParser(prog="inventcraft-mcp setup")
    parser.add_argument("client", choices=CLIENTS)
    parser.add_argument("project")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args(argv)
    try:
        print(configure(args.client, args.project, args.live, args.preview))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0
