"""Sizes, datums and tolerances in a STEP file, both ways (AP242).

STEP AP242 carries more than the shape: which face is datum A, that this
bore is 8 H7 and sits within Ø0.2 of A and B, what the part is made of.
It says so about the faces themselves, so a measuring machine or a CAM
program can read it, and not only a person.  Here a part's model
annotations (annotations.py) go out as those and come back as those.

``put(xdoc, pieces, notes)`` writes annotations on the parts of an XCAF
document before it is saved, ``take(xdoc, label, shape)`` reads one part's
back.  What STEP can say and an annotation cannot is counted, never
quietly dropped: both give back what was left out, in words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import annotations as model

AP214 = "AP214IS"
AP242 = "AP242DIS"
# what a person can ask for; "" is AP242 when there is something only it
# can carry and AP214, which everything reads, when there is not
SCHEMAS = {"": "", "AP214": AP214, "AP242": AP242}

# our characteristics and STEP's names for them
TYPES = {"straightness": "Straightness", "flatness": "Flatness",
         "circularity": "CircularityOrRoundness",
         "cylindricity": "Cylindricity", "profile_line": "ProfileOfLine",
         "profile_surface": "ProfileOfSurface",
         "parallelism": "Parallelism",
         "perpendicularity": "Perpendicularity",
         "angularity": "Angularity", "position": "Position",
         "concentricity": "Concentricity", "symmetry": "Symmetry",
         "runout": "CircularRunout", "total_runout": "TotalRunout"}


@dataclass
class Report:
    """What went across, and what could not."""

    sizes: int = 0
    datums: int = 0
    frames: int = 0
    left_out: List[str] = field(default_factory=list)

    @property
    def carried(self) -> int:
        return self.sizes + self.datums + self.frames

    def line(self) -> str:
        """In a few words, "" when there was nothing to carry."""
        bits = ["%d %s" % (n, word if n == 1 else word + "s")
                for n, word in ((self.sizes, "size"),
                                (self.datums, "datum"),
                                (self.frames, "tolerance frame")) if n]
        text = ", ".join(bits)
        if self.left_out:
            text = "%s%d left out (%s)" % (
                text + "; " if text else "", len(self.left_out),
                "; ".join(self.left_out[:3])
                + ("; ..." if len(self.left_out) > 3 else ""))
        return text

    def add(self, other: "Report") -> None:
        self.sizes += other.sizes
        self.datums += other.datums
        self.frames += other.frames
        self.left_out += other.left_out


def _enum(group: str, name: str):
    from OCP import XCAFDimTolObjects as D
    return getattr(getattr(D, "XCAFDimTolObjects_" + group),
                   "XCAFDimTolObjects_%s_%s" % (group, name))


def _named(value) -> str:
    """The last part of an enum value's name: "Position"."""
    return str(value).split(":")[0].rsplit("_", 1)[-1].strip("<> ")


def _kind_of(value, group: str) -> str:
    text = str(value).split(":")[0].strip("<> ")
    return text.rsplit("XCAFDimTolObjects_%s_" % group, 1)[-1]


def _ascii(text: str):
    from OCP.TCollection import TCollection_HAsciiString
    return TCollection_HAsciiString(str(text))


def _sequence(*labels):
    from OCP.TDF import TDF_LabelSequence
    out = TDF_LabelSequence()
    for label in labels:
        out.Append(label)
    return out


def _labels(sequence) -> List[Any]:
    return [sequence.Value(i) for i in range(1, sequence.Length() + 1)]


# ------------------------------------------------------------------ writing


class _Finder:
    """Where a face, edge or corner of the model is in the shapes being
    written, which may have been moved into another coordinate system: a
    moved copy has its faces in the same order."""

    def __init__(self, pieces: Sequence[Tuple[Any, Any, Any]]) -> None:
        self.pieces = pieces
        self._maps: Dict[Tuple[int, int, int], Any] = {}

    def _map(self, number: int, which: int, kind):
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        key = (number, which, int(kind.value))
        if key not in self._maps:
            found = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(self.pieces[number][which], kind, found)
            self._maps[key] = found
        return self._maps[key]

    def find(self, sub) -> Optional[Tuple[Any, Any]]:
        """(the part's label, the same thing in what is written)."""
        kind = sub.ShapeType()
        for number, (label, own, out) in enumerate(self.pieces):
            at = self._map(number, 1, kind).FindIndex(sub)
            if at:
                written = self._map(number, 2, kind)
                if at <= written.Extent():
                    return label, written.FindKey(at)
        return None


