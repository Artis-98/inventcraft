"""The studies as somebody sees them who has never done one: only what the
panel offers is pressed, faces are clicked, numbers typed, and the answer
is a sentence."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation_window.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index('print("a part")')], "test_simulation_window",
             "exec"))

from inventcraft.core import constraints3d as c3  # noqa: E402

pump()


def press(name):
    """A button of the guide, as with the mouse."""
    b = sim.panel.guide.buttons[name]
    assert b.isVisibleTo(sim.panel), name
    b.click()
    pump(10)
    return sim.dialog


def fill(label, value):
    w = sim.panel.guide.fields[label]
    if isinstance(w, QtWidgets.QComboBox):
        at = next(i for i in range(w.count())
                  if value.lower() in w.itemText(i).lower())
        w.setCurrentIndex(at)
        w.activated.emit(at)
    else:
        w.setText(value)
        w.editingFinished.emit()
    pump(10)


def ask(words):
    box_ = sim.panel.kind
    at = next(i for i in range(box_.count()) if words in box_.itemText(i))
    box_.setCurrentIndex(at)
    box_.activated.emit(at)
    pump(10)


def go(seconds=200):
    run = sim.panel.guide.run
    check("Simulate can be pressed", run.isEnabled(), run.toolTip())
    run.click()
    end = time.time() + seconds
    while sim.running and time.time() < end:
        pump(5)
    pump()
    check("an answer", sim.result is not None, sim.panel.step.text())
    out = sim.result.lines() if sim.result is not None else [""]
    print("     " + out[0])
    return out


def visible_face(point_test):
    """The middle of the first face of the model that is seen and fits."""
    way = np.array(vp.view_direction(), float)
    for f in kernel.faces(whole()):
        out = core.outward(f)
        if out is not None and float(np.dot(out, way)) * SIGN > 0.2 \
                and point_test(np.array(kernel.shape_centre(f)), out):
            return kernel.shape_centre(f)
    raise AssertionError("no such face in sight")


def whole():
    return sim.whole_shape()


import numpy as np  # noqa: E402

win.open_path(box("Bracket", (100, 20, 8)))
pump()
sim, vp = win.simulation, win.viewport
sim.enter()
vp.set_view("iso")
vp.fit_all()
pump(40)
# whichever way round the view's direction is told
seen = np.array(vp.view_direction(), float)
SIGN = 1.0 if seen[2] > 0 else -1.0

print("is it strong enough")
guide = sim.panel.guide
check("the first thing asked is what to find out",
      sim.panel.kind.currentText().startswith("Is it strong enough"),
      sim.panel.kind.currentText())
check("it says what is still to do, and Simulate waits",
      guide.next() is not None and "holds" in guide.next().title
      and not guide.run.isEnabled()
      and "What holds it" in guide.run.toolTip(), guide.run.toolTip())
end = visible_face(lambda c, n: abs(n[0]) > 0.9)
dialog = press("Fixed")
click(end)
check("one click on the end is enough", dialog.ok.isEnabled(),
      dialog.said.text())
dialog.accept()
pump()
check("next is what pushes", "pushes" in guide.next().title)
top = visible_face(lambda c, n: abs(n[2]) > 0.9)
dialog = press("Force")
click(top)
dialog.value.setText("200")
dialog.accept()
pump()
check("then nothing is left to say", guide.next() is None)
shot("g1_ready")
out = go()

print("how many times")
ask("How many times")
check("the holding and the pushing stay as they were", guide.next() is None,
      guide.next())
fill("Has to last", "0")
check("nought times is no answer", guide.next() is not None
      and "often" in guide.next().title)
fill("Has to last", "500000")
fill("Its skin is", "rolled")
fill("The load comes", "back and forth")
check("all taken", (sim.study.times, sim.study.finish, sim.study.cycle)
      == ("500000", "rolled", "back"))
out = go()
check("said in times", "times" in out[0] or "lasts" in out[0], out[0])
check("all endless, so coloured by the room to spare",
      sim.panel.what.currentData() == "safety" and sim._map)
item = next(i for i in sim.study.items if i.kind == core.FORCE)
item.value = "900"
sim._keep()
sim.panel.shown = None
out = go()
check("too much, and it says after how many times", "cracks" in out[0], out[0])
check("coloured by how often", sim.panel.what.currentData() == "life"
      and "endless" in sim.panel.legend.words(sim.panel.legend.bands.high)
      or sim.panel.what.currentData() == "life")
shot("g2_fatigue")

print("does it stay bent")
ask("stay bent")
item = next(i for i in sim.study.items if i.kind == core.FORCE)
item.value = "1800"
sim._keep()
out = go()
check("said how much stays", "stays bent" in out[0]
      or "gives way" in out[0], out[0])
shot("g3_bent")

print("a drop")
ask("survive a drop")
check("only the height is asked for, and it is there", guide.next() is None
      or "lands" in guide.next().title, guide.next())
if guide.next() is not None:
    dialog = press("Lands On")
    pump(30)
    click(end)
    check("clicked", dialog.ok.isEnabled(), (
        dialog.said.text(), len(dialog.item.targets)))
    dialog.accept()
    pump()
fill("Height", "1000")
out = go()
check("said whether it survives", "survives" in out[0]
      or "damaged" in out[0], out[0])
sim.panel.play.setChecked(True)
pump(30)
check("it can be seen shaking", len(sim._frames) > 10
      and sim._clock.isActive())
shot("g4_drop")
sim.panel.play.setChecked(False)
pump()
sim.leave()
pump()

print("nothing known about what it is made of")
win.document.material = "Generic"
sim.enter()
ask("How many times")
step = guide.steps[0]
check("the material is asked for", not step.done and "no strength" in
      step.help and "Choose Material" in guide.buttons, step)
check("before anything else", guide.next() is step
      and not guide.run.isEnabled())
sim.made_of(STEEL)
pump()
check("chosen, it is happy", guide.steps[0].done
      and win.document.material == STEEL)
sim.leave()

print("a bolt through two plates")


def part(name, *rows):
    d = Document()
    for kind, size, origin, cut in rows:
        f = PrimitiveFeature()
        f.kind = kind
        for key, v in zip("abc", size):
            setattr(f, key, str(v))
        f.origin = [str(v) for v in origin]
        if cut:
            f.operation = CUT
        d.add_feature(f)
    d.material = STEEL
    d.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    d.save(path)
    return path


plate = part("Plate", ("box", (40, 30, 10), (-20, -15, 0), False),
             ("cylinder", (4.5, 30), (0, 0, -10), True))
bolt = part("Bolt M8", ("cylinder", (6.5, 5), (0, 0, 20), False),
            ("cylinder", (4, 32), (0, 0, -9), False))
nut = part("Nut M8", ("cylinder", (6.5, 6.5), (0, 0, -6.5), False),
           ("cylinder", (4, 30), (0, 0, -15), True))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Joint.icasm")
some = [asm.place(p, n) for p, n in ((plate, "Lower"), (plate, "Upper"),
                                     (bolt, "Bolt"), (nut, "Nut"))]
some[1].placement = c3.Placement([0.0, 0.0, 10.0], [0.0, 0.0, 0.0])
asm.rebuild()
asm.save(asm.path)
win.open_path(asm.path)
pump(20)
sim.enter()
ask("slip or come apart")
check("a bolt is offered", "Bolt" in guide.buttons and "Glued"
      in guide.buttons)
check("and in the ribbon, only here", sim.only[core.BOLT].isVisibleTo(
    sim.only[core.BOLT].parent()))


def pick(oid, test):
    shape = asm_.occurrence(oid).shape
    return core.capture(asm_, next(
        f for f in kernel.faces(shape) if test(f)), oid)


asm_ = win.active_document
low, up, bolt_, nut_ = [o.id for o in asm_.occurrences]


def side(z):
    return lambda f: core.outward(f) is not None and abs(
        core.outward(f)[0]) > 0.9 and kernel.shape_centre(f)[0] < 0


dialog = press("Fixed")
dialog.take(pick(low, side(0)))
dialog.accept()
pump()
dialog = press("Bolt")
dialog.take(pick(bolt_, lambda f: core._frame(f) is not None and
                 core._frame(f).radius and abs(core._frame(f).radius - 4)
                 < 1e-6))
check("its size is a list to choose from", dialog.thread.currentText()
      .startswith("M8"), dialog.thread.currentText())
check("the shank can be tightened", dialog.ok.isEnabled(),
      dialog.said.text())
if SHOTS:
    dialog.grab().save(os.path.join(SHOTS, "g5_bolt_form.png"))
dialog.accept()
pump()
dialog = press("Force")
dialog.take(pick(up, side(0)))
dialog.way.setCurrentIndex(next(i for i in range(dialog.way.count())
                                if dialog.way.itemText(i) == "-X"))
dialog.value.setText("1500")
dialog.accept()
pump()
fill("They rub", "0.15")
out = go()
check("the answer first", out[0].startswith("The parts stay together"),
      out[0])
check("each joint is told about", sum("press on each other" in t
                                      for t in out) >= 3, out)
check("and the bolt", any("tightened to 17.2 kN" in t for t in out), out)
sim.panel.what.setCurrentIndex(sim.panel.what.findData("pressure"))
pump()
shot("g5_bolt")
sim.leave()
pump()
check("out again", not sim.active)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
