"""Who may use the server over the network: a key for each computer.

Each agent on another computer gets a key of its own, with a name, that can
be read only, can run out, and can be taken back without touching the
others.  A key is 256 random bits, shown once when it is made; what is kept
is its hash, in a file only this user can read, so the file gives nobody a
way in.  The server reads the file again when it changes: a key taken back
stops working at once.

Over the network the server speaks HTTPS with a certificate made here.  It
is nobody's but this computer's, so the other one is given a copy to trust.

    python -m inventcraft.mcp access new "Laptop" --days 90
    python -m inventcraft.mcp access new "Reviewer" --read-only
    python -m inventcraft.mcp access list
    python -m inventcraft.mcp access revoke "Laptop"

No Qt and no OpenCASCADE here: the window's dialog and the server share it.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..bridge import pairing

KEYS, USED = "agent-keys.json", "agent-keys-used.json"
CERT, CERT_KEY = "agent-server.pem", "agent-server-key.pem"
FULL, READ = "full", "read"
DAY = 86400.0
# wrong keys from one address before it has to wait, and for how long
TRIES, WAIT = 10, 60.0
# changes nothing of the user's, but a reader needs it to see a file at all
READER_TOOLS = {"open_document"}
MOST_BODY = 32 * 1024 * 1024
CERT_DAYS = 730


def _path(name: str) -> str:
    return os.path.join(pairing.config_dir(), name)


def _write(path: str, data: Any, private: bool = True) -> None:
    """Whole or not at all, and never readable by others on the way."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = "%s.%d.tmp" % (path, os.getpid())
    os.close(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    if private:
        pairing._restrict(temp)
    with open(temp, "wb") as f:
        f.write(data if isinstance(data, bytes)
                else (json.dumps(data, indent=1) + "\n").encode("utf-8"))
    os.replace(temp, path)


def _read(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# -- the keys ----------------------------------------------------------------


def keys() -> List[Dict[str, Any]]:
    """Every key there is: id, name, scope, created, expires (0: never),
    used (0: not yet). Never the key itself; it is not kept."""
    data = _read(_path(KEYS))
    rows = data.get("keys") if isinstance(data, dict) else None
    used = _read(_path(USED))
    used = used if isinstance(used, dict) else {}
    out = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("id") and row.get("hash"):
            out.append(dict(row, used=float(used.get(row["id"], 0) or 0)))
    return out


def _save(rows: List[Dict[str, Any]]) -> None:
    _write(_path(KEYS), {"version": 1, "keys": [
        {k: v for k, v in row.items() if k != "used"} for row in rows]})


def _hash(secret: str) -> str:
    # not a password somebody chose: 256 random bits cannot be guessed from
    # a plain hash, however fast it is
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def new_key(name: str, read_only: bool = False, days: float = 0
            ) -> Tuple[Dict[str, Any], str]:
    """Make a key; its row and the key itself, which is not seen again."""
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise ValueError("give the key a name, the computer it is for")
    rows = keys()
    if any(r["name"].lower() == name.lower() for r in rows):
        raise ValueError("there is a key called %s already" % name)
    if days < 0:
        raise ValueError("days: 0 for a key that does not run out")
    kid = secrets.token_hex(4)
    secret = "ic_%s_%s" % (kid, secrets.token_urlsafe(32))
    now = time.time()
    row = {"id": kid, "name": name, "scope": READ if read_only else FULL,
           "hash": _hash(secret), "created": now,
           "expires": now + days * DAY if days else 0}
    _save(rows + [row])
    return dict(row, used=0.0), secret


def revoke(which: str) -> Dict[str, Any]:
    """Take a key back, by its name or id."""
    rows = keys()
    for row in rows:
        if row["id"] == which or row["name"].lower() == which.lower():
            _save([r for r in rows if r is not row])
            return row
    raise ValueError("there is no key called %s" % which)


# -- the server's door ---------------------------------------------------------


class Login:
    """ASGI middleware: every request must carry a key, or the one token
    the server was started with. A read-only key can only call the tools
    that change nothing, and a session belongs to the key that began it."""

    def __init__(self, app: Any, token: str = "", readers=()) -> None:
        self.app = app
        self.token = _hash(token) if token else ""
        self.readers = set(readers) | READER_TOOLS
        self.rows: List[Dict[str, Any]] = []
        self.stamp: Any = None
        self.wrong: Dict[str, List[float]] = {}
        self.sessions: Dict[str, str] = {}
        self.noted: Dict[str, float] = {}

    def _keys(self) -> List[Dict[str, Any]]:
        try:
            found = os.stat(_path(KEYS))
            stamp = (found.st_mtime_ns, found.st_size)
        except OSError:
            stamp = None
        if stamp != self.stamp:
            self.rows, self.stamp = keys() if stamp else [], stamp
        return self.rows

    def who(self, header: bytes) -> Optional[Dict[str, Any]]:
        """Whose key this is, or None."""
        text = header.decode("latin-1")
        if text[:7].lower() != "bearer ":
            return None
        given = _hash(text[7:].strip())
        # all of them looked at, whichever fits
        found = None
        if self.token and hmac.compare_digest(given, self.token):
            found = {"id": "token", "name": "token", "scope": FULL}
        for row in self._keys():
            if hmac.compare_digest(given, str(row["hash"])) and (
                    not row.get("expires") or row["expires"] > time.time()):
                found = row
        return found

    def _note(self, row: Dict[str, Any]) -> None:
        """When a key was last used, written once a minute at most."""
        now = time.time()
        if row["id"] == "token" or now - self.noted.get(row["id"], 0) < 60:
            return
        self.noted[row["id"]] = now
        try:
            kept = _read(_path(USED))
            _write(_path(USED), dict(kept if isinstance(kept, dict) else {},
                                     **{row["id"]: now}), private=False)
        except OSError:
            pass

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope.get("type") != "http":
            return                      # nothing else is served
        where = str((scope.get("client") or ("?",))[0])
        now = time.time()
        late = [t for t in self.wrong.get(where, ()) if now - t < WAIT]
        if len(late) >= TRIES:
            await _say(send, 429, "too many wrong keys; wait a minute",
                       [(b"retry-after", b"60")])
            return
        headers = dict(scope.get("headers") or ())
        row = self.who(headers.get(b"authorization", b""))
        if row is None:
            if len(self.wrong) > 1000:
                self.wrong.clear()
            self.wrong[where] = late + [now]
            await _say(send, 401, "missing or wrong token",
                       [(b"www-authenticate", b"Bearer")])
            return
        self.wrong.pop(where, None)
        self._note(row)
        session = headers.get(b"mcp-session-id", b"").decode("latin-1")
        if session and self.sessions.get(session, row["id"]) != row["id"]:
            await _say(send, 404, "no such session")
            return
        if row["scope"] != FULL and scope.get("method") == "POST":
            body = await _body(receive)
            if body is None:
                await _say(send, 413, "too large")
                return
            refused = self._refused(body)
            if refused:
                await _say(send, 200, json.dumps(refused),
                           kind=b"application/json")
                return
            receive = _again(body, receive)

        async def seen(message) -> None:
            if message.get("type") == "http.response.start":
                for k, v in message.get("headers") or ():
                    if k.lower() == b"mcp-session-id":
                        if len(self.sessions) > 5000:
                            self.sessions.clear()
                        self.sessions[v.decode("latin-1")] = row["id"]
            await send(message)
        await self.app(scope, receive, seen)

    def _refused(self, body: bytes) -> Any:
        """The answer to a request a read-only key may not make."""
        try:
            data = json.loads(body)
        except ValueError:
            return None                 # the server says what is wrong
        for call in data if isinstance(data, list) else [data]:
            if not isinstance(call, dict) \
                    or call.get("method") != "tools/call":
                continue
            params = call.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            if name not in self.readers:
                return {"jsonrpc": "2.0", "id": call.get("id"), "result": {
                    "isError": True, "content": [{
                        "type": "text", "text": json.dumps({"error": {
                            "kind": "READ_ONLY", "message":
                            "this key may only look: %s changes things"
                            % name, "hints": [
                                "Tools that change nothing work. For more, "
                                "the user makes a key that is not "
                                "read-only."]}})}]}}
        return None


async def _say(send, status: int, text: str, headers=(),
               kind: bytes = b"text/plain") -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", kind), *headers]})
    await send({"type": "http.response.body", "body": text.encode("utf-8")})


async def _body(receive) -> Optional[bytes]:
    parts, size = [], 0
    while True:
        message = await receive()
        if message.get("type") != "http.request":
            return None
        parts.append(message.get("body") or b"")
        size += len(parts[-1])
        if size > MOST_BODY:
            return None
        if not message.get("more_body"):
            return b"".join(parts)


def _again(body: bytes, receive):
    """A request's body handed on after it was read."""
    given = []

    async def once():
        if not given:
            given.append(1)
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()
    return once


# -- the certificate ------------------------------------------------------------


def addresses() -> List[str]:
    """This computer's addresses on its networks, the main one first."""
    found: List[str] = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # nothing is sent: it only asks which way out would be taken
        probe.connect(("192.0.2.1", 9))
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    found += _named()
    return [a for a in dict.fromkeys(found) if not a.startswith("127.")]


LOOKUP = 1.5            # seconds the computer's own name may take
_looked: List[str] = []
_looking: Optional[threading.Thread] = None


def _named() -> List[str]:
    """The addresses this computer's own name gives. A Mac can take half a
    minute to answer that, so it is asked once, on the side, and waited for
    only a moment; an answer that comes later is there the next time."""
    global _looking

    def ask() -> None:
        try:
            _looked.extend(i[4][0] for i in socket.getaddrinfo(
                socket.gethostname(), None, socket.AF_INET))
        except OSError:
            pass
    if _looking is None:
        _looking = threading.Thread(target=ask, daemon=True)
        _looking.start()
        _looking.join(LOOKUP)
    return list(_looked)


def certificate(names: Optional[List[str]] = None) -> Tuple[str, str]:
    """The files of this computer's certificate and its key, made when there
    is none, when it is about to run out, or when an address is new."""
    import datetime
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    host = socket.gethostname()
    wanted = list(dict.fromkeys(["localhost", "127.0.0.1", host]
                                + (names or addresses())))
    cert_path, key_path = _path(CERT), _path(CERT_KEY)
    now = datetime.datetime.now(datetime.timezone.utc)
    old: List[str] = []
    try:
        with open(cert_path, "rb") as f:
            held = x509.load_pem_x509_certificate(f.read())
        alt = held.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value
        old = [str(n.value) for n in alt]
        if os.path.isfile(key_path) and set(wanted) <= set(old) and \
                held.not_valid_after_utc - now > datetime.timedelta(days=30):
            return cert_path, key_path
    except (OSError, ValueError, x509.ExtensionNotFound):
        pass
    alts = []
    for name in dict.fromkeys(wanted + old[:20]):
        try:
            alts.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            alts.append(x509.DNSName(name))
    # the same key while there is one, so only its paper is new
    key = None
    try:
        with open(key_path, "rb") as f:
            key = serialization.load_pem_private_key(f.read(), None)
    except (OSError, ValueError, TypeError):
        key = ec.generate_private_key(ec.SECP256R1())
        _write(key_path, key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,
                                        "InventCraft on %s" % host[:40])])
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=CERT_DAYS))
            .add_extension(x509.SubjectAlternativeName(alts), False)
            # trusted by itself, for these names, and for nothing below it
            .add_extension(x509.BasicConstraints(ca=True, path_length=0),
                           True)
            .add_extension(x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(
                key.public_key()), False)
            .sign(key, hashes.SHA256()))
    _write(cert_path, made.public_bytes(serialization.Encoding.PEM), False)
    return cert_path, key_path


