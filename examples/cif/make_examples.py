"""Reproduce every file in examples/cif/ with the current code.

Four folders; the inputs are kept and this script writes the rest from them
(no AI model, no API key):

    1_cif_to_xrdreader/<name>/      an outside CIF -> XRDreader JSON
        input.cif        the CIF (kept)
        xrdreader.json   the XRDreader JSON (--to-xjson)
        import_log.json  where each value came from; CIF items with no
                         XRDreader field (cif_unmapped)
    2_xrdreader_to_cif/<name>/      an XRDreader record -> CIF
        input.json       the record (kept; from the Zenodo deposit)
        output.cif       the CIF (--to-cif)
    3_cif_xrdreader_cif/<name>/     a CIF written by XRDreader, there and back
        1_input.cif      the CIF: output.cif of 2_xrdreader_to_cif/<name>/,
                         so both folders show the same record
        2_xrdreader.json CIF -> XRDreader JSON
        3_back_to_cif.cif JSON -> CIF again
    4_cod_round_trip/<name>/        a complete crystal structure from the
                                    COD, there and back
        1_input.cif             the COD entry (kept)
        2_xrdreader.json        CIF -> XRDreader JSON
        3_back_to_cif.cif       JSON -> CIF again (DDLm names)
        3_back_to_cif_DDL1.cif  the same with DDL1 names (read by ASE and
                                pymatgen)

and prints, for each round trip, the CIF values lost on the way back and
whether a second round trip gives the same file, and, for the COD
structures, the crystal structure ASE and pymatgen build from the original
and from the CIF written back (when ASE and pymatgen are installed).

Run from the repository root:

    python examples/cif/make_examples.py
"""

import contextlib
import io
import json
import re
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


CIF_TO_X = HERE / "1_cif_to_xrdreader"
X_TO_CIF = HERE / "2_xrdreader_to_cif"
ROUND = HERE / "3_cif_xrdreader_cif"
COD_ROUND = HERE / "4_cod_round_trip"


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def build_cif_to_xrdreader(folder):
    """input.cif -> xrdreader.json + import_log.json."""
    doc, log = to_json(folder / "input.cif")
    (folder / "xrdreader.json").write_text(_json(doc), encoding="utf-8")
    (folder / "import_log.json").write_text(_json(log), encoding="utf-8")
    return doc, log


def build_xrdreader_to_cif(folder):
    """input.json -> output.cif."""
    doc = json.loads((folder / "input.json").read_text(encoding="utf-8"))
    text = to_cif(doc)
    (folder / "output.cif").write_text(text, encoding="ascii")
    return text


def build_round_trip(folder):
    """1_input.cif -> 2_xrdreader.json -> 3_back_to_cif.cif."""
    doc, _log = to_json(folder / "1_input.cif")
    (folder / "2_xrdreader.json").write_text(_json(doc), encoding="utf-8")
    (folder / "3_back_to_cif.cif").write_text(to_cif(doc), encoding="ascii")
    return doc


def build_cod_round_trip(folder):
    """1_input.cif (COD) -> 2_xrdreader.json -> 3_back_to_cif.cif and
    3_back_to_cif_DDL1.cif."""
    doc, _log = to_json(folder / "1_input.cif")
    (folder / "2_xrdreader.json").write_text(_json(doc), encoding="utf-8")
    cif = convert_document(doc)
    (folder / "3_back_to_cif.cif").write_text(
        document_to_cif(cif), encoding="ascii"
    )
    (folder / "3_back_to_cif_DDL1.cif").write_text(
        document_to_cif(cif, ddl1=True), encoding="ascii"
    )
    return doc


def structure(path):
    """(ASE, pymatgen) description of the crystal structure built from a
    CIF: formula and number of atoms; None if ASE or pymatgen is missing."""
    try:
        from ase.io import read
        from pymatgen.io.cif import CifParser
    except ImportError:
        return None
    try:
        atoms = read(str(path))
        a = f"{atoms.get_chemical_formula()} ({len(atoms)} atoms)"
    except Exception as e:  # noqa: BLE001
        a = f"fails ({type(e).__name__})"
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            s = CifParser(str(path)).parse_structures(primitive=False)[0]
        p = f"{s.composition.reduced_formula} ({len(s)} sites)"
    except Exception as e:  # noqa: BLE001
        p = f"fails ({type(e).__name__})"
    return a, p


def examples(base):
    return sorted(p for p in base.iterdir() if p.is_dir())


def main():
    for folder in examples(CIF_TO_X):
        build_cif_to_xrdreader(folder)
        print(f"1_cif_to_xrdreader/{folder.name}: done")
    for folder in examples(X_TO_CIF):
        build_xrdreader_to_cif(folder)
        print(f"2_xrdreader_to_cif/{folder.name}: done")
    # the round trip starts from the CIF written in 2_xrdreader_to_cif/
    for src in examples(X_TO_CIF):
        (ROUND / src.name).mkdir(parents=True, exist_ok=True)
        (ROUND / src.name / "1_input.cif").write_bytes(
            (src / "output.cif").read_bytes()
        )
    rows = []
    for folder in examples(ROUND):
        doc = build_round_trip(folder)
        lost, stable = check((folder / "1_input.cif").read_text("utf-8"))
        rows.append(
            f"| `{folder.name}` | {len(doc['figures'])} | "
            f"{', '.join(lost) or 'none'} | {'yes' if stable else 'NO'} |"
        )
        print(f"3_cif_xrdreader_cif/{folder.name}: done")
    print(
        "\n".join(
            [
                "",
                "| round trip | figures | lost on the way back | "
                "2nd trip same |",
                "|---|---|---|---|",
                *rows,
            ]
        )
    )
    rows = []
    for folder in examples(COD_ROUND):
        build_cod_round_trip(folder)
        print(f"4_cod_round_trip/{folder.name}: done")
        orig = structure(folder / "1_input.cif")
        ours = structure(folder / "3_back_to_cif_DDL1.cif")
        if orig is not None:
            rows.append(
                f"| `{folder.name}` | {orig[0]} | {ours[0]} | {orig[1]} | "
                f"{ours[1]} |"
            )
    if rows:
        print(
            "\n".join(
                [
                    "",
                    "| COD structure | ASE: original | ASE: written back | "
                    "pymatgen: original | pymatgen: written back |",
                    "|---|---|---|---|---|",
                    *rows,
                ]
            )
        )
    else:
        print("(ASE or pymatgen not installed: structures not compared)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
