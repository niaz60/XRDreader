"""Query XRDreader records.

Searches the validated XRD figure records and prints the matches as a table,
or saves them as a CSV or Excel file.

Two record layouts are read:

* the Zenodo deposit of the published version (v1.0.0):
  ``XRDreader_outputs/<dataset>/<publication>/04_phase3_validated_FINAL.json``,
  with figure crops in ``<publication>/xrd_figures/``;
* newer XRDreader runs: ``<run>/results/<paper>__phase3_validated_FINAL.json``,
  with figure crops in ``<run>/results/<paper>_xrd/``. In these records each
  metadata value is a list of ``{value, unit, note, evidence_span}`` objects.

Each row of the database is one XRD figure record. Figure-level metadata are
used first; where a field is empty for the figure, the document-level value
(e.g. the radiation stated once in the Methods section) is used.

Requirements: Python 3 with pandas (and openpyxl for ``--save-xlsx``).

Examples (use --data to point at a deposit folder, a run, or a folder of runs)
--------
  python query_xrdreader.py --material ZnO
  python query_xrdreader.py --material ZnO --has lattice_parameters
  python query_xrdreader.py --space-group Fm-3m --radiation Cu
  python query_xrdreader.py --material Cu --has lattice_parameters --show publication material lattice_parameters doi
  python query_xrdreader.py --sample-form "thin film" --has synthesis_temperature
  python query_xrdreader.py --material ZnO --evidence --list
  python query_xrdreader.py --text "high-entropy" --save-csv hea_records.csv
  python query_xrdreader.py --material ZnO --save-xlsx zno.xlsx
  python query_xrdreader.py --data xrdreader_output --export-db XRDreader_database.csv
"""

import argparse
import json
import os
import re
import shutil
import sys
import textwrap
from pathlib import Path

import pandas as pd

# Metadata fields of a record (extracted in Step II, validated in Step III).
# The last nine fields exist only in records of newer XRDreader runs.
METADATA = [
    "crystal_structure", "space_group", "space_group_number", "lattice_parameters",
    "chemical_formula", "reported_phases", "radiation", "radiation_wavelength",
    "scan_range_2theta", "step_size", "context_temperature", "software",
    "profile_function", "database_refs", "miller_indices", "peak_positions_2theta",
    "formula_units_Z", "cell_volume", "xray_density", "formula_weight", "wyckoff_positions",
    "measurement_temperature", "synthesis_temperature", "sample_form",
    "measurement_pressure", "measurement_atmosphere", "diffraction_geometry",
    "diffractometer", "facility", "beamline",
]  # fmt: skip
DEFAULT_SHOW = ["dataset", "publication", "figure", "material", "reported_phases",
                "space_group", "lattice_parameters", "radiation"]  # fmt: skip
MATERIAL_COLUMNS = ["material", "reported_phases", "chemical_formula", "legend_entries",
                    "caption", "title", "publication"]  # fmt: skip
EMPTY = ("", "none", "nan", "unclear", "n/a", "not reported", "[]", "{}")


def is_filled(value):
    """True if a value is present (not empty, 'none', 'unclear', ...)."""
    return str(value).strip().lower() not in EMPTY


def _entry_text(e):
    """One {value, unit, note, evidence_span} object as text, e.g. '600 °C'
    or 'ZnO: a = 3.25 Å; c = 5.21 Å' (lattice values carry their phase)."""
    v = e.get("value")
    if isinstance(v, dict):  # lattice parameters: {'a': {'value', 'unit'}}
        text = "; ".join(
            f"{k} = {as_text(p)}" if isinstance(p, dict) else f"{k} = {p}"
            for k, p in v.items()
        )
    else:
        text = f"{'' if v is None else v} {e.get('unit') or ''}".strip()
    phase = e.get("phase") or (e.get("note") if isinstance(v, dict) else "")
    return f"{phase}: {text}" if phase and text else text


def as_text(value):
    """A stored value as readable text: plain text and lists (v1.0.0),
    {value, unit, ...} objects (newer runs), and lattice dicts of either."""
    if isinstance(value, list):
        return "; ".join(t for t in (as_text(v) for v in value) if t)
    if isinstance(value, dict):
        if "value" in value:
            return _entry_text(value)
        return "; ".join(f"{k}: {as_text(v)}" for k, v in value.items())
    return "" if value is None else str(value).strip()


