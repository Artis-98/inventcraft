"""News from IITEG inside InventCraft: notices pushed without a release.

One file, ``news.json``, sits beside the update feed and is signed with
the same key, so nothing but IITEG can put a notice in front of anybody.
Each notice says when it starts and ends.  Only a notice live today is
shown, so somebody back after a hundred days sees what is live now and
not everything they missed, and at most one comes up by itself each
time InventCraft starts.

A notice is answered, put off or turned down:

* answered (OK, stars sent, a question or a project sent): never again;
* "Don't show again": never again;
* "Later": it comes back at the next start, and until it is answered it
  waits behind the news badge beside Suggest or report.

Kinds: ``info`` (text, a picture, a link), ``stars`` (one to five, a
comment), ``question`` (a text box, or choices) and ``project`` (a part
file sent in for the loading screen, with the name to credit and the
sender's agreement).  Answers go where Suggest or report sends, a project
to its own address; nothing is sent but what is typed or picked.

For trying a notice out before it is published, ``INVENTCRAFT_NEWS``
names a local news file, ``INVENTCRAFT_NEWS_OUTBOX`` a folder the
answers are written to instead of being sent, and
``INVENTCRAFT_NEWS_STATE`` a record of answered notices of its own.  A
local file is read unsigned only when ``INVENTCRAFT_NEWS_UNSIGNED`` is
set as well.
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import shutil
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .. import __version__

FEED_NAME = "news.json"
UPLOAD_ENDPOINT = "https://api.iiteg.com/inventcraft-news.php"
STATE_FILE = "news-state.json"
KINDS = ("info", "stars", "question", "project", "changelog")
# pictures a notice can show without downloading anything: drawn by the
# program itself ("app:splash" is the loading screen as it is now, with
# where a community model and its credit would go marked on it)
BUILT_IN_PICTURES = ("app:splash",)
# a part sent in for the loading screen may be this big at most
PROJECT_BYTES = 40 * 1024 * 1024
PROJECT_TYPES = (".icpart",)


@dataclass
class Notice:
    id: str
    kind: str = "info"
    title: str = ""
    body: str = ""
    start: str = ""                 # YYYY-MM-DD, inclusive
    end: str = ""                   # YYYY-MM-DD, inclusive
    image: str = ""                 # https URL of a picture, optional
    link: Dict[str, str] = field(default_factory=dict)  # label, url
    choices: List[str] = field(default_factory=list)    # a question's
    min_version: str = ""
    max_version: str = ""
    # a project notice's how-to, shown under the body
    steps: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Notice":
        kind = str(data.get("kind", "info"))
        link = data.get("link") or {}
        return cls(id=str(data.get("id", "")),
                   kind=kind if kind in KINDS else "info",
                   title=str(data.get("title", "")),
                   body=str(data.get("body", "")),
                   start=str(data.get("start", "")),
                   end=str(data.get("end", "")),
                   image=str(data.get("image", "") or ""),
                   link={"label": str(link.get("label", "")),
                         "url": str(link.get("url", ""))}
                   if isinstance(link, dict) and link.get("url") else {},
                   choices=[str(c) for c in data.get("choices") or []],
                   min_version=str(data.get("min_version", "") or ""),
                   max_version=str(data.get("max_version", "") or ""),
                   steps=[str(s) for s in data.get("steps") or []])

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "kind": self.kind,
                               "title": self.title, "body": self.body,
                               "start": self.start, "end": self.end}
        for key in ("image", "min_version", "max_version"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        if self.link:
            out["link"] = dict(self.link)
        if self.choices:
            out["choices"] = list(self.choices)
        if self.steps:
            out["steps"] = list(self.steps)
        return out

    def live(self, today: Optional[datetime.date] = None,
             version: str = __version__) -> bool:
        """Whether it is to be seen today, by this version."""
        today = today or datetime.date.today()
        try:
            if self.start and today < datetime.date.fromisoformat(self.start):
                return False
            if self.end and today > datetime.date.fromisoformat(self.end):
                return False
        except ValueError:
            return False
        from .update import parse_version
        here = parse_version(version)
        if self.min_version and here < parse_version(self.min_version):
            return False
        if self.max_version and here > parse_version(self.max_version):
            return False
        return bool(self.id and (self.title or self.body))


# ------------------------------------------------------------------ reading

def _safe_link(url: str) -> bool:
    """Links only to IITEG's own sites and the project on GitHub: a notice
    can never send anybody anywhere else."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host == "iiteg.com" or host.endswith(".iiteg.com")
        or (host == "github.com"
            and parsed.path.lower().startswith("/artis-98/")))


