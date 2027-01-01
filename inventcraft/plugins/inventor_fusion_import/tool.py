"""autodesk2sc, the reader this plugin runs.

The reader is Patrick Demichiel's open source tool (MIT or Apache-2.0,
github.com/patrickiel/solidcraft-autodesk-import), shipped inside
InventCraft with its licences: each build fetches the one release this
plugin was written and tested against (``bundle``, called by the
PyInstaller specs) from the author's GitHub release, refusing any file
whose SHA-256 is not the one written here, into ``bin/<platform>``.  A
newer release is taken only when this file is updated and tested with
it.  Run from source, without a build, the first file that needs it asks
and fetches the same release into the plugin's data folder.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import stat
import subprocess
import sys
import tarfile
import zipfile
from typing import Any, Dict, List, Optional

VERSION = "0.6.1"
REPO = "patrickiel/solidcraft-autodesk-import"
HOME = "https://github.com/" + REPO
URL = HOME + "/releases/download/v%s/%s"
# the release's files, by platform: name, size and SHA-256
ASSETS = {
    "windows-x86_64": ("autodesk2sc-windows-x86_64.zip", 4180493,
                       "b24383d4209605f4137d5d9f0dc1f4b2efc15f0bf751dac2a266923b42003f32"),
    "linux-x86_64": ("autodesk2sc-linux-x86_64.tar.gz", 4110540,
                     "ba167c970c5d2f6da2f1b7281a32ed203c09b085b5001e5efaeced1f97faf1e3"),
    "macos-arm64": ("autodesk2sc-macos-arm64.tar.gz", 3599950,
                    "bef78b2d70aa8d9b2afefd7f01f2a1729d01760e157ab384b722e29c3849a40d"),
}
EXE = "autodesk2sc.exe" if sys.platform == "win32" else "autodesk2sc"
# where a build puts it, beside this file
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")
STAMP = "release.txt"


class ToolError(RuntimeError):
    pass


def platform_key() -> str:
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    if sys.platform == "win32":
        return "windows-x86_64"
    if sys.platform == "darwin":
        return "macos-arm64" if arm else "macos-x86_64"
    return "linux-arm64" if arm else "linux-x86_64"


def folder(data_folder: str) -> str:
    return os.path.join(data_folder, "autodesk2sc-" + VERSION)


def _in(base: str) -> str:
    for root, _dirs, files in os.walk(base):
        if EXE in files:
            return os.path.join(root, EXE)
    return ""


def _stamp(base: str) -> str:
    """Which release a build's copy is."""
    try:
        with open(os.path.join(base, STAMP), encoding="ascii") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def find(data_folder: str) -> str:
    """The reader's program, "" when it is not here.  An
    ``INVENTCRAFT_AUTODESK2SC`` environment variable names another
    (a build of your own, say); then the copy shipped with InventCraft;
    then one fetched before, run from source."""
    own = os.environ.get("INVENTCRAFT_AUTODESK2SC", "")
    if own and os.path.isfile(own):
        return own
    base = os.path.join(BUNDLED, platform_key())
    shipped = _in(base) if getattr(sys, "frozen", False) \
        or _stamp(base) == VERSION else ""
    if shipped:
        if sys.platform == "win32" or os.access(shipped, os.X_OK):
            return shipped
        # an install that lost the executable bit: a runnable copy in
        # the plugin's own folder
        copy = os.path.join(folder(data_folder), EXE)
        if not os.path.isfile(copy):
            import shutil
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            shutil.copyfile(shipped, copy)
        os.chmod(copy, os.stat(copy).st_mode | stat.S_IEXEC)
        return copy
    return _in(folder(data_folder))


def bundle() -> str:
    """For a build: this platform's reader fetched and checked into
    ``bin/<platform>``, so it ships inside InventCraft.  "" where the
    reader has no build (Linux on ARM, an Intel Mac)."""
    key = platform_key()
    if key not in ASSETS:
        print("autodesk2sc: no release for %s, not bundled" % key)
        return ""
    target = os.path.join(BUNDLED, key)
    found = _in(target)
    if found and _stamp(target) == VERSION:
        return found
    # an earlier build's, maybe an older release: never shipped as this one
    if os.path.isdir(target):
        import shutil
        shutil.rmtree(target)
    found = fetch(target)
    with open(os.path.join(target, STAMP), "w", encoding="ascii") as fh:
        fh.write(VERSION)
    return found


