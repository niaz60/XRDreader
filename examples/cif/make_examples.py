"""Build the CIF <-> XRDreader JSON examples from inputs/*.cif.

For each inputs/<name>.cif, writes <name>/:

    1_input.cif          the CIF (copied)
    2_converted.json     CIF -> XRDreader JSON (diffai-xrdreader --to-xjson)
    2_import_log.json    where each value came from; CIF items that have no
                         XRDreader field (cif_unmapped)
    3_back_to_cif.cif    JSON -> CIF again (diffai-xrdreader --to-cif)

and results.md with two checks for the CIFs written by XRDreader:

    lost     CIF values of 1_input.cif missing from 3_back_to_cif.cif
    stable   converting 3_back_to_cif.cif once more gives the same file

Run from the repository root (no API calls):

    python examples/cif/make_examples.py
"""

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from diffai.xrdreader.schema.convert_legacy import convert_document
from diffai.xrdreader.schema.from_cif import cif_to_documents, parse_cif
from diffai.xrdreader.schema.to_cif import document_to_cif

HERE = Path(__file__).resolve().parent
# block links and file bookkeeping, not values of the paper
NOT_VALUES = re.compile(
    r"\.id$|_id$|^_audit|^_xrdreader_source_evidence|^_xrdreader_legend|"
    r"^_xrdreader_figure\.curve_of"
)


def to_json(cif_path):
    """CIF file -> (XRDreader document, import log) of its first entry."""
    return cif_to_documents(cif_path)[0]


def to_cif(doc):
    return document_to_cif(convert_document(doc))


def values(cif_text):
    """CIF item -> set of values, over all data blocks."""
    out = {}
    for b in parse_cif(cif_text):
        pairs = list(b["items"].items())
        pairs += [
            (t, v)
            for lp in b["loops"]
            for r in lp["rows"]
            for t, v in zip(lp["tags"], r)
        ]
        for tag, v in pairs:
            if v not in (None, "?", ".") and not NOT_VALUES.search(tag):
                out.setdefault(tag.lower(), set()).add(v.strip().strip("'"))
    return out


def same_text(a, b):
    """Equal apart from the creation date."""

    def keep(t):
        return [x for x in t.splitlines() if "creation_date" not in x]

    return keep(a) == keep(b)


def written_by_xrdreader(cif_text):
    return "cif_xrdreader.dic" in cif_text


def round_trip(cif_text):
    """CIF text -> XRDreader JSON -> CIF text."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example.cif"
        path.write_text(cif_text, encoding="utf-8")
        return to_cif(to_json(path)[0])


def check(cif_text):
    """(lost CIF items, stable) for one CIF written by XRDreader."""
    back = round_trip(cif_text)
    a, b = values(cif_text), values(back)
    lost = sorted(t for t in a if a[t] - b.get(t, set()))
    return lost, same_text(round_trip(back), back)


def build(src, out):
    """Write the example folder of one input CIF."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    shutil.copy(src, out / "1_input.cif")
    doc, log = to_json(out / "1_input.cif")
    (out / "2_converted.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (out / "2_import_log.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (out / "3_back_to_cif.cif").write_text(to_cif(doc), encoding="ascii")
    return doc, log


def main():
    rows = []
    for src in sorted((HERE / "inputs").glob("*.cif")):
        doc, log = build(src, HERE / src.stem)
        text = src.read_text(encoding="utf-8")
        if written_by_xrdreader(text):
            lost, stable = check(text)
            lost = ", ".join(lost) or "none"
            stable = "yes" if stable else "NO"
            kind = "written by XRDreader"
        else:
            lost = stable = "n/a"
            kind = "outside CIF (COD)"
        rows.append(
            f"| `{src.stem}` | {kind} | {len(doc['figures'])} | {lost} | "
            f"{stable} | {len(log.get('cif_unmapped') or {})} |"
        )
        print(f"{src.stem}: done")
    table = "\n".join(
        [
            "| example | CIF | figures | lost on the way back | "
            "2nd trip same | not read (cif_unmapped) |",
            "|---|---|---|---|---|---|",
            *rows,
        ]
    )
    (HERE / "results.md").write_text(
        "# CIF -> XRDreader JSON -> CIF\n\nMade by `make_examples.py`.\n\n"
        + table
        + "\n",
        encoding="utf-8",
    )
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
