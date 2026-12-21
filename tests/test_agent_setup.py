"""Run with python -m unittest discover -s tests -p test_agent_setup.py."""
import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inventcraft.mcp import setup  # noqa: E402


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="CAD project ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        hook = patch.object(setup.selftest, "run", return_value=0)
        self.check = hook.start()
        self.addCleanup(hook.stop)

    def test_clients(self):
        for client, filename in setup.CLIENTS.items():
            with self.subTest(client=client):
                folder = self.root / client
                folder.mkdir()
                setup.configure(client, folder)
                path = folder / filename
                raw = path.read_text(encoding="utf8")
                if client == "codex":
                    item = tomllib.loads(raw)["mcp_servers"]["inventcraft"]
                elif client == "opencode":
                    item = json.loads(raw)["mcp"]["servers"]["inventcraft"]
                else:
                    key = "mcp" if client.startswith("opencode") else "mcpServers"
                    item = json.loads(raw)[key]["inventcraft"]
                self.assertEqual(item, setup.entry(client, folder))
                self.assertIn("headless", raw)
                setup.configure(client, folder)
                self.assertFalse(list(path.parent.glob("*.bak")))
                with self.assertRaises(ValueError):
                    setup.configure(client, folder, live=True)
                self.assertEqual(raw, path.read_text(encoding="utf8"))

    def test_existing(self):
        path = self.root / "opencode.json"
        old = b'{"mcp":{"servers":{"other":{"type":"local"}}}}'
        path.write_bytes(old)
        setup.configure("opencode", self.root)
        self.assertIn("other", json.loads(path.read_bytes())["mcp"]["servers"])
        self.assertEqual(next(self.root.glob("*.bak")).read_bytes(), old)

    def test_no_write(self):
        setup.configure("codex", self.root, preview=True)
        self.check.assert_not_called()
        self.check.return_value = 1
        with self.assertRaises(RuntimeError):
            setup.configure("cursor", self.root)
        self.assertFalse(list(self.root.iterdir()))

    def test_malformed(self):
        for s in ["{", '{"mcp":1,"mcp":{}}', '{"mcp":null}', '{"mcp":{"servers":[]}}']:
            with self.assertRaises(ValueError):
                setup.updated("opencode", s, {})
        self.check.assert_not_called()

    def test_part_job(self):
        from inventcraft.mcp import part_job

        sample = Path(__file__).resolve().parents[1] / "examples/mcp/plate.json"
        out = self.root / "plate result"
        self.assertEqual(part_job.main([str(sample), str(out)]), 0)
        self.assertTrue((out / "model.icpart").stat().st_size)
        self.assertTrue((out / "preview.png").read_bytes().startswith(b"\x89PNG"))
        self.assertTrue(json.loads((out / "inspection.json").read_bytes())["verdict"]["pass"])
        with self.assertRaises(FileExistsError):
            import asyncio
            asyncio.run(part_job.run(json.loads(sample.read_bytes()), out))


if __name__ == "__main__":
    unittest.main()
