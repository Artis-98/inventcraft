"""News from InventCraft: write a notice, look at it, publish it, take it
back, and bring home what people send in.

Every copy of InventCraft from 0.6.0 on reads its notices from
https://api.iiteg.com/inventcraft/news.json, signed with the release key
the update feed uses, and shows one at a start.  Publishing a notice is
uploading that file and its signature; no release needed.

    python tools/news.py new                    a starting news/news.json
    python tools/news.py check   [FILE]         what the app would make of it
    python tools/news.py preview [FILE]         open InventCraft with it, here only
    python tools/news.py publish [FILE]         sign it, upload it, read it back
    python tools/news.py withdraw               no notices at all, published
    python tools/news.py status                 what is live, and the inbox
    python tools/news.py inbox [--keep]         sent-in models, fetched home
    python tools/news.py setup-server           put the receiving page up

FILE defaults to news/news.json, kept in the repository so what was said
and when stays in the history.  A notice is shown from its ``start`` day
to its ``end`` day; each copy shows it once and remembers the answer.

The kinds, as core/news.py reads them:

    info       words, a picture, a link
    stars      one to five stars and a line of text, sent back
    question   a few answers to pick from (choices), sent back
    project    "your model on the loading screen": a part sent in, with a
               credit and a consent tick; picture "app:splash" draws the
               loading screen with where the model would go
    changelog  release notes; the app makes this one itself after updating

Answers to stars and question notices arrive as cards under Reddit
suggestions (#73) through the Suggest page.  Models sent in arrive as
cards under #458, Community models for the loading screen; the files
themselves stay on the server, out of reach of the web, until ``inbox``
fetches them to build/news-inbox/ and deletes them there.

Uploads go over FTPS with the credentials in deploy.json (see deploy.py),
and the signature uses the release key (see release.py); neither is in
this repository.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

DEFAULT = os.path.join(ROOT, "news", "news.json")
STAGE = os.path.join(ROOT, "build", "news-publish")
INBOX = os.path.join(ROOT, "build", "news-inbox")
PAGE = os.path.join(ROOT, "tools", "api", "inventcraft-news.php")
PAGE_LOCK = os.path.join(ROOT, "tools", "api", "uploads-news-projects.htaccess")
PROJECTS = "uploads/news-projects"
LIVE = "https://api.iiteg.com/inventcraft/news.json"


def say(text: str = "") -> None:
    print(text, flush=True)


def fail(text: str) -> "NoReturn":                             # noqa: F821
    say("STOPPED: " + text)
    sys.exit(1)


def ask(question: str) -> bool:
    try:
        return input(question + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# ------------------------------------------------------------------ the file

STARTER = {
    "notices": [
        {
            "id": "2027-01-community-models",
            "kind": "project",
            "title": "Your model on the loading screen",
            "body": ("Made something you are proud of in InventCraft? Send "
                     "it in and it may be the model everyone sees while "
                     "InventCraft starts, with your name beside it."),
            "image": "app:splash",
            "steps": [
                "Save it as one part: File, Save Copy As Part.",
                "Pick that .icpart below and say how to credit you.",
                "Tick the box to say it may be shown, and send."
            ],
            "start": "2027-01-05",
            "end": "2027-02-28",
            "min_version": "0.6.0"
        }
    ]
}


def load(path: str):
    """The notices as the app reads them, and the raw list, or stop."""
    from inventcraft.core import news
    if not os.path.isfile(path):
        fail("no %s.  python tools/news.py new makes one to start from."
             % os.path.relpath(path, ROOT))
    with open(path, "rb") as handle:
        data = handle.read()
    try:
        raw = json.loads(data.decode("utf-8")).get("notices")
    except (ValueError, AttributeError) as exc:
        fail("%s is not JSON the app can read: %s" % (path, exc))
    if not isinstance(raw, list):
        fail('%s needs {"notices": [ ... ]}' % path)
    return data, raw, news.parse(data)


def problems(raw: List[dict], notices) -> List[str]:
    """What would go wrong, said plainly."""
    from inventcraft.core import news
    out = []
    ids = [str(item.get("id", "")) for item in raw]
    for item in raw:
        name = item.get("id") or "(a notice with no id)"
        if not item.get("id"):
            out.append("%s: every notice needs an id; it is how a copy "
                       "remembers it has shown it" % name)
        if ids.count(str(item.get("id", ""))) > 1:
            out.append("%s: the id is used twice" % name)
        kind = item.get("kind", "info")
        if kind not in news.KINDS:
            out.append("%s: kind %r is not one of %s; it would show as info"
                       % (name, kind, ", ".join(news.KINDS)))
        if not item.get("title"):
            out.append("%s: no title" % name)
        for key in ("start", "end"):
            if item.get(key):
                try:
                    time.strptime(item[key], "%Y-%m-%d")
                except ValueError:
                    out.append("%s: %s %r is not YYYY-MM-DD"
                               % (name, key, item[key]))
        if kind == "question" and len(item.get("choices") or []) < 2:
            out.append("%s: a question wants at least two choices" % name)
    for item, notice in zip(raw, notices):
        if item.get("image") and not notice.image:
            out.append("%s: the picture %s is dropped: only https on an "
                       "iiteg.com site, or app:splash" % (notice.id,
                                                          item["image"]))
        link = (item.get("link") or {}).get("url", "")
        if link and not notice.link:
            out.append("%s: the link %s is dropped: only iiteg.com sites and "
                       "github.com/artis-98" % (notice.id, link))
    return out


def describe(notices) -> None:
    if not notices:
        say("  no notices: every copy shows nothing")
    for n in notices:
        when = "%s to %s" % (n.start or "now", n.end or "for good")
        say("  %-28s %-9s %s" % (n.id, n.kind, n.title))
        say("  %-28s %-9s shown %s%s" % ("", "", when,
                                         ", from %s" % n.min_version
                                         if n.min_version else ""))


# ------------------------------------------------------------------ commands

def do_new(path: str) -> int:
    if os.path.exists(path):
        fail("%s is there already; edit it, or move it away first"
             % os.path.relpath(path, ROOT))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(STARTER, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    say("Wrote %s: the loading screen notice, from 5 January to the end "
        "of February." % os.path.relpath(path, ROOT))
    say("Change the words and dates, then: python tools/news.py preview")
    return 0


def do_check(path: str) -> int:
    _data, raw, notices = load(path)
    say("%s, as InventCraft reads it:" % os.path.relpath(path, ROOT))
    describe(notices)
    found = problems(raw, notices)
    for line in found:
        say("  ! " + line)
    say("  fine" if not found else "")
    return 1 if found else 0


def do_preview(path: str) -> int:
    _data, raw, notices = load(path)
    for line in problems(raw, notices):
        say("  ! " + line)
    here = tempfile.mkdtemp(prefix="inventcraft-news-preview-")
    env = dict(os.environ)
    env.update({
        "INVENTCRAFT_NEWS": path,
        "INVENTCRAFT_NEWS_UNSIGNED": "1",
        # answers go to a folder here, nothing is sent; and a fresh record
        # of what was shown, so every notice comes up again
        "INVENTCRAFT_NEWS_OUTBOX": os.path.join(here, "outbox"),
        "INVENTCRAFT_NEWS_STATE": os.path.join(here, "state.json"),
    })
    pyw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    subprocess.Popen([exe, os.path.join(ROOT, "inventcraft.py")], env=env,
                     cwd=ROOT)
    say("InventCraft is starting with %s.  One notice shows per start; "
        "the rest wait under the news button." % os.path.relpath(path, ROOT))
    say("Answers you send are only written to %s" % os.path.join(here, "outbox"))
    return 0


def _sign(data: bytes) -> str:
    import release
    from inventcraft.core import update
    key = release.load_key()
    if key is None:
        fail("the release key is not on this computer (see release.py); "
             "without it no copy would believe the file")
    signature = key.sign(data).hex()
    if not update.verify(data, signature):
        fail("the key here is not the one InventCraft trusts")
    return signature


def _upload(data: bytes, signature: str) -> None:
    import deploy
    os.makedirs(STAGE, exist_ok=True)
    body = os.path.join(STAGE, "news.json")
    with open(body, "wb") as handle:
        handle.write(data)
    with open(body + ".sig", "w", encoding="ascii") as handle:
        handle.write(signature)
    link = deploy.Link(deploy.settings("api"))
    try:
        # the signature last: a copy reading in between sees a file and a
        # signature that do not match, and shows nothing rather than
        # something unsigned
        link.put(body, "news.json")
        link.put(body + ".sig", "news.json.sig")
    finally:
        link.close()


def _live():
    """The notices as a copy out there gets them, signature checked."""
    from inventcraft.core import news, update
    try:
        data = update.fetch_signed(LIVE.rsplit("/", 1)[0] + "/", "news.json",
                                   20)
    except Exception as exc:                            # noqa: BLE001
        return None, str(exc)
    return news.parse(data), ""


def _publish(data: bytes, what: str, yes: bool) -> int:
    if not yes and not ask("Publish %s to every copy of InventCraft?" % what):
        say("Nothing was published.")
        return 1
    _upload(data, _sign(data))
    time.sleep(1)
    live, why = _live()
    if live is None:
        fail("uploaded, but reading it back failed: %s" % why)
    say("Live now at %s, signature checked, as a copy reads it:" % LIVE)
    describe(live)
    return 0


def do_publish(path: str, yes: bool) -> int:
    data, raw, notices = load(path)
    found = problems(raw, notices)
    say("%s:" % os.path.relpath(path, ROOT))
    describe(notices)
    if found:
        for line in found:
            say("  ! " + line)
        fail("fix those first")
    return _publish(data, "these %d notice(s)" % len(notices), yes)


def do_withdraw(yes: bool) -> int:
    data = b'{"notices": []}\n'
    return _publish(data, "no notices at all (every live one taken back)",
                    yes)


def _page_limits():
    try:
        with urllib.request.urlopen(
                "https://api.iiteg.com/inventcraft-news.php", timeout=20) as r:
            return json.loads(r.read().decode("utf-8")), ""
    except Exception as exc:                            # noqa: BLE001
        return None, str(exc)


def do_status() -> int:
    live, why = _live()
    say("Live notices (%s):" % LIVE)
    if live is None:
        say("  none published yet, or not readable: %s" % why)
    else:
        describe(live)
    limits, why = _page_limits()
    say("Receiving page: %s" % ("up, takes parts up to %.0f MB, %d an hour "
                                "from one address"
                                % (limits["max_bytes"] / 1e6,
                                   limits["per_hour"])
                                if limits else "not reachable: " + why))
    import deploy
    link = deploy.Link(deploy.settings("apiroot"))
    try:
        waiting = [n for n, kind in link.listing(PROJECTS)
                   if kind == "file" and n.endswith(".icpart")]
    finally:
        link.close()
    say("Models waiting on the server: %d%s" % (
        len(waiting), "  (python tools/news.py inbox)" if waiting else ""))
    return 0


def do_inbox(keep: bool) -> int:
    import deploy
    link = deploy.Link(deploy.settings("apiroot"))
    got = 0
    try:
        names = [n for n, kind in link.listing(PROJECTS)
                 if kind == "file" and n.endswith(".icpart")]
        if not names:
            say("No models waiting.")
            return 0
        os.makedirs(INBOX, exist_ok=True)
        for name in sorted(names):
            local = os.path.join(INBOX, name)
            with open(local, "wb") as handle:
                link.ftp.retrbinary("RETR " + link.path(PROJECTS + "/" + name),
                                    handle.write)
            if os.path.getsize(local) != link.size(PROJECTS + "/" + name):
                fail("%s came down short; left on the server" % name)
            got += 1
            if not keep:
                link.delete(PROJECTS + "/" + name)
            say("  %s" % name)
    finally:
        link.close()
    say("%d model(s) in %s%s.  Who to credit is on each card under #458."
        % (got, os.path.relpath(INBOX, ROOT),
           "" if keep else ", and gone from the server"))
    return 0


def do_setup_server() -> int:
    import deploy
    link = deploy.Link(deploy.settings("apiroot"))
    try:
        link.put(PAGE_LOCK, PROJECTS + "/.htaccess")
        link.put(PAGE, "inventcraft-news.php")
    finally:
        link.close()
    limits, why = _page_limits()
    if not limits:
        fail("uploaded, but the page does not answer: %s" % why)
    say("The receiving page is up: parts up to %.0f MB, %d an hour from one "
        "address; the models folder is locked to the web."
        % (limits["max_bytes"] / 1e6, limits["per_hour"]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("new", "check", "preview",
                                            "publish", "withdraw", "status",
                                            "inbox", "setup-server"))
    parser.add_argument("file", nargs="?", default=DEFAULT)
    parser.add_argument("--yes", action="store_true",
                        help="publish without asking")
    parser.add_argument("--keep", action="store_true",
                        help="inbox: leave the models on the server too")
    args = parser.parse_args()
    path = os.path.abspath(args.file)
    return {
        "new": lambda: do_new(path),
        "check": lambda: do_check(path),
        "preview": lambda: do_preview(path),
        "publish": lambda: do_publish(path, args.yes),
        "withdraw": lambda: do_withdraw(args.yes),
        "status": do_status,
        "inbox": lambda: do_inbox(args.keep),
        "setup-server": do_setup_server,
    }[args.command]()


if __name__ == "__main__":
    sys.exit(main())
