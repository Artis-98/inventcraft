"""A company's border and title block out of a DWG or DXF (issue 196).

The sheet is made up, as AutoCAD writes one: the paper's edge, a frame in
a frame with zones, a title block with attributes in German, a revision
table in the top corner, and a part with a view label drawn over it.
"""
import os
import random
import struct
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
os.environ["INVENTCRAFT_TEMPLATES_DIR"] = tempfile.mkdtemp(prefix="ic_tpl_")

import dwgmake                                                    # noqa: E402
from PySide6 import QtWidgets                                     # noqa: E402

from inventcraft.core import (cadfile, drawing as dwg, dwgread,        # noqa: E402
                         fileformat, templates, titleread)

FAILS = []
here = tempfile.mkdtemp(prefix="titleread_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def put(name, data):
    path = os.path.join(here, name)
    with open(path, "wb") as handle:
        handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def refused(path):
    """What is said of a file that cannot be read, "" if it was read."""
    try:
        titleread.read(path)
    except cadfile.CadError as exc:
        return str(exc)
    return ""


# ------------------------------------------------------------- the sheet

def g(*p):
    return "".join("%3d\n%s\n"%(p[i],p[i+1]) for i in range(0,len(p),2))
def line(x1,y1,x2,y2,layer="0",*more): return g(0,"LINE",8,layer,10,x1,20,y1,11,x2,21,y2,*more)
def text(x,y,h,t,layer="0",*more): return g(0,"TEXT",8,layer,10,x,20,y,40,h,1,t,*more)
def attdef(x,y,h,tag,value,flags=0,*more): return g(0,"ATTDEF",8,"0",10,x,20,y,40,h,1,value,3,"?",2,tag,70,flags,*more)
def rect(x0,y0,x1,y1,layer="0",w=None):
    return g(0,"LWPOLYLINE",8,layer,90,4,70,1,*(() if w is None else (370,w)),10,x0,20,y0,10,x1,20,y0,10,x1,20,y1,10,x0,20,y1)
def company(k=1.0):
    b=g(0,"BLOCK",2,"ACME_TITLE",8,"0",70,2,10,0,20,0)
    b+=rect(0,0,180,40,"0",50)+line(0,10,180,10)+line(0,20,180,20)+line(0,30,120,30)+line(60,0,60,40)+line(120,0,120,40)+line(150,0,150,10)
    for x,y,t in((1,37.5,"Title"),(1,27.5,"Material"),(1,17.5,"Gezeichnet"),(1,7.5,"Ma%%223stab"),(61,37.5,"Zeichnungsnummer"),(61,27.5,"Gewicht"),(61,17.5,"Datum"),(61,7.5,"Projekt"),(121,7.5,"Blatt"),(151,7.5,"Rev.")): b+=text(x,y,1.8,t)
    b+=g(0,"MTEXT",8,"0",10,150,20,35,40,4,41,0,71,5,1,"{\\fArial|b1|i0;ACME}\\PWerkzeugbau")
    b+=g(0,"CIRCLE",8,"0",10,130,20,35,40,3)
    at=[(2,32,3.5,"BENENNUNG",""),(2,22,3,"WERKSTOFF",""),(2,12,3,"GEZ.",""),(2,2,3,"MASSSTAB",""),(62,32,3.5,"ZEICHNUNGS-NR.",""),(62,22,3,"GEWICHT",""),(62,12,3,"DATUM",""),(62,2,3,"PROJEKT-NR",""),(122,2,3,"BLATT",""),(152,2,3,"REV","")]
    for x,y,h,t,v in at: b+=attdef(x,y,h,t,v)
    b+=g(0,"ENDBLK",8,"0")
    e=rect(0,0,420,297,"PAPER")+rect(20,10,410,287,"FRAME",70)+rect(15,5,415,292,"FRAME")
    for i in range(1,8): x=20+390*i/8; e+=line(x,5,x,10)+line(x,287,x,292)
    for i in range(8): x=20+390*(i+.5)/8; e+=text(x,7,2.5,i+1,"FRAME",72,4,11,x,21,7.5)
    for i in range(4): y=10+277*(i+.5)/4; e+=text(17.5,y,2.5,"ABCD"[i],"FRAME",72,4,11,17.5,21,y)
    e+=line(215,0,215,15,"FRAME")+text(13,60,2.5,"ACME form 12 rev 3","FRAME",50,90)
    vals={"BENENNUNG":"Old bracket","WERKSTOFF":"S235","GEZ.":"JD","PROJEKT-NR":"P-100","BLATT":"1 von 2"}
    e+=g(0,"INSERT",8,"0",66,1,2,"ACME_TITLE",10,230,20,10)
    for x,y,h,t,v in at: e+=g(0,"ATTRIB",8,"0",10,230+x,20,10+y,40,h,1,vals.get(t,v),2,t,70,0)
    e+=g(0,"SEQEND",8,"0")
    # a revision table hung on the top right corner, and a part drawn on it
    e+=rect(330,267,410,287)+line(330,277,410,277)+text(331,279,2.5,"Rev  Change  Date")
    e+=rect(100,100,200,200,"PART")+g(0,"CIRCLE",8,"PART",10,150,20,150,40,20)+text(120,90,3,"SECTION A-A","PART")
    e+=line(20,20,400,280,"HIDDEN")
    t=g(0,"TABLE",2,"LAYER",70,5)+"".join(g(0,"LAYER",2,n,70,0,62,c,6,"CONTINUOUS",370,w) for n,c,w in(("0",7,25),("PAPER",7,-3),("FRAME",7,35),("PART",1,50),("HIDDEN",-3,25)))+g(0,"ENDTAB")
    out=g(0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1027",9,"$INSUNITS",70,4,0,"ENDSEC",0,"SECTION",2,"TABLES")+t+g(0,"ENDSEC",0,"SECTION",2,"BLOCKS")+b+g(0,"ENDSEC",0,"SECTION",2,"ENTITIES")+e+g(0,"ENDSEC",0,"EOF")
    return out


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
source = put("ACME A3.dxf", company())
found = titleread.read(source)
doc = found.document
sheet = doc.sheets[0]
block = doc.title_blocks[sheet.title_block]
border = doc.borders[sheet.border]

check("the sheet is A3, landscape", (sheet.size, sheet.orientation)
      == ("A3", dwg.LANDSCAPE), (sheet.size, sheet.orientation))
check("the frame is the inner one, where it was",
      border.frame(420, 297) == (20, 10, 410, 287), border.frame(420, 297))
check("the title block is as big as it was, in its corner",
      (block.width, block.height) == (180, 40), (block.width, block.height))
by = {f.name: f for f in block.fields if f.name != "text"}
check("its attributes are tied to our properties",
      {k: v.text for k, v in by.items()} == {
          "BENENNUNG": "Drawing.Title", "WERKSTOFF": "Model.Material",
          "GEZ.": "Drawing.Author", "MASSSTAB": "Sheet.Scale",
          "ZEICHNUNGS-NR.": "Model.PartNumber", "GEWICHT": "Model.Mass",
          "DATUM": "Drawing.Date", "REV": "Drawing.Revision",
          "BLATT": "<Sheet.Number> von <Sheet.Count>",
          "PROJEKT-NR": "Drawing.PROJEKT-NR"},
      {k: v.text for k, v in by.items()})
check("one drawing's own values stay behind",
      not any("bracket" in (f.text + f.value) or "S235" in f.value
              for f in block.fields))
check("one InventCraft has no name for is asked for by its own",
      found.asked == ["PROJEKT-NR"] and "PROJEKT-NR" in doc.properties)
words = [f.text for f in block.fields if f.kind == dwg.STATIC]
check("labels come over, %% codes and all",
      "Ma\u00dfstab" in words and "ACME" in words and "Werkzeugbau" in words,
      words)
check("a thick line stays thick", [0, 0, 180, 0, 0.5] in block.lines)
check("zones, filing note and revision table belong to the border",
      {"1", "8", "A", "D", "ACME form 12 rev 3", "Rev  Change  Date"}
      <= {t.text for t in border.texts},
      [t.text for t in border.texts])
check("the note runs up the page",
      [t.turn for t in border.texts if t.text.startswith("ACME")] == [90.0])
check("the part drawn on the sheet stays out, and that is said",
      found.left_out == 41 and "41" in found.summary()
      and not any("SECTION" in t.text for t in border.texts + block.fields),
      found.left_out)
check("what its layer hides stays out",
      not any(abs(s[0] - s[2]) > 300 and abs(s[1] - s[3]) > 200
              for s in border.lines))

again = dwg.DrawingDocument()
again.load_dict(doc.to_dict())
check("saved and opened it is the same", again.to_dict() == doc.to_dict())
plain = dwg.Border()
check("an ordinary border is written as before",
      set(plain.to_dict()) == {"name", "margin", "left_margin", "zones",
                               "zone_size"}
      and "turn" not in dwg.TextField().to_dict())
check("on another sheet size it is a plain frame with its margins",
      border.own(420, 297) and not border.own(594, 420)
      and border.frame(594, 420) == (20, 10, 584, 410))


# ------------------------------------------------------- every DWG version

file = cadfile.read(source)


def flat(held):
    space = held.blocks["*MODEL_SPACE"].entities
    return cadfile.flatten(held, space)


def lines(held, wide=True):
    return sorted(tuple(round(v, 5) + 0.0 for v in s[:5 if wide else 4])
                  for s in flat(held).lines)


def texts(held):
    return sorted((round(t.x, 5), round(t.y, 5), t.text, t.tag, t.align,
                   round(t.turn, 4), t.height) for t in flat(held).texts)


# the logo as one text of two lines, which is how AutoCAD has it
logo = next(e for e in file.blocks["ACME_TITLE"].entities
            if e.kind == "text" and len(e.data["texts"]) == 2)
written = cadfile.read(source)
written.blocks["ACME_TITLE"].entities[
    file.blocks["ACME_TITLE"].entities.index(logo)] = cadfile.Entity(
        "mtext", "0", 0.0, {"at": (150.0, 35.0), "height": 4.0, "wide": 0.0,
                            "attach": 5,
                            "raw": "{\\fArial|b1|i0;ACME}\\PWerkzeugbau"})
made = {}
for version, year in sorted(dwgread.NAMES.items()):
    if version == dwgread.R13:
        continue
    data = made[version] = dwgmake.make(written, version)
    held = cadfile.read(put("ACME %s.dwg" % year, data))
    check("a DWG of %s holds the same" % year,
          lines(held, version >= 1015) == lines(file, version >= 1015)
          and texts(held) == texts(file) and not held.skipped,
          held.skipped)
    out = titleread.read(os.path.join(here, "ACME %s.dwg" % year))
    got = next(iter(out.document.title_blocks.values()))
    check("and gives the same title block",
          [f.to_dict() for f in got.fields]
          == [f.to_dict() for f in block.fields]
          and len(got.lines) == len(block.lines))

rng = random.Random(196)
good = True
for trial in range(120):
    size = rng.choice((1, 3, 7, 30, 200, 5000, 29696))
    data = bytes(rng.choice(b"\0\0\0\1ABC") if rng.random() < 0.8
                 else rng.randrange(256) for _ in range(size))
    if trial % 3 == 0:
        data = (data[:max(1, size // 7)] * 9)[:size]
    if trial % 7 == 0 and size > 20000:
        noise = bytes(rng.randrange(256) for _ in range(20000))
        data = data[:400] + noise + data[:400] + data[:900]
    good = good and dwgread.unpack_2004(
        dwgmake.pack_2004(data), len(data)) == data \
        and dwgread.unpack_2007(
            dwgmake.pack_2007(data), len(data)) == data
check("both compressions give back what went in", good)

# nothing but lines and words: an A1 frame far from the origin with no
# paper edge, in metres, its texts in angle brackets, and a view drawn on it
loose = [(0, 0, 811, 0), (811, 0, 811, 574), (811, 574, 0, 574),
         (0, 574, 0, 0), (631, 0, 631, 55), (631, 55, 811, 55),
         (631, 20, 811, 20), (700, 0, 700, 20), (200, 200, 400, 200),
         (400, 200, 400, 330), (400, 330, 200, 330), (200, 330, 200, 200)]
rows = "".join(line(3 + a / 1e3, 2 + b / 1e3, 3 + c / 1e3, 2 + d / 1e3)
               for a, b, c, d in loose)
rows += text(3.633, 2.04, 0.005, "<\u041d\u0430\u0438\u043c\u0435\u043d\u043e"
             "\u0432\u0430\u043d\u0438\u0435>")
rows += text(3.633, 2.05, 0.002, "ACME Ltd") + text(3.29, 2.18, 0.005, "VIEW")
out = titleread.read(put("loose.dxf", g(0, "SECTION", 2, "ENTITIES") + rows
                         + g(0, "ENDSEC", 0, "EOF")))
got = out.document.title_blocks["loose"]
check("loose lines: the sheet, the frame and the block are found",
      out.document.sheets[0].size == "A1" and out.left_out == 5
      and [round(v, 3) for v in out.document.borders["loose"].margins]
      == [20, 10, 10, 10]
      and (round(got.width, 3), round(got.height, 3)) == (180, 55)
      and [f.text for f in got.fields] == ["Drawing.Title", "ACME Ltd"],
      (out.summary(), [f.text for f in got.fields]))

# seen in real drawings: an A2 with nothing but its edge and marks for its
# middle, and a title block whose rules meet neither each other nor that
rows = rect(0, 0, 594, 420)
for a, b, c, d in ((297, 0, 297, 10), (297, 410, 297, 420),
                   (0, 210, 10, 210), (574, 210, 594, 210)):
    rows += line(a, b, c, d)
for x, y, wide in ((396, 5.4, 183), (396, 30.2, 183), (460, 42.6, 119),
                   (460, 55, 119)):
    rows += line(x, y, x + wide, y)
rows += line(520, 8, 520, 25.5)
spots = ((398, 20), (398, 10), (462, 33), (462, 45), (523, 20), (523, 10),
         (540, 33))
for i, (x, y) in enumerate(spots):
    rows += text(x, y, 3, "Word %d" % i)
rows += rect(100, 150, 300, 300) + text(150, 140, 5, "VIEW A")
plan = g(0, "SECTION", 2, "HEADER", 9, "$INSUNITS", 70, 4, 0, "ENDSEC",
         0, "SECTION", 2, "ENTITIES") + rows + g(0, "ENDSEC", 0, "EOF")
for path in (put("rules.dxf", plan), put("rules.dwg", dwgmake.make(
        cadfile.read(put("rules.dxf", plan)), 1032))):
    out = titleread.read(path)
    got = out.document.title_blocks["rules"]
    edge = out.document.borders["rules"]
    check("a title block that touches nothing is found, %s" % path[-3:],
          out.document.sheets[0].size == "A2" and len(got.lines) == 5
          and len(got.fields) == 7
          and (round(got.width, 1), round(got.height, 1)) == (198, 55),
          (out.summary(), got.width, got.height))
    check("the marks for the middle are the border's",
          len(edge.lines) == 8 and not edge.texts and out.left_out == 5,
          (len(edge.lines), out.left_out))

# and two sheets of 594 x 297 on one layout, each with a title block made
# of two blocks side by side
rows = ""
for low, name in ((0, "LOWER"), (397, "UPPER")):
    rows += rect(0, low, 594, low + 297) + rect(50, low + 90, 250, low + 200)
    rows += g(0, "INSERT", 8, "0", 66, 1, 2, "TITLE", 10, 484, 20, low + 5)
    rows += g(0, "ATTRIB", 8, "0", 10, 486, 20, low + 9, 40, 4, 1, name,
              2, "ZONE", 70, 0) + g(0, "SEQEND", 8, "0")
    rows += g(0, "INSERT", 8, "0", 2, "SIGNED", 10, 420, 20, low + 5)
    rows += text(60, low + 80, 5, "VIEW " + name)
both = g(0, "SECTION", 2, "BLOCKS")
both += g(0, "BLOCK", 2, "TITLE", 8, "0", 70, 2, 10, 0, 20, 0)
both += rect(0, 0, 100, 40) + line(0, 20, 100, 20)
both += attdef(2, 4, 4, "ZONE", "") + g(0, "ENDBLK", 8, "0")
both += g(0, "BLOCK", 2, "SIGNED", 8, "0", 70, 0, 10, 0, 20, 0)
both += rect(0, 0, 60, 40) + text(2, 30, 3, "Signed") + g(0, "ENDBLK", 8, "0")
both += g(0, "ENDSEC", 0, "SECTION", 2, "ENTITIES") + rows
out = titleread.read(put("two.dxf", both + g(0, "ENDSEC", 0, "EOF")))
got = out.document.title_blocks["two"]
check("of two sheets on one layout one is taken, at its own size",
      out.document.sheets[0].size == "Custom"
      and out.document.sheets[0].extent() == (594, 297), out.summary())
check("with its own title block and nothing of the other",
      (got.width, got.height) == (174, 45) and len(got.lines) == 9
      and [f.value or f.text for f in got.fields] in (
          ["UPPER", "Signed"], ["Signed", "UPPER"])
      and len(out.document.borders["two"].lines) == 4,
      (got.width, got.height, len(got.lines),
       [f.to_dict() for f in got.fields],
       len(out.document.borders["two"].lines)))

# a sheet in paper space, its frame alone: the paper is what it says
paper = cadfile.CadFile(layers={"0": cadfile.Layer()})
paper.blocks["*MODEL_SPACE"] = cadfile.Block("*Model_Space")
inch = cadfile.Block("*Paper_Space")
paper.blocks["*PAPER_SPACE"] = inch
for kind in (((0.25, 0.25), (16.25, 0.25), (16.25, 10.25), (0.25, 10.25)),
             ((10.25, 0.25), (16.25, 0.25), (16.25, 2.25), (10.25, 2.25))):
    inch.entities.append(cadfile.Entity("poly", "0", 0.0, {
        "points": [(p, 0.0) for p in kind], "closed": True}))
inch.entities.append(cadfile.text_entity("0", (10.5, 1.0), (0, 0), 0.125,
                                         "<TITLE>"))
for version in (1015, 1018, 1021, 1032):
    path = put("B %d.dwg" % version, dwgmake.make(
        paper, version, ("Sheet B", 431.8, 279.4, 0)))
    out = titleread.read(path).document
    frame = out.borders[out.sheets[0].border].frame(431.8, 279.4)
    fields = next(iter(out.title_blocks.values())).fields
    check("an inch sheet in paper space, %d" % version,
          out.sheets[0].size == "Tabloid" and out.standard == "ANSI"
          and [round(v, 2) for v in frame] == [11.35, 12.35, 417.75, 266.35]
          and [(f.kind, f.text) for f in fields]
          == [(dwg.PROPERTY, "Drawing.Title")],
          (out.sheets[0].size, frame))


# ------------------------------------------------- what cannot be read

said = refused(put("old.idw", b"\xd0\xcf\x11\xe0 whatever"))
check("an .idw is told to be saved as a DWG in Inventor",
      "Inventor" in said and ".dwg" in said, said)
check("also one called something else",
      refused(put("renamed.dwg", b"\xd0\xcf\x11\xe0 whatever")) == said)
check("a version from before R13 is named",
      "AC1009" in refused(put("r12.dwg", b"AC1009" + bytes(200))))
check("a binary DXF is told to be saved as text",
      "text" in refused(put("b.dxf", b"AutoCAD Binary DXF\r\n\x1a\0")))
for name, data in (("empty.dxf", b""), ("note.dxf", b"hello\nthere\n"),
                   ("picture.dwg", b"\x89PNG\r\n" + bytes(90)),
                   ("cut.dwg", b"AC1032"), ("zeros.dwg", b"AC1018"
                                            + bytes(4000))):
    check("%s is refused with a sentence" % name,
          len(refused(put(name, data))) > 20, refused(put(name, data)))

# sizes that are lies: none may take the memory it asks for
lie = bytearray(made[1018])
head = bytearray(a ^ b for a, b in zip(lie[0x80:0xEC], dwgread._mask(0x6C)))
at = struct.unpack_from("<Q", head, 0x54)[0] + 0x100
struct.pack_into("<I", lie, at + 4, 0xFFFFFFF0)
check("a page that says it unpacks to 4 GB is not believed",
      "broken" in refused(put("lie.dwg", bytes(lie))))

slow, other = 0.0, []
count = {"read": 0, "refused": 0}
for version, data in made.items():
    for trial in range(24):
        broken = bytearray(data)
        if trial % 4 == 0:
            broken = broken[:rng.randrange(6, len(broken))]
        else:
            for _ in range(rng.choice((1, 3, 20, 200))):
                broken[rng.randrange(6, len(broken))] = rng.randrange(256)
        path = put("broken.dwg", bytes(broken))
        start = time.time()
        try:
            count["refused" if refused(path) else "read"] += 1
        except Exception as exc:                          # noqa: BLE001
            other.append((version, trial, repr(exc)))
        slow = max(slow, time.time() - start)
text = company()
for trial in range(72):
    rows = text.split("\n")
    if trial % 4 == 0:
        rows = rows[:rng.randrange(len(rows))]
    else:
        for _ in range(rng.choice((1, 5, 60))):
            rows[rng.randrange(len(rows))] = rng.choice(
                ("-1", "1e308", "nan", "", "0", "99999999999", "{\\", "INSERT"))
    path = put("broken.dxf", "\n".join(rows))
    start = time.time()
    try:
        count["refused" if refused(path) else "read"] += 1
    except Exception as exc:                              # noqa: BLE001
        other.append(("dxf", trial, repr(exc)))
    slow = max(slow, time.time() - start)
check("240 damaged files are read or refused, and nothing else happens",
      not other and count["refused"] > 20, (count, other[:3]))
check("none of them for long", slow < 10.0, slow)

loop = cadfile.read(source)
loop.blocks["ACME_TITLE"].entities += [cadfile.Entity("insert", "0", 0.0, {
    "block": "ACME_TITLE", "at": (1.0, 1.0), "scale": (1.0, 1.0),
    "turn": 0.0, "attribs": []}) for _ in range(9)]
start = time.time()
try:
    flat(loop)
    ended = ""
except cadfile.CadError as exc:
    ended = str(exc)
check("a block that holds itself does not go on for ever",
      "too much" in ended and time.time() - start < 20.0, ended)


# ------------------------------------------------------ in the program

template = templates.bring_in(source, fileformat.DRAWING)
check("loaded it is a template in the Templates folder",
      template.name == "ACME A3" and template.path.endswith(".icdraw")
      and os.path.isfile(template.path) and "A3" in template.said)
check("a second one of its name goes beside it",
      templates.bring_in(source, fileformat.DRAWING).name == "ACME A3 (2)")
new = templates.new_from(template)
check("a drawing started from it has the border and the title block",
      new.sheets[0].border == new.sheets[0].title_block == "ACME A3"
      and new.borders["ACME A3"].lines)

from inventcraft.ui import dialogs, drawing_forms, drawingexport, i18n  # noqa: E402
from inventcraft.ui.titleblock_ui import BorderDialog               # noqa: E402

shown = []
box = QtWidgets.QMessageBox
held = (QtWidgets.QFileDialog.getOpenFileName, box.warning, box.information)
box.warning = staticmethod(lambda *a, **k: shown.append(("warning", a[2])))
box.information = staticmethod(lambda *a, **k: shown.append(("said", a[2])))
try:
    i18n.install(app, "de")
    window = dialogs.NewDocumentDialog(None)
    for name in ("ACME 2018.dwg", "old.idw"):
        QtWidgets.QFileDialog.getOpenFileName = staticmethod(
            lambda *a, **k: (shown.append(("filter", a[3])),
                             (os.path.join(here, name), ""))[1])
        window._load_template(fileformat.DRAWING)
    check("Load Template offers DWG and DXF", "*.dwg *.dxf" in shown[0][1],
          shown[0])
    check("a DWG becomes the template New Drawing starts from",
          templates.default_for(fileformat.DRAWING).name == "ACME 2018")
    check("what came of it is said, in the language in use",
          shown[1][0] == "said" and "Blatt: A3" in shown[1][1]
          and "PROJEKT-NR" in shown[1][1], shown[1])
    check("an .idw gets its advice there too",
          shown[3][0] == "warning" and ".dwg" in shown[3][1], shown[3])
    check("and the waiting pointer is gone", app.overrideCursor() is None)
finally:
    (QtWidgets.QFileDialog.getOpenFileName, box.warning,
     box.information) = held
    i18n.load("en")

form = drawing_forms.SheetDialog(None, new, new.sheets[0])
check("Edit Sheet asks for the project number",
      list(form.asked) == ["PROJEKT-NR"])
form.asked["PROJEKT-NR"].setText("P-2027")
form.apply()
values = dwg.properties_for(new, new.sheets[0])
check("and the title block shows it", dwg.resolve_field(
    next(f for f in new.title_blocks["ACME A3"].fields
         if f.name == "PROJEKT-NR"), values) == "P-2027")
ordinary = dwg.DrawingDocument()
check("our own title block asks for nothing new", not drawing_forms.SheetDialog(
    None, ordinary, ordinary.add_sheet("A3")).asked)
odd = new.sheets[0]
odd.size, odd.custom = "Custom", [500.0, 300.0]
form = drawing_forms.SheetDialog(None, new, odd)
form.apply()
check("Edit Sheet keeps a sheet of its own size", odd.size == "Custom"
      and odd.extent() == (500.0, 300.0), (odd.size, odd.extent()))
odd.size = "A3"

out = drawingexport.to_dxf(new, odd, os.path.join(here, "out.dxf"))
back = titleread.read(out).document
check("exported as DXF and loaded again, the frame and the note are there",
      back.borders["out"].frame(420, 297) == (20, 10, 410, 287)
      and [t.turn for t in back.borders["out"].texts
           if t.text == "ACME form 12 rev 3"] == [90.0])

turned = new.title_blocks["ACME A3"]
turned.fields.append(dwg.TextField("side", text="SIDE", x=5, y=5, turn=90.0))
turned.take_sketch(turned.as_sketch())
check("a text that runs up the page does so after the sketcher",
      90.0 in turned.drawn_turns())

form = BorderDialog(None, new, "ACME A3")
check("a border from a file is kept as it is", form.own.isChecked()
      and not form.margin.isEnabled())
form.apply()
check("until told otherwise", bool(new.borders["ACME A3"].lines))
form.own.setChecked(False)
form.apply()
check("then it is a plain one", not new.borders["ACME A3"].lines
      and new.borders["ACME A3"].frame(420, 297) == (20, 10, 410, 287))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
