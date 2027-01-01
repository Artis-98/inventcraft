"""Projects: which folder the work of the moment lives in.

Inventor's idea, and a good one.  A project is a file sitting in a folder,
and that folder is where documents are saved and looked for.  Switching
project switches the place everything happens, and the recent list with it,
so two jobs never leave their files interleaved in one directory.

The project file is plain JSON rather than an InventCraft archive.  It holds no
geometry, people do read it when something has gone wrong, and it wants to
survive being copied around with the folder it describes.

What is *in* a project - its name, its recent documents - lives in the file.
What is merely true of this machine - which projects are known about, which
one is active - is settings, and is kept by the caller.  That split is what
lets a project folder be copied to another machine and still make sense.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import fileformat

EXTENSION = ".icproj"
MAX_RECENT = 12
DEFAULT_NAME = "Default"
DEFAULT_FOLDER = "InventCraft"


class ProjectError(Exception):
    """A project could not be read, written or created."""


@dataclass
class Project:
    """One project file, and the folder it speaks for."""

    name: str = DEFAULT_NAME
    path: str = ""
    recent: List[Dict[str, Any]] = field(default_factory=list)
    created: str = ""
    # which way is up for every new part and assembly in this project: "Z"
    # as InventCraft has it, or "Y" as SolidWorks, Fusion and Inventor's own
    # templates do
    up: str = "Z"
    # the units new documents in this project are drawn in; "" leaves it to
    # Application Options
    units: str = ""
    # its documents kept as folders of text as well, for git (gittree)
    git: bool = False
    # what it is, in the words its project page opens with
    about: str = ""

    @property
    def folder(self) -> str:
        """Where this project's documents live: the file's own directory."""
        return os.path.dirname(os.path.abspath(self.path)) if self.path else ""

    @property
    def valid(self) -> bool:
        return bool(self.path) and os.path.isfile(self.path)

    # ------------------------------------------------------------- recents

    def remember(self, path: str, doc_type: str = fileformat.PART) -> None:
        path = os.path.abspath(path)
        pinned = any(e.get("pinned") for e in self.recent
                     if os.path.normcase(e.get("path", ""))
                     == os.path.normcase(path))
        self.recent = [e for e in self.recent
                       if os.path.normcase(e.get("path", ""))
                       != os.path.normcase(path)]
        self.recent.insert(0, {"path": path, "type": doc_type,
                               "opened": fileformat.now(),
                               **({"pinned": True} if pinned else {})})
        # the oldest makes room, but not one that was pinned
        for entry in self.recent[:0:-1]:
            if len(self.recent) <= MAX_RECENT:
                break
            if not entry.get("pinned"):
                self.recent.remove(entry)
        self._save_recent()

    def pin(self, path: str, on: bool = True) -> None:
        """Keep a document at the head of the list, or let it go again."""
        for entry in self.recent:
            if os.path.normcase(entry.get("path", "")) \
                    == os.path.normcase(path):
                entry.pop("pinned", None)
                if on:
                    entry["pinned"] = True
        self._save_recent()

    def recent_in_order(self) -> List[Dict[str, Any]]:
        """The pinned ones first, and each lot latest first."""
        return sorted(self.recent, key=lambda e: not e.get("pinned"))

    def forget(self, path: str) -> None:
        self.recent = [e for e in self.recent
                       if os.path.normcase(e.get("path", ""))
                       != os.path.normcase(path)]
        self._save_recent()

    def clear_recent(self) -> None:
        self.recent = []
        self._save_recent()

    def relink(self, old_path: str, new_path: str) -> int:
        """A document on the list found again somewhere else: point it
        there, and every other missing one from the same old folder with
        it (GitHub #36).  How many were mended."""
        roots = fileformat.moved_roots(old_path, new_path)
        mended = 0
        for entry in self.recent:
            path = entry.get("path", "")
            if os.path.normcase(path) == os.path.normcase(old_path):
                entry["path"] = os.path.abspath(new_path)
                mended += 1
            elif roots and path and not os.path.exists(path):
                moved = fileformat.follow_move(path, roots)
                if moved:
                    entry["path"] = moved
                    mended += 1
        if mended:
            self._save_recent()
        return mended

    def forget_paths(self, paths) -> int:
        """Take these documents off the recent list, leaving the files and
        the rest of the list alone.  How many came off."""
        gone = {os.path.normcase(os.path.abspath(p)) for p in paths}
        kept = [e for e in self.recent
                if os.path.normcase(os.path.abspath(e["path"])) not in gone]
        removed = len(self.recent) - len(kept)
        if removed:
            self.recent = kept
            self._save_recent()
        return removed

    def _save_recent(self) -> None:
        """The list written down where that can be done.  In a folder that
        is read only, or gone, it is kept until the program closes: opening
        a document must not fail for the sake of the list."""
        try:
            self.save()
        except ProjectError:
            pass

    # ------------------------------------------------------- the file itself

    def to_dict(self) -> Dict[str, Any]:
        # documents inside the folder are written relative to it, so the
        # folder can be moved and its recent list still points at them
        # (GitHub #36); ones elsewhere stay absolute
        folder = self.folder
        recent = []
        for entry in self.recent:
            entry = dict(entry)
            path = entry.get("path", "")
            if folder and os.path.isabs(path):
                inside = os.path.relpath(path, folder) if os.path.splitdrive(
                    path)[0].lower() == os.path.splitdrive(
                    folder)[0].lower() else ".."
                if not inside.startswith(".."):
                    entry["path"] = inside.replace(os.sep, "/")
            recent.append(entry)
        about = {"about": self.about} if self.about else {}
        if self.git:
            # what is only true of this machine stays out of git
            return {"inventcraft_project": 1, "name": self.name,
                    "created": self.created, "up": self.up,
                    "units": self.units, "git": True, **about}
        return {"inventcraft_project": 1, "name": self.name,
                "created": self.created, "folder": folder, "up": self.up,
                "units": self.units, **about,
                "recent": recent}

    def save(self) -> str:
        if not self.path:
            raise ProjectError("this project has nowhere to be saved")
        folder = os.path.dirname(os.path.abspath(self.path))
        try:
            os.makedirs(folder, exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.to_dict(), handle, indent=2)
            if self.git:
                from . import gittree
                gittree.keep_local(folder, recent=self.recent)
        except OSError as exc:
            raise ProjectError("could not write %s: %s" % (self.path, exc))
        return self.path

    @classmethod
    def load(cls, path: str) -> "Project":
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError("could not read %s: %s"
                               % (os.path.basename(path), exc))
        if not isinstance(data, dict):
            raise ProjectError("%s is not a project file"
                               % os.path.basename(path))
        recent = [dict(e) for e in data.get("recent", [])
                  if isinstance(e, dict) and e.get("path")]
        folder = os.path.dirname(os.path.abspath(path))
        if data.get("git"):
            from . import gittree
            recent = [dict(e) for e in gittree.local(folder).get(
                "recent") or [] if isinstance(e, dict) and e.get("path")]
        old = str(data.get("folder") or "")
        for entry in recent:
            entry["path"] = _where_now(str(entry["path"]), folder, old)
        return cls(name=str(data.get("name")
                            or os.path.splitext(os.path.basename(path))[0]),
                   path=os.path.abspath(path),
                   recent=recent,
                   created=str(data.get("created") or fileformat.now()),
                   up="Y" if str(data.get("up", "Z")).upper() == "Y" else "Z",
                   units=str(data.get("units") or ""),
                   git=bool(data.get("git")),
                   about=str(data.get("about") or ""))

    @classmethod
    def create(cls, name: str, folder: str) -> "Project":
        """Start a project in ``folder``, refusing to sit on an existing one."""
        name = (name or "").strip()
        if not name:
            raise ProjectError("a project needs a name")
        if any(ch in name for ch in '\\/:*?"<>|'):
            raise ProjectError("a project name cannot contain \\ / : * ? \" < > |")
        path = os.path.join(os.path.abspath(folder), name + EXTENSION)
        if os.path.exists(path):
            raise ProjectError("%s already has a project called %s"
                               % (folder, name))
        project = cls(name=name, path=path, created=fileformat.now())
        project.save()
        return project


def _where_now(stored: str, folder: str, old_folder: str) -> str:
    """An entry of the recent list, as an absolute path today."""
    if not os.path.isabs(stored):
        return os.path.normpath(os.path.join(folder, stored))
    if os.path.exists(stored):
        return stored
    # written before paths were kept relative, and the folder moved since
    if old_folder:
        try:
            inside = os.path.relpath(stored, old_folder)
        except ValueError:
            inside = ".."
        if not inside.startswith(".."):
            return os.path.normpath(os.path.join(folder, inside))
    found = fileformat.rebase_path(stored, folder, levels=0)
    return found or stored


def textconv_command() -> str:
    """The command git runs to read a document as text: this program
    with --textconv, the installed one or the source launcher."""
    import sys
    if getattr(sys, "frozen", False):
        return '"%s" --textconv' % sys.executable.replace("\\", "/")
    launcher = os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "inventcraft.py")
    return '"%s" "%s" --textconv' % (sys.executable.replace("\\", "/"),
                                     launcher.replace("\\", "/"))