def parse(data: bytes) -> List[Notice]:
    """The notices in a news file, those with a link anywhere unsafe
    dropped of their link."""
    try:
        raw = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return []
    items = raw.get("notices", []) if isinstance(raw, dict) else raw
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        notice = Notice.from_dict(item)
        if notice.link and not _safe_link(notice.link.get("url", "")):
            notice.link = {}
        if notice.image and notice.image not in BUILT_IN_PICTURES \
                and not _safe_link(notice.image):
            notice.image = ""
        out.append(notice)
    return out


def source() -> str:
    """Where the news is read from: a test file, or the published feed."""
    return os.environ.get("INVENTCRAFT_NEWS", "").strip()


def fetch(timeout: float = 8.0) -> List[Notice]:
    """The notices, signature checked; [] when there are none or the
    network is not there."""
    from . import update
    local = source()
    try:
        if local and not local.lower().startswith("https://"):
            with open(local, "rb") as handle:
                data = handle.read()
            if not os.environ.get("INVENTCRAFT_NEWS_UNSIGNED"):
                with open(local + ".sig", "r", encoding="ascii") as sig:
                    if not update.verify(data, sig.read().strip()):
                        return []
            return parse(data)
        if local:
            base, name = local.rsplit("/", 1)
            return parse(update.fetch_signed(base + "/", name, timeout))
        return parse(update.fetch_signed(update.DEFAULT_FEED, FEED_NAME,
                                         timeout))
    except Exception:                                   # noqa: BLE001
        return []


def whats_new(version: str = __version__,
              timeout: float = 8.0) -> Optional[Notice]:
    """This version's release notes as a notice, from the signed update
    feed, once the version running is the one the feed is about; None
    when the feed says something else or cannot be reached.  Read once
    after an update, it is answered like any other notice."""
    from . import update
    try:
        data = json.loads(update.fetch_signed(update.DEFAULT_FEED,
                                              "latest.json", timeout))
    except Exception:                                   # noqa: BLE001
        return None
    if str(data.get("version", "")) != version or not data.get("notes"):
        return None
    return whats_new_notice(version, str(data["notes"]))


def whats_new_notice(version: str, notes: str) -> Notice:
    return Notice(id="whats-new-%s" % version, kind="changelog",
                  title="What's new in InventCraft %s" % version,
                  body=notes, link={"label": "Every release",
                                    "url": "https://ic.iiteg.com/"
                                           "changelog.html"})


# -------------------------------------------------------------------- state

class State:
    """What this computer has done with which notice."""

    def __init__(self, path: str = "") -> None:
        if not path:
            # a test run keeps its own, so trying a notice out leaves the
            # real record alone
            path = os.environ.get("INVENTCRAFT_NEWS_STATE", "").strip()
        if not path:
            from . import prefs
            path = prefs.config_path(STATE_FILE)
        self.path = path
        self.answered: List[str] = []
        self.dismissed: List[str] = []
        self.later: List[str] = []
        # News from InventCraft can be turned off altogether
        self.enabled = True
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            self.answered = list(data.get("answered", []))
            self.dismissed = list(data.get("dismissed", []))
            self.later = list(data.get("later", []))
            self.enabled = bool(data.get("enabled", True))
        except (OSError, ValueError, AttributeError):
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump({"answered": self.answered,
                           "dismissed": self.dismissed,
                           "later": self.later,
                           "enabled": self.enabled}, handle, indent=1)
        except OSError:
            pass

    def done(self, notice_id: str) -> bool:
        return notice_id in self.answered or notice_id in self.dismissed

    def answer(self, notice_id: str) -> None:
        self._move(notice_id, self.answered)

    def dismiss(self, notice_id: str) -> None:
        self._move(notice_id, self.dismissed)

    def put_off(self, notice_id: str) -> None:
        if notice_id not in self.later and not self.done(notice_id):
            self.later.append(notice_id)
            self.save()

    def _move(self, notice_id: str, into: List[str]) -> None:
        for bucket in (self.later, self.answered, self.dismissed):
            if notice_id in bucket:
                bucket.remove(notice_id)
        into.append(notice_id)
        self.save()