# -- what the other computer is told ---------------------------------------------


def client_setup(address: str, port: int, secret: str) -> Dict[str, str]:
    """How an agent on another computer is connected: a command for Claude
    Code, and the settings other clients take."""
    url = "https://%s:%d/mcp" % (address, port)
    return {
        "url": url,
        "claude": 'claude mcp add --transport http inventcraft %s --header '
                  '"Authorization: Bearer %s"' % (url, secret),
        "json": json.dumps({"mcpServers": {"inventcraft": {
            "type": "http", "url": url,
            "headers": {"Authorization": "Bearer " + secret}}}}, indent=2),
        "trust": "NODE_EXTRA_CA_CERTS=<where you put %s>" % CERT}


def _when(stamp: float, none: str) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp)) \
        if stamp else none


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="inventcraft-mcp access")
    subs = parser.add_subparsers(dest="action", required=True)
    new = subs.add_parser("new", help="make a key for one computer")
    new.add_argument("name")
    new.add_argument("--read-only", action="store_true",
                     help="it can look and change nothing")
    new.add_argument("--days", type=float, default=0,
                     help="how long it works (default: until taken back)")
    new.add_argument("--port", type=int, default=8000)
    subs.add_parser("list", help="the keys there are")
    gone = subs.add_parser("revoke", help="take a key back")
    gone.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            rows = keys()
            for r in rows:
                print("%-24s %-9s made %s  used %s  until %s" % (
                    r["name"], "read-only" if r["scope"] == READ else "full",
                    _when(r["created"], "?"), _when(r["used"], "never"),
                    _when(r["expires"], "taken back")))
            if not rows:
                print("No keys.")
        elif args.action == "revoke":
            print("%s can no longer connect." % revoke(args.name)["name"])
        else:
            _row, secret = new_key(args.name, args.read_only, args.days)
            cert, _key = certificate()
            told = client_setup((addresses() or ["127.0.0.1"])[0], args.port,
                                secret)
            print("The key, shown only now:\n\n  %s\n" % secret)
            print("Copy %s to the other computer. There, with Claude Code:"
                  "\n\n  set %s\n  %s\n" % (cert, told["trust"],
                                            told["claude"]))
            print("Any other client:\n\n%s\n" % told["json"])
            print("Start the server here with:\n\n  --transport "
                  "streamable-http --bind 0.0.0.0 --https --port %d"
                  % args.port)
    except ValueError as exc:
        print(exc)
        return 1
    return 0