def put(xdoc, pieces: Sequence[Tuple[Any, Any, Any]], notes, shape,
        document=None) -> Report:
    """A part's annotations written on its labels.  ``pieces`` is a
    (label, shape in the model, shape written) for each of its solids,
    ``shape`` the body the annotations stand on."""
    from OCP.XCAFDoc import (XCAFDoc_Datum, XCAFDoc_Dimension,
                             XCAFDoc_DocumentTool, XCAFDoc_GeomTolerance)
    from OCP import XCAFDimTolObjects as D

    report = Report()
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(xdoc.Main())
    table = XCAFDoc_DocumentTool.DimTolTool_s(xdoc.Main())
    finder = _Finder(pieces)

    def places(note) -> Optional[List[Any]]:
        found = model._resolve(note, shape)
        out = []
        for sub in found or []:
            hit = finder.find(sub)
            if hit is None:
                return None
            label = shapes.AddSubShape(hit[0], hit[1])
            if label.IsNull():
                return None
            out.append(label)
        return out or None

    datum_at: Dict[str, List[Any]] = {}
    frames = []
    for note in notes:
        model.evaluate(note, shape, document)
        if note.lost:
            report.left_out.append("%s has lost what it measured"
                                   % note.label())
            continue
        if note.kind == model.NOTE:
            report.left_out.append("%s is only words" % note.label())
            continue
        at = places(note)
        if at is None:
            report.left_out.append("%s is not on a body in the file"
                                   % note.label())
            continue
        if note.kind == model.DATUM:
            datum_at.setdefault(note.text, at)
        elif note.kind == model.FRAME:
            frames.append((note, at))
        else:
            size = _dimension(note)
            if len(at) == 2 and _father(at[0]) != _father(at[1]):
                report.left_out.append("%s goes from one body to another"
                                       % note.label())
                continue
            label = table.AddDimension()
            table.SetDimension(_sequence(at[0]), _sequence(*at[1:]), label)
            XCAFDoc_Dimension.Set_s(label).SetObject(size)
            report.sizes += 1

    def datum(letter: str, position: int, modifier: str = ""):
        """A datum as one frame uses it: its place in the frame is part
        of it, so each use has its own; the letter makes them one."""
        label = table.AddDatum()
        table.SetDatum(_sequence(*datum_at[letter]), label)
        made = D.XCAFDimTolObjects_DatumObject()
        made.SetName(_ascii(letter))
        made.SetPosition(position)
        if modifier:
            made.AddModifier(_enum("DatumSingleModif", modifier))
        XCAFDoc_Datum.Set_s(label).SetObject(made)
        return label

    used = set()
    for note, at in frames:
        key, zone, datums = model.frame_parts(note.text)
        value = model.zone_value(zone)
        if key not in TYPES or not value:
            report.left_out.append("%s does not read as a tolerance"
                                   % note.label())
            continue
        wanted = []
        missing = ""
        for place, text in enumerate(datums, 1):
            modifier = ("MaximumMaterialRequirement" if "Ⓜ" in text else
                        "LeastMaterialRequirement" if "Ⓛ" in text else "")
            for letter in re.findall(r"[A-Z]+", text):
                if letter not in datum_at:
                    missing = missing or letter
                wanted.append((letter, place, modifier))
        if missing:
            report.left_out.append("%s names datum %s, which is not there"
                                   % (note.label(), missing))
            continue
        label = table.AddGeomTolerance()
        table.SetGeomTolerance(_sequence(*at), label)
        made = D.XCAFDimTolObjects_GeomToleranceObject()
        made.SetType(_enum("GeomToleranceType", TYPES[key]))
        made.SetValue(value)
        if "Ø" in zone or "⌀" in zone:
            made.SetTypeOfValue(_enum(
                "GeomToleranceTypeValue",
                "SphericalDiameter" if zone.upper().startswith("S")
                else "Diameter"))
        if "Ⓜ" in zone:
            made.SetMaterialRequirementModifier(
                _enum("GeomToleranceMatReqModif", "M"))
        elif "Ⓛ" in zone:
            made.SetMaterialRequirementModifier(
                _enum("GeomToleranceMatReqModif", "L"))
        made.SetSemanticName(_ascii(note.label()))
        XCAFDoc_GeomTolerance.Set_s(label).SetObject(made)
        for letter, place, modifier in wanted:
            table.SetDatumToGeomTol(datum(letter, place, modifier), label)
            used.add(letter)
        report.frames += 1
    for letter in datum_at:
        if letter not in used:
            datum(letter, 0)
        report.datums += 1
    return report


