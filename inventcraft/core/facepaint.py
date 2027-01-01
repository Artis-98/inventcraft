"""Face appearance overrides. Only persistent face references enter a part.
The face numbers used for drawing and meshing are local to the current build.
"""
import math
from dataclasses import dataclass, fields

from . import kernel, materials, naming


@dataclass
class Painted(materials.Appearance):
    """A placed solid's base look and overrides, in kernel.faces order."""
    # Texture caches use dataclasses.astuple(look) as a key.
    overrides: tuple = ()

    @property
    def faces(self):
        return dict(self.overrides)


def decorated(look, faces):
    if not faces:
        return look
    return Painted(**{f.name: getattr(look, f.name)
                      for f in fields(materials.Appearance)}, overrides=tuple(faces.items()))


def pieces(shape, look):
    yield shape, look
    if isinstance(look, Painted):
        faces = kernel.faces(shape)
        for i, own in look.overrides:
            if i < len(faces):
                yield faces[i], own


def _members(document):
    for body in document.bodies:
        if body.valid:
            tags = body.tags
            if tags is not None and not tags.is_for(body.shape):
                tags = None
            for i, face in enumerate(kernel.faces(body.shape)):
                yield body, i, face, tags.roles(face) if tags else set()


def _direct(record, members):
    ref = naming.ShapeRef.from_dict(record["ref"])
    if ref.roles:
        # Never fall back to a nearby face when its maker is gone.
        hits = [m for m in members if m[3].intersection(ref.roles)]
        if len(hits) > 1:
            # one step's face in several pieces: the one most like it by
            # place and by size, for a flange's rim and the floor of its
            # boss are both centred on the same axis
            across = math.sqrt(max(ref.size, 0.0))
            return min(hits, key=lambda m: math.dist(
                kernel.shape_centre(m[2]), ref.centre)
                + abs(math.sqrt(max(kernel.face_area(m[2]), 0.0)) - across))
        if hits:
            return hits[0]
        return None
    # Imports and older cached bodies may have only a fingerprint.
    group = [m for m in members if m[0].name == record["body"]]
    if group:
        hit = ref.resolve(group[0][0].shape)
        if hit is not None and ref.resolved:
            for m in group:
                if m[2].IsSame(hit):
                    current = naming.ShapeRef.capture(hit, "face", m[1], m[0].shape)
                    if ref.same_as(current) or (current.geom == ref.geom and
                            current.local and ref.local and
                            math.dist(current.local, ref.local) < 1e-4):
                        return m
    return None


def assign(document, faces, name):
    members = list(_members(document))
    chosen = [m for m in members if any(m[2].IsSame(f) for f in faces)]
    if not chosen:
        return False
    kept = []
    for record in document.face_appearances:
        hit = _direct(record, members)
        if not hit or not any(hit[2].IsSame(m[2]) for m in chosen):
            kept.append(record)
    if name:
        for body, i, face, roles in chosen:
            ref = naming.ShapeRef.capture(face, "face", i, body.shape)
            ref.roles = sorted(roles)
            kept.append(dict(body=body.name, ref=ref.to_dict(), name=name))
    if kept == document.face_appearances:
        return False
    document.push_undo()
    document.face_appearances = kept
    document.modified = True
    document.note_change()
    return True


def _unnamed_copies(document, members, originals):
    """For imports there may be no roles to suffix. Use the actual pattern
    transforms, accepting only a unique matching face on the finished solid.
    """
    from .threads import _copies
    copies = {}
    for step in document.features:
        if step.type_name not in ("pattern", "mirror") or step.suppressed or step.error:
            continue
        if step.type_name == "pattern":
            by_feature, bodies = step.of == "features", step.bodies
        else:
            by_feature, bodies = step.scope == "features", step.solids
        moves = _copies(document, step)
        sources = list(originals.values()) + list(copies.values())
        for (body, i, face, _), look in sources:
            if by_feature:
                if document.feature_of_face(face) not in step.parents:
                    continue
            elif bodies and body.name not in bodies:
                continue
            for move in moves:
                mark = naming.ShapeRef.capture(move(face), "face", i)
                matches = [m for m in members
                           if math.dist(kernel.shape_centre(m[2]), mark.centre) < 2e-6
                           and mark.same_as(naming.ShapeRef.capture(m[2], "face", m[1]))]
                if len(matches) == 1:
                    hit = matches[0]
                    key = hit[0].name, hit[1]
                    if key not in originals:
                        copies[key] = hit, look
    return {key: look for key, (_, look) in copies.items()}


def _passed_on(looks, face):
    """The look a copied face takes from its original.  Where one step made
    several faces under one name, each with its size, the one as large."""
    for look, size in reversed(looks):
        if not size or abs(kernel.face_area(face) - size) < 1e-4 * size:
            return look
    return None


def resolve(document):
    """Direct choices win over inherited ones, then the nearest ancestor."""
    if not getattr(document, "face_appearances", None):
        return {}, []
    members = list(_members(document))
    missing, inherited, direct, unnamed = [], {}, {}, {}
    for record in document.face_appearances:
        hit = _direct(record, members)
        if not hit:
            missing.append(record["name"])
            continue
        body, i, face, roles = hit
        look = materials.library().carried(record["name"], document.own_looks)
        direct[body.name, i] = look
        if not roles:
            unnamed[body.name, i] = hit, look
        for role in roles:
            alone = sum(role in m[3] for m in members) < 2
            inherited.setdefault(role, []).append(
                (look, 0.0 if alone else kernel.face_area(face)))
    if unnamed:
        for key, look in _unnamed_copies(document, members, unnamed).items():
            direct.setdefault(key, look)
    result = {}
    for body, i, face, roles in members:
        look = direct.get((body.name, i))
        if look is None:
            for role in sorted(roles):
                while "@" in role:
                    role = role.rsplit("@", 1)[0]
                    look = _passed_on(inherited.get(role, ()), face)
                    if look is not None:
                        break
                if look is not None:
                    break
        if look is not None:
            result.setdefault(body.name, {})[i] = look
    return result, missing
