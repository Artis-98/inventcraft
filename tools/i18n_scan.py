"""Texts the code shows that the language tables do not have.

    python tools/i18n_scan.py [--since DIR] [--json OUT]

Reads the source, not the screen: every string handed to something that
shows it (a button, a label, a menu entry, a tooltip, a message), and the
strings in the tables at the top of the modules.  ``--since`` leaves out
the strings another copy of the source has too, for what a version added.
What shows only at run time is caught by INVENTCRAFT_I18N_RECORD instead.
"""
import ast
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

# calls whose string arguments are shown, by the name called
SHOWN = {
    "add_big", "add_small", "add_split", "add_panel", "add_panel_right",
    "add_tab", "setText", "setToolTip", "setPlaceholderText",
    "setWindowTitle", "setTitle", "setStatusTip", "addAction", "addMenu",
    "addTab", "addRow", "addItem", "setHeaderLabels", "setSpecialValueText",
    "setInformativeText", "setTabText", "setItemText", "insertItem",
    "setHorizontalHeaderLabels", "set_hint", "set_note", "say", "tell",
    "status", "hint", "tr", "QLabel", "QPushButton", "QCheckBox",
    "QRadioButton", "QGroupBox", "QToolButton", "QAction", "QMenu",
    "QDockWidget", "QTreeWidgetItem", "information", "warning", "critical",
    "question", "about", "getText", "getDouble", "getItem", "getInt",
    "add_note", "note", "check_box", "button", "row", "section",
    "note_label", "_say", "_tell", "_status", "_note", "_hint", "_button",
    "message", "flash", "toast", "show_message", "_message", "problem",
    "_problem", "ValueError", "RuntimeError", "addButton", "setLabelText",
}
WORDS = re.compile(r"[A-Za-z]{2,}")


def strings(node):
    """The strings an argument can come to."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            yield node.value
    elif isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mod):
            yield from strings(node.left)
        else:
            yield from strings(node.left)
            yield from strings(node.right)
    elif isinstance(node, ast.IfExp):
        yield from strings(node.body)
        yield from strings(node.orelse)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for item in node.elts:
            yield from strings(item)
    elif isinstance(node, ast.Dict):
        for item in list(node.keys) + list(node.values):
            if item is not None:
                yield from strings(item)
    elif isinstance(node, ast.BoolOp):
        for item in node.values:
            yield from strings(item)


def shown(path):
    """{text: line} of what one file shows."""
    with open(path, encoding="utf-8-sig") as f:
        tree = ast.parse(f.read())
    out = {}

    def add(node, at):
        for text in strings(node):
            text = text.strip()
            if len(text) > 1 and WORDS.search(text):
                out.setdefault(text, at)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else \
                getattr(f, "id", "")
            if name in SHOWN:
                for arg in list(node.args) + [k.value for k in node.keywords]:
                    add(arg, node.lineno)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
            # tables of labels and hints
            if isinstance(node.value, (ast.Tuple, ast.List, ast.Dict)):
                add(node.value, node.lineno)
            else:
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target]
                names = [getattr(t, "id", getattr(t, "attr", ""))
                         for t in targets]
                if any(re.search("(?i)label|title|hint|tip|text|note|name",
                                 n) for n in names):
                    add(node.value, node.lineno)
        elif isinstance(node, ast.For):
            add(node.iter, node.lineno)
    return out


def sentence(text):
    """Text for a person, not a key, a path, a style or a bit of code."""
    if re.search(r"[{}<>]|::|\\|^\W*[#./]|;\s*$|=", text):
        return False
    if re.fullmatch(r"[a-z0-9_.:/|%-]+", text):
        return False                    # a key
    if re.fullmatch(r"[A-Z0-9_ .%-]+", text) and len(text) < 6:
        return False
    return True


def scan(root):
    out = {}
    for folder in ("ui", "core", "simulation"):
        for at, _dirs, names in os.walk(os.path.join(root, "inventcraft",
                                                     folder)):
            for name in sorted(names):
                if name.endswith(".py"):
                    path = os.path.join(at, name)
                    for text, line in shown(path).items():
                        if sentence(text):
                            out.setdefault(text, "%s:%d" % (
                                os.path.relpath(path, root).replace(
                                    "\\", "/"), line))
    return out


def main(argv):
    from inventcraft.ui import i18n
    found = scan(HERE)
    if "--since" in argv:
        old = scan(argv[argv.index("--since") + 1])
        found = {t: at for t, at in found.items() if t not in old}
    i18n.load("de")
    # a loose format string, "%s: %s", would pass for a translation of
    # most sentences
    i18n._templates = []
    missing = {t: at for t, at in found.items() if i18n._word(t) is None
               and not all(i18n._word(p) for p in t.split("\n"))}
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w",
                  encoding="utf-8") as f:
            json.dump(missing, f, ensure_ascii=False, indent=0)
    print("%d texts, %d without a translation" % (len(found), len(missing)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