def _father(label) -> str:
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDF import TDF_Tool
    text = TCollection_AsciiString()
    TDF_Tool.Entry_s(label.Father(), text)
    return text.ToCString()


def _grade(grade: int):
    """The grade that is written as ``grade``: the writer puts down its own
    count of them, two past the number (H7 went out as H9)."""
    return _enum("DimensionGrade",
                 "IT0" if grade == 2 else "IT01" if grade == 1
                 else "IT%d" % (grade - 2))


def _dimension(note):
    from OCP import XCAFDimTolObjects as D
    from . import tolerance

    made = D.XCAFDimTolObjects_DimensionObject()
    if note.kind in (model.DIAMETER, model.HOLE):
        kind = "Size_Diameter"
    elif len(note.refs) == 2:
        kind = "Location_LinearDistance"
    else:
        kind = "Size_CurveLength"
    made.SetType(_enum("DimensionType", kind))
    made.SetValue(float(note.value))
    if note.tolerance:
        fit = tolerance._CLASS.match(note.tolerance.strip())
        letters = fit.group(1) if fit else ""
        try:
            if fit:
                made.SetClassOfTolerance(
                    letters[0].isupper(),
                    _enum("DimensionFormVariance", letters.upper()),
                    _grade(int(fit.group(2))))
            else:
                read = tolerance.parse(note.tolerance, note.value)
                made.SetUpperTolValue(read.upper)
                # the writer turns this one's sign over: what is down
                # from the size goes in as a plus to come out as a minus
                made.SetLowerTolValue(-read.lower)
        except (tolerance.ToleranceError, ValueError, AttributeError):
            pass                        # a typed text that is no number
    made.SetSemanticName(_ascii(note.label()))
    return made


def material(xdoc, labels, name: str, density: float) -> None:
    """What a part is made of, by name and density, on its labels.  A part
    nobody gave a material to says nothing."""
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    if not name or name == "Generic":
        return
    table = XCAFDoc_DocumentTool.MaterialTool_s(xdoc.Main())
    made = table.AddMaterial(_ascii(name), _ascii(""),
                             float(density),
                             _ascii("density measure"),
                             _ascii("POSITIVE_RATIO_MEASURE"))
    for label in labels:
        table.SetMaterial(label, made)


def of_parts(assembly) -> List[Tuple[Any, List[Any], str, float]]:
    """What an assembly's parts state, sub-assemblies opened up: (the
    part's body, its annotations, its material, the density) for each part
    that states anything."""
    from . import leaves, materials
    library = materials.library()
    out = []
    seen = set()
    flat = leaves.flat(assembly)
    for occ in flat.active():
        path = flat.component_path(occ)
        if not path or path in seen or occ.shape is None:
            continue
        seen.add(path)
        notes, name, density = in_part_file(path)
        if name == "Generic":
            name = ""
        if notes or name:
            out.append((occ.shape, notes, name,
                        density or library.material(name).density))
    return out


def in_part_file(path: str) -> Tuple[List[Any], str, float]:
    """The model annotations a part file holds, its material and a density
    of its own if it has one, without building the part."""
    from . import fileformat
    if fileformat.is_assembly(path):
        return [], "", 0.0
    try:
        held = fileformat.read(path).geometry or {}
    except Exception:                                   # noqa: BLE001
        return [], "", 0.0
    return ([model.ModelAnnotation.from_dict(a) for a in
             held.get("annotations") or []], str(held.get("material") or ""),
            float(held.get("density") or 0.0))


