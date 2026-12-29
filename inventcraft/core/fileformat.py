"""The InventCraft document container.

An InventCraft file is a ZIP archive, not a blob, so anything that can read a ZIP
can inspect it - including the OS shell, which is why the thumbnail lives
inside as a plain PNG.

    manifest.json    metadata: format, version, type, units, timestamps
    geometry.json    the model itself
    thumbnail.png    256x256 preview rendered at save time

Four document types, following Inventor's convention:

    .icpart   part
    .icasm    assembly
    .icdraw   drawing
    .iccam    CAM sheet

Reading always starts with the manifest: a file that does not declare itself
as InventCraft is rejected outright, and one written by a newer schema is refused
rather than half-parsed.  Older schemas are migrated forward on load.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import threading
import time
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

FORMAT = "InventCraft"
# the marker every file written before 0.5.6 carries inside: still read,
# never written, so nobody's existing work stops opening
OLDER_FORMATS = ("DATUM",)
SCHEMA_VERSION = 1
# a file with something in it that an older build would read wrongly, and not
# notice, says this one instead, so that build asks to be updated.  Every
# other file goes on saying SCHEMA_VERSION and opens there as before.
NEEDS_NEWER = 2

MANIFEST_NAME = "manifest.json"
GEOMETRY_NAME = "geometry.json"
THUMBNAIL_NAME = "thumbnail.png"
THUMBNAIL_SIZE = 256

PART = "part"
ASSEMBLY = "assembly"
DRAWING = "drawing"
CAM = "cam"
DOCUMENT_TYPES = (PART, ASSEMBLY, DRAWING, CAM)

EXTENSIONS = {PART: ".icpart", ASSEMBLY: ".icasm", DRAWING: ".icdraw",
              CAM: ".iccam"}
TYPE_BY_EXTENSION = {ext: kind for kind, ext in EXTENSIONS.items()}

TYPE_LABELS = {PART: "Part", ASSEMBLY: "Assembly", DRAWING: "Drawing",
               CAM: "CAM Sheet"}

# JSON compresses very well and is cheap to deflate at level 1; the PNG is
# already compressed, so it is stored as-is. Saves stay fast either way.
JSON_COMPRESSION = zipfile.ZIP_DEFLATED
JSON_COMPRESS_LEVEL = 1
BLOB_COMPRESSION = zipfile.ZIP_STORED


class FileFormatError(Exception):
    """The file is not a readable InventCraft document."""


class UnsupportedVersionError(FileFormatError):
    """The file was written by a newer build than this one."""


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def extension_for(doc_type: str) -> str:
    return EXTENSIONS.get(doc_type, EXTENSIONS[PART])


def type_for_path(path: str) -> Optional[str]:
    return TYPE_BY_EXTENSION.get(os.path.splitext(path)[1].lower())


def is_type(path: str, doc_type: str) -> bool:
    """Whether a file name is one of this kind, by new ending or old."""
    return type_for_path(path or "") == doc_type


def is_part(path: str) -> bool:
    return is_type(path, PART)


def is_assembly(path: str) -> bool:
    return is_type(path, ASSEMBLY)


def ensure_extension(path: str, doc_type: str) -> str:
    """Give a path the right extension for its document type."""
    wanted = extension_for(doc_type)
    stem, ext = os.path.splitext(path)
    if ext.lower() == wanted:
        return path
    if ext.lower() in TYPE_BY_EXTENSION:
        return stem + wanted        # replace an ending of another type
    return path + wanted


def patterns(*doc_types: str) -> str:
    """The file dialog patterns for these types."""
    return " ".join("*%s" % extension_for(kind)
                    for kind in doc_types or DOCUMENT_TYPES)


def type_filter(doc_type: str) -> str:
    """One type, for an open dialog: "InventCraft Part (*.icpart)"."""
    return "InventCraft %s (%s)" % (TYPE_LABELS.get(doc_type, "Part"),
                                    patterns(doc_type))


def save_filter(doc_type: str) -> str:
    return "InventCraft %s (*%s)" % (TYPE_LABELS.get(doc_type, "Part"),
                                     extension_for(doc_type))


FOREIGN_OPENED = (".step", ".stp", ".iges", ".igs", ".brep", ".brp",
                  ".stl", ".obj", ".3mf")


def own_extensions() -> tuple:
    """Every extension InventCraft opens by itself: a plugin's format
    never takes one of these over."""
    return tuple(EXTENSIONS.values()) + FOREIGN_OPENED


def plugin_patterns() -> list:
    """(title, patterns) of the formats plugins add."""
    try:
        from .plugins import format_patterns
        return format_patterns()
    except Exception:                                   # noqa: BLE001
        return []


def open_filter(doc_type: Optional[str] = None) -> str:
    """Dialog filter, narrowed to one type or listing all of them."""
    if doc_type:
        return "%s;;All files (*)" % type_filter(doc_type)
    everything = patterns(*DOCUMENT_TYPES)
    foreign = "*.step *.stp *.iges *.igs"
    meshes = "*.stl *.obj *.3mf"
    added = plugin_patterns()
    extra = "".join(" " + pats for _title, pats in added)
    parts = ["Everything InventCraft opens (%s %s %s%s)"
             % (everything, foreign, meshes, extra),
             "InventCraft documents (%s)" % everything]
    parts += [type_filter(k) for k in DOCUMENT_TYPES]
    parts.append("STEP and IGES, from other CAD systems (%s)" % foreign)
    parts.append("Meshes: STL, OBJ, 3MF (%s)" % meshes)
    parts += ["%s (%s)" % (title, pats) for title, pats in added]
    parts.append("All files (*)")
    return ";;".join(parts)


# --------------------------------------------------------------------------
# reading and writing
# --------------------------------------------------------------------------


@dataclass
class Manifest:
    format: str = FORMAT
    version: int = SCHEMA_VERSION
    type: str = PART
    units: str = "mm"
    created: str = ""
    modified: str = ""
    application: str = ""
    references: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "format": self.format,
            "version": self.version,
            "type": self.type,
            "units": self.units,
            "created": self.created or now(),
            "modified": self.modified or now(),
        }
        if self.application:
            data["application"] = self.application
        if self.references:
            data["references"] = self.references
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Manifest":
        return cls(
            format=str(data.get("format", "")),
            version=int(data.get("version", 0)),
            type=str(data.get("type", PART)),
            units=str(data.get("units", "mm")),
            created=str(data.get("created", "")),
            modified=str(data.get("modified", "")),
            application=str(data.get("application", "")),
            references=list(data.get("references", [])),
        )


@dataclass
class DocumentArchive:
    manifest: Manifest
    geometry: Dict[str, Any]
    thumbnail: Optional[bytes] = None
    path: str = ""
    migrated_from: Optional[int] = None
    # further JSON members a document type wanted kept separate from its
    # model data - a drawing's generated views, for instance, which are
    # bulky, derived, and better not tangled up with what was authored
    extra: Dict[str, Any] = field(default_factory=dict)
    # pictures kept in the archive, by name under images/: a sketch's
    # picture to trace over, say
    blobs: Dict[str, bytes] = field(default_factory=dict)


# where pictures live in the archive
BLOB_FOLDER = "images/"


def saving_name(path: str) -> str:
    """What a save writes to first, its own: two copies of the program
    opening one frame both bring it up to its skeleton, and through one
    shared name each took the file from under the other."""
    return "%s.%d-%d.saving" % (path, os.getpid(), threading.get_ident())


def swap_in(temporary: str, path: str) -> None:
    """The finished file put in place of the old one.  Windows refuses
    while somebody reads the old one, which is over in a moment."""
    for wait in (0.02, 0.05, 0.1, 0.3):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if os.name != "nt":
                raise
            time.sleep(wait)
    os.replace(temporary, path)


def write(path: str, doc_type: str, geometry: Dict[str, Any],
          units: str = "mm", thumbnail: Optional[bytes] = None,
          created: str = "", application: str = "",
          references: Optional[List[Dict[str, Any]]] = None,
          extra: Optional[Dict[str, Any]] = None,
          blobs: Optional[Dict[str, bytes]] = None,
          facts=None, mirror: bool = True) -> str:
    """Write a InventCraft archive, replacing any file already at ``path``.
    ``facts`` gives its size and mass, asked only when its project keeps a
    page of text for git (gittree)."""
    if doc_type not in DOCUMENT_TYPES:
        raise FileFormatError("unknown document type %r" % doc_type)

    path = ensure_extension(path, doc_type)
    manifest = Manifest(
        type=doc_type, units=units, created=created or now(), modified=now(),
        version=version_for(doc_type, geometry),
        application=application, references=list(references or []),
    )

    from . import gittree
    mirror = mirror and gittree.before_save(path)
    # write beside the target then swap, so a failure never eats the old file
    temporary = saving_name(path)
    try:
        with zipfile.ZipFile(temporary, "w") as archive:
            archive.writestr(
                MANIFEST_NAME,
                json.dumps(manifest.to_dict(), indent=1),
                compress_type=JSON_COMPRESSION,
                compresslevel=JSON_COMPRESS_LEVEL)
            archive.writestr(
                GEOMETRY_NAME,
                json.dumps(geometry, indent=1),
                compress_type=JSON_COMPRESSION,
                compresslevel=JSON_COMPRESS_LEVEL)
            for name, payload in (extra or {}).items():
                archive.writestr(
                    str(name), json.dumps(payload, indent=1),
                    compress_type=JSON_COMPRESSION,
                    compresslevel=JSON_COMPRESS_LEVEL)
            if thumbnail:
                archive.writestr(THUMBNAIL_NAME, thumbnail,
                                 compress_type=BLOB_COMPRESSION)
            for name, payload in (blobs or {}).items():
                archive.writestr(BLOB_FOLDER + str(name), payload,
                                 compress_type=BLOB_COMPRESSION)
        # the file this replaces, kept in OldVersions beside it first
        from . import oldversions
        oldversions.stash(path, oldversions.keep_setting())
        swap_in(temporary, path)
    except Exception:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
        raise
    if mirror:
        gittree.after_save(path, facts)
    return path


def _open(path: str) -> zipfile.ZipFile:
    """The archive, opened.  Windows refuses at the moment another
    copy of the program puts a new one in its place: that is waited out."""
    for wait in (0.02, 0.05, 0.1, 0.3) if os.name == "nt" else ():
        try:
            return zipfile.ZipFile(path, "r")
        except (PermissionError, FileNotFoundError):
            time.sleep(wait)
    return zipfile.ZipFile(path, "r")


def _is_archive(path: str) -> bool:
    """Whether it is there and an archive.  On Windows one just being
    replaced cannot be looked into, or is not there for a moment; one not
    there twice running is not there."""
    missing = 0
    for wait in (0.02, 0.05, 0.1, 0.2, 0.3) if os.name == "nt" else ():
        if zipfile.is_zipfile(path):
            return True
        missing = 0 if os.path.exists(path) else missing + 1
        if missing == 2:
            return False
        time.sleep(wait)
    return zipfile.is_zipfile(path)


def peek(path: str) -> Manifest:
    """Read just the manifest - enough to decide whether a file is openable."""
    if not _is_archive(path):
        if not os.path.exists(path):
            raise FileFormatError("file not found: %s" % path)
        raise FileFormatError(
            "%s is not an InventCraft document (expected an InventCraft "
            "archive)"
            % os.path.basename(path))
    try:
        with _open(path) as archive:
            raw = archive.read(MANIFEST_NAME)
    except KeyError:
        raise FileFormatError(
            "%s has no manifest, so it is not an InventCraft document"
            % os.path.basename(path)) from None
    except zipfile.BadZipFile as exc:
        raise FileFormatError("%s is damaged: %s"
                              % (os.path.basename(path), exc)) from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FileFormatError("the manifest is unreadable: %s" % exc) from exc

    manifest = Manifest.from_dict(data)
    _validate(manifest, path)
    return manifest


def version_for(doc_type: str, geometry: Dict[str, Any]) -> int:
    """The schema a document has to say it is.

    A body derived from a file is held by constraints, and some of a part's
    solids can be left out (derive.py).  A build from before that leaves
    both unread: the body would lie at the origin, with every solid.  Extend
    Surface and Ruled Surface treat every edge picked, where the step says
    ``whole`` (surfacefeatures.py): a build from before that leaves some of
    the edges as they were.  Neither would say a word.

    An older CAM reader would cut every part on one sheet, including
    unplaced parts. Ordinary jobs without nesting data stay compatible."""
    if doc_type == CAM and (
            "sheets" in geometry or "nest" in geometry or
            any(p.get("sheet") or p.get("turns")
                for p in geometry.get("parts", []))):
        return NEEDS_NEWER
    if doc_type == PART:
        for feature in geometry.get("features") or ():
            # A legacy rebuild could silently move picks on a later step.
            if (feature.get("type") == "extrude"
                    and feature.get("thin_version") == 2
                    and feature.get("wall_changed", True)):
                return NEEDS_NEWER
            if feature.get("type") == "derive" and (
                    feature.get("placed") is not None
                    or any(not e.get("sole")
                           for e in feature.get("only") or ())):
                return NEEDS_NEWER
            if feature.get("type") in ("surface_extend", "surface_ruled") \
                    and feature.get("whole") is True:
                return NEEDS_NEWER
    return SCHEMA_VERSION


def _validate(manifest: Manifest, path: str) -> None:
    name = os.path.basename(path)
    if manifest.format != FORMAT and manifest.format not in OLDER_FORMATS:
        raise FileFormatError(
            "%s is not an InventCraft document: its manifest says format %r"
            % (name, manifest.format or "(missing)"))
    if manifest.version <= 0:
        raise FileFormatError("%s has no schema version in its manifest" % name)
    supported = NEEDS_NEWER if manifest.type in (PART, CAM) else SCHEMA_VERSION
    if manifest.version > supported:
        raise UnsupportedVersionError(
            "%s was written by a newer version of InventCraft (file schema "
            "%d, this build reads up to %d). Update InventCraft to open it."
            % (name, manifest.version, supported))
    if manifest.type not in DOCUMENT_TYPES:
        raise FileFormatError("%s declares an unknown document type %r"
                              % (name, manifest.type))


def read(path: str, expected_type: Optional[str] = None) -> DocumentArchive:
    """Open a InventCraft archive, migrating an older schema forward if needed."""
    from . import gittree
    gittree.freshen(path)       # its text may have been pulled since
    manifest = peek(path)
    if expected_type and manifest.type != expected_type:
        raise FileFormatError(
            "%s is a %s, not a %s"
            % (os.path.basename(path),
               TYPE_LABELS.get(manifest.type, manifest.type),
               TYPE_LABELS.get(expected_type, expected_type)))

    with _open(path) as archive:
        try:
            geometry_raw = archive.read(GEOMETRY_NAME)
        except KeyError:
            raise FileFormatError(
                "%s has a manifest but no model data"
                % os.path.basename(path)) from None
        thumbnail = None
        if THUMBNAIL_NAME in archive.namelist():
            thumbnail = archive.read(THUMBNAIL_NAME)
        extra: Dict[str, Any] = {}
        blobs: Dict[str, bytes] = {}
        for name in archive.namelist():
            if name in (MANIFEST_NAME, GEOMETRY_NAME, THUMBNAIL_NAME):
                continue
            if name.startswith(BLOB_FOLDER) and len(name) > len(BLOB_FOLDER):
                blobs[name[len(BLOB_FOLDER):]] = archive.read(name)
                continue
            if not name.endswith(".json"):
                continue
            try:
                extra[name] = json.loads(archive.read(name).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue

    try:
        geometry = json.loads(geometry_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FileFormatError("the model data is unreadable: %s" % exc) from exc

    migrated_from = None
    if manifest.version < SCHEMA_VERSION:
        migrated_from = manifest.version
        geometry = migrate(geometry, manifest.version, manifest.type)
        manifest.version = SCHEMA_VERSION

    return DocumentArchive(manifest=manifest, geometry=geometry,
                     thumbnail=thumbnail, path=path,
                     migrated_from=migrated_from, extra=extra, blobs=blobs)


# a file as it stands (path, size, time) -> what glance() saw in it
_GLANCED: Dict[Tuple[str, int, int], Dict[str, Any]] = {}


def glance(path: str) -> Dict[str, Any]:
    """The few things an assembly asks of every part it holds, read once
    for as long as the file stays as it is: ``type``, ``imports`` (the
    paths its import features read, as written), ``decals`` and
    ``sketches`` (whether one shows).  Opening sixty five parts asked for
    these with a whole read, and a whole part, each time."""
    from . import gittree
    gittree.freshen(path)
    stat = os.stat(path)
    key = (os.path.abspath(path), stat.st_size, stat.st_mtime_ns)
    held = _GLANCED.get(key)
    if held is not None:
        return held
    archive = read(path)
    features = [f for f in archive.geometry.get("features") or []
                if isinstance(f, dict)]
    shows = False
    if archive.manifest.type == PART and any(
            f.get("type") == "sketch" for f in features):
        from .document import Document
        doc = Document()
        doc.load_dict(archive.geometry)
        shows = bool(doc.visible_sketches())
    held = {"type": archive.manifest.type,
            "imports": [str(f["path"]) for f in features
                        if f.get("type") == "import" and f.get("path")
                        and not f.get("suppressed")],
            "decals": any(f.get("type") == "decal" for f in features),
            "sketches": shows}
    _GLANCED[key] = held
    while len(_GLANCED) > 4096:
        _GLANCED.pop(next(iter(_GLANCED)))
    return held


def thumbnail_of(path: str) -> Optional[bytes]:
    """The stored preview image, if the archive carries one."""
    try:
        if not zipfile.is_zipfile(path):
            return None
        with zipfile.ZipFile(path, "r") as archive:
            if THUMBNAIL_NAME in archive.namelist():
                return archive.read(THUMBNAIL_NAME)
    except (OSError, zipfile.BadZipFile):
        return None
    return None


# --------------------------------------------------------------------------
# migration
# --------------------------------------------------------------------------


def migrate(geometry: Dict[str, Any], from_version: int,
            doc_type: str = PART) -> Dict[str, Any]:
    """Bring model data written by an older schema up to the current one.

    Schema 1 is the first InventCraft archive, so there is nothing older to bring
    forward yet; the pre-InventCraft FORGE files are no longer read.  Each future
    step is to be small and forward-only, and a step that cannot be made is
    an error rather than a silent partial load.
    """
    data = dict(geometry)
    version = from_version

    if version != SCHEMA_VERSION:
        raise FileFormatError(
            "no migration path from schema %d to %d" % (from_version,
                                                        SCHEMA_VERSION))
    return data


# --------------------------------------------------------------------------
# assembly references
# --------------------------------------------------------------------------


@dataclass
class ComponentRef:
    """A part referenced by an assembly.

    The path is relative to the assembly file so a project folder can be
    moved as a unit; ``name`` is the file name as it was when the reference
    was made, which is what makes a broken link reportable rather than just
    missing.
    """

    path: str = ""
    name: str = ""
    label: str = ""
    transform: List[float] = field(
        default_factory=lambda: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    suppressed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"path": self.path, "name": self.name, "label": self.label,
                "transform": list(self.transform),
                "suppressed": self.suppressed}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ComponentRef":
        return cls(path=str(data.get("path", "")),
                   name=str(data.get("name", "")),
                   label=str(data.get("label", "")),
                   transform=[float(v) for v in
                              data.get("transform", [0, 0, 0, 0, 0, 0])],
                   suppressed=bool(data.get("suppressed", False)))

    def resolve(self, base_dir: str) -> Optional[str]:
        """Absolute path of the referenced file, or None when it is gone."""
        if not self.path:
            return None
        return looked_up(("resolve", base_dir, self.path, self.name),
                         lambda: self._resolve(base_dir))

    def _resolve(self, base_dir: str) -> Optional[str]:
        candidate = os.path.normpath(os.path.join(base_dir, self.path))
        if os.path.exists(candidate):
            return candidate
        # the folder may have been reorganised; look for the remembered name
        if self.name:
            nearby = os.path.join(base_dir, self.name)
            if os.path.exists(nearby):
                return nearby
        # or moved as a whole: a path written where it was (GitHub #36)
        return rebase_path(self.path, base_dir)


_LOOK = threading.local()


@contextmanager
def one_look():
    """The files on the disk looked at once each while this lasts. Drawing
    two thousand components of forty files asked thirty thousand times
    whether a file was there. Only round something that reads, quickly:
    what changes on the disk meanwhile is seen the next time."""
    if getattr(_LOOK, "seen", None) is not None:
        yield
        return
    _LOOK.seen = {}
    try:
        yield
    finally:
        _LOOK.seen = None


def looked_up(key: Any, find: Any) -> Any:
    """``find()``, or what it answered before within ``one_look``."""
    seen = getattr(_LOOK, "seen", None)
    if seen is None:
        return find()
    if key not in seen:
        seen[key] = find()
    return seen[key]


def rebase_path(stored: str, base_dir: str, levels: int = 4) -> Optional[str]:
    """Find a file whose folder was moved, by the end of its old path.

    ``C:/Old/Job/parts/bolt.ipt`` seen from an assembly now in
    ``D:/New/Job/asm`` is looked for as ``D:/New/Job/parts/bolt.ipt`` and
    the like: the longest tail of the old path that exists under the base
    folder or one of the few folders above it.  Only for paths that are
    gone where they were, so a file that is there is never second guessed.
    """
    if not stored or not base_dir:
        return None
    parts = [p for p in stored.replace("\\", "/").split("/")
             if p and p not in (".", "..") and not p.endswith(":")]
    if not parts:
        return None
    roots, here = [], os.path.abspath(base_dir)
    for _ in range(levels + 1):
        roots.append(here)
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
    for start in range(len(parts)):
        tail = os.path.join(*parts[start:])
        # a bare file name is trusted only in the base folder itself: a
        # bolt.ipt three folders up is more likely somebody else's bolt
        for root in (roots if start < len(parts) - 1 else roots[:1]):
            candidate = os.path.normpath(os.path.join(root, tail))
            if os.path.isfile(candidate):
                return candidate
    return None


def find_moved(path: str, base_dir: str) -> str:
    """A file a document points at, where it is now.

    As written when it is there.  When it is not, because the folder moved
    or the drive is mounted somewhere else (``/run/media/me/disk`` is now
    ``/mnt/disk``), the end of its old path is looked for round the
    document's own folder, the way a component's is (GitHub #36: a part's
    imported STEP file).  The old path when nothing is found, so the error
    still names it.
    """
    if not path:
        return path
    if not os.path.isabs(path) and base_dir:
        candidate = os.path.normpath(os.path.join(base_dir, path))
    else:
        candidate = path
    if os.path.exists(candidate) or not base_dir:
        return candidate
    return rebase_path(path, base_dir) or candidate


def moved_roots(old_path: str, new_path: str) -> Optional[Tuple[str, str]]:
    """Where a folder went, from one file found again by hand.

    ``/mnt/a/v1/parts/bolt.icpart`` found at ``/run/b/v1/parts/bolt.icpart``
    says ``/mnt/a`` is now ``/run/b``: the folders the two paths share at
    their ends moved together, so every other file under the old one is
    looked for under the new (GitHub #36, a drive mounted somewhere else).
    None when the file names differ, since then nothing else can follow.
    """
    a = [p for p in os.path.normpath(old_path).replace("\\", "/").split("/")]
    b = [p for p in os.path.normpath(new_path).replace("\\", "/").split("/")]
    if not a or not b or os.path.normcase(a[-1]) != os.path.normcase(b[-1]):
        return None
    same = 0
    while (same < min(len(a), len(b)) - 1
           and os.path.normcase(a[-2 - same]) == os.path.normcase(b[-2 - same])):
        same += 1
    old_root = "/".join(a[:len(a) - 1 - same]) or "/"
    new_root = "/".join(b[:len(b) - 1 - same]) or "/"
    return os.path.normpath(old_root), os.path.normpath(new_root)


def follow_move(path: str, roots: Tuple[str, str]) -> Optional[str]:
    """``path`` under the old root, if it is there under the new one."""
    old_root, new_root = roots
    try:
        inside = os.path.relpath(os.path.normpath(path), old_root)
    except ValueError:                  # another drive on Windows
        return None
    if inside == ".." or inside.startswith(".." + os.sep) or \
            os.path.isabs(inside):
        return None
    candidate = os.path.normpath(os.path.join(new_root, inside))
    return candidate if os.path.isfile(candidate) else None


def relink(references: List["ComponentRef"], base_dir: str,
           found: "ComponentRef", new_path: str) -> int:
    """Point a missing reference at where its file is now, and every other
    missing one from the same old folder with it.  How many were mended."""
    def where_it_was(ref):
        if os.path.isabs(ref.path) or not base_dir:
            return os.path.normpath(ref.path)
        return os.path.normpath(os.path.join(base_dir, ref.path))

    old = where_it_was(found)
    roots = moved_roots(old, new_path)
    found.path = relative_path(new_path, base_dir) if base_dir else new_path
    found.name = os.path.basename(new_path)
    mended = 1
    if roots is None:
        return mended
    for ref in references:
        if ref is found or not ref.path or ref.resolve(base_dir or ""):
            continue
        moved = follow_move(where_it_was(ref), roots)
        if moved:
            ref.path = relative_path(moved, base_dir) if base_dir else moved
            mended += 1
    return mended


@dataclass
class BrokenLink:
    reference: ComponentRef
    reason: str

    def describe(self) -> str:
        return "%s - %s" % (self.reference.name or self.reference.path
                            or "(unnamed)", self.reason)


def check_links(references: List[ComponentRef], base_dir: str,
                allowed: Optional[Tuple[str, ...]] = None) -> List[BrokenLink]:
    """Report every reference that cannot be opened, and why.

    ``allowed`` is the set of document types the referring file can use: an
    assembly takes parts and sub-assemblies, a CAM sheet takes parts only.
    """
    allowed = allowed or (PART, ASSEMBLY)
    broken: List[BrokenLink] = []
    for ref in references:
        if ref.suppressed:
            continue
        resolved = ref.resolve(base_dir)
        if resolved is None:
            broken.append(BrokenLink(
                ref, "file not found at %s" % (ref.path or "(no path)")))
            continue
        try:
            manifest = peek(resolved)
        except UnsupportedVersionError as exc:
            broken.append(BrokenLink(ref, str(exc)))
            continue
        except FileFormatError as exc:
            broken.append(BrokenLink(ref, str(exc)))
            continue
        if manifest.type not in allowed:
            broken.append(BrokenLink(
                ref, "is a %s, and only %s can be used here"
                     % (TYPE_LABELS.get(manifest.type, manifest.type),
                        " or ".join(TYPE_LABELS.get(k, k).lower()
                                    for k in allowed))))
    return broken


def relative_path(target: str, base_dir: str) -> str:
    """Path of ``target`` relative to the assembly, keeping it portable."""
    try:
        return os.path.relpath(target, base_dir).replace(os.sep, "/")
    except ValueError:
        # different drive on Windows - an absolute path is the only option
        return target.replace(os.sep, "/")


# --------------------------------------------------------------------------
# git: the archive as text, for `git diff` (FreeCAD #11936)
# --------------------------------------------------------------------------

GITATTRIBUTES = "".join(
    "*%s diff=inventcraft\n" % ext
    for ext in sorted(set(EXTENSIONS.values())))


def text_dump(path: str) -> str:
    """A document as plain text: its manifest and data as indented JSON,
    every other entry by size and checksum. Git's textconv runs this, so
    `git diff` shows what changed line by line instead of "binary files
    differ". The save time is left out, so a file saved again unchanged
    shows no difference."""
    import hashlib
    out = []
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            data = archive.read(name)
            if name.endswith(".json"):
                try:
                    value = json.loads(data.decode("utf-8"))
                except Exception:
                    value = None
                if isinstance(value, dict) and name == MANIFEST_NAME:
                    value = {k: v for k, v in value.items()
                             if k not in ("modified",)}
                if value is not None:
                    out.append("=== %s" % name)
                    out.append(json.dumps(value, indent=1, sort_keys=True))
                    continue
            out.append("=== %s  (%d bytes, sha1 %s)"
                       % (name, len(data), hashlib.sha1(data).hexdigest()))
    return "\n".join(out) + "\n"
