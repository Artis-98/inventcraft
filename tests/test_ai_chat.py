"""The AI Chat: a conversation in the real window with the real MCP server,
against a stand-in for Anthropic's service that speaks its protocol."""
import http.server
import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets as _qt  # noqa: E402

REAL_EXEC = _qt.QDialog.exec            # harness puts its own there

import harness  # noqa: E402,F401

try:
    import anthropic
    import mcp  # noqa: F401
except ImportError as exc:
    print("  SKIP  the chat's libraries are not installed (%s)" % exc)
    sys.exit(0)

WORK = tempfile.mkdtemp(prefix="ic_chat_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")
for name in [n for n in os.environ if n.startswith("ANTHROPIC_")]:
    del os.environ[name]
os.environ["ANTHROPIC_CONFIG_DIR"] = os.path.join(WORK, "none")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.chat import keys, session  # noqa: E402
from inventcraft.core import prefs  # noqa: E402
from inventcraft.ui import chat_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


# -- a password store of the test's own ---------------------------------------


class Store:
    held = {}

    def get_password(self, s, u):
        return self.held.get((s, u))

    def set_password(self, s, u, p):
        self.held[(s, u)] = p

    def delete_password(self, s, u):
        del self.held[(s, u)]


keys._store = Store


# -- Anthropic's side ----------------------------------------------------------


REQUESTS, SCRIPT = [], []
HOLD = threading.Event()


class Service(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):                                      # noqa: N802
        try:
            self.answer()
        except (OSError, ValueError):
            pass                              # the client hung up: Stop

    def answer(self):
        body = json.loads(self.rfile.read(
            int(self.headers["content-length"])))
        REQUESTS.append(({k.lower(): v for k, v in self.headers.items()},
                         body))
        step = SCRIPT.pop(0) if SCRIPT else [("text", "Nothing more.")]
        if callable(step):
            step = step(body)
        if isinstance(step, tuple):
            status, error = step
            data = json.dumps({"type": "error", "error": error}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def out(event):
            self.wfile.write(("event: %s\ndata: %s\n\n" % (
                event["type"], json.dumps(event))).encode())
            self.wfile.flush()
        why, details = "end_turn", None
        out({"type": "message_start", "message": {
            "id": "msg_%d" % len(REQUESTS), "type": "message",
            "role": "assistant", "model": body["model"], "content": [],
            "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 1,
                      "cache_read_input_tokens": 20000}}})
        for i, (kind, *data) in enumerate(step):
            if kind == "hold":
                HOLD.wait(30)
                continue
            if kind == "refuse":
                why = "refusal"
                details = {"type": "refusal", "category": None,
                           "explanation": data[0]}
                continue
            if kind == "text":
                block = {"type": "text", "text": ""}
                parts = [{"type": "text_delta", "text": data[0][n:n + 9]}
                         for n in range(0, len(data[0]), 9)]
            elif kind == "note":
                block = {"type": "thinking", "thinking": "", "signature": ""}
                parts = [{"type": "thinking_delta", "thinking": data[0]},
                         {"type": "signature_delta", "signature": "c2ln"}]
            else:
                why = "tool_use"
                block = {"type": "tool_use", "name": data[0], "input": {},
                         "id": "toolu_%d_%d" % (len(REQUESTS), i)}
                parts = [{"type": "input_json_delta",
                          "partial_json": json.dumps(data[1])}]
            out({"type": "content_block_start", "index": i,
                 "content_block": block})
            for part in parts:
                out({"type": "content_block_delta", "index": i,
                     "delta": part})
            out({"type": "content_block_stop", "index": i})
        out({"type": "message_delta",
             "delta": {"stop_reason": why, "stop_sequence": None,
                       "stop_details": details},
             "usage": {"output_tokens": 300}})
        out({"type": "message_stop"})


service = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service)
service.daemon_threads = True
threading.Thread(target=service.serve_forever, daemon=True).start()
session.client_for = lambda key: anthropic.AsyncAnthropic(
    api_key=key or "none", max_retries=0,
    base_url="http://127.0.0.1:%d" % service.server_port)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def until(test, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
        if test():
            return True
        time.sleep(0.005)
    return False


win = MainWindow()
win.resize(1400, 860)
win.show()
app.processEvents()

# -- the key

check("no key at first", not keys.ready())
dialog = chat_ui.KeyDialog(win, check=lambda k: "" if k.endswith("good")
                           else "Anthropic did not accept the key.")
dialog.show()
dialog.field.setText("hello")
check("something that is no key cannot be saved",
      not dialog.ok_button.isEnabled() and "sk-ant-" in dialog.state.text())
dialog.field.setText("sk-ant-api03-0123456789-bad")
dialog.ok_button.click()
check("a key Anthropic refuses is not kept", until(
    lambda: "not accept" in dialog.state.text(), 5) and not keys.saved())
dialog.field.setText("sk-ant-api03-0123456789-good")
dialog.ok_button.click()
check("a good one is", until(lambda: not dialog.isVisible(), 5)
      and keys.saved().endswith("good"))
check("and it is not in the preferences",
      "sk-ant" not in json.dumps(prefs.prefs().to_dict()))

# -- from the start page

if os.environ.get("IC_SHOT"):
    win.show_chat()
    win.start_page.describe.setText("a wall bracket for a 40 mm pipe")
    until(lambda: False, 0.5)
    win.grab().save(os.path.join(os.environ["IC_SHOT"], "chat_home.png"))

PLATE = {"ops": [
    {"op": "parameter", "name": "w", "value": 40},
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": ["w", 30]}, "id": "r"},
        {"circle": {"center": [0, 0], "d": 8}, "id": "c"}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 5}]}
SCRIPT[:] = [
    [("note", "Starting with a new part."), ("tool", "new_document", {})],
    [("tool", "build", PLATE), ("tool", "render_view", {})],
    [("tool", "read_guide", {"topic": "sketches"}),
     ("tool", "find_geometry", {"what": "no such thing"})],
    [("text", "A **plate** of 40 x 30 x 5 mm, with <b>one</b> hole.")]]
check("agents are off", not win.agent_bridge.listening
      and not prefs.prefs().allow_agents)
win.start_page.describe.setText("a plate with a hole")
win.start_page.build_button.click()
panel = win.chat_panel
check("the panel opens and is busy", win.chat_dock.isVisible()
      and panel.busy and panel.stop_button.isVisible())
check("the answer comes", until(lambda: not panel.busy), panel.lines_text())
app.processEvents()
shown = panel.lines_text()
check("it was built in this window",
      win.session.active is not None and not win.on_start_page
      and abs(win.document.body_properties()["volume"]
              - (40 * 30 - 3.14159265 * 16) * 5) < 1
      if hasattr(win.document, "body_properties") else
      len(win.document.features) >= 2, shown)
check("what it did is shown in words", "Building" in shown
      and "Starting with a new part." in shown
      and any("did not work" in s for s in shown), shown)
check("its text is markdown, and never HTML",
      any("&lt;b&gt;" in s for s in shown), shown)
check("and its picture", any(
    not w.pixmap().isNull()
    for w in panel.scroll.widget().findChildren(QtWidgets.QLabel)))
check("the cost is shown", "$" in panel.cost.text(), panel.cost.text())

headers, first = REQUESTS[0]
check("the request: key, model, tools",
      (headers.get("x-api-key") or headers.get("authorization", ""))
      .endswith("good") and first["model"] == "claude-opus-5-6"
      and first["fallbacks"] == "default"
      and first["thinking"] == {"type": "adaptive", "display": "updates"},
      {k: v for k, v in first.items() if k not in ("tools", "system")})
listed = {t["name"]: t for t in first["tools"]}
check("the everyday tools are listed, the rest are searched for",
      session.ALWAYS <= set(listed)
      and not any(listed[n].get("defer_loading") for n in session.ALWAYS)
      and listed["drawing_create"].get("defer_loading") is True,
      session.ALWAYS - set(listed))
check("the start of every request is the same", all(
    b["tools"] == first["tools"] and b["system"] == first["system"]
    for _, b in REQUESTS))
check("the history only grows", all(
    json.dumps(b["messages"][:len(a["messages"]) - 1])
    == json.dumps(a["messages"][:-1])
    for (_, a), (_, b) in zip(REQUESTS, REQUESTS[1:])))
last = REQUESTS[3][1]["messages"][-1]["content"]
check("a guide is read, a failed call says so",
      len(last) == 2 and "ketch" in json.dumps(last[0]["content"])
      and not last[0]["is_error"] and last[1]["is_error"], last)
check("the person's words came with what is in front",
      "start page" in json.dumps(first["messages"][0])
      and "a plate with a hole" in json.dumps(first["messages"][0]))

shots = os.environ.get("IC_SHOT")
if shots:
    until(lambda: False, 0.5)
    win.grab().save(os.path.join(shots, "chat.png"))