def put_parts(xdoc, made, carried) -> Report:
    """An assembly's parts' annotations on their labels.  ``made`` is a
    (label, shape) for each body written, ``carried`` from of_parts."""
    from OCP.TopLoc import TopLoc_Location
    from . import kernel

    report = Report()
    here = TopLoc_Location()
    for body, notes, name, density in carried:
        whole = body.Located(here)
        # a part of several solids is written as one for each
        kinds = [whole] + kernel.solids(whole)
        pieces = [(label, own, own) for label, own in made
                  if any(own.IsSame(k.Located(own.Location()))
                         or own.IsPartner(k) for k in kinds)]
        if pieces:
            material(xdoc, [label for label, _o, _w in pieces], name, density)
            report.add(put(xdoc, pieces, notes, whole))
    return report


# ------------------------------------------------------------------ reading


def in_file(path: str) -> bool:
    """Whether a STEP file says anything of the kind, from a look at its
    text: reading one takes long enough not to do it for nothing."""
    words = (b"DIMENSIONAL_SIZE", b"DIMENSIONAL_LOCATION", b"DATUM_FEATURE",
             b"_TOLERANCE(", b"DATUM(")
    try:
        with open(path, "rb") as fh:
            tail = b""
            while True:
                block = fh.read(1 << 20)
                if not block:
                    return False
                text = tail + block
                if any(w in text for w in words):
                    return True
                tail = block[-32:]
    except OSError:
        return False


def material_of(label) -> Tuple[str, float]:
    """(name, density in g/cm3) a file gives a part, ("", 0) for none."""
    from OCP.TDataStd import TDataStd_TreeNode
    from OCP.TDF import TDF_AttributeIterator
    from OCP.XCAFDoc import XCAFDoc_Material
    # walked rather than asked for by its id: asking a part that has none
    # brings the program down
    on = TDF_AttributeIterator(label, True)
    while on.More():
        node = on.Value()
        on.Next()
        if not isinstance(node, TDataStd_TreeNode) or not node.HasFather():
            continue
        look = TDF_AttributeIterator(node.Father().Label(), True)
        while look.More():
            made = look.Value()
            if isinstance(made, XCAFDoc_Material):
                called = made.GetName()
                return (called.ToCString() if called is not None else "",
                        float(made.GetDensity()))
            look.Next()
    return "", 0.0


def made_of(document, name: str, density: float) -> None:
    """Give a part the material a file names: the library's own where it
    has one by that name, else its name kept with its weight."""
    from . import materials
    known = materials.library().materials
    same = next((k for k in known if k.lower() == name.strip().lower()), "")
    if same:
        document.material = same
        return
    document.properties["Material"] = name.strip()
    if density > 0:
        # read as written, whatever unit it was in: 2700 kg/m3 comes as
        # 0.0027, and nothing solid is that light
        document.density = density * 1000.0 if density < 0.02 else density


@dataclass
class Found:
    """One size, datum or frame a file states, about one part of it."""

    kind: str
    part: int                       # the part's label tag
    faces: List[Any]                # what it is about, in the part's place
    value: float = 0.0
    text: str = ""                  # a frame's or a datum's
    tolerance: str = ""
    name: str = ""
    times: int = 1                  # how many places it is said of


def _mm(value: float) -> str:
    return ("%.6f" % value).rstrip("0").rstrip(".") or "0"


def _tolerance_text(upper: float, lower: float) -> str:
    if abs(upper) < 1e-12 and abs(lower) < 1e-12:
        return ""
    if abs(upper + lower) < 1e-9:
        return "±" + _mm(abs(upper))

    def one(v: float) -> str:
        return "0" if abs(v) < 1e-12 else ("+" if v > 0 else "-") + \
            _mm(abs(v))
    return "%s/%s" % (one(upper), one(lower))


@dataclass
class Said:
    """A size as the file's own text has it, in the file's own unit."""

    nominal: Optional[float] = None
    upper: Optional[float] = None
    lower: Optional[float] = None
    fit: str = ""


_ENTITY = re.compile(
    r"#(\d+)\s*=\s*\(?\s*("
    r"DIMENSIONAL_SIZE\w*|DIMENSIONAL_LOCATION\w*|ANGULAR_SIZE|"
    r"ANGULAR_LOCATION|DIRECTED_DIMENSIONAL_LOCATION|"
    r"DIMENSIONAL_CHARACTERISTIC_REPRESENTATION|"
    r"SHAPE_DIMENSION_REPRESENTATION|PLUS_MINUS_TOLERANCE|TOLERANCE_VALUE|"
    r"LIMITS_AND_FITS|LENGTH_MEASURE_WITH_UNIT|MEASURE_WITH_UNIT|"
    r"MEASURE_REPRESENTATION_ITEM|REPRESENTATION_ITEM)\b")
