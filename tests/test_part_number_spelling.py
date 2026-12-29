"""A part's number is found on drawings and data sheets however it was
given: typed in the window, or set by a generator or an agent."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import bom, datasheet, views  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def said(**held):
    doc = Document()
    doc.properties.update({k.replace("_", " "): v for k, v in held.items()})
    return views.model_properties("C:/x/file.icpart", None,
                                  doc)["Model.PartNumber"]


check("typed in the window", said(PartNumber="A-1") == "A-1")
check("set by an agent", said(Part_Number="B-2") == "B-2",
      said(Part_Number="B-2"))
check("both: the window's", said(Part_Number="B-2", PartNumber="A-1")
      == "A-1")
check("none: the file's name", said() == "file", said())
check("an empty one is none", said(PartNumber="", Part_Number="B-2")
      == "B-2")
for key in ("PartNumber", "Part Number"):
    doc = Document()
    doc.properties[key] = "A-1"
    check("on the data sheet, " + key,
          datasheet.facts(doc)["part_number"] == "A-1")

for spelled in ("Vendor Part Number", "VendorPartNumber"):
    link = spelled.replace("Part Number", "Link").replace("PartNumber",
                                                          "Link")
    row = bom.Row(quantity=2, part_number="A-1",
                  extra={spelled: "V-9", link: "https://example.com"})
    bought = bom.purchase_list([row])[1:]
    check("on the purchase list, " + spelled,
          [r[1] for r in bought] == ["V-9"]
          and bought[0][5] == "https://example.com", bought)
    check("in the parts list's column, " + spelled,
          row.value("vendor_part") == "V-9")
sys.exit(1 if FAILS else 0)
