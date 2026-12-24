"""OPF's own door for other programs: http://127.0.0.1:7878, with the
token from its settings, the same way its agent tools go in.

OPF slices what it is sent and puts the plate in a queue. It never starts
a print from here: that stays a button in OPF.

What a printer can be asked for is only offered when OPF says so itself, in
``GET /api/v1/plates/options``, a list with one of these for each printer
(all but the id may be left out):

    {"id": "a", "bed": {"w": 256, "d": 256, "h": 256},
     "filaments": ["PLA", "Bambu Lab TPU 95A HF"],
     "plates": ["Textured PEI Plate"], "brims": ["auto", "none", "5"],
     "layer_heights": [0.12, 0.2, 0.28]}

``plates/make`` then gets them as the fields material, plate, brim and
layer_height.  An OPF without that address takes a material and no more,
and nothing is offered that it would quietly leave out.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid

HOST = "http://127.0.0.1:7878"


class Refused(ValueError):
    """What OPF answered, in its own words."""


def config_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser(
            "~/.config")
    return os.path.join(base, "OPF", "farm.json")


def address() -> str:
    given = os.environ.get("OPF_URL", "").rstrip("/")
    if given:
        return given
    try:
        with open(config_path(), encoding="utf-8") as f:
            port = int(json.load(f)["settings"]["api"].get("port") or 7878)
        return "http://127.0.0.1:%d" % port
    except (OSError, ValueError, KeyError, TypeError):
        return HOST


def token() -> str:
    if os.environ.get("OPF_TOKEN"):
        return os.environ["OPF_TOKEN"]
    try:
        with open(config_path(), encoding="utf-8") as f:
            return str(json.load(f)["settings"]["api"].get("token") or "")
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def call(method: str, path: str, body: bytes = None, kind: str = "",
         timeout: float = 8.0):
    request = urllib.request.Request(address() + path, body, method=method)
    if kind:
        request.add_header("Content-Type", kind)
    key = token()
    if key:
        request.add_header("Authorization", "Bearer " + key)
    # straight to this computer: a proxy has no business in between
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as answer:
            text = answer.read().decode("utf-8") or "null"
    except urllib.error.HTTPError as exc:
        try:
            said = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            said = {}
        words = said.get("error") or "OPF answered %d" % exc.code
        fits = [p.get("name", "") for p in said.get("fits_on") or []]
        if fits and "would go on" not in words:
            words += " It would go on %s." % ", ".join(fits)
        raise Refused(words) from None
    except (urllib.error.URLError, OSError):
        raise Refused("OPF is not running on this computer. Start OPF "
                      "Slicer and try again.") from None
    try:
        return json.loads(text)
    except ValueError:
        raise Refused("%s answered, but it is not OPF" % address()) from None


def printers() -> list:
    out = call("GET", "/api/v1/printers", timeout=4.0)
    return out if isinstance(out, list) else []


def options() -> dict:
    """What each printer can be asked for, by the printer's id; nothing
    from an OPF that does not say."""
    try:
        out = call("GET", "/api/v1/plates/options", timeout=4.0)
    except Refused:
        return {}
    return {str(p["id"]): p for p in out
            if isinstance(p, dict) and p.get("id")} \
        if isinstance(out, list) else {}


def loaded(printer: dict) -> list:
    """The materials in a printer, each once."""
    out = []
    for slot in printer.get("filament") or []:
        what = str((slot or {}).get("material") or "").strip()
        if what and what not in out:
            out.append(what)
    return out


def remove(job: str) -> None:
    """A plate taken out of the queue again."""
    from urllib.parse import quote
    call("DELETE", "/api/v1/queue/" + quote(str(job), safe=""))


def percent(value) -> int:
    """How far a print is: OPF says it from 0 to 1."""
    value = float(value or 0)
    return int(round(min(1.0, max(0.0, value)) * 100))


def make_plate(path: str, copies: int = 1, printer: str = "",
               material: str = "", name: str = "", **more) -> dict:
    """A model file sliced by OPF and queued; what it became."""
    edge = "ic" + uuid.uuid4().hex
    parts = []

    def field(key, value):
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"'
                      '\r\n\r\n%s\r\n' % (edge, key, value)).encode("utf-8"))
    for key, value in (("copies", int(copies)), ("printer", printer),
                       ("material", material), ("name", name),
                       *more.items()):
        if value:
            field(key, value)
    file_name = os.path.basename(path).replace('"', "'")
    with open(path, "rb") as f:
        data = f.read()
    parts.append(('--%s\r\nContent-Disposition: form-data; name="file"; '
                  'filename="%s"\r\nContent-Type: model/3mf\r\n\r\n' % (
                      edge, file_name)).encode("utf-8") + data + b"\r\n")
    parts.append(("--%s--\r\n" % edge).encode("ascii"))
    # slicing takes as long as it takes: a big plate is minutes
    out = call("POST", "/api/v1/plates/make", b"".join(parts),
               "multipart/form-data; boundary=" + edge, timeout=900.0)
    return (out or {}).get("value") or {}


def size_of(path: str):
    """How big the largest object of a 3MF is, (w, d, h) in mm; None for
    one that cannot be read here."""
    import re
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            text = z.read("3D/3dmodel.model").decode("utf-8")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
    best = None
    for block in re.findall(r"<vertices>(.*?)</vertices>", text, re.S):
        pts = [tuple(map(float, m)) for m in re.findall(
            r'x="([^"]+)" y="([^"]+)" z="([^"]+)"', block)]
        if pts:
            size = tuple(max(p[i] for p in pts) - min(p[i] for p in pts)
                         for i in range(3))
            best = size if best is None else tuple(map(max, best, size))
    return best


def time_text(minutes) -> str:
    minutes = int(round(float(minutes or 0)))
    return "%d h %02d min" % divmod(minutes, 60) if minutes >= 60 \
        else "%d min" % minutes


def queue_lines(found: list) -> list:
    out = []
    for p in found:
        now = p.get("current")
        status = str(p.get("status") or "")
        if now and status == "finished":
            state = "finished %s" % now.get("name", "")
        elif now:
            # what it is doing in OPF's own word: printing, paused, ...
            state = "%s %s, %d%%" % (status or "printing", now.get(
                "name", ""), percent(p.get("progress")))
            if p.get("remaining_sec") and status == "printing":
                state += ", %s left" % time_text(p["remaining_sec"] / 60.0)
        else:
            state = status
        out.append("%s (%s): %s" % (p.get("name", ""), p.get("model", ""),
                                    state))
        for n, q in enumerate(p.get("queue") or [], 1):
            out.append("    %d. %s, %s, %g g" % (
                n, q.get("name", ""), time_text(q.get("minutes")),
                q.get("grams") or 0))
        if not p.get("queue"):
            out.append("    nothing queued")
    return out