_NUMBER = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?)"


def said_in(path: str) -> List[Said]:
    """Every size a file states, in its order, with the tolerance as it is
    written there.  OpenCASCADE hands a lower limit back without its sign,
    which turns +0.2/-0.1 and +0.2/+0.1 into one another, and an ISO class
    in a way Python cannot reach, so those two are read here."""
    try:
        with open(path, "r", encoding="latin-1") as fh:
            text = fh.read()
    except OSError:
        return []
    bodies: Dict[int, Tuple[str, str]] = {}
    sizes: List[int] = []
    for hit in _ENTITY.finditer(text):
        number, name = int(hit.group(1)), hit.group(2)
        end = text.find(";", hit.end())
        bodies[number] = (name, text[hit.end():end])
        if "DIMENSIONAL_SIZE" in name or name.endswith("LOCATION") \
                or "DIMENSIONAL_LOCATION" in name or name == "ANGULAR_SIZE":
            sizes.append(number)

    def refs(body: str) -> List[int]:
        return [int(n) for n in re.findall(r"#(\d+)", body)]

    def measure(number: int) -> Optional[float]:
        name, body = bodies.get(number, ("", ""))
        hit = re.search(r"MEASURE\s*\(\s*" + _NUMBER, body) or \
            re.search(r"^\s*\(\s*" + _NUMBER, body)
        return float(hit.group(1)) if hit else None

    out = {number: Said() for number in sizes}
    for name, body in bodies.values():
        if name == "DIMENSIONAL_CHARACTERISTIC_REPRESENTATION":
            links = refs(body)
            if len(links) < 2 or links[0] not in out:
                continue
            items = [n for n in refs(bodies.get(links[1], ("", ""))[1])
                     if measure(n) is not None]
            named = [n for n in items if "nominal" in bodies[n][1]]
            if named or len(items) == 1:
                out[links[0]].nominal = measure((named or items)[0])
        elif name == "PLUS_MINUS_TOLERANCE":
            links = refs(body)
            if len(links) < 2 or links[1] not in out:
                continue
            kind, inner = bodies.get(links[0], ("", ""))
            said = out[links[1]]
            if kind == "TOLERANCE_VALUE":
                ends = [measure(n) for n in refs(inner)[:2]]
                if len(ends) == 2 and None not in ends:
                    said.lower, said.upper = ends
            elif kind == "LIMITS_AND_FITS":
                words = re.findall(r"'([^']*)'", inner)
                if len(words) >= 3 and words[0]:
                    letter = (words[0].lower() if "shaft" in words[1].lower()
                              else words[0].upper())
                    said.fit = letter + words[2]
    return [out[n] for n in sizes]


def _paired(values: Sequence[float], said: Sequence[Said]
            ) -> List[Optional[Tuple[Said, float]]]:
    """Each size the reader gave with what the text says of it and what
    its unit is in mm.  The reader keeps the file's order and may leave
    some out, so they are matched in order by their value."""
    if not said:
        return [None] * len(values)
    for scale in (1.0, 25.4, 10.0, 1000.0, 304.8):
        out: List[Optional[Tuple[Said, float]]] = []
        at = 0
        for value in values:
            while at < len(said):
                one = said[at]
                at += 1
                if one.nominal is None or (one.upper or 0.0) < 0 or abs(
                        one.nominal * scale - value) <= max(
                            1e-6, 1e-6 * abs(value)):
                    out.append((one, scale))
                    break
            else:
                break
        if len(out) == len(values):
            return out
    return [None] * len(values)