def waiting(notices: List[Notice], state: State,
            today: Optional[datetime.date] = None) -> List[Notice]:
    """Notices live today and not answered or turned down: what the news
    badge holds."""
    return [n for n in notices if n.live(today) and not state.done(n.id)]


def to_show(notices: List[Notice], state: State,
            today: Optional[datetime.date] = None) -> Optional[Notice]:
    """The one notice to bring up by itself at this start, or None."""
    pending = waiting(notices, state, today)
    return pending[0] if pending else None


# ------------------------------------------------------------------ answers

def _outbox() -> str:
    return os.environ.get("INVENTCRAFT_NEWS_OUTBOX", "").strip()


def answer_message(notice: Notice, answer: Dict[str, Any]) -> Dict[str, Any]:
    """What goes back for an answer to a notice (a project's file apart)."""
    import platform
    lines = ["News: %s (%s)" % (notice.title, notice.id)]
    if "stars" in answer:
        lines.append("Stars: %d of 5" % int(answer["stars"]))
    if answer.get("choice"):
        lines.append("Answer: %s" % answer["choice"])
    if answer.get("text"):
        lines.append(str(answer["text"]))
    if answer.get("tag"):
        lines.append("Credit as: %s" % answer["tag"])
    return {"kind": "news", "notice": notice.id, "text": "\n".join(lines),
            "answer": {k: v for k, v in answer.items() if k != "file"},
            "version": __version__,
            "os": "%s %s" % (platform.system(), platform.release())}


def send_answer(notice: Notice, answer: Dict[str, Any],
                timeout: float = 60.0) -> bool:
    """An answer on its way; True when it went (or, testing, was written
    to the outbox).  A project's file goes with it, as the answer's
    ``file`` path."""
    message = answer_message(notice, answer)
    path = answer.get("file", "")
    outbox = _outbox()
    if outbox:
        os.makedirs(outbox, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = os.path.join(outbox, "%s-%s" % (stamp, notice.id))
        if path:
            shutil.copyfile(path, base + "-" + os.path.basename(path))
            message["file"] = os.path.basename(path)
        with open(base + ".json", "w", encoding="utf-8") as handle:
            json.dump(message, handle, indent=1)
        return True
    if path:
        return _upload(message, path, timeout)
    from ..ui import feedback
    return feedback.send(message, timeout)


def _upload(message: Dict[str, Any], path: str, timeout: float) -> bool:
    """A project sent in: the message and the file, to its own address."""
    import urllib.error
    import urllib.request
    with open(path, "rb") as handle:
        data = handle.read()
    body = dict(message)
    body["file"] = {"name": os.path.basename(path),
                    "data": base64.b64encode(data).decode("ascii")}
    request = urllib.request.Request(
        UPLOAD_ENDPOINT, data=json.dumps(body).encode("utf-8"),
        method="POST", headers={"Content-Type": "application/json",
                                "User-Agent": "InventCraft/%s" % __version__})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return 200 <= int(reply.status) < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def check_project(path: str) -> str:
    """Why a file cannot be sent as a project, or "" when it can."""
    if not path:
        return "Pick the file to send."
    if os.path.splitext(path)[1].lower() not in PROJECT_TYPES:
        return ("Send a part (.icpart). For an assembly, use File, Save "
                "Copy As Part first and send that one file.")
    if not os.path.isfile(path):
        return "That file is not there."
    if os.path.getsize(path) > PROJECT_BYTES:
        return "That file is over %d MB." % (PROJECT_BYTES // (1024 * 1024))
    return ""
