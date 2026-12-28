"""Every document open at once, and what each one knows about the others.

InventCraft keeps all open files in a single process behind one tab strip, the way
Inventor does.  That makes two things possible that a window-per-document
application cannot do well:

    a part being edited in its own tab is the *same object* the assembly
    refers to, so there is no save-and-reload round trip;

    and because it is the same object, the assembly can be told that its
    part has moved on without being forced to rebuild there and then.

That second point is what Local Update is.  Each open document carries a
``revision`` that goes up whenever it is rebuilt, and a ``published``
revision, which is what the assemblies referring to it currently see.  They
drift apart as you edit; Local Update closes the gap.  Nothing updates behind
your back, which matters when a rebuild of a large assembly is not free.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..core import fileformat


def same_file(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(
        os.path.abspath(b))


@dataclass
class OpenDocument:
    """One document in a tab."""

    key: str = ""
    document: Any = None
    doc_type: str = fileformat.PART

    # bumped every time this document rebuilds, so anything referring to it
    # can tell that it has moved on
    revision: int = 0
    # the revision assemblies and sheets currently see, and the body they
    # see it as.  Only Local Update moves these forward.
    published: int = 0
    published_shape: Any = None

    # what this document was built against, when it refers to others:
    # absolute path -> the revision of that document at the time
    sources: Dict[str, int] = field(default_factory=dict)
    # absolute path -> when a file not open here was last written, at the
    # time this was built
    on_disk: Dict[str, float] = field(default_factory=dict)
    # a sheet's: the files that were changed since its lines were drawn,
    # as its own file tells, and those of them that are gone
    behind: List[str] = field(default_factory=list)
    lost: List[str] = field(default_factory=list)
    # one from before 0.6.9 cannot tell: the files written after it
    maybe: List[str] = field(default_factory=list)

    camera: Any = None
    # Navigation is per tab, independent of geometry undo and file contents.
    view_past: list = field(default_factory=list)
    view_future: list = field(default_factory=list)
    view_anchor: Any = None
    fov: float = 45.0
    lighting: str = "default"
    object_shadows: bool = True
    # the Section View this document had when its tab was left, so each
    # tab keeps its own cut and gets it back unchanged
    section: Any = None
    untitled: int = 0
    # digest of the document's contents the last time it was looked at, so a
    # rebuild that changed nothing does not count as a change
    signature: Optional[str] = None
    # the session it is open in, which knows the parts held from an edit
    # in place
    session: Any = field(default=None, repr=False, compare=False)

    @property
    def path(self) -> str:
        return getattr(self.document, "path", "") or ""

    @property
    def title(self) -> str:
        return getattr(self.document, "title", "Untitled")

    @property
    def modified(self) -> bool:
        return bool(getattr(self.document, "modified", False)) \
            or bool(self.unsaved_parts)

    @property
    def unsaved_parts(self) -> List[Any]:
        """The documents edited in place inside this assembly that are
        still to be saved; one with a tab of its own is saved there."""
        if self.session is None or self.doc_type != fileformat.ASSEMBLY:
            return []
        return self.session.unsaved_inside(self)

    @property
    def label(self) -> str:
        """What the tab says: a real file name, or the placeholder title."""
        if self.path:
            return os.path.basename(self.path)
        shown = getattr(self.document, "display_title", "")
        if shown:
            return shown
        return "%s%s" % (self.title,
                         fileformat.extension_for(self.doc_type))

    @property
    def is_part(self) -> bool:
        return self.doc_type == fileformat.PART

    @property
    def direct_references(self) -> List[str]:
        """Absolute paths of the files this document itself places."""
        document = self.document
        base = getattr(document, "base_dir", "")
        out: List[str] = []
        for ref in getattr(document, "components", []) or []:
            resolved = ref.resolve(base) if base else (
                ref.path if ref.path and os.path.exists(ref.path) else None)
            if resolved:
                out.append(os.path.abspath(resolved))
        return out

    @property
    def references(self) -> List[str]:
        """Absolute paths of the files this document places, and of the
        parts inside the sub-assemblies it places: a part edited in its
        own tab is behind an assembly that holds it two levels down just
        as much as one that places it itself (GitHub #57)."""
        out: List[str] = []
        seen = set()
        for path in self.direct_references:
            for each in [path] + nested_parts(path):
                key = os.path.normcase(each)
                if key not in seen:
                    seen.add(key)
                    out.append(each)
        return out

    def holders_of(self, part_path: str) -> List[str]:
        """The sub-assemblies this document places that hold that part,
        somewhere inside them."""
        want = os.path.normcase(os.path.abspath(part_path))
        return [path for path in self.direct_references
                if any(os.path.normcase(p) == want
                       for p in nested_parts(path))]

    def publish(self) -> None:
        """Make this document's current body the one others will see."""
        self.published_shape = getattr(self.document, "shape", None)
        self.published = self.revision

    def digest(self) -> Optional[str]:
        try:
            return hashlib.blake2b(self.document.snapshot().encode("utf-8"),
                                   digest_size=16).hexdigest()
        except Exception:
            return None

    def note_change(self) -> bool:
        """Bump the revision only when the document's contents really moved.

        A rebuild is not a change: previewing a dialog, cancelling it, or
        simply switching to a tab all rebuild, and if any of those counted
        then every assembly would claim to be out of date the moment you
        looked at one of its parts.  Comparing a digest of the document
        makes the answer exact.
        """
        current = self.digest()
        if current is None:
            self.revision += 1
            return True
        if self.signature is None:
            self.signature = current
            return False
        if current == self.signature:
            return False
        self.signature = current
        self.revision += 1
        return True

    def touch(self) -> None:
        self.revision += 1
        self.signature = self.digest()


_NESTED: Dict[str, Any] = {}


def nested_parts(path: str) -> List[str]:
    """The part files inside an assembly file, all the way down; [] for a
    part.  Read from the file, kept until it changes on disk."""
    if not fileformat.is_assembly(path):
        return []
    key = os.path.normcase(os.path.abspath(path))
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return []
    hit = _NESTED.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    from ..core.parts import leaf_parts
    found = [os.path.abspath(p) for p in leaf_parts(path)]
    _NESTED[key] = (stamp, found)
    return found


class Session:
    """The set of open documents, and the questions the window asks of it."""

    def __init__(self) -> None:
        self.documents: List[OpenDocument] = []
        self.active: Optional[OpenDocument] = None
        self._next_key = 1
        self._untitled: Dict[str, int] = {}
        # {path: document} of what is held from an edit in place; the
        # window's own
        self.in_place: Dict[str, Any] = {}

    # ------------------------------------------------------------- contents

    def __len__(self) -> int:
        return len(self.documents)

    def __iter__(self):
        return iter(self.documents)

    def add(self, document: Any, doc_type: str) -> OpenDocument:
        entry = OpenDocument(key="doc%d" % self._next_key, document=document,
                             doc_type=doc_type, session=self)
        self._next_key += 1
        if not getattr(document, "path", ""):
            count = self._untitled.get(doc_type, 0) + 1
            self._untitled[doc_type] = count
            entry.untitled = count
            # Part1, then Part2: a number is not used twice in a run, not
            # even after its document is closed, as in Inventor
            document.untitled = count
        self.documents.append(entry)
        return entry

    def remove(self, entry: OpenDocument) -> None:
        if entry in self.documents:
            self.documents.remove(entry)
        if self.active is entry:
            self.active = None

    def by_key(self, key: str) -> Optional[OpenDocument]:
        return next((e for e in self.documents if e.key == key), None)

    def by_path(self, path: str) -> Optional[OpenDocument]:
        return next((e for e in self.documents if same_file(e.path, path)),
                    None)

    def by_document(self, document: Any) -> Optional[OpenDocument]:
        return next((e for e in self.documents if e.document is document),
                    None)

    def parts(self) -> List[OpenDocument]:
        return [e for e in self.documents if e.is_part]

    def modified(self) -> List[OpenDocument]:
        return [e for e in self.documents if e.modified]

    # ---------------------------------------------- edited in place, unsaved

    def unsaved_in_place(self) -> Dict[str, Any]:
        """{path: document} edited in place, not saved, and in no tab."""
        return {key: document for key, document in self.in_place.items()
                if getattr(document, "modified", False)
                and self.by_document(document) is None}

    def unsaved_inside(self, entry: OpenDocument) -> List[Any]:
        """Those of them that an assembly holds, however deep.  What is
        held is read as it is now, a component just placed with it."""
        waiting = self.unsaved_in_place()
        if not waiting:
            return []
        from ..core.parts import files_under
        found: List[Any] = []
        seen = set()
        ways = list(entry.direct_references)
        while ways:
            path = ways.pop()
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            if key in waiting:
                found.append(waiting[key])
            held = self.in_place.get(key)
            if getattr(held, "components", None):
                ways += OpenDocument(document=held).direct_references
            else:
                ways += files_under(path)
        return found

    # ------------------------------------------------------- live geometry

    def live_shape(self, path: str) -> Any:
        """The body an assembly should use for a file that is also open.

        Returns the *published* body, not the live one, so an edit next door
        does not appear until Local Update says so.  A document that has
        never published does so now, which is what makes opening an assembly
        and a part together behave sensibly from the first rebuild.
        """
        entry = self.by_path(path)
        if entry is None or not entry.is_part:
            return None
        if entry.published_shape is None:
            entry.publish()
        return entry.published_shape

    def publish_all(self) -> int:
        """Let every open part's current state through. Returns how many moved."""
        moved = 0
        for entry in self.parts():
            if entry.published != entry.revision or entry.published_shape is None:
                entry.publish()
                moved += 1
        return moved

    # ---------------------------------------------------------- staleness

    def now_open(self, entry: OpenDocument) -> None:
        """A part has got a tab: what was built from its file until now has
        seen it as it was opened, unless the file was written since.  The
        change made in the tab went to the first document that asked, and
        the next one, a drawing of the same assembly, never heard of it."""
        if not entry.is_part or not entry.path:
            return
        key = os.path.normcase(os.path.abspath(entry.path))
        try:
            stamp = os.path.getmtime(entry.path)
        except OSError:
            return
        for other in self.documents:
            seen = other.on_disk.get(key)
            if other is entry or seen is None or key in other.sources:
                continue
            other.sources[key] = entry.published if seen == stamp else -1

    def record_new_sources(self, entry: OpenDocument) -> None:
        """A sheet draws an open part as it is now, published or not: what
        its first view of one was drawn from is what it has seen.  Files
        without a tab, and assemblies, it knows by when they were written."""
        for path in entry.references:
            key = os.path.normcase(path)
            source = self.by_path(path)
            if source is not None and source.is_part:
                if key not in entry.sources:
                    entry.sources[key] = source.revision
            elif key not in entry.on_disk:
                try:
                    entry.on_disk[key] = os.path.getmtime(path)
                except OSError:
                    pass

    def record_sources(self, entry: OpenDocument) -> None:
        """Remember which revision of each referenced part this was built
        on, and for a file not open here, when it was last written."""
        before = entry.sources
        entry.sources = {}
        entry.on_disk = {}
        for path in entry.references:
            source = self.by_path(path)
            if source is not None:
                key = os.path.normcase(path)
                # a sheet that was drawn from it as it is now stays level
                entry.sources[key] = source.revision \
                    if entry.doc_type == fileformat.DRAWING \
                    and before.get(key) == source.revision \
                    else source.published
            if source is None or (entry.doc_type == fileformat.DRAWING
                                  and not source.is_part):
                # an assembly is drawn from its file, open or not
                try:
                    entry.on_disk[os.path.normcase(path)] = \
                        os.path.getmtime(path)
                except OSError:
                    pass

    def changed_on_disk(self, entry: OpenDocument) -> List[str]:
        """Files this document places, not open here, written since it was
        built: saved by another copy of InventCraft, or from a tab since
        closed (GitHub #57).  For a sheet also the open assemblies, which
        it draws from their files."""
        out: List[str] = []
        for path in entry.references:
            key = os.path.normcase(path)
            seen = getattr(entry, "on_disk", {}).get(key)
            if seen is None:
                continue
            source = self.by_path(path)
            if source is not None and (
                    source.is_part or entry.doc_type != fileformat.DRAWING):
                continue
            try:
                if os.path.getmtime(path) != seen:
                    out.append(path)
            except OSError:
                pass
        return out

    def stale_sources(self, entry: OpenDocument) -> List[OpenDocument]:
        """Open parts this document refers to that have been edited since."""
        out: List[OpenDocument] = []
        for path in entry.references:
            source = self.by_path(path)
            if source is None or not source.is_part:
                continue
            seen = entry.sources.get(os.path.normcase(path))
            if entry.doc_type == fileformat.DRAWING \
                    and seen == source.revision:
                continue
            if source.revision != source.published:
                out.append(source)
                continue
            if seen is not None and seen != source.published:
                out.append(source)
        return out

    def is_stale(self, entry: OpenDocument) -> bool:
        if entry.behind:
            return True
        with fileformat.one_look():
            return bool(self.stale_sources(entry)) \
                or bool(self.changed_on_disk(entry))

    def unsaved_models(self, entry: OpenDocument) -> List[str]:
        """The assemblies a sheet draws, from their files, that have
        changes in their tab that are not saved."""
        if entry.doc_type != fileformat.DRAWING:
            return []
        found = [self.by_path(path) for path in entry.references]
        return sorted({e.label for e in found
                       if e is not None and not e.is_part and e.modified})

    def dependents_of(self, entry: OpenDocument) -> List[OpenDocument]:
        """Open assemblies and sheets that place this document."""
        if not entry.path:
            return []
        return [e for e in self.documents
                if e is not entry
                and any(same_file(p, entry.path) for p in e.references)]

    # ------------------------------------------------------------- tab data

    def tab_entries(self) -> List[Dict[str, Any]]:
        return [{
            "key": e.key,
            "title": e.label,
            "type": e.doc_type,
            "modified": e.modified,
            "stale": self.is_stale(e),
            "tooltip": e.path or "Not saved yet",
        } for e in self.documents]