def evidence_text(value):
    """The quotes behind a value (newer runs only; empty for v1.0.0)."""
    items = value if isinstance(value, list) else [value]
    quotes = [
        str(e.get("evidence_span") or "").strip()
        for e in items
        if isinstance(e, dict)
    ]
    return " | ".join(q for q in quotes if q)


def space_group_key(text):
    """Normalized space-group key for matching different spellings:
    'Fm-3m', 'Fm3m', 'Fm3̅m' and 'F m -3 m' all give 'fm3m'."""
    return re.sub(r"[\s\-_¯̅()]", "", str(text)).lower()


ELEMENT = re.compile(r"^[A-Z][a-z]?$")


def contains(series, text):
    """Case-insensitive substring match. A query that looks like an element
    symbol ('Mo', 'Cu', 'Fe') is matched as a symbol: 'Mo' matches 'Mo Kα',
    'MoKα', 'MoO2' and 'Mo50W50', but not 'monochromatic'."""
    values = series.fillna("").astype(str)
    if ELEMENT.match(text):
        return values.str.contains(
            rf"(?<![A-Za-z]){re.escape(text)}(?![a-z])", regex=True
        )
    return values.str.contains(text, case=False, regex=False)


def find_records(data):
    """List (record file, layout, dataset name, crop folder) for every record
    under data, which is one folder or a list of folders (searched with their
    subfolders)."""
    if isinstance(data, (list, tuple)):
        return [r for folder in data for r in find_records(folder)]
    data = Path(data)
    found = []
    for f in sorted(
        data.rglob("04_phase3_validated_FINAL.json")
    ):  # v1.0.0 deposit
        found.append(
            (f, "v1.0.0", f.parent.parent.name, f.parent / "xrd_figures")
        )
    for f in sorted(
        data.rglob("*__phase3_validated_FINAL.json")
    ):  # newer XRDreader runs
        stem = f.name[: -len("__phase3_validated_FINAL.json")]
        run = (
            f.parent.parent.name
            if f.parent.name == "results"
            else f.parent.name
        )
        found.append((f, "current", run, f.parent / f"{stem}_xrd"))
    return found


def _crop(folder, page, number):
    """Path of the figure crop for a page and figure number, or ''."""
    page, number = str(page), str(number)
    if not (page.isdigit() and number.isdigit()) or not folder.is_dir():
        return ""
    crops = sorted(
        folder.glob(f"page_{int(page):03d}_fig_{int(number):03d}_*.png")
    )
    return str(crops[0]) if crops else ""


