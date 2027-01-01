"""Bodies loaded from referenced files, cached until the file changes.

Both the assembly editor and the CAM sheet refer to parts on disk rather
than copying them, and both rebuild often enough that re-running a part's
feature tree each time would make them unusable.  The cache lives here so
neither has to depend on the other.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from OCP.TopoDS import TopoDS_Shape

from . import fileformat
from .paramlink import stamp as own_stamp
from .fileformat import ASSEMBLY, PART, FileFormatError

MAX_NESTING = 8


# Below this many parts to build, and with no workers running, the build
# stays in the window: starting workers would cost more than it saved.
PREFETCH_START = 30


def _weight(path: str) -> int:
    """Roughly how much building a part is: its file and what it imports."""
    from . import bodycache
    try:
        total = os.path.getsize(path)
        for place in bodycache.imported_files(path):
            if os.path.exists(place):
                total += os.path.getsize(place)
        return total
    except Exception:
        return 0


def leaf_parts(path: str, depth: int = 0, seen=None) -> List[str]:
    """Every part file an assembly places, sub-assemblies opened up.

    Read from the files alone, without building anything, so the parts
    can be handed out to be built before the assembly is.
    """
    seen = set() if seen is None else seen
    key = os.path.normcase(os.path.abspath(path))
    if key in seen or depth > MAX_NESTING or not os.path.isfile(path):
        return []
    seen.add(key)
    if not fileformat.is_assembly(path):
        return [path]
    try:
        geometry = fileformat.read(path).geometry
    except Exception:
        return []
    base = os.path.dirname(os.path.abspath(path))
    out: List[str] = []
    for component in geometry.get("components", []) or []:
        place = str(component.get("path") or "")
        if not place:
            continue
        if not os.path.isabs(place):
            place = os.path.normpath(os.path.join(base, place))
        out += leaf_parts(place, depth + 1, seen)
    return out

# what each assembly file places, by its own stamp, so the files under it are
# looked at without reading it again
_PLACED: Dict[str, Any] = {}


def stamp_of(path: str, depth: int = 0):
    """What a file's body goes by: its own stamp and, for an assembly, that
    of every file under it, however deep. An assembly is not written when a
    part in it is, and one two levels up went on showing the old part.
    Raises OSError when the file itself is gone."""
    own = own_stamp(path)
    if not path.lower().endswith(".icasm") or depth > MAX_NESTING:
        return own
    key = os.path.normcase(os.path.abspath(path))
    hit = _PLACED.get(key)
    if hit is None or hit[0] != own:
        found = []
        try:
            base = os.path.dirname(os.path.abspath(path))
            for raw in fileformat.peek(path).references:
                where = fileformat.ComponentRef.from_dict(raw).resolve(base)
                if where and where not in found:
                    found.append(where)
        except Exception:                               # noqa: BLE001
            pass
        hit = _PLACED[key] = (own, found)
    under = []
    for other in hit[1]:
        try:
            under.append(stamp_of(other, depth + 1))
        except OSError:
            under.append(None)
    return (own, tuple(under))


def files_under(path: str, depth: int = 0) -> List[str]:
    """Every file an assembly on disk places, however deep."""
    if not path.lower().endswith(".icasm") or depth > MAX_NESTING:
        return []
    try:
        stamp_of(path)
    except OSError:
        return []
    out: List[str] = []
    for other in _PLACED[os.path.normcase(os.path.abspath(path))][1]:
        for one in [other] + files_under(other, depth + 1):
            if one not in out:
                out.append(one)
    return out


# what each assembly file says it places, by its own stamp
_SAID: Dict[str, Any] = {}


def placed_under(path: str, depth: int = 0) -> List[Any]:
    """Every file an assembly on disk places, however deep, as
    (name, path); the path is None for one that is not there."""
    if not path.lower().endswith(".icasm") or depth > MAX_NESTING:
        return []
    key = os.path.normcase(os.path.abspath(path))
    try:
        own = own_stamp(path)
        hit = _SAID.get(key)
        if hit is None or hit[0] != own:
            hit = _SAID[key] = (own, [
                fileformat.ComponentRef.from_dict(raw)
                for raw in fileformat.peek(path).references])
    except Exception:                                   # noqa: BLE001
        return []
    base = os.path.dirname(os.path.abspath(path))
    out: List[Any] = []
    for ref in hit[1]:
        where = ref.resolve(base)
        name = os.path.basename(where) if where else (
            ref.name or os.path.basename(ref.path.replace("\\", "/")))
        for one in [(name, where)] + (
                placed_under(where, depth + 1) if where else []):
            if one not in out:
                out.append(one)
    return out


def made_of(path: str) -> List[Any]:
    """Every file a model's shape comes from, itself first, as
    (name, path): what it places, and what any of them derives a body or
    takes parameters from.  Of these last, one that is not there is left
    out: the body it gave is kept in the file that took it."""
    from .paramlink import chain
    out: List[Any] = [(os.path.basename(path), path)] + placed_under(path)
    seen = {os.path.normcase(os.path.abspath(p)) for _n, p in out if p}
    todo = [p for _n, p in out if p]
    while todo:
        for other in chain(todo.pop(0)):
            for name, where in [(os.path.basename(other), other)] \
                    + placed_under(other):
                if not where or not os.path.exists(where):
                    continue
                key = os.path.normcase(os.path.abspath(where))
                if key not in seen:
                    seen.add(key)
                    out.append((name, where))
                    todo.append(where)
    return out


def part_in_state(path: str, state: str):
    """The part in a file, built as one of its model states."""
    from .document import Document
    from .modelstates import PRIMARY

    opened = fileformat.read(path, expected_type=PART)
    part = Document()
    part.load_dict(opened.geometry)
    part.path = path
    if state not in part.model_states:
        raise FileFormatError("%s has no model state called %s"
                              % (os.path.basename(path), state))
    if state != part.model_states.active:
        part.model_states.activate(part, state if state else PRIMARY)
    part.rebuild()
    return part


class BodyLooks(list):
    """The looks of a part whose solids do not all look alike, one for each
    in the order of its body's pieces: a list, as a sub-assembly's looks
    are, so whoever draws those draws these.  ``whole`` is the part's own
    look, for when the body at hand has other pieces than these; ``names``
    what the solids are called."""

    def __init__(self, looks, names, whole) -> None:
        super().__init__(looks)
        self.names = list(names)
        self.whole = whole

    def fit(self, shape) -> bool:
        return shape is not None and shape.NbChildren() == len(self) > 1


def _looks_in(document) -> Tuple[Any, Optional[BodyLooks]]:
    """(the look of a part, its solids' own where they differ)."""
    whole = document.material_appearance
    if not (getattr(document, "body_colours", None)
            or getattr(document, "body_appearances", None)
            or getattr(document, "face_appearances", None)):
        return whole, None
    bodies = [b.name for b in document.bodies if b.valid]
    # what the slicer reads in a solid is not in the part's body
    bodies = [n for n in bodies if not document.is_print_area(n)] or bodies
    from . import facepaint
    overrides = facepaint.resolve(document)[0]
    looks = [facepaint.decorated(document.look_of(n), overrides.get(n))
             for n in bodies]
    if not looks:
        return whole, None
    if overrides and len(looks) == 1:
        return looks[0], BodyLooks(looks, bodies, looks[0])
    if not overrides and all(look == looks[0] for look in looks):
        return looks[0], None
    return whole, BodyLooks(looks, bodies, whole)


class PartLibrary:
    """Referenced bodies, keyed by path and modification time.

    Keying on the file's timestamp is what makes the link live: a part
    edited in another window comes through on the next rebuild without
    anything having to notice that it changed.
    """

    def __init__(self) -> None:
        self._cache: Dict[str, Tuple[float, Optional[TopoDS_Shape]]] = {}
        # appearances, keyed the same way: an assembly wants the
        # colour without rebuilding the whole feature tree for it
        self._looks: Dict[str, Tuple[float, Any]] = {}
        # for an assembly: the files its bodies came from, in order
        self._members: Dict[str, List[Optional[str]]] = {}
        self._names: Dict[str, List[str]] = {}
        # decals, keyed the same way: (face, picture) in the file's own
        # coordinates, so an assembly can show its parts' stickers
        self._decals: Dict[str, Tuple[float, list]] = {}
        # Set by the window when documents are open in tabs: a part being
        # edited in its own tab is what an assembly should use, not the older
        # copy sitting on disk.  The provider decides *when* that edit becomes
        # visible, which is what makes Local Update a deliberate act rather
        # than the assembly twitching on every keystroke next door.
        self.provider: Optional[Callable[[str], Optional[TopoDS_Shape]]] = None
        # and the document itself, for its colour: that shows at once
        self.live: Optional[Callable[[str], Any]] = None

    @staticmethod
    def _key(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def forget(self, path: Optional[str] = None) -> None:
        if path is None:
            self._cache.clear()
            self._looks.clear()
            self._decals.clear()
        else:
            key = self._key(path)
            self._cache.pop(key, None)
            self._looks.pop(key, None)
            self._decals.pop(key, None)
            # and the same part in any of its model states
            states = key + "\x00"
            for held in [k for k in self._cache if k.startswith(states)]:
                self._cache.pop(held, None)

    def appearance(self, path: str):
        """What the part in this file is meant to look like.

        Read from the file rather than by rebuilding it, because an
        assembly only needs the colour and rebuilding every component's
        feature tree to find one out would be absurd.  Cached on the
        timestamp the same way bodies are, so recolouring a part shows up
        in the assembly on the next rebuild.
        """
        from . import fileformat, materials

        return self._both_looks(path)[0]

    def body_looks(self, path: str) -> Optional[BodyLooks]:
        """The looks of a part's solids where they differ, or None: a part
        in one look is asked for it with appearance()."""
        return self._both_looks(path)[1]

    def _both_looks(self, path: str) -> Tuple[Any, Optional[BodyLooks]]:
        from . import fileformat, materials

        # open in a tab, it looks as it does there, saved or not
        shown = self.live(path) if self.live is not None else None
        if getattr(shown, "material_appearance", None) is not None:
            return _looks_in(shown)
        key = self._key(path)
        try:
            stamp = (stamp_of(path), materials.library().version)
        except OSError:
            return materials.library().appearance("Default"), None

        hit = self._looks.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]

        look, solids = materials.library().appearance("Default"), None
        try:
            geometry = fileformat.read(path).geometry
            named = str(geometry.get("appearance") or "")
            lib = materials.library()
            look = lib.carried(named or lib.material(str(
                geometry.get("material") or "Generic")).appearance,
                geometry.get("looks"))
            if geometry.get("body_colours") or \
                    geometry.get("body_appearances") or geometry.get("face_appearances"):
                # which piece of the body is which solid, only the part
                # built knows; its file mostly holds that ready made
                from .document import Document
                look, solids = _looks_in(Document.load(path))
        except Exception:
            pass
        self._looks[key] = (stamp, (look, solids))
        return look, solids

    def decals(self, path: str, depth: int = 0) -> list:
        """The pictures this file shows, as (face, picture) pairs where
        the file itself puts them: a part's own decals, or every decal of
        an assembly's parts, each moved to where its part sits.

        A part is only rebuilt for this when its file has a decal at all,
        and the answer is kept on the file's timestamp like its body.
        """
        key = self._key(path)
        try:
            stamp = stamp_of(path)
        except OSError:
            return []
        hit = self._decals.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        out: list = []
        try:
            if depth <= MAX_NESTING:
                if fileformat.peek(path).type == ASSEMBLY:
                    out = self._assembly_decals(path, depth)
                else:
                    out = self._part_decals(path)
        except Exception:                               # noqa: BLE001
            out = []
        self._decals[key] = (stamp, out)
        return out

    @staticmethod
    def _part_decals(path: str) -> list:
        if not fileformat.glance(path)["decals"]:
            return []
        from .document import Document
        from .printjoints import DecalFeature
        doc = Document.load(path)
        doc.rebuild()
        return [(f.patch, f.image_path) for f in doc.features
                if isinstance(f, DecalFeature) and not f.suppressed
                and f.patch is not None and f.image_path]

    def _assembly_decals(self, path: str, depth: int) -> list:
        from .assembly import AssemblyDocument
        asm = AssemblyDocument.load(path)
        out = []
        for occ in asm.occurrences:
            if occ.suppressed or not occ.visible:
                continue
            child = occ.ref.resolve(asm.base_dir) if asm.base_dir else None
            if not child or not os.path.isfile(child):
                continue
            where = occ.placement.location()
            for face, image in self.decals(child, depth + 1):
                out.append((face.Moved(where), image))
        return out

    def is_fresh(self, path: str) -> bool:
        """Whether this file's body is already to hand, here or on disk."""
        from . import bodycache

        hit = self._cache.get(self._key(path))
        try:
            if hit is not None and hit[0] == stamp_of(path):
                return True
        except OSError:
            return False
        try:
            return bodycache.has(bodycache.key_for_part(path))
        except Exception:
            return False

    def prefetch(self, paths: Iterable[str], force: bool = False,
                 wait=None, each=None) -> int:
        """Build the parts that are not built yet, on every core at once.

        Parts are independent of each other, so an assembly's missing
        bodies can all be built together, each in its own worker, instead
        of one after another in the window. The workers leave their bodies
        in the body cache, which the ordinary build then reads in a moment.
        Returns how many were built this way; nothing is lost when it is
        none, because the ordinary build still builds whatever is missing.
        The biggest go first, so no core is left with a big one at the end
        while the others are done. ``wait`` and ``each`` are as for
        Pool.map: how to wait, and who to tell how far it has got.
        """
        from . import rules, workers

        wanted, seen = [], set()
        for path in paths:
            key = self._key(path)
            if key in seen or not os.path.isfile(path):
                continue
            seen.add(key)
            if fileformat.is_part(path) and not self.is_fresh(path):
                wanted.append(os.path.abspath(path))
        held = workers.pool()
        if held is None or not wanted:
            return 0
        # Starting workers takes a second or two, so it is only worth it
        # for a good number of parts, unless they are running already.
        if not force and held.running == 0 and len(wanted) < PREFETCH_START:
            return 0
        trusted = sorted(rules.trusted_paths())
        wanted.sort(key=_weight, reverse=True)
        results = held.map("build", [{"path": p, "trusted": trusted}
                                     for p in wanted], wait=wait, each=each)
        return sum(1 for r in results if isinstance(r, dict) and r.get("built"))

    def looks(self, path: str, depth: int = 0):
        """What an assembly's parts look like, in the order of its bodies.

        A list with an appearance for each part and a nested list for each
        sub-assembly, matching the compound the assembly builds, so whoever
        draws it can colour each part as itself. None for a part, which
        has one look and is asked for it with appearance().
        """
        members = self._members.get(self._key(path))
        if members is None or depth > MAX_NESTING:
            return None
        out = []
        for member in members:
            if not member:
                out.append(None)
            elif self._key(member) in self._members:
                out.append(self.looks(member, depth + 1) or None)
            else:
                look, solids = self._both_looks(member)
                out.append(solids or look)
        return out

    def called(self, path: str, depth: int = 0):
        """What an assembly calls its parts, in the order of its bodies:
        (name, None) for a part, (name, that list again) for a
        sub-assembly.  None for a part."""
        members = self._members.get(self._key(path))
        names = self._names.get(self._key(path)) or []
        if members is None or depth > MAX_NESTING \
                or len(names) != len(members):
            return None
        return [(name, self.called(member, depth + 1) if member else None)
                for name, member in zip(names, members)]

    def shape(self, path: str, depth: int = 0,
              state: str = "") -> Optional[TopoDS_Shape]:
        """The body a referenced file builds to, or None when it has none.

        ``state`` asks for one of a part's model states rather than the one
        it was saved in; see modelstates.
        """
        if state:
            if fileformat.peek(path).type == ASSEMBLY:
                return self._assembly_state(path, depth, state)
            return self._state_shape(path, state)
        if self.provider is not None:
            live = self.provider(path)
            if live is not None:
                return live

        key = self._key(path)
        try:
            stamp = stamp_of(path)
        except OSError:
            self._cache.pop(key, None)
            return None

        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]

        shape = self._build(path, depth)
        self._cache[key] = (stamp, shape)
        return shape

    def peek(self, path: str) -> Optional[TopoDS_Shape]:
        """The body of a file if it is already to hand, without building
        it: what shape() would give back at once, or None."""
        if self.provider is not None:
            try:
                live = self.provider(path)
            except Exception:
                live = None
            if live is not None:
                return live
        hit = self._cache.get(self._key(path))
        if hit is None:
            return None
        try:
            if hit[0] != stamp_of(path):
                return None
        except OSError:
            return None
        return hit[1]

    def names(self, path: str) -> Dict[str, Any]:
        """A part's named entities, read from its file: {name: [refs]},
        what an assembly constraint by name looks up.  Kept until the file
        changes."""
        key = self._key(path) + "\x00names"
        try:
            stamp = stamp_of(path)
        except OSError:
            return {}
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        try:
            opened = fileformat.read(path, expected_type=PART)
            found = dict((opened.geometry or {}).get("named_entities")
                         or {})
        except Exception:
            found = {}
        self._cache[key] = (stamp, found)
        return found

    def ports(self, path: str) -> List[Any]:
        """The ports a part names itself (ports.py), read from its file
        and kept until the file changes."""
        from .ports import Port

        key = self._key(path) + "\x00ports"
        try:
            stamp = stamp_of(path)
        except OSError:
            return []
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        try:
            opened = fileformat.read(path, expected_type=PART)
            found = [Port.from_dict(p) for p in
                     (opened.geometry or {}).get("ports") or []]
        except Exception:
            found = []
        self._cache[key] = (stamp, found)
        return found

    def threads(self, path: str) -> List[Any]:
        """The threads a part carries, read from its file and kept until
        the file changes."""
        from .threads import marks_in_file
        key = self._key(path) + "\x00threads"
        try:
            stamp = stamp_of(path)
        except OSError:
            return []
        hit = self._cache.get(key)
        if hit is None or hit[0] != stamp:
            hit = self._cache[key] = (stamp, marks_in_file(path))
        return hit[1]

    def keepouts(self, path: str) -> List[Dict[str, Any]]:
        """The keep-outs a part carries, read from its file."""
        key = self._key(path) + "\x00keepouts"
        try:
            stamp = stamp_of(path)
        except OSError:
            return []
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        try:
            opened = fileformat.read(path, expected_type=PART)
            found = [dict(k) for k in
                     (opened.geometry or {}).get("keepouts") or []]
        except Exception:
            found = []
        self._cache[key] = (stamp, found)
        return found

    def _assembly_state(self, path: str, depth: int, state: str):
        """A sub-assembly in one of its representations, its constraints'
        values changed by name where it is flexible: built on its own,
        and kept under its path and that state."""
        key = self._key(path) + "\x00" + state
        try:
            stamp = stamp_of(path)
        except OSError:
            return None
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        sub = self._build_sub(path, depth, state)
        self._members[key] = list(getattr(sub, "members", []))
        self._names[key] = list(getattr(sub, "member_names", []))
        self._cache[key] = (stamp, sub.shape)
        # a sweep makes a state a step: the last few are enough
        kept = self.__dict__.setdefault("_states", [])
        kept.append(key)
        while len(kept) > 96:
            old = kept.pop(0)
            if old not in kept:
                self._cache.pop(old, None)
                self._members.pop(old, None)
                self._names.pop(old, None)
        return sub.shape

    def sub_assembly(self, path: str, state: str = ""):
        """A sub-assembly as a document, solved in the state it is placed
        in: for reading what is in it and where.  The last few are kept;
        one of them is shared, so it is not to be changed."""
        key = (self._key(path), state)
        try:
            stamp = stamp_of(path)
        except OSError:
            return None
        kept = self.__dict__.setdefault("_subs", {})
        hit = kept.pop(key, None)
        if hit is None or hit[0] != stamp:
            hit = (stamp, self._build_sub(path, 0, state))
        kept[key] = hit
        while len(kept) > 24:
            kept.pop(next(iter(kept)))
        return hit[1]

    def _build_sub(self, path: str, depth: int, state: str):
        from .asmtools import activate, read_flexible
        from .assembly import AssemblyDocument

        rep, offsets = read_flexible(state)
        sub = AssemblyDocument.load(path)
        sub.library = self
        if rep and rep in sub.representations:
            activate(sub, rep)
        for constraint in sub.constraints:
            if constraint.name in offsets:
                constraint.offset = offsets[constraint.name]
                constraint.loose = False
        sub.rebuild(depth=depth + 1)
        return sub

    def _state_shape(self, path: str, state: str) -> Optional[TopoDS_Shape]:
        """A part as one of its model states, built and kept like any other.

        Kept under the part's own key with the state's name added, so the
        same file in three states is three bodies in the cache, each built
        once.
        """
        import hashlib
        from . import bodycache, mesh

        key = self._key(path) + "\x00" + state
        try:
            stamp = stamp_of(path)
        except OSError:
            self._cache.pop(key, None)
            return None
        hit = self._cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]

        stored = ""
        try:
            stored = hashlib.sha256(
                (bodycache.key_for_part(path) + "|state:" + state)
                .encode("utf-8")).hexdigest()
        except Exception:
            stored = ""
        shape = bodycache.load(stored) if stored else None
        if shape is not None:
            mesh.accept_stored(shape)
        else:
            part = part_in_state(path, state)
            shape = part.shape
            mesh.mesh(shape)
            if stored and part.last_report.ok and bodycache.cacheable(part):
                bodycache.store(stored, shape)
        self._cache[key] = (stamp, shape)
        return shape

    def _build(self, path: str, depth: int) -> Optional[TopoDS_Shape]:
        if depth > MAX_NESTING:
            raise FileFormatError(
                "%s is nested more than %d assemblies deep - check for a "
                "component that places itself" % (os.path.basename(path),
                                                  MAX_NESTING))
        manifest = fileformat.peek(path)
        if manifest.type == ASSEMBLY:
            # imported here rather than at the top: an assembly is made of
            # parts, so the other direction would be a cycle
            from .assembly import AssemblyDocument

            sub = AssemblyDocument.load(path)
            sub.library = self
            sub.rebuild(depth=depth + 1)
            self._members[self._key(path)] = list(
                getattr(sub, "members", []))
            self._names[self._key(path)] = list(
                getattr(sub, "member_names", []))
            return sub.shape
        if manifest.type == PART:
            from . import bodycache, mesh
            from .document import Document

            # The finished body, if this exact file has been built before.
            # Rebuilding a part from its tree costs about twenty times
            # what reading the answer back does, and an assembly pays that
            # for every component it places.
            key = ""
            try:
                key = bodycache.key_for_part(path)
            except Exception:
                key = ""
            if key:
                held = bodycache.load(key)
                if held is not None:
                    mesh.accept_stored(held)
                    return held

            # load builds it; building it again was half of every cold open
            part = Document.load(path)
            # meshed now, on every core, so the triangles are kept with the
            # body and the next open neither builds nor meshes it
            mesh.mesh(part.shape)
            if key and part.last_report.ok and bodycache.cacheable(part):
                bodycache.store(key, part.shape)
                bodycache.housekeep()
            return part.shape
        raise FileFormatError(
            "%s is a %s, which has no body to place"
            % (os.path.basename(path),
               fileformat.TYPE_LABELS.get(manifest.type, manifest.type)))
