"""OPF's own door for other programs: http://127.0.0.1:7878, with the
token from its settings, the same way its agent tools go in.

OPF slices what it is sent and puts the plate in a queue. It never starts
a print from here: that stays a button in OPF.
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


def make_plate(path: str, copies: int = 1, printer: str = "",
               material: str = "", name: str = "") -> dict:
    """A model file sliced by OPF and queued; what it became."""
    edge = "ic" + uuid.uuid4().hex
    parts = []

    def field(key, value):
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"'
                      '\r\n\r\n%s\r\n' % (edge, key, value)).encode("utf-8"))
    for key, value in (("copies", int(copies)), ("printer", printer),
                       ("material", material), ("name", name)):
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


def time_text(minutes) -> str:
    minutes = int(round(float(minutes or 0)))
    return "%d h %02d min" % divmod(minutes, 60) if minutes >= 60 \
        else "%d min" % minutes


def queue_lines(found: list) -> list:
    out = []
    for p in found:
        now = p.get("current")
        state = "printing %s, %d%%" % (
            now.get("name", ""), round(p.get("progress") or 0)) if now \
            else str(p.get("status") or "")
        out.append("%s (%s): %s" % (p.get("name", ""), p.get("model", ""),
                                    state))
        for n, q in enumerate(p.get("queue") or [], 1):
            out.append("    %d. %s, %s, %g g" % (
                n, q.get("name", ""), time_text(q.get("minutes")),
                q.get("grams") or 0))
        if not p.get("queue"):
            out.append("    nothing queued")
    return out