# -- stopped between two calls, and going on after it

before = len(win.document.features)
SCRIPT[:] = [
    [("text", "Let me see"), ("hold",), ("tool", "model_tree", {})],
    [("text", "Fine.")]]
panel.fill("make it bigger")
panel.send_button.click()
until(lambda: any("Let me see" in s for s in panel.lines_text()), 30)
panel.stop_button.click()
check("Stop ends the turn", until(lambda: not panel.busy, 10)
      and any(s.startswith("Stopped") for s in panel.lines_text()))
HOLD.set()
check("nothing changed", len(win.document.features) == before)
panel.fill("go on")
panel.send_button.click()
check("and the chat goes on", until(lambda: not panel.busy, 30)
      and any("Fine." in s for s in panel.lines_text()), panel.lines_text())

# -- stopped inside a call: every call in the history has its answer

talk = panel.talk
real = talk._call


async def slow(sess, call):
    import asyncio
    await asyncio.sleep(30)
    return await real(sess, call)
talk._call = slow
SCRIPT[:] = [[("tool", "model_tree", {}), ("tool", "status", {})]]
panel.fill("look")
panel.send_button.click()
until(lambda: any(getattr(b, "type", "") == "tool_use"
                  for b in talk.messages[-2]["content"]), 20)
panel.stop_button.click()
until(lambda: not panel.busy, 10)
talk._call = real
answers = talk.messages[-1]["content"]
check("calls that were stopped are answered for", len(answers) == 2
      and all(a["is_error"] for a in answers), answers)

# -- a problem gives the words back

SCRIPT[:] = [(401, {"type": "authentication_error", "message": "bad key"})]
panel.fill("round the corners")
panel.send_button.click()
until(lambda: not panel.busy, 30)
size = len(talk.messages)
check("a refused key is said in words", any(
    "did not accept" in s for s in panel.lines_text()), panel.lines_text())
check("and what was written is back in the box",
      panel.input.toPlainText() == "round the corners"
      and "round the corners" not in json.dumps(
          talk.messages, default=str))
SCRIPT[:] = [[("text", "Half an"), ("refuse", "Declined for a test.")]]
panel.send_button.click()
until(lambda: not panel.busy, 30)
check("a declined answer is not kept", any(
    "Declined for a test." in s for s in panel.lines_text())
    and len(talk.messages) == size, len(talk.messages))

# -- the assistant's code is asked about

asked = []


def no(_parent, message, schema):
    asked.append((message, schema))
    return None


panel.ask = no
SCRIPT[:] = [[("tool", "run_script", {"code": "print(1 + 1)"})],
             [("text", "You said no.")]]
panel.fill("run something")
panel.send_button.click()
check("a script is asked about first", until(lambda: not panel.busy, 60)
      and len(asked) == 1 and "print(1 + 1)" in asked[0][0], asked)
told = json.dumps(REQUESTS[-1][1]["messages"][-1])
check("No is no", "USER_DECLINED" in told, told)


def answer(yes):
    def press():
        box = QtWidgets.QApplication.activeModalWidget()
        if box is None:
            QtCore.QTimer.singleShot(50, press)
            return
        for b in box.findChildren(QtWidgets.QPushButton):
            if b.text() == ("Allow" if yes else "Don't allow"):
                b.click()
    QtCore.QTimer.singleShot(50, press)
    ours, QtWidgets.QDialog.exec = QtWidgets.QDialog.exec, REAL_EXEC
    try:
        return chat_ui.ask_person(win, asked[0][0], asked[0][1])
    finally:
        QtWidgets.QDialog.exec = ours


check("the question's window: no", answer(False) is None)
got = answer(True)
check("and yes, for this code only", got["allow"] is True
      and got["for_session"] is False, got)

# -- the end

check("the way in is open while there is a chat", win.agent_bridge.listening)
panel.new_chat()
check("a new chat is empty, and the way in is shut",
      not panel.lines_text() and not win.agent_bridge.listening
      and panel.talk is None, panel.lines_text())
talk._thread.join(20)
check("its server is gone with it", not talk._thread.is_alive())
panel.model.setCurrentIndex(1)
panel.model.activated.emit(1)
check("the model is remembered",
      prefs.load().chat_model == "claude-sonnet-5-6")
win.ribbon.chat_button.click()
check("the button puts the panel away", not win.chat_dock.isVisible())

for entry in list(win.session):
    entry.document.dirty = False
print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