def make_git_friendly(folder: str) -> List[str]:
    """Set a project folder up so `git diff` reads its documents as text:
    a .gitattributes naming the InventCraft files (kept if already there,
    its lines added), and when the folder is in a git repository, the
    textconv command in that repository's own config. What was done, as
    lines to show."""
    import subprocess
    done = []
    attributes = os.path.join(folder, ".gitattributes")
    have = ""
    if os.path.exists(attributes):
        with open(attributes, encoding="utf-8") as handle:
            have = handle.read()
    wanted = [line for line in fileformat.GITATTRIBUTES.splitlines()
              if line not in have.splitlines()]
    if wanted:
        with open(attributes, "a", encoding="utf-8") as handle:
            if have and not have.endswith("\n"):
                handle.write("\n")
            handle.write("\n".join(wanted) + "\n")
        done.append("added %d line(s) to .gitattributes" % len(wanted))
    else:
        done.append(".gitattributes already names the InventCraft files")
    command = textconv_command()
    try:
        inside = subprocess.run(
            ["git", "-C", folder, "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=10)
        if inside.returncode == 0:
            subprocess.run(["git", "-C", folder, "config",
                            "diff.inventcraft.textconv", command],
                           check=True, timeout=10)
            done.append("set diff.inventcraft.textconv in this repository")
        else:
            done.append("not a git repository yet: after git init, run\n"
                        "git config diff.inventcraft.textconv '%s'" % command)
    except (OSError, subprocess.SubprocessError):
        done.append("git was not found: when it is installed, run\n"
                    "git config diff.inventcraft.textconv '%s'" % command)
    return done


def keep_for_git(project: "Project", on: bool = True) -> List[str]:
    """A project's documents kept as text folders from now on, and those it
    has written out; or no longer.  What was done, as lines to show."""
    from . import gittree
    if not on:
        project.git = False
        project.save()
        return ["The .src folders are no longer written. They are left as "
                "they are."]
    project.git = True
    project.save()
    done = []
    if gittree.ignore_files(project.folder):
        done.append("The documents themselves are left out of git "
                    "(.gitignore): their .src folders are what goes in.")
    done += gittree.sync(project.folder).lines()
    import subprocess
    try:
        tracked = subprocess.run(
            ["git", "-C", project.folder, "ls-files"] + [
                "*" + e for e in fileformat.EXTENSIONS.values()],
            capture_output=True, text=True, timeout=10).stdout.split("\n")
        tracked = [t for t in tracked if t]
        if tracked:
            done.append("Git still holds %d of them from before. To have it "
                        "let go of them, the files staying here:\n"
                        "git rm --cached %s" % (len(tracked), " ".join(
                            '"*%s"' % e for e in sorted(
                                {os.path.splitext(t.strip('"'))[1]
                                 for t in tracked}))))
    except (OSError, subprocess.SubprocessError):
        pass
    return done


def view_for_up(up: str):
    """The Front and Top a new document starts with for a project's up
    axis: InventCraft's own for Z; for Y, SolidWorks' (Top along +Y, Front
    facing +Z) for Y."""
    from .viewsetup import ViewSetup
    if str(up).upper() == "Y":
        return ViewSetup(front=(0.0, 0.0, 1.0), top=(0.0, 1.0, 0.0))
    return ViewSetup()


def documents_folder(home: Optional[str] = None) -> str:
    """Where a fresh install puts its first project."""
    base = home or os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.normpath(os.path.join(base, DEFAULT_FOLDER))


def default_folders(home: Optional[str] = None) -> List[str]:
    """Where the first project may go, the best first: Documents, then the
    user's own folder, then beside the settings."""
    from . import prefs
    folders = [documents_folder(home),
               os.path.join(os.path.expanduser("~"), DEFAULT_FOLDER),
               os.path.join(prefs.config_dir(), "Projects")]
    return [f for n, f in enumerate(folders)
            if os.path.normcase(f) not in map(os.path.normcase, folders[:n])]


# why a folder cannot be written in
MISSING = "missing"             # it is not there, and cannot be made
PROTECTED = "protected"         # Windows keeps programs out of it
READ_ONLY = "read only"         # no right to write, or a full disk
DAMAGED = "damaged"             # the project file in it cannot be read


def write_trouble(folder: str) -> str:
    """"" for a folder that files can be written in, made if need be;
    otherwise why not: MISSING, PROTECTED or READ_ONLY.

    Controlled folder access, Windows' protection against ransomware,
    answers a program it does not know with "file not found" for a folder
    that is there, so that answer is told apart from a folder gone."""
    try:
        os.makedirs(folder, exist_ok=True)
        handle, path = tempfile.mkstemp(prefix=".inventcraft-", dir=folder)
        os.close(handle)
        os.remove(path)
        return ""
    except OSError as exc:
        above = os.path.abspath(folder)
        while not os.path.isdir(above) and os.path.dirname(above) != above:
            above = os.path.dirname(above)
        there = os.path.isdir(folder) or os.path.normcase(above) \
            == os.path.normcase(os.path.dirname(os.path.abspath(folder)))
        if not there:
            return MISSING
        if isinstance(exc, FileNotFoundError) and sys.platform == "win32":
            return PROTECTED
        return READ_ONLY


class ProjectManager:
    """The known projects, and which one is in use.

    The store is handed in rather than reached for, so the UI can keep the
    list in Qt's settings and a test can keep it in a dictionary.  It needs
    only ``get(key, default)`` and ``set(key, value)``.
    """

    ACTIVE = "project/active"
    KNOWN = "project/known"
    # the folder the first project was meant for, and why it is not there
    ELSEWHERE = "project/elsewhere"

    def __init__(self, store, home: Optional[str] = None) -> None:
        self.store = store
        self.home = home
        self._cache: Dict[str, Project] = {}
        # what bringing a git project's files and text together came to,
        # when there is something to say (gittree.Synced)
        self.synced = None
        # a project held in memory only, when no folder at all will take one
        self._nowhere: Optional[Project] = None

    # ------------------------------------------------------------- the list

    def known_paths(self) -> List[str]:
        raw = self.store.get(self.KNOWN, "[]")
        try:
            paths = json.loads(raw) if isinstance(raw, str) else list(raw)
        except (json.JSONDecodeError, TypeError):
            paths = []
        return [p for p in paths if isinstance(p, str)]

    def _set_known(self, paths: List[str]) -> None:
        seen, out = set(), []
        for path in paths:
            key = os.path.normcase(os.path.abspath(path))
            if key not in seen:
                seen.add(key)
                out.append(os.path.abspath(path))
        self.store.set(self.KNOWN, json.dumps(out))

    def known(self) -> List[Project]:
        """Every project still on disk, the missing ones quietly dropped."""
        out, alive = [], []
        for path in self.known_paths():
            if not os.path.isfile(path):
                continue
            try:
                out.append(Project.load(path))
                alive.append(path)
            except ProjectError:
                continue
        if alive != self.known_paths():
            self._set_known(alive)
        return out

    def add(self, project: Project) -> None:
        self._set_known([project.path] + self.known_paths())

    def rename(self, path: str, name: str) -> Project:
        """Give a project a new name; its file and folder stay where they are."""
        name = (name or "").strip()
        if not name:
            raise ProjectError("a project needs a name")
        key = os.path.normcase(os.path.abspath(path))
        project = self._cache.get(key) or Project.load(path)
        project.name = name
        project.save()
        self._cache[key] = project
        return project

    def set_units(self, path: str, units: str) -> Project:
        """The units the project's new documents are drawn in; "" for the
        ones in Application Options."""
        key = os.path.normcase(os.path.abspath(path))
        project = self._cache.get(key) or Project.load(path)
        project.units = units or ""
        project.save()
        self._cache[key] = project
        return project

    def set_up(self, path: str, up: str) -> Project:
        """Which way is up for the project's new documents, "Z" or "Y"."""
        key = os.path.normcase(os.path.abspath(path))
        project = self._cache.get(key) or Project.load(path)
        project.up = "Y" if str(up).upper() == "Y" else "Z"
        project.save()
        self._cache[key] = project
        return project

    def set_git(self, path: str, on: bool) -> List[str]:
        """The project's documents kept as text for git, or not."""
        key = os.path.normcase(os.path.abspath(path))
        project = self._cache.get(key) or Project.load(path)
        self._cache[key] = project
        return keep_for_git(project, on)

    def forget(self, path: str) -> None:
        """Take a project off the list without touching the folder itself."""
        key = os.path.normcase(os.path.abspath(path))
        self._set_known([p for p in self.known_paths()
                         if os.path.normcase(os.path.abspath(p)) != key])
        self._cache.pop(key, None)
        if os.path.normcase(self.active_path()) == key:
            rest = self.known()
            self.store.set(self.ACTIVE, rest[0].path if rest else "")

    # ---------------------------------------------------------- the active one

    def active_path(self) -> str:
        return str(self.store.get(self.ACTIVE, "") or "")

    def activate(self, path: str) -> Project:
        project = Project.load(path)
        self.store.set(self.ACTIVE, project.path)
        self.add(project)
        self._cache[os.path.normcase(project.path)] = project
        self._sync(project)
        return project

    def _sync(self, project: Project) -> None:
        """A git project come into use: files pulled since are made."""
        self.synced = None
        if not project.git:
            return
        from . import gittree
        try:
            got = gittree.sync(project.folder)
        except OSError:
            return
        if got.stuck or got.deleted_here or got.deleted_there:
            self.synced = got

    def active(self) -> Project:
        """The project in use, making the default one if there is none yet."""
        path = self.active_path()
        key = os.path.normcase(path)
        if path and os.path.isfile(path):
            if key in self._cache:
                return self._cache[key]
            try:
                project = Project.load(path)
                self._cache[key] = project
                self._sync(project)
                return project
            except ProjectError:
                pass
        return self.ensure_default()

    def ensure_default(self) -> Project:
        """The project a fresh install starts in: Documents, ready to use.

        When Documents is missing, read only or protected, the next folder
        that takes one (default_folders); elsewhere() then says so.  Never
        an error: the program opens whatever the folders are like."""
        if self._nowhere is not None:
            return self._nowhere
        folders = default_folders(self.home)
        for folder in folders:
            project = self._default_in(folder)
            if project is None:
                continue
            self.store.set(self.ELSEWHERE, "" if folder == folders[0]
                           else json.dumps({
                               "project": project.path,
                               "wanted": folders[0],
                               "why": write_trouble(folders[0])
                               or DAMAGED}))
            self.store.set(self.ACTIVE, project.path)
            self.add(project)
            self._cache[os.path.normcase(project.path)] = project
            return project
        self._nowhere = Project(created=fileformat.now())
        return self._nowhere

    @staticmethod
    def _default_in(folder: str) -> Optional[Project]:
        """The first project in this folder, made if there is none; None
        where that cannot be done.  One already there is only read."""
        path = os.path.join(folder, DEFAULT_NAME + EXTENSION)
        try:
            if os.path.isfile(path):
                return Project.load(path)
            project = Project(name=DEFAULT_NAME, path=path,
                              created=fileformat.now())
            project.save()
            return project
        except ProjectError:
            return None

    def elsewhere(self) -> Optional[Dict[str, str]]:
        """What to tell about where documents go, or None when all is well.

        "wanted" is the folder that could not be used and "why" the reason
        (write_trouble); "used" is the one taken instead: the same folder
        when a project that exists is in one that can only be read, and ""
        when no folder was found."""
        project = self.active()
        if not project.path:
            wanted = documents_folder(self.home)
            return {"wanted": wanted, "used": "",
                    "why": write_trouble(wanted) or READ_ONLY}
        try:
            said = json.loads(self.store.get(self.ELSEWHERE, "") or "{}")
        except (json.JSONDecodeError, TypeError):
            said = {}
        if isinstance(said, dict) and said.get("wanted") and os.path.normcase(
                str(said.get("project"))) == os.path.normcase(project.path):
            return {"wanted": str(said["wanted"]), "used": project.folder,
                    "why": str(said.get("why") or READ_ONLY)}
        try:
            # opened for writing and left as it is: nothing is made or
            # changed in a folder where all is well
            with open(project.path, "r+b"):
                return None
        except OSError:
            why = write_trouble(project.folder)
        return {"wanted": project.folder, "used": project.folder,
                "why": why} if why else None

    def accept_elsewhere(self) -> None:
        """The person has read it, and the folder in use is fine."""
        self.store.set(self.ELSEWHERE, "")

    def use_folder(self, folder: str) -> Project:
        """Work in this folder from now on: in the project called Default
        there, or a new one.  ProjectError when it cannot be written in."""
        path = os.path.join(os.path.abspath(folder), DEFAULT_NAME + EXTENSION)
        project = self.activate(path) if os.path.isfile(path) \
            else self.create(DEFAULT_NAME, folder)
        self._nowhere = None
        self.store.set(self.ELSEWHERE, "")
        return project

    def create(self, name: str, folder: str, activate: bool = True) -> Project:
        project = Project.create(name, folder)
        self.add(project)
        if activate:
            self.store.set(self.ACTIVE, project.path)
            self._cache[os.path.normcase(project.path)] = project
        return project


class DictStore:
    """A settings store backed by a plain dictionary, for tests."""

    def __init__(self, data: Optional[Dict[str, Any]] = None) -> None:
        self.data = dict(data or {})

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