def describe() -> str:
    """What would be downloaded, for the question asked first."""
    asset = ASSETS.get(platform_key())
    if asset is None:
        return ""
    return "%s (%.1f MB) from %s, release v%s" % (
        asset[0], asset[1] / 1e6, HOME.replace("https://", ""), VERSION)


def download(data_folder: str, progress=None) -> str:
    """Fetch, check and unpack the reader; its program's path."""
    return fetch(folder(data_folder), progress)


def fetch(target: str, progress=None) -> str:
    """The pinned release for this platform, checked and unpacked into
    ``target``; its program's path."""
    key = platform_key()
    if key not in ASSETS:
        raise ToolError(
            "the Inventor and Fusion reader has no build for this computer (%s); "
            "build it from %s and set INVENTCRAFT_AUTODESK2SC to it"
            % (key, HOME))
    name, size, digest = ASSETS[key]
    url = URL % (VERSION, name)
    from urllib.request import Request, urlopen
    if progress:
        progress("Downloading the Inventor and Fusion reader", 0, 0)
    request = Request(url, headers={"User-Agent": "InventCraft"})
    data = bytearray()
    with urlopen(request, timeout=60) as reply:
        while True:
            chunk = reply.read(1 << 16)
            if not chunk:
                break
            data += chunk
            if len(data) > size * 2:
                raise ToolError("the download is larger than it should be")
            if progress:
                progress("Downloading the Inventor and Fusion reader",
                         min(len(data), size) // 1024, size // 1024)
    got = hashlib.sha256(bytes(data)).hexdigest()
    if got != digest:
        raise ToolError("the downloaded %s is not the file this plugin was "
                        "tested with (SHA-256 %s); nothing was installed"
                        % (name, got[:16]))
    os.makedirs(target, exist_ok=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(bytes(data))) as zf:
            _safe_extract(zf.namelist(), target)
            zf.extractall(target)
    else:
        with tarfile.open(fileobj=io.BytesIO(bytes(data)),
                          mode="r:gz") as tf:
            _safe_extract(tf.getnames(), target)
            tf.extractall(target, filter="data")
    program = _in(target)
    if not program:
        raise ToolError("the download holds no %s" % EXE)
    if sys.platform != "win32":
        os.chmod(program, os.stat(program).st_mode | stat.S_IEXEC)
    return program


def _safe_extract(names: List[str], target: str) -> None:
    root = os.path.realpath(target)
    for n in names:
        dest = os.path.realpath(os.path.join(target, n))
        if dest != root and not dest.startswith(root + os.sep):
            raise ToolError("the download holds a file outside its folder")


def run(program: str, args: List[str], timeout: float = 600,
        cwd: str = "") -> subprocess.CompletedProcess:
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([program] + list(args), capture_output=True,
                          timeout=timeout, creationflags=flags,
                          cwd=cwd or None)


def run_json(program: str, args: List[str], timeout: float = 600
             ) -> Dict[str, Any]:
    done = run(program, args, timeout)
    out = done.stdout.decode("utf-8", "replace").strip()
    if done.returncode != 0 or not out.startswith(("{", "[")):
        err = done.stderr.decode("utf-8", "replace").strip()
        raise ToolError(_last_line(err) or _last_line(out)
                        or "the reader stopped (code %d)" % done.returncode)
    return json.loads(out)


def _last_line(text: str) -> str:
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1].strip() if lines else ""


def ensure(data_folder: str, ctx) -> str:
    """The reader, asking to download it the first time."""
    program = find(data_folder)
    if program:
        return program
    what = describe()
    if not what:
        raise ToolError("the Inventor and Fusion reader has no build for this "
                        "computer (%s)" % platform_key())
    if not ctx.confirm(
            "Opening Inventor and Fusion files needs autodesk2sc, a free open "
            "source reader by Patrick Demichiel (MIT or Apache-2.0 licence).\n\n"
            "Download it now? It is %s, checked against the copy this "
            "plugin was tested with, and kept for next time.\n\n"
            "InventCraft is not affiliated with or endorsed by Autodesk."
            % what):
        raise ToolError("the Inventor and Fusion reader is needed to open this file")
    return download(data_folder, ctx.progress)
