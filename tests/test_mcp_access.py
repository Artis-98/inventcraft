"""Agents on other computers: keys that can look only, run out and be taken
back, over HTTPS, with a real client and a real server."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WORK = tempfile.mkdtemp(prefix="ic_access_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")
os.environ.pop("INVENTCRAFT_MCP_TOKEN", None)

from inventcraft.mcp import access  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the keys")
laptop, full = access.new_key("  Laptop ")
review, look = access.new_key("Reviewer", read_only=True, days=30)
held = open(access._path(access.KEYS), encoding="utf-8").read()
check("the file has no key in it", full not in held and look not in held
      and full.split("_", 2)[2] not in held)
check("names are tidied and told apart", laptop["name"] == "Laptop")
try:
    access.new_key("laptop")
    check("a name is used once", False)
except ValueError:
    check("a name is used once", True)
check("one runs out, one does not", laptop["expires"] == 0
      and 29 < (review["expires"] - time.time()) / 86400 <= 30)

print("the door")


async def knock(login, header=None, method="POST", body=b"{}", ip="1.2.3.4",
                more=()):
    sent, headers = [], list(more)
    if header:
        headers.append((b"authorization", header.encode()))
    parts = [body[:5], body[5:]]

    async def receive():
        if not parts:
            return {"type": "http.disconnect"}
        part = parts.pop(0)
        return {"type": "http.request", "body": part,
                "more_body": bool(parts)}

    async def send(m):
        sent.append(m)
    await login({"type": "http", "method": method, "headers": headers,
                 "client": (ip, 5)}, receive, send)
    return sent[0]["status"], sent[-1].get("body", b"")


reached = []


async def inner(scope, receive, send):
    body = b""
    while True:
        m = await receive()
        body += m.get("body", b"")
        if not m.get("more_body"):
            break
    reached.append(body)
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"mcp-session-id", b"S1")]})
    await send({"type": "http.response.body", "body": b"in"})


def call(tool):
    return json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                       "params": {"name": tool}}).encode()


async def door():
    login = access.Login(inner, "tok", {"inspect"})
    for what, header, want in (
            ("no key", None, 401), ("a wrong key", "Bearer ic_x_y", 401),
            ("a key's name", "Bearer Laptop", 401),
            ("its hash", "Bearer " + laptop["hash"], 401),
            ("the key", "Bearer " + full, 200),
            ("the server's own token", "Bearer tok", 200)):
        got, _ = await knock(login, header)
        check("%s: %d" % (what, want), got == want, got)
    reached.clear()
    got, said = await knock(login, "Bearer " + look, body=call("build"),
                            ip="5.5.5.5")
    check("a read-only key cannot build, and is told", b"READ_ONLY" in said
          and json.loads(said)["id"] == 7 and not reached, said)
    got, said = await knock(login, "Bearer " + look, ip="5.5.5.5",
                            body=b"[" + call("inspect") + b","
                            + call("run_script") + b"]")
    check("nor hide it among others", b"READ_ONLY" in said and not reached)
    await knock(login, "Bearer " + look, body=call("inspect"), ip="5.5.5.5")
    check("it can look, its request whole", reached == [call("inspect")])
    session = [(b"mcp-session-id", b"S1")]
    await knock(login, "Bearer " + full)
    login.sessions["S1"] = laptop["id"]
    got, _ = await knock(login, "Bearer " + look, more=session,
                         ip="5.5.5.5")
    check("nor carry on another key's session", got == 404, got)
    got, _ = await knock(login, "Bearer " + full, more=session)
    check("whose session it is can", got == 200)
    for _i in range(access.TRIES):
        await knock(login, "Bearer guess", ip="9.9.9.9")
    got, _ = await knock(login, "Bearer " + full, ip="9.9.9.9")
    other, _ = await knock(login, "Bearer " + full, ip="8.8.8.8")
    check("guessing is stopped, for that address only",
          got == 429 and other == 200, (got, other))
    access.revoke("Reviewer")
    got, _ = await knock(login, "Bearer " + look, ip="5.5.5.5")
    check("taken back: out at once, the server still running", got == 401)
    rows = access.keys()
    rows[0]["expires"] = time.time() - 1
    access._save(rows)
    got, _ = await knock(login, "Bearer " + full, ip="6.6.6.6")
    check("run out: out", got == 401)
    rows[0]["expires"] = 0
    access._save(rows)
    check("when it was used is kept", access.keys()[0]["used"] > 0)


asyncio.run(door())

print("the addresses")
real, access._looking = socket.getaddrinfo, None
socket.getaddrinfo = lambda *a, **k: time.sleep(20) or []
began = time.time()
access.addresses()
access.addresses()
check("a computer slow to know its own name holds nothing up",
      time.time() - began < 5, time.time() - began)
socket.getaddrinfo, access._looking = real, None

print("the certificate")
cert, key = access.certificate()
first = open(cert).read()
check("made once", access.certificate() == (cert, key)
      and open(cert).read() == first)
paper = open(key).read()
access.certificate(["10.9.8.7"])
check("a new address, a new paper, the same key",
      open(cert).read() != first and open(key).read() == paper)

print("a server and a client")
env = dict(os.environ, PYTHONPATH=ROOT)


def run(*args):
    return subprocess.run([sys.executable, "-m", "inventcraft.mcp", *args],
                          cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=100, stdin=subprocess.DEVNULL)


sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
sock.close()
said = run("access", "new", "Desk", "--read-only", "--port", str(port))
desk = [w for w in said.stdout.split() if w.startswith("ic_")][0]
check("the command makes a key and says how to connect",
      "claude mcp add" in said.stdout and access.CERT in said.stdout,
      said.stdout + said.stderr)
listed = run("access", "list").stdout
check("and lists them without the keys", "Desk" in listed
      and "read-only" in listed and desk not in listed, listed)
proc = subprocess.Popen(
    [sys.executable, "-m", "inventcraft.mcp", "--transport",
     "streamable-http", "--port", str(port), "--https", "--until-closed"],
    cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL)


async def talk():
    import httpx2 as httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    url = "https://127.0.0.1:%d/mcp" % port
    for _ in range(150):
        try:
            socket.create_connection(("127.0.0.1", port), 0.3).close()
            break
        except OSError:
            await asyncio.sleep(0.2)
    import ssl
    ctx = ssl.create_default_context(cafile=cert)
    async with httpx.AsyncClient(verify=ctx) as plain:
        r = await plain.post(url, json={})
        check("nobody gets in without a key", r.status_code == 401, r)
    try:
        async with httpx.AsyncClient() as stranger:
            await stranger.post(url, json={})
        check("a client that was not given the certificate turns away",
              False)
    except httpx.ConnectError:
        check("a client that was not given the certificate turns away", True)

    async def tries(secret):
        async with httpx.AsyncClient(verify=ctx, headers={
                "Authorization": "Bearer " + secret}, timeout=60) as web:
            async with streamable_http_client(url, http_client=web) as st:
                async with ClientSession(st[0], st[1]) as s:
                    await s.initialize()
                    a = await s.call_tool("status", {})
                    b = await s.call_tool("new_document", {"type": "part"})
                    return a, b
    a, b = await tries(desk)
    check("the read-only one looks", not a.is_error, a)
    check("and cannot make a document", b.is_error
          and "READ_ONLY" in b.content[0].text, b)
    a, b = await tries(full)
    check("the full one can", not a.is_error and not b.is_error, b)


try:
    asyncio.run(talk())
    proc.stdin.close()
    try:
        proc.wait(20)
        ended = True
    except subprocess.TimeoutExpired:
        ended = False
    check("the server ends with whoever started it", ended)
finally:
    if proc.poll() is None:
        proc.kill()

for row in access.keys():
    access.revoke(row["id"])
r = run("--transport", "streamable-http", "--bind", "0.0.0.0")
check("open to the network with no key at all: refused",
      r.returncode == 2 and "access new" in r.stderr, r.stderr[-300:])

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
