"""The package managers' own files for a release: winget (Windows) and a
Homebrew cask (macOS), written from what is really on GitHub.

    python tools/packages.py                 the latest release
    python tools/packages.py 0.6.5           one version
    python tools/packages.py --out <folder>  default build/packages

Nothing is sent anywhere.  What to do with them, each needs a yes first:

winget     winget validate <folder>, winget install --manifest <folder> on a
           test machine, then a pull request to microsoft/winget-pkgs with
           the folder manifests/i/IITEG/InventCraft/<version>.
Homebrew   a tap of our own, Artis-98/homebrew-inventcraft, holding
           Casks/inventcraft.rb.  Homebrew's main cask list takes only apps
           signed by an Apple developer account, which this is not.
           Then: brew install --cask artis-98/inventcraft/inventcraft

The checksums come from GitHub's own record of each file.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

REPO = "Artis-98/inventcraft"
ID = "IITEG.InventCraft"
SCHEMA = "1.10.0"
APP_ID = "{8C4E2F6A-9D1B-4E57-B3A2-7F0C5D8E1A94}_is1"      # installer.iss
SHORT = ("Free, open source parametric CAD: parts, assemblies, drawings, "
         "sheet metal, frames, 3D printing and milling.")
LONG = ("InventCraft is a free, open source, history based solid modeller. "
        "Sketches with constraints, features, assemblies, drawings, sheet "
        "metal, frames, 3D printing and 3-axis milling, plugins, and an MCP "
        "server so AI agents can design in it.")
TAGS = ("3d-printing", "assembly", "cad", "cam", "drawing", "mcp",
        "modeling", "parametric", "sheet-metal", "step")


def release(version: str = "") -> dict:
    url = "https://api.github.com/repos/%s/releases/%s" % (
        REPO, "tags/v" + version if version else "latest")
    ask = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "inventcraft-packages"})
    with urllib.request.urlopen(ask, timeout=30) as answer:
        return json.load(answer)


def asset(rel: dict, end: str) -> tuple:
    """(url, sha256) of the release's file with this ending."""
    for a in rel["assets"]:
        if a["name"].endswith(end):
            digest = str(a.get("digest") or "")
            if not digest.startswith("sha256:"):
                raise SystemExit("GitHub gives no sha256 for %s" % a["name"])
            return a["browser_download_url"], digest[len("sha256:"):]
    raise SystemExit("%s has no %s" % (rel["tag_name"], end))


def winget(rel: dict, folder: str) -> str:
    version = rel["tag_name"].lstrip("v")
    url, sha = asset(rel, "-setup.exe")
    top = "PackageIdentifier: %s\nPackageVersion: %s\n" % (ID, version)

    def head(kind):
        return ("# yaml-language-server: $schema=https://aka.ms/winget-"
                "manifest.%s.%s.schema.json\n\n" % (kind, SCHEMA))

    def tail(kind):
        return "ManifestType: %s\nManifestVersion: %s\n" % (kind, SCHEMA)
    files = {
        ID + ".yaml": head("version") + top + "DefaultLocale: en-US\n"
        + tail("version"),
        ID + ".installer.yaml": head("installer") + top + (
            "InstallerType: inno\n"
            "Scope: user\n"
            "InstallModes:\n- interactive\n- silent\n- silentWithProgress\n"
            "UpgradeBehavior: install\n"
            # it updates itself, and Windows goes on showing the version
            # that was installed: without this every upgrade --all would
            # put an older one over it
            "RequireExplicitUpgrade: true\n"
            "FileExtensions:\n- icasm\n- iccam\n- icdraw\n- icpart\n"
            "ProductCode: '%s'\n"
            "ReleaseDate: %s\n"
            "Installers:\n"
            "- Architecture: x64\n"
            "  InstallerUrl: %s\n"
            "  InstallerSha256: %s\n" % (
                APP_ID, rel["published_at"][:10], url, sha.upper()))
        + tail("installer"),
        ID + ".locale.en-US.yaml": head("defaultLocale") + top + (
            "PackageLocale: en-US\n"
            "Publisher: SIA IITEG\n"
            "PublisherUrl: https://iiteg.com\n"
            "PublisherSupportUrl: https://github.com/%s/issues\n"
            "PackageName: InventCraft\n"
            "PackageUrl: https://ic.iiteg.com\n"
            "License: %s\n"
            "LicenseUrl: https://github.com/%s/blob/main/LICENSE\n"
            "ShortDescription: '%s'\n"
            "Description: '%s'\n"
            "Moniker: inventcraft\n"
            "Tags:\n%s"
            "ReleaseNotesUrl: %s\n" % (
                REPO, LICENCE, REPO, SHORT, LONG,
                "".join("- %s\n" % t for t in TAGS), rel["html_url"]))
        + tail("defaultLocale"),
    }
    where = os.path.join(folder, "winget", version)
    os.makedirs(where, exist_ok=True)
    for name, text in files.items():
        with open(os.path.join(where, name), "w", encoding="utf-8",
                  newline="\n") as f:
            f.write(text)
    return where


CASK = '''\
cask "inventcraft" do
  version "%(version)s"
  sha256 "%(sha)s"

  url "https://github.com/%(repo)s/releases/download/v#{version}/InventCraft-#{version}-macos-arm64.zip"
  name "InventCraft"
  desc "Parametric CAD for parts, assemblies, drawings and 3D printing"
  homepage "https://ic.iiteg.com/"

  livecheck do
    url :url
    strategy :github_latest
  end

  depends_on arch: :arm64
  depends_on macos: ">= :ventura"

  app "%(app)s"

  caveats <<~EOS
    InventCraft is not signed with an Apple developer account. The first
    time, macOS refuses to open it: close the warning, then choose Open
    Anyway in System Settings, Privacy & Security.
  EOS
end
'''


def cask(rel: dict, folder: str) -> str:
    url, sha = asset(rel, "-macos-arm64.zip")
    path = os.path.join(folder, "homebrew", "Casks", "inventcraft.rb")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(CASK % {"version": rel["tag_name"].lstrip("v"), "sha": sha,
                        "repo": REPO, "app": APP_IN_ZIP})
    return path


LICENCE = "MIT"
APP_IN_ZIP = "pack/InventCraft.app"      # as macos.yml packs it


def main(argv) -> int:
    folder = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "build", "packages")
    if "--out" in argv:
        i = argv.index("--out")
        folder = os.path.abspath(argv[i + 1])
        del argv[i:i + 2]
    rel = release(argv[0].lstrip("v") if argv else "")
    print(winget(rel, folder))
    print(cask(rel, folder))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
