"""The Send to Slicer plugin (idea 272): the 3MF it writes, the slicer it
starts, and OPF's queue, against a stand-in for OPF: no slicer is opened
and no real farm is touched."""
import http.server
import json
import os
import re
import sys
import tempfile
import threading
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_slicer_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError                  # noqa: E402
from inventcraft.bridge.host import InProcessHost                  # noqa: E402
from inventcraft.core import plugins                               # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


GOT = {}
OFFERS = []
REMOVED = []


class Opf(http.server.BaseHTTPRequestHandler):
    def _answer(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer test-token":
            return self._answer(401, {"error": "Send the token."})
        if self.path.endswith("/plates/options"):
            return self._answer(200, OFFERS) if OFFERS else self._answer(
                404, {"error": "Not found"})
        self._answer(200, [
            {"id": "a", "name": "Ada", "model": "Bambu Lab A1", "status":
             "printing", "progress": 0.416, "current": {"name": "Clip"},
             "remaining_sec": 5400, "filament": [
                 {"unit": 0, "slot": 0, "material": "PETG"},
                 {"unit": 0, "slot": 1, "material": "PETG"},
                 {"unit": 0, "slot": 2, "material": None}],
             "queue": [{"id": "q1", "name": "Hook", "minutes": 95,
                        "grams": 21}]},
            {"id": "b", "name": "Bo", "model": "Bambu Lab A1 mini",
             "status": "idle", "progress": 0, "current": None,
             "queue": []},
            {"id": "c", "name": "Cy", "model": "Bambu Lab A1",
             "status": "finished", "progress": 1,
             "current": {"name": "Cap"}, "queue": []}])

    def do_DELETE(self):
        REMOVED.append(self.path)
        self._answer(200, {"ok": True})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        edge = self.headers["Content-Type"].split("boundary=")[1].encode()
        GOT.clear()
        for piece in body.split(b"--" + edge)[1:-1]:
            head, data = piece.strip(b"\r\n").split(b"\r\n\r\n", 1)
            name = re.search(rb'name="([^"]*)"', head).group(1).decode()
            GOT[name] = data
        if GOT.get("printer") == b"Bo":
            return self._answer(400, {"error": "Too big for Bo.",
                                      "fits_on": [{"name": "Ada"}]})
        self._answer(200, {"ok": True, "value": {
            "job": {"id": "n1", "name": GOT["name"].decode()},
            "printer": {"name": "Ada"}, "minutes": 61, "grams": 14.5,
            "material": GOT.get("material", b"PLA").decode()}})

    def log_message(self, *_args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Opf)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ["OPF_URL"] = "http://127.0.0.1:%d" % server.server_port
os.environ["OPF_TOKEN"] = "test-token"

plugins.switch("send_to_slicer", True)
h = InProcessHost()


def run(command, doc="", **values):
    try:
        return h.call("plugins", {"action": "command", "command": command,
                                  "doc": doc, "values": values})
    except BridgeError as exc:
        return {"error": str(exc)}


ids = [c["id"] for c in h.call("plugins", {"action": "list"})["commands"]]
check("its three commands", {"send_to_slicer.send", "send_to_slicer.queue",
                             "send_to_slicer.show"} <= set(ids), ids)
sender = plugins.registry().command("send_to_slicer.send").run.__self__
STARTED = []
type(sender).start = staticmethod(STARTED.append)
glob = type(sender).send.__globals__
slicers, opf = glob["slicers"], glob["opf"]
fake = os.path.join(WORK, "orca-slicer.exe")
open(fake, "w").close()
slicers.installed = lambda: {"OrcaSlicer": [fake]}

got = run("send_to_slicer.send")
check("nothing open is said", "Open a part" in got.get("error", ""), got)
doc = h.call("new_document", {})["doc"]
h.call("build", {"doc": doc, "ops": [
    {"op": "sketch", "id": "s", "entities": [
        {"rect": {"size": [40, 5], "corner": [0, 0]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 30}]})
saved = os.path.join(WORK, "Side plate.icpart")
h.call("save_document", {"doc": doc, "path": saved})
got = run("send_to_slicer.send", doc)
check("the slicer is started with the file", len(STARTED) == 1
      and STARTED[0][0] == fake and STARTED[0][1].endswith(
          "Side plate.3mf"), (got, STARTED))


def model(path):
    with zipfile.ZipFile(path) as z:
        text = z.read("3D/3dmodel.model").decode()
    pts = [tuple(float(v) for v in m) for m in re.findall(
        r'x="([^"]+)" y="([^"]+)" z="([^"]+)"', text)]
    return text, [max(p[i] for p in pts) - min(p[i] for p in pts)
                  for i in range(3)], [min(p[i] for p in pts)
                                       for i in range(3)]


text, size, low = model(STARTED[0][1])
check("laid flat, the best way up", abs(size[2] - 5) < 1e-6, size)
check("set down on the bed", max(abs(v) for v in low) < 1e-6, low)
check("named after its file, no folder given away",
      '<metadata name="Title">Side plate</metadata>' in text
      and WORK not in text, text[:400])
got = run("send_to_slicer.send", doc, up="")
check("or as it stands", abs(model(STARTED[1][1])[1][2] - 30) < 1e-6)
check("to the same file, for Reload from disk",
      STARTED[0][1] == STARTED[1][1])
got = run("send_to_slicer.send", doc, open=False)
check("or written without opening anything", len(STARTED) == 2
      and "Reload from disk" in got["said"][0], got)
got = run("send_to_slicer.send", doc, slicer="Another program",
          program=os.path.join(WORK, "none.exe"))
check("a program that is not there is said", "no program" in got.get(
    "error", ""), got)

print("an assembly")
asm = h.call("new_document", {"type": "assembly"})["doc"]
for n in range(2):
    h.call("place_component", {"doc": asm, "file": saved,
                               "transform": {"position": [0, 0, 40 * n]}})
got = run("send_to_slicer.send", asm)
text = model(STARTED[-1][1])[0]
check("each component an object of its own", text.count("<item ") == 2,
      (got, text.count("<item ")))
check("by its name", 'name="Side plate:1"' in text
      and 'name="Side plate:2"' in text,
      re.findall(r'<object [^>]*>', text))
check("and the part they share is there once", text.count("<mesh>") == 1,
      text.count("<mesh>"))

from inventcraft.core import meshimport                            # noqa: E402
from inventcraft.core.assembly import AssemblyDocument             # noqa: E402
from inventcraft.core.document import Document                     # noqa: E402
red = Document.load(saved)
red.appearance = "Rubber, Black"
red.save(os.path.join(WORK, "Black plate.icpart"))
two = AssemblyDocument()
for n, name in enumerate(("Side plate", "Black plate")):
    o = two.place(os.path.join(WORK, name + ".icpart"))
    o.grounded = True
    o.placement.position = [60.0 * n, 7.0 * n, 3.0]
two.rebuild()
for up, high in (("", 30), ("+Y", 12), ("best", 30), ("-X", 100)):
    out = plugins.export_document(two, os.path.join(WORK, "two.3mf"), up)
    mesh = meshimport.read(out)
    check("up %r: turned together, on the bed's corner" % up,
          abs(mesh.size()[2] - high) < 1e-3
          and abs(mesh.vertices[mesh.faces].min(axis=(0, 1))).max() < 1e-3,
          (mesh.size(), mesh.vertices.min(axis=0)))
    text = zipfile.ZipFile(out).read("3D/3dmodel.model").decode()
    check("up %r: each in its colour" % up, len(set(re.findall(
        r'displaycolor="([^"]+)"', text))) == 2)
kept = meshimport.read(plugins.export_document(
    two, os.path.join(WORK, "kept.3mf"), "", True))
check("kept where it is modelled", abs(
    kept.vertices.min(axis=0) - (0, 0, 3)).max() < 1e-3,
    str(kept.vertices.min(axis=0)))

print("OPF")
got = run("send_to_slicer.queue", doc, copies=3, material="PETG")
check("sliced and queued, never started", got.get("said", [""])[-1] ==
      "Queued on Ada: Side plate, PETG, 1 h 01 min, 14.5 g. Start it in "
      "OPF." and not REMOVED, got)
check("what OPF was sent", GOT.get("copies") == b"3"
      and GOT.get("material") == b"PETG" and "printer" not in GOT
      and GOT["file"][:2] == b"PK", list(GOT))
got = run("send_to_slicer.queue", doc, material="")
check("a material nobody named is said", any(
    "sliced it as PLA" in s for s in got.get("said", [])), got)
got = run("send_to_slicer.queue", doc, printer="Ada")
check("what is loaded in it is what is used", GOT.get("material") == b"PETG"
      and GOT.get("printer") == b"Ada", list(GOT.items())[:3])
got = run("send_to_slicer.queue", doc, printer="Ada", queue=False)
check("time and grams first, and taken out again",
      REMOVED == ["/api/v1/queue/n1"] and got["said"][-1] ==
      "Not queued. On Ada it would be PETG, 1 h 01 min, 14.5 g.", got)
got = run("send_to_slicer.queue", doc, printer="Ada", brim="5")
check("what OPF does not take is never sent", "brim" not in GOT, list(GOT))
OFFERS.append({"id": "a", "bed": {"w": 256, "d": 256, "h": 256},
               "filaments": ["PLA", "Bambu Lab TPU 95A HF"],
               "plates": ["Textured PEI Plate"], "brims": ["none", "5"],
               "layer_heights": [0.12, 0.2]})
got = run("send_to_slicer.queue", doc, printer="Ada", brim="5",
          plate="Textured PEI Plate", layer_height="0.12",
          material="Bambu Lab TPU 95A HF")
check("and what it says it takes is", (
    GOT.get("brim"), GOT.get("plate"), GOT.get("layer_height"),
    GOT.get("material")) == (b"5", b"Textured PEI Plate", b"0.12",
                             b"Bambu Lab TPU 95A HF"), got)
OFFERS[0]["bed"] = {"w": 30, "d": 30, "h": 30}
GOT.clear()
got = run("send_to_slicer.queue", doc, printer="Ada")
check("too big is said before slicing", "30 x 30 x 30 mm" in got.get(
    "error", "") and not GOT, got)
del OFFERS[:]
got = run("send_to_slicer.queue", doc, printer="Bo")
check("a refusal in OPF's words, with what would fit",
      "Too big for Bo. It would go on Ada." in got.get("error", ""), got)
got = run("send_to_slicer.show")
check("the queue is read back", got["said"] == [
    "Ada (Bambu Lab A1): printing Clip, 42%, 1 h 30 min left",
    "    1. Hook, 1 h 35 min, 21 g", "Bo (Bambu Lab A1 mini): idle",
    "    nothing queued", "Cy (Bambu Lab A1): finished Cap",
    "    nothing queued"], got)
os.environ["OPF_URL"] = "http://127.0.0.1:9"
got = run("send_to_slicer.show")
check("OPF not running is said plainly", "not running" in got.get(
    "error", ""), got)
server.shutdown()

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
