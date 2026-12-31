"""Exercise the Windows launch boundary without opening a desktop."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_tests

root = Path(tempfile.mkdtemp())
parent = {"INVENTCRAFT_CONFIG_DIR": str(root), "INVENTCRAFT_SETTINGS_ORG": "parent"}
attempts = []


def child(command, **kwargs):
    env = kwargs.get("env") or os.environ
    log = Path(command[command.index("--log") + 1])
    attempts.append((env.copy(), log))
    code = int(len(attempts) == 1)
    assert Path(env["INVENTCRAFT_CONFIG_DIR"]).is_dir()
    (Path(env["TEMP"]) / "ic_left_12345678").mkdir()
    log.write_text("FAIL first attempt" if code else "ok", encoding="utf-8")
    return subprocess.CompletedProcess(command, code, stdout="", stderr="")


with patch.dict(os.environ, parent), patch.object(tempfile, "tempdir", str(root)), \
        patch.object(sys, "platform", "win32"), patch.object(subprocess, "run", child):
    failed, _, diagnostics = run_tests.run("test_layout.py", 10)
    passed, _, _ = run_tests.run("test_layout.py", 10)
    run_tests.run("test_other.py", 10)
    assert failed and not passed
    assert all(os.environ[k] == v for k, v in parent.items())

for key in (*parent, "TEMP", "APPDATA", "LOCALAPPDATA"):
    values = {env.get(key) for env, _ in attempts}
    assert len(values) == 3 and parent.get(key) not in values, key
for env, log in attempts:
    config = Path(env["INVENTCRAFT_CONFIG_DIR"])
    assert config.parent == Path(env["TEMP"])
    # the failed one's log stays, and all else either made is gone
    failed_one = log == attempts[0][1]
    assert log.is_file() == failed_one == Path(env["TEMP"]).exists()
    assert not failed_one or os.listdir(env["TEMP"]) == [log.name]
first = attempts[0][1]
assert first.read_text(encoding="utf-8") == "FAIL first attempt"
assert any(str(first) in line for line in diagnostics)
print("PASS Windows child settings, retry and first-pass diagnostics")

for name in ("airflow_window", "airflow_heat_window", "contact", "groups_and_insides"):
    assert run_tests.alone("test_" + name + ".py"), name
print("PASS reserve the slow and timed scripts for individual runs")
