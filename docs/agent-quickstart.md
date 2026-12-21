# Design a part with InventCraft from a desktop agent

A local coding agent can create an editable part and a preview without a
running InventCraft window or a registered connector. The client needs
permission to execute local programs. A website alone cannot install CAD.

## First use

1. Check for InventCraft in the user's applications. On Windows the default
   is `%LOCALAPPDATA%\Programs\InventCraft\InventCraft.exe`. Ask before
   downloading or installing anything. [Official downloads](https://ic.iiteg.com)
   and [releases](https://github.com/Artis-98/inventcraft/releases/latest).
2. On Windows x64, [connect-agent.ps1](../tools/connect-agent.ps1) from a
   trusted checkout locates the executable. With explicit user approval,
   `./tools/connect-agent.ps1 -Install` installs a missing copy for the
   current user after checking the installer against GitHub's SHA-256 digest.
   No update of existing installs. No global chatbot settings are changed.
3. Check `InventCraft.exe --mcp --help` for **part** and **setup**. These
   commands require a build containing this change. For 0.6.4 and older use
   [manual registration](MCP.md#connect-a-client) with explicit
   `--host headless --tools all`. From source, substitute
   `python -m inventcraft.mcp` for `InventCraft.exe --mcp`.

## Make one part now

The agent translates the request into [a JSON job](../examples/mcp/plate.json)
with a nonempty native build operations array and optional inspection
expectations. Use a fresh output directory for each iteration.

```powershell
$ic = "$env:LOCALAPPDATA\Programs\InventCraft\InventCraft.exe"
& $ic --mcp part .\examples\mcp\plate.json .\plate-result | Out-Host
```

The bundled client starts its own headless server with code execution off.
It checks geometry validity plus the requested expectations, then produces
`inspection.json`, `preview.png` and `model.icpart`. Check the exit code
and review the preview. A failed job may leave partial output for diagnosis.
This check does not establish strength or printability. Printing is separate.

## Connect a project for interactive work

In **Preferences → AI**, select a client and **Choose project and connect**.
Keep **Allow agents** off for background work. For a live session select
**Work in this window**, enable **Allow agents**, apply and keep the app open.
Existing automatic routing is available with explicit `--host auto`.

For a local agent with user approval the equivalent is:

```powershell
& $ic --mcp setup opencode "D:\CAD\Bracket" | Out-Host
```

Use an existing, trusted project directory. Options include `--preview` for
a read-only check and `--live` for desktop routing. The Windows helper also
accepts `-Client opencode -Project D:\CAD\Bracket` for background setup.

| Client key | Project file |
| --- | --- |
| opencode (tested with 2.6.6) | opencode.json, mcp.servers |
| opencode-legacy | opencode.json, mcp |
| claude (Claude Code) | .mcp.json |
| codex | .codex/config.toml |
| cursor | .cursor/mcp.json |

Setup checks the CAD backend in a temporary directory before writing,
backs up changed files beside the original, and refuses conflicting
InventCraft entries. Keep machine-specific configs and backups private.
JSON with comments requires manual merging. Setup grants all tool groups
and adds this folder to allowed paths. Client roots and normal server
permissions also apply. Review the [safety model](MCP.md#safety-model).

Reopen that exact folder in the client. Review any trust prompts.
Verify the client's tool list and call `status(capabilities=True)`.
For background work expect `host_mode=headless`, `gui_host.connected=false`
and a new document handle starting with d. For OpenCode check `opencode mcp list`
in the project. If the client has not reloaded, use the one-part route.
To disconnect, remove only the inventcraft entry and reload the client.
