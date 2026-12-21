"""Build a native part without configuring a desktop client."""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import sys

from . import selftest


async def run(job, folder):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    ops = job["ops"]
    if not isinstance(ops, list) or not ops:
        raise ValueError("Provide a non-empty ops array.")
    exe, args = selftest._command()
    env = dict(os.environ)
    env.pop("INVENTCRAFT_ALLOW_DIRS", None)
    if not getattr(sys, "frozen", False):
        args.insert(0, "-P")
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    args += ["--host", "headless", "--no-code"]
    folder.mkdir(exist_ok=False)
    params = StdioServerParameters(command=exe, args=args, cwd=str(folder), env=env)
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()

            async def call(name, **kwargs):
                result = await session.call_tool(name, kwargs)
                if result.is_error:
                    raise RuntimeError(f"{name}: {selftest._payload(result)}")
                return result

            doc = selftest._payload(await call("new_document"))["doc"]
            if not doc.startswith("d"):
                raise RuntimeError("Expected an isolated document")
            await call("build", doc=doc, ops=ops)
            expected = dict(job.get("expected", {}))
            expected["valid"] = True
            report = selftest._payload(await call("inspect", doc=doc, expected=expected))
            (folder / "inspection.json").write_text(json.dumps(report, indent=2), encoding="utf8")
            if report.get("verdict", {}).get("pass") is not True:
                raise ValueError("Inspection failed. See inspection.json.")
            image = await call("render_view", doc=doc)
            for block in image.content:
                if block.type == "image":
                    png = base64.b64decode(block.data)
                    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("Invalid PNG")
                    (folder / "preview.png").write_bytes(png)
                    break
            else:
                raise RuntimeError("No PNG returned")
            await call("save_document", doc=doc, path=str(folder / "model.icpart"))


def main(argv):
    parser = argparse.ArgumentParser(prog="inventcraft-mcp part")
    parser.add_argument("job", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args(argv)
    try:
        job = json.loads(args.job.read_text(encoding="utf-8-sig"))
        asyncio.run(asyncio.wait_for(run(job, args.output.absolute()), 300))
    except Exception as exc:
        while getattr(exc, "exceptions", None):
            exc = exc.exceptions[0]
        parser.error(str(exc) or type(exc).__name__)
    print(args.output.absolute())
    return 0
