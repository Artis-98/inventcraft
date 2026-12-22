"""The plugin gallery: each plugin tried with this version, its pictures
taken from what its builders make, and the page for ic.iiteg.com.

    python tools/hidden_run.py -- python tools/plugin_gallery.py try [id ...]
        runs every builder and the plugin's own test, writes tested.json in
        the plugin's folder and the pictures in docs/plugins/
    python tools/plugin_gallery.py page <plugins.html> <out folder>
        the gallery section put in a copy of the live page, pictures beside
        it; nothing is uploaded

Run ``try`` before a release, one process per plugin side by side.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PICTURES = os.path.join(ROOT, "docs", "plugins")
# a plugin's own test, for what no builder shows: commands and importers
SUITES = {"cabinet": "test_plugins", "gridfinity": "test_gridfinity",
          "brick_builder": "test_brick_builder",
          "steel_connections": "test_steel_connections",
          "fans": "test_fans",
          "send_to_slicer": "test_send_to_slicer",
          "inventor_fusion_import": "test_plugin_formats"}
# which builders are pictured, the first the biggest; else the first two
SHOWN = {"steel_connections": ["platform", "stairs"],
         "cabinet": ["kitchen", "carcass"],
         "fans": ["axial", "propeller"],
         "brick_builder": ["catalog_set", "catalog_part"]}
START, END = "<!-- gallery -->", "<!-- /gallery -->"


def ids() -> list:
    from inventcraft.core import plugins
    return [p.id for p in plugins.registry().plugins.values() if p.shipped]


def try_them(wanted) -> int:
    os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_gal_")
    from PySide6 import QtWidgets
    from inventcraft.core import plugincheck, plugins
    for pid in wanted or ids():
        plugins.switch(pid, True)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from inventcraft.ui.main_window import MainWindow
    win = MainWindow()
    win.resize(1300, 900)
    win.show()
    os.makedirs(PICTURES, exist_ok=True)
    bad = 0
    for pid in wanted or ids():
        plugin = plugins.registry().plugins[pid]
        shown = SHOWN.get(pid) or [b.split(".", 1)[-1]
                                   for b in plugin.builders[:2]]

        def picture(bid, handle, workspace):
            short = bid.split(".", 1)[-1]
            if short not in shown:
                return
            entry = workspace.get(handle)
            path = entry.document.path
            if not path:
                path = os.path.join(tempfile.mkdtemp(prefix="ic_gal_"),
                                    "part.icpart")
                entry.document.save(path)
            win.open_path(path)
            for _ in range(5):
                app.processEvents()
            win.viewport.fit_all()
            app.processEvents()
            raw = os.path.join(tempfile.gettempdir(), "ic_gal_%s.png" % short)
            win.viewport.grab_image(raw, clean=True)
            from PIL import Image
            im = Image.open(raw).convert("RGB")
            w, h = im.size
            cut = min(w, int(h * 4 / 3))
            im = im.crop(((w - cut) // 2, 0, (w + cut) // 2, h))
            im.thumbnail((960, 720), Image.LANCZOS)
            im.save(os.path.join(PICTURES, "%s-%d.jpg" % (
                pid, shown.index(short) + 1)), quality=86, optimize=True)
            os.remove(raw)
        report = plugincheck.check(pid, made=picture)
        suite = SUITES.get(pid)
        if suite and report.ok:
            got = subprocess.run([sys.executable, os.path.join(
                ROOT, "tests", suite + ".py")], cwd=ROOT,
                capture_output=True, text=True, errors="replace")
            report.suite = got.returncode == 0
            if not report.suite:
                report.ok = False
                report.why = "%s fails" % suite
                print(got.stdout[-1500:])
        plugincheck.stamp(plugin, report)
        print("%-24s %s" % (pid, report.summary()))
        bad += not report.ok
    win.close()
    return 1 if bad else 0


def card(plugin, folder: str) -> str:
    from inventcraft.core import plugincheck
    marks = {v: m for v, m in plugincheck.tested(plugin).items()
             if m.get("ok") and m.get("plugin") == plugin.version
             and plugincheck._tried(m)}
    pics = [n for n in sorted(os.listdir(PICTURES))
            if re.match(re.escape(plugin.id) + r"-\d+\.jpg$", n)]
    img = os.path.join(folder, "img", "plugins")
    os.makedirs(img, exist_ok=True)
    for n in pics:
        shutil.copy2(os.path.join(PICTURES, n), img)
    logo = plugin.logo()
    shutil.copy2(logo, os.path.join(img, plugin.id + os.path.splitext(
        logo)[1]))
    logo = "img/plugins/%s%s" % (plugin.id, os.path.splitext(logo)[1])
    top = ('<div class="pg-pics">%s</div>' % "".join(
        '<img src="img/plugins/%s" alt="%s, made by the plugin" '
        'loading="lazy" width="960" height="720">' % (
            n, html.escape(plugin.name)) for n in pics)
        if pics else '<div class="pg-pics pg-logo"><img src="%s" alt="" '
        'loading="lazy"></div>' % logo)
    last = sorted(marks, key=plugincheck._number)
    return ('<article class="pg-card" id="plugin-%s">%s<div class="pg-text">'
            '<h3><img src="%s" alt="" width="36" height="36">%s</h3>'
            '<p>%s</p><p class="pg-foot"><span>%s</span><span>By %s</span>'
            '</p></div></article>' % (
                plugin.id, top, logo, html.escape(plugin.name),
                html.escape(plugin.description),
                '<b class="pg-ok">✓ Tested with %s</b>' % last[-1] if last
                else "Not tested yet", html.escape(plugin.author or "IITEG")))


STYLE = """<style>
    .pg-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:22px;margin-top:30px}
    .pg-card{border:1px solid #d6dbe2;border-radius:16px;overflow:hidden;background:#fff;display:flex;flex-direction:column}
    .pg-pics{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:thin;background:#e9edf2;aspect-ratio:4/3}
    .pg-pics img{width:100%;height:100%;flex:0 0 100%;object-fit:cover;scroll-snap-align:start}
    .pg-logo{display:grid;place-items:center}.pg-logo img{width:46%;height:auto;object-fit:contain}
    .pg-text{padding:18px 20px 16px;display:flex;flex-direction:column;flex:1;color:#3b4556}
    .pg-text h3{display:flex;align-items:center;gap:10px;margin:0 0 8px;font-size:20px;color:#1b2333}
    .pg-text p{margin:0 0 12px;font-size:14px;line-height:1.5}
    .pg-foot{display:flex;justify-content:space-between;gap:10px;margin-top:auto!important;margin-bottom:0!important;font-size:13px!important}
    .pg-ok{color:#23713f}
  </style>"""


def page(live: str, folder: str) -> int:
    os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_gal_")
    from inventcraft.core import plugins
    with open(live, encoding="utf-8") as f:
        text = f.read()
    os.makedirs(folder, exist_ok=True)
    cards = "\n      ".join(card(p, folder) for p in
                            plugins.registry().plugins.values() if p.shipped)
    block = ('%s%s<section class="capabilities shell" id="gallery">'
             '<div class="section-kicker">GALLERY</div><h2>Every '
             'plugin, and what it makes.</h2><p>The pictures are what each '
             'builder makes with its first answers. Tested means every '
             'builder was run and the plugin\'s own tests passed with that '
             'version.</p><div class="pg-grid">\n      %s\n    </div>'
             '<p style="margin-top:22px">Made one yourself? Press Test in '
             'Manage Plugins, then <a class="text-link" href="https://'
             'github.com/Artis-98/inventcraft/issues/new">tell us about '
             'it</a>.</p></section>%s' % (START, STYLE, cards, END))
    if START in text:
        text = re.sub(re.escape(START) + ".*?" + re.escape(END),
                      lambda _m: block, text, flags=re.S)
    else:
        at = '    <section class="capabilities shell" id="inventor-fusion">'
        if text.count(at) != 1:
            raise SystemExit("the page has changed: put %s where the gallery "
                             "goes" % (START + END))
        text = text.replace(at, "    " + block + "\n" + at)
    out = os.path.join(folder, "plugins.html")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(out)
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["try"]:
        raise SystemExit(try_them(args[1:]))
    if args[:1] == ["page"] and len(args) == 3:
        raise SystemExit(page(args[1], args[2]))
    sys.stderr.write(__doc__)
    raise SystemExit(2)