def load_database(data):
    """Read every record under data into a table with one row per figure."""
    rows = []
    for record_file, layout, dataset, crop_dir in find_records(data):
        try:
            doc = json.loads(Path(record_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(
                f"Skipped unreadable record file: {record_file}",
                file=sys.stderr,
            )
            continue
        methods = doc.get("methods") or {}
        if layout == "v1.0.0":
            publication = re.sub(
                r"_[0-9a-f]{10}$", "", record_file.parent.name
            )
        else:
            publication = Path(str(doc.get("pdf") or record_file.name)).stem
        for fig in doc.get("figures") or []:
            plot = fig.get("plot_info") or {}
            meta = fig.get("xrd_metadata") or {}
            row = {
                "dataset": dataset,
                "format": layout,
                "publication": publication,
                "title": doc.get("title") or doc.get("pdf"),
                "doi": doc.get("published_doi") or doc.get("doi"),
                "figure": fig.get("figure_number"),
                "page": fig.get("page"),
                "caption": fig.get("caption"),
                "material": as_text(fig.get("material") or plot.get("reported_materials")
                                    or doc.get("main_material")),
                "legend_entries": as_text(plot.get("legend_entries")),
                "reported_temperatures": as_text(plot.get("reported_temperatures")),
            }  # fmt: skip
            for field in METADATA:
                value = meta.get(field)
                if not is_filled(as_text(value)):  # not stated for the figure
                    value = methods.get(field)
                text = as_text(value)
                row[field] = text if is_filled(text) else ""
                row[f"{field}_evidence"] = (
                    evidence_text(value) if row[field] else ""
                )
            row["image"] = _crop(
                crop_dir, fig.get("page"), fig.get("figure_number")
            )
            rows.append(row)
    db = pd.DataFrame(rows)
    # Line breaks copied from the PDF text (captions, quotes) are replaced by
    # spaces, so that each cell holds one line.
    for col in db.columns:
        if db[col].dtype == object:
            db[col] = db[col].map(
                lambda v: (
                    re.sub(r"\s*\n\s*", " ", v).strip()
                    if isinstance(v, str)
                    else v
                )
            )
    return db


def ordered(hits, show):
    """Columns for saving: the shown ones first, then the other columns that
    have a value in at least one record (empty columns are left out), quotes
    last."""
    filled = [c for c in hits.columns if hits[c].map(is_filled).any()]
    rest = [c for c in filled if c not in show and not c.endswith("_evidence")]
    quotes = [c for c in filled if c.endswith("_evidence") and c not in show]
    return hits[[c for c in show if c in hits.columns] + rest + quotes]


def _cell(value, width):
    """A value as text, shortened with '…' to at most width characters."""
    text = "" if value is None or value != value else str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def format_table(table, width=30):
    """Format a table as text with | borders. Each column is at most width
    characters wide; longer text is shortened with '…'."""
    width = max(width, 4)
    cols = list(table.columns)
    rows = [
        [_cell(v, width) for v in r] for r in table.itertuples(index=False)
    ]
    widths = [
        max([len(_cell(c, width))] + [len(r[i]) for r in rows])
        for i, c in enumerate(cols)
    ]

    def line(cells):
        return (
            "| " + " | ".join(c.ljust(w) for c, w in zip(cells, widths)) + " |"
        )

    sep = "|" + "|".join("-" * (w + 2) for w in widths) + "|"
    return "\n".join(
        [line([_cell(c, width) for c in cols]), sep] + [line(r) for r in rows]
    )


def format_records(table, line_width=100):
    """Format a table as one block per record, one field per line. Empty
    fields are left out and long values are wrapped, not shortened."""
    label = max(len(c) for c in table.columns) + 2
    value_width = max(line_width - label - 2, 20)
    blocks = []
    for n, row in enumerate(table.itertuples(index=False), 1):
        lines = [f"Record {n} of {len(table)}"]
        for col, value in zip(table.columns, row):
            text = _cell(value, 10**9)
            if not text:
                continue
            wrapped = textwrap.wrap(text, value_width) or [""]
            lines.append("  " + col.ljust(label) + wrapped[0])
            lines += [" " * (label + 2) + w for w in wrapped[1:]]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


NARROW = {"figure", "page", "format", "space_group_number", "formula_units_Z"}
WIDE = {"caption", "title", "legend_entries", "image"}


def _xlsx_width(col):
    """Fixed column width in Excel: narrow for numbers, wide for long text."""
    if col in NARROW:
        return 10
    if col in WIDE or col.endswith("_evidence"):
        return 50
    return 30


def write_xlsx(table, path):
    """Save a table as an Excel workbook with fixed column widths, text
    wrapped inside each cell (rows grow to fit), and a frozen header row with
    filter buttons."""
    import math

    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    widths = [_xlsx_width(c) for c in table.columns]
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        table.to_excel(writer, index=False, sheet_name="records")
        ws = writer.sheets["records"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        wrap = Alignment(wrap_text=True, vertical="top")
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for r, row in enumerate(ws.iter_rows(), start=1):
            lines = 1
            for cell, w in zip(row, widths):
                cell.alignment = wrap
                if r == 1:
                    cell.font = Font(bold=True)
                text = "" if cell.value is None else str(cell.value)
                lines = max(lines, math.ceil(len(text) / max(w - 2, 1)))
            ws.row_dimensions[r].height = 15 * lines  # fit the wrapped text


def filter_records(db, args):
    """Records that match all filters given on the command line."""
    hits = db
    if args.material:
        hits = hits[pd.concat([contains(hits[c], args.material) for c in MATERIAL_COLUMNS],
                              axis=1).any(axis=1)]  # fmt: skip
    if args.space_group:
        key = space_group_key(args.space_group)
        hits = hits[
            hits["space_group"]
            .map(lambda v: key in space_group_key(v))
            .astype(bool)
        ]
    if args.crystal:
        hits = hits[contains(hits["crystal_structure"], args.crystal)]
    if args.radiation:
        hits = hits[contains(hits["radiation"], args.radiation)
                    | contains(hits["radiation_wavelength"], args.radiation)]  # fmt: skip
    if args.sample_form:
        hits = hits[contains(hits["sample_form"], args.sample_form)]
    if args.text:
        hits = hits[hits.astype(str).apply(
            lambda col: col.str.contains(args.text, case=False, regex=False)).any(axis=1)]  # fmt: skip
    for field in args.has:
        hits = hits[hits[field].map(is_filled).astype(bool)]
    return hits


def build_parser():
    """Command-line options."""
    p = argparse.ArgumentParser(
        prog="query_xrdreader",
        description="Query XRDreader records (the Zenodo deposit or your own XRDreader runs).",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)  # fmt: skip
    p.add_argument("--data", nargs="+", metavar="FOLDER",
                   default=[os.environ.get("XRDREADER_DEPOSIT", ".")],
                   help="folder(s) to search for records, with their subfolders "
                        "(a deposit folder, a run folder, or a folder of runs); "
                        "default: current folder")  # fmt: skip
    p.add_argument("--material",
                   help="material system, searched in materials, phases, formula, legend, "
                        "caption and title")  # fmt: skip
    p.add_argument("--space-group", help="e.g. Fm-3m, P63mc (any spelling)")
    p.add_argument(
        "--crystal", help="crystal system/structure, e.g. cubic, wurtzite"
    )
    p.add_argument("--radiation", help="e.g. Cu, Mo, synchrotron")
    p.add_argument(
        "--sample-form",
        help="e.g. powder, thin film (newer XRDreader runs only)",
    )
    p.add_argument("--text", help="free text, searched in every column")
    p.add_argument("--has", nargs="+", default=[], metavar="FIELD",
                   help="only records where these fields are filled")  # fmt: skip
    p.add_argument("--show", nargs="+", default=DEFAULT_SHOW, metavar="COLUMN",
                   help="columns to print")  # fmt: skip
    p.add_argument("--width", type=int, default=30, metavar="N",
                   help="maximum width of a printed column (default 30); "
                        "longer text is cut with '…'")  # fmt: skip
    p.add_argument("--list", action="store_true",
                   help="print one block per record, one field per line, "
                        "instead of a table")  # fmt: skip
    p.add_argument("--evidence", action="store_true",
                   help="also print the quote behind each shown metadata value "
                        "(newer XRDreader runs only)")  # fmt: skip
    p.add_argument("--save-csv", metavar="FILE",
                   help="save the matching records as CSV (shown columns first, "
                        "then every other filled column)")  # fmt: skip
    p.add_argument("--save-xlsx", metavar="FILE",
                   help="save the matching records as an Excel file with fixed "
                        "column widths and wrapped text (same columns as "
                        "--save-csv)")  # fmt: skip
    p.add_argument("--export-db", metavar="FILE",
                   help="save the whole database as one CSV and stop")  # fmt: skip
    return p


def main(argv=None):
    """Run a query. Returns 0 on success, 1 if no records were found, and 2
    for an invalid column name or a missing package."""
    # Write UTF-8 so that symbols such as α and Å print on every console and
    # when the output is redirected to a file.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    db = load_database(args.data)
    if db.empty:
        where = ", ".join(str(Path(d).resolve()) for d in args.data)
        print(f"No XRDreader records found under {where}")
        return 1

    if args.export_db:
        db.to_csv(args.export_db, index=False, encoding="utf-8-sig")
        print("Saved database to", args.export_db)
        return 0

    for col in args.has + args.show:
        if col not in db.columns:
            print(
                f"Unknown column {col!r}. Columns: {', '.join(c for c in db.columns if not c.endswith('_evidence'))}"
            )
            return 2
    hits = filter_records(db, args)
    print(
        f"Matches: {len(hits)} records from {hits['publication'].nunique()} publications\n"
    )
    if len(hits):
        show = []
        for col in args.show:
            show.append(col)
            if args.evidence and col in METADATA:
                show.append(f"{col}_evidence")
        screen = shutil.get_terminal_size((120, 24)).columns
        if args.list:
            print(format_records(hits[show], screen - 1))
        else:
            table = format_table(hits[show], args.width)
            print(table)
            if (hits[show].astype(str).map(len) > args.width).any().any():
                print(f"\n(text longer than {args.width} characters is cut "
                      "with '…'; use --width, --list, --save-xlsx or "
                      "--save-csv for the full text)")  # fmt: skip
            if len(table.splitlines()[0]) > screen:
                print("(the table is wider than the terminal; use --list, "
                      "fewer --show columns, a smaller --width or a wider "
                      "window)")  # fmt: skip
    if args.save_csv:
        ordered(hits, args.show).to_csv(
            args.save_csv, index=False, encoding="utf-8-sig"
        )
        print("\nSaved", len(hits), "records to", args.save_csv)
    if args.save_xlsx:
        try:
            write_xlsx(ordered(hits, args.show), args.save_xlsx)
        except ImportError:
            print("--save-xlsx needs openpyxl: pip install openpyxl")
            return 2
        print("\nSaved", len(hits), "records to", args.save_xlsx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
