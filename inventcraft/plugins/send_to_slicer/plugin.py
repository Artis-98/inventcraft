"""Send to Slicer: the part on screen in the slicer you use, one click.

The 3MF is always written to the same place for the same file, so after a
change in InventCraft, sending again and Reload from disk in the slicer
brings the new shape in with the supports and settings already made there.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys

from inventcraft.plugin_api import BOOL, CHOICE, INTEGER, TEXT, Command, Field

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    spec = importlib.util.spec_from_file_location(
        "inventcraft_send_to_slicer_" + name,
        os.path.join(HERE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


opf, slicers = _load("opf"), _load("slicers")

WAYS = [("best", "The way that needs least support"),
        ("", "As it stands in the model"),
        ("-Z", "Upside down"), ("+X", "+X up"), ("-X", "-X up"),
        ("+Y", "+Y up"), ("-Y", "-Y up")]
ANY = "OPF picks"
OTHER = "Another program"


class Sender:
    def __init__(self, folder):
        self._folder = folder

    # -- remembered between runs ------------------------------------------
    def _file(self):
        return os.path.join(self._folder(), "settings.json")

    def settings(self) -> dict:
        try:
            with open(self._file(), encoding="utf-8") as f:
                got = json.load(f)
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def remember(self, **values) -> None:
        with open(self._file(), "w", encoding="utf-8") as f:
            json.dump(dict(self.settings(), **values), f, indent=1)

    # -- what is sent -------------------------------------------------------
    def _write(self, ctx, up, keep=False) -> str:
        if ctx.kind not in ("part", "assembly"):
            raise ValueError("Open a part or an assembly first: that is "
                             "what goes to the slicer.")
        name = os.path.splitext(os.path.basename(ctx.path))[0] \
            or "InventCraft part"
        name = re.sub(r'[<>:"/\\|?*]', "_", name)
        # two files of one name in different folders do not overwrite each
        # other: a short mark of the folder keeps them apart
        import hashlib
        where = hashlib.sha1(os.path.dirname(ctx.path).lower().encode(
            "utf-8")).hexdigest()[:8]
        return ctx.export(os.path.join(self._folder(), "sent", where,
                                       name + ".3mf"), up,
                          **({"keep": True} if keep else {}))

    def send(self, ctx):
        found = slicers.installed()
        kept = self.settings()
        names = list(found) + [OTHER]
        last = kept.get("slicer")
        answers = ctx.ask("Send to Slicer", [
            Field("slicer", "Slicer", CHOICE,
                  last if last in names else names[0], choices=names),
            Field("up", "Way up", CHOICE, kept.get("up", "best"),
                  choices=WAYS),
            Field("keep", "Keep position", BOOL, False,
                  "Where it is modelled is where it lies on the plate: "
                  "for parts laid out in the model"),
            Field("program", "Program", TEXT, kept.get("program", ""),
                  "The slicer's program file, for %s" % OTHER.lower()),
            Field("open", "Open the slicer", BOOL, True,
                  "Off: only write the 3MF, for Reload from disk in a "
                  "slicer that has it open")])
        if answers is None:
            return None
        if answers["slicer"] == OTHER:
            program = answers["program"].strip().strip('"')
            if not os.path.exists(program):
                raise ValueError(
                    "Give the slicer's program file." if not program else
                    "There is no program at %s." % program)
            start = ["open", "-a", program] if sys.platform == "darwin" \
                and program.endswith(".app") else [program]
        else:
            start = found[answers["slicer"]]
        path = self._write(ctx, answers["up"], answers["keep"])
        self.remember(slicer=answers["slicer"], up=answers["up"],
                      program=answers["program"])
        if answers["open"]:
            self.start(slicers.command_for(start, path))
            ctx.say("Sent to %s: %s" % (
                answers["slicer"] if answers["slicer"] != OTHER
                else os.path.basename(start[-1]), path))
        else:
            ctx.say("Written, use Reload from disk in the slicer: %s" % path)
        return path

    @staticmethod
    def start(command) -> None:
        more = {}
        if sys.platform == "win32":
            more["creationflags"] = subprocess.DETACHED_PROCESS
        else:
            more["start_new_session"] = True
        # a packaged InventCraft's own libraries are not the slicer's
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("QT_", "PYTHON", "_MEI", "_PYI"))}
        for key in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            if key + "_ORIG" in env:
                env[key] = env.pop(key + "_ORIG")
        subprocess.Popen(command, close_fds=True, env=env,
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **more)

    # -- OPF ------------------------------------------------------------------
    def queue(self, ctx):
        """Sliced by OPF and put in a printer's queue."""
        found = opf.printers()
        if not found:
            raise ValueError("OPF has no printers yet: add one in OPF "
                             "Slicer first.")
        kept = self.settings()
        names = [ANY] + [p["name"] for p in found]
        answers = ctx.ask("Print on OPF", [
            Field("printer", "Printer", CHOICE, kept.get("printer")
                  if kept.get("printer") in names else ANY, choices=names),
            Field("copies", "Copies", INTEGER, 1, low=1, high=200),
            Field("material", "Material", CHOICE, kept.get("material", ""),
                  "The printer's own when left open", choices=[
                      ("", "The printer's own"), "PLA", "PETG", "TPU",
                      "ABS", "ASA", "PC", "PA"]),
            Field("up", "Way up", CHOICE, kept.get("up", "best"),
                  choices=WAYS)])
        if answers is None:
            return None
        path = self._write(ctx, answers["up"])
        self.remember(printer=answers["printer"], up=answers["up"],
                      material=answers["material"])
        ctx.say("OPF is slicing it...")
        made = opf.make_plate(
            path, answers["copies"], "" if answers["printer"] == ANY
            else answers["printer"], answers["material"],
            os.path.splitext(os.path.basename(path))[0])
        ctx.say("Queued on %s: %s, %s, %g g. Start it in OPF." % (
            (made.get("printer") or {}).get("name", "OPF"),
            (made.get("job") or {}).get("name", ""),
            opf.time_text(made.get("minutes")), made.get("grams") or 0))
        return made

    def show(self, ctx):
        """What prints and what waits, on every printer."""
        lines = opf.queue_lines(opf.printers()) or ["OPF has no printers "
                                                    "yet."]
        if ctx.window is not None:
            from PySide6 import QtWidgets
            QtWidgets.QMessageBox.information(ctx.window, "OPF Queue",
                                              "\n".join(lines))
        else:
            for line in lines:
                ctx.say(line)
        return lines


def setup(api):
    sender = Sender(lambda: api.data_folder)
    api.add_command(Command(
        id="send", title="Send to Slicer", run=sender.send,
        icon="logo", description="The open part or assembly in your "
        "slicer, turned the best way up and in its colours"))
    api.add_command(Command(
        id="queue", title="Print on OPF", run=sender.queue,
        icon="slicer.svg", description="Sliced by OPF and put in a "
        "printer's queue; you start the print in OPF"))
    api.add_command(Command(
        id="show", title="OPF Queue", run=sender.show, icon="queue.svg",
        description="What each OPF printer is printing, and what waits"))
