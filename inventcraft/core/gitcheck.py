"""The check a git host runs on every push: a GitHub Actions workflow that
fetches InventCraft, rebuilds every part and assembly of the project and
fails when one no longer builds (inventcraft/batch.py does the checking)."""
from __future__ import annotations

import os
import subprocess

NAME = "inventcraft.yml"

WORKFLOW = """\
# Rebuilds and checks every InventCraft part and assembly on each change.
# Made by InventCraft (Projects, Edit, Add GitHub Check); yours to edit.
name: InventCraft

on:
  push:
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

env:
  INVENTCRAFT: "%(version)s"

jobs:
  check:
    runs-on: ubuntu-24.04
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4

      - name: Libraries
        run: |
          sudo apt-get update
          sudo apt-get install -y --no-install-recommends \\
            libgl1 libegl1 libglu1-mesa libopengl0

      - name: InventCraft, kept from the last run
        id: kept
        uses: actions/cache@v4
        with:
          path: ~/inventcraft
          key: inventcraft-${{ env.INVENTCRAFT }}

      - name: InventCraft
        if: steps.kept.outputs.cache-hit != 'true'
        run: |
          mkdir -p ~/inventcraft
          curl -fsSL "https://github.com/Artis-98/inventcraft/releases/download/v$INVENTCRAFT/InventCraft-$INVENTCRAFT-linux-x86_64.tar.gz" \\
            | tar -xz -C ~/inventcraft

      # broken models and unmet requirements fail; a sketch left free or
      # several bodies only warn. Take --warn out to fail on those too.
      - name: Rebuild and check
        run: ~/inventcraft/InventCraft/InventCraft --check "%(folder)s" --warn --step step

      - name: The STEP files
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: step
          path: step
          if-no-files-found: ignore
"""


def top_of(folder: str) -> str:
    """The repository a folder is in, "" when none."""
    try:
        got = subprocess.run(
            ["git", "-C", folder, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return os.path.abspath(got.stdout.strip()) if got.returncode == 0 else ""


def write(folder: str, version: str = "") -> str:
    """The workflow put in the project's repository; its path.  One that is
    there already is somebody's, and stays: ValueError."""
    from .. import __version__
    top = top_of(folder)
    if not top:
        raise ValueError("%s is not in a git repository yet: git init there "
                         "first" % folder)
    path = os.path.join(top, ".github", "workflows", NAME)
    if os.path.exists(path):
        raise ValueError("%s is there already" % path)
    inside = os.path.relpath(os.path.realpath(folder),
                             os.path.realpath(top)).replace(os.sep, "/")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(WORKFLOW % {"version": version or __version__,
                            "folder": inside})
    return path