def take(xdoc, said: Sequence[Said] = ()
         ) -> Tuple[List[Found], List[str]]:
    """Everything of the kind a document states, and what it states that
    a model annotation cannot."""
    from OCP.TDF import TDF_LabelSequence
    from OCP.XCAFDoc import (XCAFDoc_Datum, XCAFDoc_Dimension,
                             XCAFDoc_DimTolTool, XCAFDoc_DocumentTool,
                             XCAFDoc_GeomTolerance, XCAFDoc_ShapeTool)

    table = XCAFDoc_DocumentTool.DimTolTool_s(xdoc.Main())
    out: List[Found] = []
    left: List[str] = []

    def listed(get) -> List[Any]:
        found = TDF_LabelSequence()
        get(found)
        return _labels(found)

    def about(label) -> Tuple[List[Any], List[Any], int]:
        first, second = TDF_LabelSequence(), TDF_LabelSequence()
        XCAFDoc_DimTolTool.GetRefShapeLabel_s(label, first, second)
        part = 0
        sides: List[List[Any]] = [[], []]
        for side, labels in zip(sides, (first, second)):
            for one in _labels(labels):
                shape = XCAFDoc_ShapeTool.GetShape_s(one)
                if shape is None or shape.IsNull():
                    continue
                holder = one if XCAFDoc_ShapeTool.IsSimpleShape_s(one) and \
                    not XCAFDoc_ShapeTool.IsSubShape_s(one) else one.Father()
                part = part or holder.Tag()
                side.append(shape)
        return sides[0], sides[1], part

    datums_seen = set()
    for label in listed(table.GetDatumLabels):
        made = XCAFDoc_Datum.Set_s(label).GetObject()
        if made is None or made.GetName() is None:
            continue
        letter = made.GetName().ToCString().strip().upper()
        faces, _none, part = about(label)
        if not faces or (part, letter) in datums_seen:
            continue
        datums_seen.add((part, letter))
        out.append(Found(model.DATUM, part, faces[:1], text=letter))

    for label in listed(table.GetGeomToleranceLabels):
        made = XCAFDoc_GeomTolerance.Set_s(label).GetObject()
        faces, _none, part = about(label)
        called = _kind_of(made.GetType(), "GeomToleranceType")
        key = next((k for k, v in TYPES.items() if v == called),
                   "concentricity" if called == "Coaxiality" else "")
        if not key or not faces:
            left.append("a %s tolerance" % (called.lower() or "geometric"))
            continue
        zone = _mm(made.GetValue())
        shape = _named(made.GetTypeOfValue())
        zone = {"Diameter": "Ø", "SphericalDiameter": "SØ"}.get(
            shape, "") + zone
        zone += {"M": "Ⓜ", "L": "Ⓛ"}.get(
            _named(made.GetMaterialRequirementModifier()), "")
        used = TDF_LabelSequence()
        XCAFDoc_DimTolTool.GetDatumWithObjectOfTolerLabels_s(label, used)
        places: Dict[int, str] = {}
        for one in _labels(used):
            datum = XCAFDoc_Datum.Set_s(one).GetObject()
            if datum is None or datum.GetName() is None:
                continue
            at = int(datum.GetPosition())
            letter = datum.GetName().ToCString().strip().upper()
            many = datum.GetModifiers()
            marks = {_kind_of(many.Value(i), "DatumSingleModif")
                     for i in range(1, many.Length() + 1)}
            letter += ("Ⓜ" if "MaximumMaterialRequirement" in marks else
                       "Ⓛ" if "LeastMaterialRequirement" in marks else "")
            places[at] = (places[at] + "-" + letter if at in places
                          else letter)
        out.append(Found(
            model.FRAME, part, faces[:1], value=made.GetValue(),
            text="|".join([key, zone] + [places[k] for k in sorted(places)]),
            times=len(faces)))

    sizes = [(label, XCAFDoc_Dimension.Set_s(label).GetObject())
             for label in listed(table.GetDimensionLabels)]
    texts = _paired([made.GetValue() for _label, made in sizes], said)
    for (label, made), pair in zip(sizes, texts):
        first, second, part = about(label)
        kind = _kind_of(made.GetType(), "DimensionType")
        faces = first + second
        if not faces:
            left.append("a size of nothing in particular")
            continue
        found = Found(model.LINEAR, part, faces, value=made.GetValue())
        if pair is not None and pair[0].fit:
            found.tolerance = pair[0].fit
        elif pair is not None and pair[0].upper is not None:
            stated, scale = pair
            found.tolerance = _tolerance_text(stated.upper * scale,
                                              stated.lower * scale)
            if stated.nominal is not None:
                found.value = stated.nominal * scale
        elif made.IsDimWithRange():
            half = (made.GetUpperBound() - made.GetLowerBound()) / 2.0
            found.tolerance = _tolerance_text(half, -half)
        elif made.IsDimWithPlusMinusTolerance() \
                or made.IsDimWithClassOfTolerance():
            left.append("the tolerance of a size of %s" % _mm(found.value))
        if kind == "Size_Diameter":
            found.kind, found.faces = model.DIAMETER, faces[:1]
            found.times = _apart(faces)
        elif kind == "Size_Radius":
            found.kind, found.faces = model.DIAMETER, faces[:1]
            found.times = _apart(faces)
            found.text = "R" + _mm(found.value)
            found.value *= 2.0
        elif kind.startswith("Location_") and kind not in (
                "Location_Angular", "Location_None") and first and second:
            found.faces = [first[0], second[0]]
        elif kind in ("Size_Thickness", "Size_CurveLength") \
                and len(faces) <= 2:
            pass
        else:
            left.append("a %s size" % kind.split("_", 1)[-1].lower())
            continue
        out.append(found)
    return out, left


