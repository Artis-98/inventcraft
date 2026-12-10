"""News from IITEG: notices live only between their dates, one brought up
at a start, answered or turned down never again, put off for later kept
behind the badge; links only to IITEG's own sites; answers written to the
test outbox; and the window's bar, notice window and badge."""
import datetime
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_news_")
os.environ["INVENTCRAFT_NEWS_STATE"] = os.path.join(WORK, "state.json")
os.environ["INVENTCRAFT_NEWS_OUTBOX"] = os.path.join(WORK, "outbox")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import news                                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


today = datetime.date(2027, 5, 20)
feed = {"notices": [
    {"id": "old", "kind": "info", "title": "Gone", "body": "x",
     "start": "2027-01-01", "end": "2027-01-10"},
    {"id": "spool", "kind": "project", "title": "Send your project",
     "body": "Shown on the loading screen.", "start": "2027-05-16",
     "end": "2027-05-26", "steps": ["Save it", "Send it"]},
    {"id": "rate", "kind": "stars", "title": "How is it going?",
     "start": "2027-05-16", "end": "2027-05-26"},
    {"id": "evil", "kind": "info", "title": "Click",
     "start": "2027-05-16", "end": "2027-05-26",
     "link": {"label": "Go", "url": "https://example.com/phish"}},
    {"id": "good", "kind": "info", "title": "Changelog",
     "start": "2027-05-16", "end": "2027-05-26",
     "link": {"label": "Read", "url": "https://ic.iiteg.com/changelog.html"}},
    {"id": "future", "kind": "info", "title": "Not yet",
     "start": "2027-06-01", "end": "2027-06-10"},
]}
notices = news.parse(json.dumps(feed).encode("utf-8"))
by_id = {n.id: n for n in notices}

print("which are live")
check("a notice past its end is not", not by_id["old"].live(today))
check("one before its start is not", not by_id["future"].live(today))
check("one between its dates is", by_id["spool"].live(today))
check("first day and last day count",
      by_id["spool"].live(datetime.date(2027, 5, 16))
      and by_id["spool"].live(datetime.date(2027, 5, 26)))
check("a version range keeps it from others",
      not news.Notice(id="v", title="t", min_version="9.0.0").live(today))

print("links")
check("a link anywhere but IITEG's own sites is dropped",
      not by_id["evil"].link)
check("one to ic.iiteg.com kept", by_id["good"].link.get("url", "")
      .startswith("https://ic.iiteg.com"))

print("one at a start, and what happens to it")
state = news.State()
check("the first live one comes up", news.to_show(notices, state, today)
      .id == "spool")
check("the badge holds every live one", [n.id for n in news.waiting(
    notices, state, today)] == ["spool", "rate", "evil", "good"])
state.put_off("spool")
check("put off: it comes up again at the next start",
      news.to_show(notices, news.State(), today).id == "spool")
check("and stays behind the badge", "spool" in [
    n.id for n in news.waiting(notices, news.State(), today)])
state.dismiss("spool")
check("turned down: never again", news.to_show(
    notices, news.State(), today).id == "rate")
state.answer("rate")
check("answered: never again", "rate" not in [
    n.id for n in news.waiting(notices, news.State(), today)])
check("a hundred days away shows only what is live then",
      news.waiting(notices, news.State(), datetime.date(2027, 9, 1)) == [])

print("a project sent in, to the test outbox")
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
d.rebuild()
part = d.save(os.path.join(WORK, "Cube"))
check("an assembly is refused, with what to do",
      "Save Copy As Part" in news.check_project(os.path.join(WORK, "x.icasm"))
      or "Save Copy As Part" in news.check_project(part + ".icasm"))
check("a part is fine", news.check_project(part) == "")
sent = news.send_answer(by_id["spool"], {"file": part, "tag": "@maker",
                                         "consent": True})
out = sorted(os.listdir(os.environ["INVENTCRAFT_NEWS_OUTBOX"]))
check("written to the outbox, the part beside its message", sent
      and any(f.endswith(".json") for f in out)
      and any(f.endswith("Cube.icpart") for f in out), out)
msg = json.load(open(os.path.join(os.environ["INVENTCRAFT_NEWS_OUTBOX"],
                                  next(f for f in out if f.endswith(".json")))))
check("saying who to credit", "@maker" in msg["text"], msg["text"])

print("the window")
from inventcraft.ui import news_ui                                       # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
os.remove(os.environ["INVENTCRAFT_NEWS_STATE"])
win = MainWindow()
win.resize(1300, 850)
win.show()
ctl = win.news
live = [n for n in notices if n.live(today)]
for n in live:
    n.start, n.end = "2020-01-01", "2099-01-01"
ctl.state = news.State()
ctl._arrived(live)
check("the bar comes up with the first", win.news_bar.isVisible()
      and "Send your project" in win.news_bar.message.text())
check("its button says what it asks", win.news_bar.open_button.text()
      == "Send yours")
check("the badge counts them", win.ribbon.news_button.isVisible()
      and win.ribbon.news_button.text() == "4 news",
      win.ribbon.news_button.text())
win.news_bar.later_requested.emit()
check("Later: the bar goes, the badge stays",
      not win.news_bar.isVisible() and win.ribbon.news_button.isVisible())

dialog = news_ui.NoticeDialog(win, by_id["rate"])
check("stars: nothing picked is refused", dialog.answer() is None)
dialog.stars.set_value(4)
check("four stars given", dialog.answer() == {"stars": 4})
dialog = news_ui.NoticeDialog(win, by_id["spool"])
dialog.file_edit.setText(part)
dialog.tag_edit.setText("@maker")
check("a project without the box ticked is refused", dialog.answer() is None)
dialog.consent.setChecked(True)
check("ticked, it goes", (dialog.answer() or {}).get("tag") == "@maker")

real = QtWidgets.QMessageBox.information
QtWidgets.QMessageBox.information = staticmethod(lambda *a, **k: None)
dialog._send()
QtWidgets.QMessageBox.information = real
check("sending closes it as answered", dialog.result_action == "answered")
ctl._act(by_id["spool"], dialog.result_action)
check("and the badge counts one fewer", win.ribbon.news_button.text()
      == "3 news", win.ribbon.news_button.text())
print("this version's release notes")
notes = news.whats_new_notice("9.9.9", "Big release.\n\n### New\n\n- **Work planes**: in assemblies.")
check("a changelog notice, read once", notes.kind == "changelog"
      and notes.id == "whats-new-9.9.9")
dialog = news_ui.NoticeDialog(win, notes)
browser = dialog.findChild(QtWidgets.QTextBrowser)
check("shown in full, the markdown as headings and bold",
      browser is not None and "Work planes" in browser.toPlainText()
      and "**" not in browser.toPlainText(),
      browser and browser.toPlainText())
win.news_bar.show_notice(notes)
check("its bar says What's new", win.news_bar.open_button.text()
      == "What's new")

news_ui.set_news_enabled(False)
check("news can be turned off", not news_ui.news_enabled())
news_ui.set_news_enabled(True)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