def _apart(faces) -> int:
    """How many bores a list of round faces is: a bore is often two half
    faces in a file, and that is still one."""
    from .constraints3d import frame_from_shape
    axes = []
    for face in faces:
        frame = frame_from_shape(face)
        if frame is None:
            continue
        d, o = frame.direction, frame.origin
        along = sum(d[i] * o[i] for i in range(3))
        foot = tuple(o[i] - along * d[i] for i in range(3))
        if not any(sum((a - b) ** 2 for a, b in zip(foot, one)) < 1e-6
                   for one in axes):
            axes.append(foot)
    return max(1, len(axes))


def annotate(document, shape, found: Sequence[Found],
             report: Optional[Report] = None) -> Report:
    """Put what a file states about a part on the part, as annotations of
    its own.  One that does not find its face there is counted as left
    out."""
    from OCP.TopAbs import TopAbs_EDGE

    report = report or Report()
    for one in found:
        refs, kinds = model.capture(shape, one.faces)
        note = model.ModelAnnotation(kind=one.kind, refs=refs,
                                     ref_kinds=kinds,
                                     tolerance=one.tolerance)
        if one.kind in model.GEOMETRIC:
            note.text = one.text
        elif one.kind == model.LINEAR and len(one.faces) == 1 \
                and one.faces[0].ShapeType() != TopAbs_EDGE:
            report.left_out.append("a size on one flat face")
            continue
        if len(refs) != len(one.faces):
            report.left_out.append("%s on a face that is not there"
                                   % model.KIND_LABELS[one.kind].lower())
            continue
        model.evaluate(note, shape, document)
        if note.lost:
            report.left_out.append("%s that cannot be measured"
                                   % model.KIND_LABELS[one.kind].lower())
            continue
        if one.kind not in model.GEOMETRIC:
            # the file's own number where the model does not measure it
            text = one.text
            if not text and abs(note.value - one.value) > \
                    max(1e-4, 1e-6 * abs(one.value)):
                text = ("Ø" if one.kind == model.DIAMETER else "") + \
                    _mm(one.value)
            if one.times > 1:
                text = "%dx %s" % (one.times, text or "<>")
            note.text = text
        note.id = document.new_id()
        note.offset = model.default_offset(note, shape)
        model.clear_of(note, document.annotations)
        document.annotations.append(note)
        if one.kind == model.DATUM:
            report.datums += 1
        elif one.kind == model.FRAME:
            report.frames += 1
        else:
            report.sizes += 1
    model.evaluate_all(document)
    return report


def adopt(document, path: str) -> Report:
    """What a STEP file just imported into a part states about it, put on
    the part.  The file is only read again when it has something to say."""
    from . import stepimport

    report = Report()
    if path.lower().rsplit(".", 1)[-1] not in ("step", "stp") \
            or document.shape is None or not in_file(path):
        return report

    def walk(node) -> None:
        for child, _where, _name in node.children:
            walk(child)
        if node.stated:
            annotate(document, document.shape, node.stated, report)
    for root in stepimport.read(path):
        walk(root)
    return report
