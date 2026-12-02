"""Write XRDreader output as a CIF file (CifCore 3.3.0 / pdCIF 2.5.0).

Usage::

    python -m diffai.xrdreader.schema.to_cif IN_ROOT OUT_ROOT

``IN_ROOT`` is searched for XRDreader documents: the pipeline's
``<paper>__phase3_validated_FINAL.json`` (written to
``OUT_ROOT/<same path>/<paper>/``, one folder per paper, since a run's
results folder holds several papers) and ``04_phase3_validated_FINAL.json``
(written to ``OUT_ROOT/<same path>/``). Each one is mapped to CIF items
with :mod:`convert_legacy` (see ``README_CIF.md`` written there).

One file per paper, in pdCIF multi-block form:

* ``data_<paper>``            -- the paper (title, DOI, how the file was made)
* ``data_<paper>_figN``       -- one diffraction pattern (figure N):
                                 radiation, wavelength, temperature, scan,
                                 software, profile function, peaks
* ``data_<paper>_figN_Pk``    -- one phase seen in that pattern: name,
                                 formula, cell, space group, density,
                                 database references, atom sites, hkl

Blocks are linked with the dictionary's own identifiers: ``_pd_phase.id``,
``_structure.id``, ``_structure.phase_id``, ``_structure.diffrn_id``,
``_diffrn.id`` and ``_pd_diffractogram.diffrn_id``.

Every data name written is taken from ``cif_fields.json`` (the released
dictionaries); nothing outside the dictionaries is written as a data name.
Values that exist in XRDreader but have no single CIF item stay in the
XRDreader JSON (see convert_legacy 'unassigned'). Where a single-valued
item was reported more than once, the first value is written and the
others are listed in a comment, so nothing is chosen silently.

Two versions of every file are written, with the same data: the main one
with the DDLm names of the cited dictionaries (``_cell.length_a``), and a
copy in ``CIF1_names/`` with the older DDL1 names (``_cell_length_a``) for
programs that only read those (e.g. checkCIF). Items that exist only in
the DDLm dictionaries keep their DDLm name in the copy.
"""

import hashlib
import json
import re
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

from diffai.xrdreader.schema import load_cif_fields
from diffai.xrdreader.schema.convert_legacy import (
    ENRICHED_NAME,
    FINAL_NAME,
    convert_document,
)

NOT_WRITTEN_NAME = "XRDreader_not_written.json"  # log next to the CIF
OUT_NAME = (
    "XRDreader_per_paper.cif"  # whole paper: linked blocks (pdCIF layout)
)
# order of the single-valued items in each block
PHASE_ORDER = (
    "pd_phase_name", "chemical_formula_sum", "chemical_formula_weight",
    "cell_length_a", "cell_length_b", "cell_length_c", "cell_angle_alpha",
    "cell_angle_beta", "cell_angle_gamma", "cell_volume",
    "cell_formula_units_z", "space_group_crystal_system",
    "space_group_it_number", "space_group_name_h_m_alt",
    "exptl_crystal_density_diffrn",
)  # fmt: skip
PATTERN_ORDER = (
    "xrdreader_sample_form", "pd_prep_temperature", "pd_prep_conditions",
    "diffrn_ambient_temperature", "diffrn_ambient_temperature_gt",
    "diffrn_ambient_temperature_lt", "diffrn_ambient_pressure",
    "diffrn_ambient_pressure_gt", "diffrn_ambient_pressure_lt",
    "diffrn_ambient_environment", "diffrn_measurement_device_make",
    "diffrn_source_facility", "diffrn_source_beamline",
    "pd_instr_geometry", "pd_meas_2theta_range_min",
    "pd_meas_2theta_range_max", "pd_meas_2theta_range_inc",
    "computing_structure_refinement", "pd_proc_ls_profile_function",
)  # fmt: skip
# items of the sample / specimen: a block with any of them gets the
# _pd_spec.id / _pd_prep.id links
SAMPLE_ITEMS = (
    "pd_prep_temperature", "pd_prep_conditions", "xrdreader_sample_form",
)  # fmt: skip
# DDL1 name preferred by checkCIF where the DDLm item has no DDL1 alias
DDL1_OVERRIDE = {"diffrn_radiation_wavelength_type": "_diffrn_radiation_type"}

# XRDreader's own items, defined in cif_xrdreader.dic (prefix 'xrdreader').
# They hold what CIF has no item for: figure, legend, sample form, and the
# evidence (paper wording + quote) of each value
# with its evidence, and values that were not written (with the reason).
XRDREADER_DIC = ("cif_xrdreader.dic", "0.3.0")
XRD_CATEGORIES = {
    "xrdreader_record": ("source_file",),
    "xrdreader_figure": ("number", "page", "caption", "material", "curve_of"),
    "xrdreader_sample": ("form",),
    "xrdreader_legend": ("id", "panel", "label", "color", "linestyle"),
    "xrdreader_source_evidence": (
        "id",
        "data_name",
        "as_reported",
        "quote",
        "derived",
    ),
    # values measured by a technique that is not X-ray/neutron diffraction
    # (RHEED, TEM, Raman, ...): never in a standard CIF item
    "xrdreader_other_measurement": (
        "id",
        "quantity",
        "value",
        "unit",
        "method",
        "method_class",
        "note",
        "evidence",
    ),
}
XRD_ITEMS = {
    f"{cat}_{obj}": f"_{cat}.{obj}"
    for cat, objs in XRD_CATEGORIES.items()
    for obj in objs
}
# CIF 1.1 is ASCII: Greek letters and common symbols are written with the
# CIF markup codes (IUCr: \a = alpha, \A = Alpha, ...); the rest is folded
# to ASCII
GREEK = dict(zip("αβχδεφγηικλμνοπθρστυωξψζ", "abcdefghiklmnopqrstuwxyz"))
GREEK.update({k.upper(): v.upper() for k, v in GREEK.items()})
CIF_MARKUP = {
    **{k: "\\" + v for k, v in GREEK.items()},
    "µ": r"\m",  # micro sign, not Greek mu
    "Å": r"\%A", "°": r"\%", "℃": r"\%C", "×": r"\\times",
    "±": "+-", "−": "-", "–": "-", "—": "-", "≈": "~", "’": "'", "‘": "'",
    "“": '"', "”": '"', "·": ".",
}  # fmt: skip


# --------------------------------------------------------------------------
# names and values
# --------------------------------------------------------------------------


@lru_cache(maxsize=2)
def _names(ddl1):
    """schema field -> data name to write."""
    out = {}
    for field, e in load_cif_fields()["fields"].items():
        name = e["cif_name"]
        if ddl1:
            old = [
                a
                for a in e["aliases"]
                if "." not in a and a not in e["deprecated_aliases"]
            ]
            name = DDL1_OVERRIDE.get(field) or (old[0] if old else name)
        out[field] = name
    return out


def name(field, ddl1=False):
    if field in XRD_ITEMS:  # '_xrdreader_figure.number' / DDL1 '_..._number'
        return XRD_ITEMS[field].replace(".", "_") if ddl1 else XRD_ITEMS[field]
    try:
        return _names(ddl1)[field]
    except KeyError:
        raise KeyError(f"{field} is not an item of the CIF dictionaries")


_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾"
_SUPER_RUN = re.compile(f"[{_SUPERSCRIPTS}]+")
_FROM_SUPER = str.maketrans(_SUPERSCRIPTS, "0123456789+-=()")


def ascii_text(text):
    """CIF 1.1 text: markup codes for Greek/units, superscripts as ^...^
    ('10⁻⁶' -> '10^-6^', not '106'), else ASCII fold."""
    text = _SUPER_RUN.sub(
        lambda m: "^" + m.group(0).translate(_FROM_SUPER) + "^", str(text)
    )
    text = "".join(CIF_MARKUP.get(c, c) for c in text)
    text = unicodedata.normalize("NFKD", text)
    return text.encode("ascii", "ignore").decode("ascii")


# bare (unquoted) value: not starting with a CIF delimiter, and no brackets
# or braces anywhere (CIF 2 readers take [ ] { } as list / table markers)
_BARE = re.compile(r"[^\s'\"#$_;\[\]{}][^\s\[\]{}]*")
_RESERVED = re.compile(r"(data_|save_|loop_|global_|stop_)", re.I)


def fmt(value):
    """One CIF value: bare, quoted or a semicolon text field."""
    if value is None:
        return "?"
    if isinstance(value, bool):
        value = "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, int):
        return str(value)
    v = ascii_text(value).strip()
    # '#' after a space is valid inside quotes, but common CIF readers
    # (e.g. pymatgen) cut it off as a comment: write 'card #36-1451' as
    # 'card No.36-1451'
    v = re.sub(r"(?<=\s)#\s*", "No.", v)
    if v == "":
        return "?"
    if (
        "\n" not in v
        and _BARE.fullmatch(v)
        and not _RESERVED.match(v)
        and v not in ("?", ".")
    ):
        return v
    # the delimiter the value does not contain first ("the film's" ->
    # "..."): valid in CIF 1.1 either way, but simpler readers split on it
    if "\n" not in v and "'" not in v:
        return f"'{v}'"
    if "\n" not in v and '"' not in v:
        return f'"{v}"'
    if "\n" not in v and "' " not in v and not v.endswith("'"):
        return f"'{v}'"
    if "\n" not in v and '" ' not in v and not v.endswith('"'):
        return f'"{v}"'
    return "\n;" + v.replace("\n;", "\n ;") + "\n;"


def _slug(text, limit=40):
    s = re.sub(r"[^A-Za-z0-9]+", "_", ascii_text(text)).strip("_")
    return s[:limit].rstrip("_") or "xrdreader"


# evidence that points to a CIF line ('paper.cif: _pd_phase.name ZnO'), as
# from_cif writes for a value read from a CIF: not a quote from the paper
_CIF_POINTER = re.compile(r"^[^\s:][^:]*\.cif: _\S+")


def _paper_quote(evidence):
    """The paper's quote(s) in an evidence text, without the parts that only
    point to a CIF line (so they are not written as a quote, and converting
    the CIF again does not add to them)."""
    if not evidence:
        return evidence
    parts = [p.strip() for p in str(evidence).split(" ... ")]
    return " ... ".join(p for p in parts if not _CIF_POINTER.match(p))


def _values(entry):
    """List of schema values from a field entry (single or list)."""
    items = entry if isinstance(entry, list) else [entry]
    return [v for v in items if isinstance(v, dict) and "value" in v]


# --------------------------------------------------------------------------
# blocks
# --------------------------------------------------------------------------


class Block:
    def __init__(self, code, ddl1):
        self.code, self.ddl1, self.lines = code, ddl1, [f"data_{code}", ""]
        self.written = []  # (field, value) pairs, checked by validate()
        # (data name, text as reported, evidence, derived?)
        self.reported = []

    def section(self, title, write, *args):
        """Run write(self, *args) under a '# ---- title ----' comment line;
        the header is removed again if nothing was written. Comment lines
        are ignored by CIF readers."""
        start = len(self.lines)
        self.lines.append(f"# ---- {title} " + "-" * max(4, 66 - len(title)))
        write(self, *args)
        if len(self.lines) == start + 1:
            self.lines.pop()

    def comment(self, text):
        for line in str(text).splitlines() or [""]:
            self.lines.append("# " + ascii_text(line))

    def item(self, field, value):
        tag = name(field, self.ddl1)
        v = fmt(value)
        self.written.append((field, value))
        if v.startswith("\n"):
            self.lines.append(tag + v)
        else:
            self.lines.append(f"{tag:<40s} {v}")

    def single(self, field, values):
        """A single-valued item; extra reported values become a comment."""
        values = _values(values)
        if not values:
            return
        first = values[0]
        if first["value"] is None:  # e.g. 'room temperature', no number
            self.comment(
                f"{name(field, self.ddl1)}: reported "
                f"'{first['reported']}' without a number"
            )
            return
        # the paper's wording goes on a comment line above the item, not
        # after the value: some readers (ASE) take the rest of the line as
        # part of the value
        reported = ascii_text(first.get("reported")).strip()
        if reported != ascii_text(first["value"]).strip():
            self.lines.append(f"# reported as: {reported}")
        note = str(first.get("note") or "")
        if note.startswith(("derived", "not confirmed")):
            # e.g. an IT number derived from the reported H-M symbol
            self.lines.append(f"# {ascii_text(note)}")
        # with the paper's uncertainty where it gives one: '300(5)'
        self.item(field, first.get("cif_value") or first["value"])
        self.reported.append(
            (
                name(field, self.ddl1),
                first.get("reported"),
                (first.get("evidence") or {}).get("text"),
                note.startswith("derived"),
            )
        )
        for extra in values[1:]:
            self.comment(
                f"  also reported for this item: " f"{extra['reported']}"
            )
            self.reported.append(
                (
                    name(field, self.ddl1),
                    extra.get("reported"),
                    (extra.get("evidence") or {}).get("text"),
                    str(extra.get("note") or "").startswith("derived"),
                )
            )

    @staticmethod
    def _one_line(text, limit=300):
        """Free text for a loop value: one line, at most `limit` chars."""
        if text in (None, ""):
            return None
        return " ".join(str(text).split())[:limit]

    def xrdreader_loops(self, fig=None):
        """XRDreader items at the end of a block: the figure's legend
        (pattern blocks) and, for every value written, the paper's wording
        and the quote it was taken from (all blocks)."""
        if fig is not None:
            legend = fig.get("xrdreader", {}).get("legend") or []
            self.loop(
                [
                    f"xrdreader_legend_{o}"
                    for o in XRD_CATEGORIES["xrdreader_legend"]
                ],
                [
                    [
                        i,
                        e.get("panel"),
                        e.get("label"),
                        e.get("color"),
                        e.get("linestyle"),
                    ]
                    for i, e in enumerate(legend, 1)
                ],
            )
        self.loop(
            [
                f"xrdreader_source_evidence_{o}"
                for o in XRD_CATEGORIES["xrdreader_source_evidence"]
            ],
            [
                [
                    i,
                    tag,
                    self._one_line(rep),
                    self._one_line(_paper_quote(ev)),
                    "yes" if derived else "no",
                ]
                for i, (tag, rep, ev, derived) in enumerate(self.reported, 1)
            ],
        )

    def other_measurements(self, doc):
        """Non-XRD values of the paper (RHEED, TEM, Raman, ...), with their
        method: written only here, never in a standard CIF item, so they
        are not read as values of the XRD pattern."""
        rows = [
            [
                i,
                self._one_line(e.get("quantity")),
                self._one_line(e.get("value")),
                self._one_line(e.get("unit")),
                self._one_line(e.get("method")),
                self._one_line(e.get("method_class")),
                self._one_line(e.get("note")),
                self._one_line(e.get("evidence_span")),
            ]
            for i, e in enumerate(doc.get("other_measurements") or [], 1)
        ]
        self.loop(
            [
                f"xrdreader_other_measurement_{o}"
                for o in XRD_CATEGORIES["xrdreader_other_measurement"]
            ],
            rows,
        )

    def loop(self, fields, rows, row_comments=None):
        if not rows:
            return
        self.lines.append("loop_")
        for f in fields:
            self.lines.append(" " + name(f, self.ddl1))
        for i, row in enumerate(rows):
            self.written.extend(zip(fields, row))
            vals = [fmt(v) for v in row]
            # a semicolon text field must start and end on its own line
            line, out = "", []
            for v in vals:
                if v.startswith("\n"):
                    out.append(" " + line.strip())
                    out.append(v.strip("\n"))
                    line = ""
                else:
                    line += "  " + v
            comment = (
                row_comments[i] if row_comments and row_comments[i] else None
            )
            if line.strip():
                out.append(" " + line.strip())
            out = [o for o in out if o.strip()]
            if comment:  # on its own line above the row (see single())
                out.insert(0, " # " + ascii_text(comment))
            self.lines.extend(out)

    def text(self):
        return "\n".join(self.lines).rstrip() + "\n"


def _phase_block(code, sec, pid, diffrn_id, ddl1):
    b = Block(code, ddl1)
    b.item("pd_phase_id", pid)
    b.item("structure_id", pid)
    b.item("structure_phase_id", pid)
    b.item("structure_diffrn_id", diffrn_id)
    b.section("phase (standard CIF)", _phase_items, sec, pid)
    b.section(
        "XRDreader items: values as reported (cif_xrdreader.dic)",
        Block.xrdreader_loops,
    )
    return b


def _phase_items(b, sec, pid):
    """Phase items: name, formula, cell, space group, density, database
    references, atom sites and reflections."""
    if sec.get("note"):
        b.comment(sec["note"])
    for field in PHASE_ORDER:
        if field in sec:
            b.single(field, sec[field])
    refs = _values(sec.get("database_related", []))
    b.loop(["database_related_id", "database_related_database_id",
            "database_related_entry_code"],
           [[i, r["value"]["database_id"], r["value"]["entry_code"]]
            for i, r in enumerate(refs, 1)],
           [r["reported"] for r in refs])  # fmt: skip
    # symmetry operations, when the record has them (read from a CIF):
    # they fix the setting of the space group (e.g. origin choice 2)
    ops = sec.get("symops") or []
    b.loop(["space_group_symop_id", "space_group_symop_operation_xyz"],
           [[i, op] for i, op in enumerate(ops, 1)])  # fmt: skip
    sites = sec.get("atom_sites", [])
    # element and occupancy columns only when some site has them
    more = [k for k in ("atom_site_type_symbol", "atom_site_occupancy")
            if any(s.get(k) for s in sites)]  # fmt: skip
    b.loop(["atom_site_label", "atom_site_wyckoff_symbol",
            "atom_site_site_symmetry_multiplicity", "atom_site_fract_x",
            "atom_site_fract_y", "atom_site_fract_z", *more],
           [[s.get("atom_site_label") or f"site{i}",
             s.get("atom_site_wyckoff_symbol"),
             s.get("atom_site_site_symmetry_multiplicity"),
             s.get("atom_site_fract_x"), s.get("atom_site_fract_y"),
             s.get("atom_site_fract_z"), *[s.get(k) for k in more]]
            for i, s in enumerate(sites, 1)],
           [None if s.get("atom_site_label") else
            f"label not reported; site from '{s['reported']}'"
            for s in sites])  # fmt: skip
    refl = sec.get("reflections", [])
    b.loop(["refln_index_h", "refln_index_k", "refln_index_l",
            "pd_refln_phase_id"],
           [[r["refln_index_h"], r["refln_index_k"], r["refln_index_l"],
             pid] for r in refl])  # fmt: skip


def _phase_with_id(b, sec, code):
    b.item("pd_phase_id", code)
    _phase_items(b, sec, code)


def _figure_items(b, fig):
    """XRDreader figure items: number, page, caption, plotted material."""
    x = fig.get("xrdreader", {})
    for obj, key in (
        ("number", "figure_number"),
        ("page", "page"),
        ("caption", "caption"),
        ("material", "plotted_material"),
        ("curve_of", "curve_of"),
    ):
        if x.get(key) not in (None, ""):
            b.item(f"xrdreader_figure_{obj}", x[key])


def _pattern_block(code, fig, diffrn_id, ddl1):
    b = Block(code, ddl1)
    b.item("pd_diffractogram_id", code)
    b.item("pd_diffractogram_diffrn_id", diffrn_id)
    b.item("diffrn_id", diffrn_id)
    whole = fig.get("xrdreader", {}).get("curve_of")
    if whole:
        b.comment(
            f"one curve of the figure in block {whole}; its phases, peaks "
            "and legend are given for the figure as a whole, there"
        )
    sample = fig.get("sample", {})
    if any(k in sample for k in SAMPLE_ITEMS):
        # pdCIF links: the pattern was collected from a specimen
        # (_pd_spec.id), taken from a sample (_pd_prep.id)
        b.item("pd_diffractogram_spec_id", f"{code}_spec")
        b.item("pd_spec_id", f"{code}_spec")
        b.item("pd_spec_prep_id", f"{code}_prep")
        b.item("pd_prep_id", f"{code}_prep")
    b.section("figure (XRDreader items)", _figure_items, fig)
    b.section(
        "measurement (standard CIF, powder dictionary)", _pattern_items, fig
    )
    b.section(
        "XRDreader items: legend, values not written, values as "
        "reported (cif_xrdreader.dic)",
        Block.xrdreader_loops,
        fig,
    )
    return b


def _pattern_items(b, fig, only_phase=None):
    """Measurement items of one diffraction pattern (figure): temperature,
    scan, software, profile, wavelengths and peaks (peaks of one phase only
    when only_phase is given)."""
    items = {**fig.get("sample", {}), **fig.get("document", {}),
             **fig.get("measurement", {})}  # fmt: skip
    peaks = []
    for sec in fig.get("phases", []):  # pattern items stored with phases
        if only_phase is not None and sec["pd_phase_id"] != only_phase:
            continue
        for field in ("pd_proc_ls_profile_function",):
            if field in sec and field not in items:
                items[field] = sec[field]
        for v in _values(sec.get("pd_peak_2theta_maximum", [])):
            peaks.append((v["value"], None, sec["pd_phase_id"], v))
        for v in _values(sec.get("pd_peak_width_2theta", [])):
            peaks.append((None, v["value"], sec["pd_phase_id"], v))
    for field in PATTERN_ORDER:
        if field in items:
            b.single(field, items[field])
    waves = _values(items.get("diffrn_radiation_wavelength_value", []))
    kind = _values(items.get("diffrn_radiation_wavelength_type", []))
    if waves or kind:
        ktype = kind[0]["value"] if kind else None
        if waves:
            rows = [
                [i, w["value"], w.get("wavelength_type") or ktype]
                for i, w in enumerate(waves, 1)
            ]
            notes = []
            for w in waves:
                note = str(w.get("note") or "")
                derived = note.startswith("derived")
                # e.g. 'derived from 17.5 keV (λ = hc/E)'
                notes.append(w["reported"] + (f"; {note}" if derived else ""))
                b.reported.append(
                    (
                        name("diffrn_radiation_wavelength_value", b.ddl1),
                        w.get("reported"),
                        (w.get("evidence") or {}).get("text"),
                        derived,
                    )
                )
        else:
            rows, notes = [[1, None, ktype]], [kind[0]["reported"]]
        if not b.ddl1:  # DDLm: the type belongs to each wavelength row
            b.loop(
                [
                    "diffrn_radiation_wavelength_id",
                    "diffrn_radiation_wavelength_value",
                    "diffrn_radiation_wavelength_type",
                ],
                rows,
                notes,
            )
        else:
            # DDL1 has no type per wavelength; its _diffrn_radiation_type is
            # one value for the experiment and may not be looped: write it
            # once, and only the wavelengths in the loop
            types = list(dict.fromkeys(r[2] for r in rows if r[2]))
            if types:
                b.item("diffrn_radiation_wavelength_type", types[0])
                if len(types) > 1:
                    b.comment(
                        "also reported (one radiation type per wavelength "
                        "in the DDLm file): " + "; ".join(types[1:])
                    )
            if any(r[1] is not None for r in rows):
                b.loop(
                    [
                        "diffrn_radiation_wavelength_id",
                        "diffrn_radiation_wavelength_value",
                    ],
                    [r[:2] for r in rows],
                    notes,
                )
    # the phase a peak belongs to, by name; peaks of no named phase get none
    names = {
        sec["pd_phase_id"]: (sec.get("pd_phase_name") or {}).get("value")
        for sec in fig.get("phases", [])
    }

    def peak_note(p):
        phase = names.get(p[2])
        reported = f"reported: {p[3]['reported']}"
        return f"{phase}; {reported}" if phase else reported

    b.loop(
        ["pd_peak_id", "pd_peak_2theta_maximum", "pd_peak_width_2theta"],
        [[i, p[0], p[1]] for i, p in enumerate(peaks, 1)],
        [peak_note(p) for p in peaks],
    )


CREATION = "XRDreader: text extraction from the published paper"


def _head_items(b, doc, code, source_file=None):
    """Paper items and the dictionaries the file conforms to."""
    meta = doc.get("xrdreader", {})
    b.comment("Written by XRDreader from the text of a published paper.")
    b.comment(
        "Values are as reported by the authors (not refined by " "XRDreader)."
    )
    b.lines.append("# ---- publication (standard CIF) " + "-" * 33)
    dics = [*doc["schema"]["cif_dictionaries"].items(), XRDREADER_DIC]
    b.loop(
        ["audit_conform_dict_name", "audit_conform_dict_version"],
        [[k, v] for k, v in dics],
    )
    b.item("audit_block_code", code)
    b.item("audit_creation_method", CREATION)
    if meta.get("title"):
        b.item("publ_section_title", meta["title"])
    doi = meta.get("published_doi") or meta.get("doi")
    if doi:
        b.item("journal_paper_doi", doi)
    if source_file or meta.get("pdf"):
        # the PDF file name only (not the folder it was read from)
        name = re.split(r"[\\/]", str(source_file or meta.get("pdf")))[-1]
        b.item("xrdreader_record_source_file", name)


def _split_by_temperature(fig):
    """[(suffix, fig)]: one entry per measurement temperature, and per
    sample when the figure shows samples prepared at different
    temperatures.

    _diffrn and _pd_prep are Set categories (one measurement / one sample
    per block), so a figure with patterns at several temperatures (e.g.
    100 K and 320 K), or of samples annealed at 500, 600 and 700 °C, becomes
    one pattern block per temperature / sample."""
    out = []
    for sfx, part in _split_by_measurement_temperature(fig):
        out += [(sfx + s2, p2) for s2, p2 in _split_by_sample(part)]
    return out


def _split_by_sample(fig):
    """One entry per preparation temperature the converter marked as a
    separate sample (the caption / legend names each one)."""
    sample = fig.get("sample", {})
    preps = _values(sample.get("pd_prep_temperature", []))
    if len(preps) < 2 or not all(p.get("one_block_per_value") for p in preps):
        return [("", fig)]
    return [
        (
            "_prep" + _slug(format(float(p["value"]), "g"), 10) + "K",
            dict(fig, sample=dict(sample, pd_prep_temperature=[p])),
        )
        for p in preps
    ]


def _split_by_measurement_temperature(fig):
    temps = _values(
        fig.get("measurement", {}).get("diffrn_ambient_temperature", [])
    )
    distinct = []
    for t in temps:
        if t["value"] not in [d["value"] for d in distinct]:
            distinct.append(t)
    if len(distinct) < 2:
        return [("", fig)]
    out = []
    for t in distinct:
        meas = dict(fig["measurement"], diffrn_ambient_temperature=[t])
        v = t["value"]
        sfx = (
            "_RT"
            if v is None
            else "_" + _slug(format(float(v), "g"), 10) + "K"
        )
        out.append((sfx, dict(fig, measurement=meas)))
    return out


def _figure_codes(doc, paper):
    """(block code, figure) for every pattern block, codes unique in the
    file.

    A figure with several curves (temperatures or samples) gives one block
    for the figure as a whole, with what is only known per figure (phases,
    peaks, legend), and one block per curve with that curve's own value.
    Copying the phases into every curve block would claim each curve shows
    every phase, which the record does not say."""
    seen = set()

    def unique(base):
        code, k = base, 1
        while code in seen:
            k += 1
            code = f"{base}_{k}"
        seen.add(code)
        return code

    for whole in doc.get("figures", []):
        x = whole.get("xrdreader", {})
        base = (
            f"{paper}_doc"
            if x.get("document_level")
            else f"{paper}_fig{_slug(str(x.get('figure_number')), 10)}"
        )
        parts = _split_by_temperature(whole)
        if len(parts) == 1:
            yield unique(base), whole
            continue
        fcode = unique(base)
        yield fcode, _whole_figure(whole)
        for sfx, part in parts:
            yield unique(base + sfx), _one_curve(part, fcode)


def _whole_figure(fig):
    """The figure-level block of a split figure: everything but the values
    that differ between its curves."""
    meas = dict(fig.get("measurement", {}))
    sample = dict(fig.get("sample", {}))
    for sec, field in ((meas, "diffrn_ambient_temperature"),
                       (sample, "pd_prep_temperature")):  # fmt: skip
        if len({v["value"] for v in _values(sec.get(field, []))}) > 1:
            sec.pop(field)  # differs between curves: in the curve blocks
    return dict(fig, measurement=meas, sample=sample)


def _one_curve(part, figure_code):
    """One curve of a split figure: its own temperature / sample and the
    setup shared by all curves; no phases, peaks or legend (those are in
    the figure block)."""
    x = {
        k: v
        for k, v in part.get("xrdreader", {}).items()
        if k not in ("caption", "legend", "curve_labels")
    }
    return dict(part, phases=[], xrdreader={**x, "curve_of": figure_code})


def _paper_code(doc, limit=20):
    """Block-name prefix for a paper: the title's first words, and a short
    hash when the title is cut, so codes stay short but unique
    ('International_3f9a1c' rather than 40 characters of title)."""
    meta = doc.get("xrdreader", {})
    title = meta.get("title") or meta.get("pdf") or "xrdreader"
    full = _slug(title, 1000)
    if len(full) <= limit:
        return full
    short = ""
    for word in full.split("_"):
        if short and len(short) + 1 + len(word) > limit:
            break
        short = f"{short}_{word}" if short else word[:limit]
    # DOI and PDF name too: some papers share a (wrongly read) title. The
    # file name only, not its folder: a CIF keeps just the name
    pdf = re.split(r"[\\/]", str(meta.get("pdf") or ""))[-1]
    key = "|".join(
        [str(meta.get(k) or "") for k in ("doi", "published_doi")] + [pdf]
    )
    # the ASCII slug, not the title: a CIF title is ASCII and must give
    # the same code when read back
    digest = hashlib.sha1(f"{key}|{full}".encode()).hexdigest()[:6]
    return f"{short}_{digest}"


def _check(blocks):
    problems = validate(blocks)
    if problems:
        raise ValueError(
            "values not valid for the CIF dictionaries:\n"
            + "\n".join(problems)
        )


def document_to_cif(doc, ddl1=False):
    """Per-publication CIF: one file, one block for the paper, one per
    figure (diffraction pattern) and one per phase, linked by the
    multiblock dictionary's IDs."""
    paper = _paper_code(doc)
    head = Block(paper, ddl1)
    _head_items(head, doc, paper)
    head.section(
        "measured by other techniques, not X-ray diffraction "
        "(cif_xrdreader.dic)",
        Block.other_measurements,
        doc,
    )
    blocks = [head]
    for fcode, fig in _figure_codes(doc, paper):
        diffrn_id = f"{fcode}_D"
        blocks.append(_pattern_block(fcode, fig, diffrn_id, ddl1))
        for sec in fig.get("phases", []):
            pid = f"{fcode}_{sec['pd_phase_id']}"
            blocks.append(_phase_block(pid, sec, pid, diffrn_id, ddl1))
    blocks += _unlinked_blocks(doc, paper, ddl1)
    _check(blocks)
    return "\n".join(["#\\#CIF_1.1", ""] + [b.text() for b in blocks])


def _unlinked_blocks(doc, paper, ddl1):
    """One measurement block per paper-level setup the paper does not tie to
    a figure (Cu10Sn3: a D8 ADVANCE and a D8 Discover): its own _diffrn.id,
    and no pattern points to it, because the paper does not say which figure
    each was used for."""
    blocks = []
    for i, e in enumerate(doc.get("unlinked_measurements") or [], 1):
        code = f"{paper}_doc_D{i}"
        b = Block(code, ddl1)
        b.item("diffrn_id", code)
        b.comment(
            "measurement conditions the paper reports without saying which "
            "figure they belong to: no pattern block links to this block"
        )
        b.single(e["field"], [e["value"]])
        b.section(
            "values as reported (cif_xrdreader.dic)", Block.xrdreader_loops
        )
        blocks.append(b)
    return blocks


def _figure_other(doc, fig):
    """The non-XRD rows of one figure (their note starts with 'Fig. N'),
    for its per-phase file; the paper's own rows are in the per-paper
    file only, not repeated in every phase."""
    num = (fig.get("xrdreader") or {}).get("figure_number")
    tag = f"Fig. {num}"
    rows = [
        e
        for e in doc.get("other_measurements") or []
        if re.match(rf"{re.escape(tag)}(?:;|$)", str(e.get("note") or ""))
    ]
    return {"other_measurements": rows}


def document_to_split_cifs(doc, ddl1=False):
    """Per-phase CIFs: one ordinary single-block file per phase of each
    figure (or per figure, if it has no phase), holding the paper, the
    measurement of that pattern and the phase. Returns
    [(file stem, text)], e.g. ('fig6_P0', ...)."""
    paper = _paper_code(doc)
    out = []
    for fcode, fig in _figure_codes(doc, paper):
        for sec in fig.get("phases") or [None]:
            code = f"{fcode}_{sec['pd_phase_id']}" if sec else fcode
            b = Block(code, ddl1)
            _head_items(b, doc, code)
            b.section("figure (XRDreader items)", _figure_items, fig)
            b.section(
                "measurement (standard CIF, powder dictionary)",
                _pattern_items,
                fig,
                sec["pd_phase_id"] if sec else None,
            )
            if sec:
                b.section("phase (standard CIF)", _phase_with_id, sec, code)
            b.section(
                "XRDreader items: legend, values not written, values "
                "as reported (cif_xrdreader.dic)",
                Block.xrdreader_loops,
                fig,
            )
            b.section(
                "measured by other techniques, not X-ray diffraction "
                "(cif_xrdreader.dic)",
                Block.other_measurements,
                _figure_other(doc, fig),
            )
            _check([b])
            # file name without the paper part (already the folder name)
            out.append((code[len(paper) + 1 :], "#\\#CIF_1.1\n\n" + b.text()))
    return out


_NUMBER = re.compile(r"-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?(\(\d+\))?")


def validate(blocks):
    """Check written values against the dictionaries: numeric type,
    integer type, enumeration and range. Returns a list of problems."""
    fields = load_cif_fields()["fields"]
    problems = []
    for b in blocks:
        for field, value in b.written:
            if value is None or field in XRD_ITEMS:  # own items: free text
                continue
            e, v = fields[field], str(value)
            cont = e.get("contents")
            where = f"{b.code}: {e['cif_name']} = {v!r}"
            if cont in ("Real", "Integer", "Count", "Index"):
                if not _NUMBER.fullmatch(v):
                    problems.append(f"{where} is not a number")
                    continue
                if cont != "Real" and not re.fullmatch(r"-?\d+", v):
                    problems.append(f"{where} is not an integer")
                rng = e.get("range") or ""
                if ":" in rng:
                    lo, hi = rng.split(":")
                    x = float(re.sub(r"\(\d+\)", "", v))
                    if (lo and x < float(lo)) or (hi and x > float(hi)):
                        problems.append(f"{where} is outside {rng}")
            if e.get("enumeration") and v not in e["enumeration"]:
                problems.append(f"{where} is not an allowed value")
    return problems


def legacy_to_cif(final, enriched=None, ddl1=False):
    """CIF text straight from an XRDreader FINAL document."""
    return document_to_cif(convert_document(final, enriched), ddl1)


def check_names(cif_text):
    """Data names in cif_text that are in neither the IUCr dictionaries
    nor cif_xrdreader.dic."""
    known = set(load_cif_fields()["name_index"]) | {
        n.lower() for v in XRD_ITEMS.values() for n in (v, v.replace(".", "_"))
    }
    tags = re.findall(r"^\s*(_\S+)", cif_text, re.M)
    return sorted({t for t in tags if t.lower() not in known})


# --------------------------------------------------------------------------
# folders
# --------------------------------------------------------------------------


SPLIT_DIR = "XRDreader_per_phase"  # one single-block CIF per phase


CIF1_DIR = "CIF1_names"  # same files with DDL1 names
README_NAME = "README_CIF.md"
README = """# XRDreader CIF files

Each paper's XRDreader output is written as CIF in two versions. Both hold
exactly the same data; only the data names differ.

| File | Data names | Use it for |
|---|---|---|
| `{per_paper}` (+ `{per_phase}/`) | DDLm, e.g. `_cell.length_a` | The main version. These are the names of the current IUCr dictionaries (coreCIF 3.3.0, pdCIF 2.5.0, core multiblock 1.1.0) that the files are mapped to. |
| `{cif1}/{per_paper}` (+ `{cif1}/{per_phase}/`) | DDL1, e.g. `_cell_length_a` | Programs that only read the older names, e.g. IUCr checkCIF, which reports "data names not supported" for DDLm names and then skips its structural checks. |

Why two versions: DDLm is the current dictionary language and the only one
that defines every item used here. Many programs still read only the DDL1
names. Writing both, each as a complete file, avoids mixing the two styles in
the main file.

Items with no DDL1 name keep their DDLm name in the `{cif1}` copy:
{ddlm_only}

Items starting with `_xrdreader_` are defined in XRDreader's own dictionary,
`cif_xrdreader.dic` (listed in each file's `_audit_conform` loop): sample form,
source PDF, figure, legend, and the source evidence for every value.

- `_xrdreader_source_evidence`: for each written value, the data name, the
  value as the paper reports it, the paper's quote, and `derived`: `yes` when
  XRDreader derived the value instead of the paper stating it, `no`
  otherwise. Two values are derived: the IT number from a reported
  Hermann-Mauguin symbol (comment `# derived from the space-group symbol`),
  and an X-ray wavelength from a reported photon energy when the paper gives
  no wavelength (λ = hc/E; comment `# derived from 17.5 keV (λ = hc/E)`).
- Limits: a measurement temperature or pressure reported as a limit ('below
  7 K', '< 10^-6^ Torr') is written to the bound items
  `_diffrn.ambient_temperature_lt` / `_gt` and `_diffrn.ambient_pressure_lt` /
  `_gt`. A range ('300-10 K') is not written: it is usually a series of
  patterns.
- Superscripts in text are written as `^...^` (`10^-6^`, `cm^-1^`).
- `_xrdreader_other_measurement`: structural values the paper reports from a
  technique other than X-ray or neutron diffraction (RHEED, LEED, SAED, TEM,
  Raman, ...), with the quantity, value, unit, method, `method_class`
  (`surface_diffraction`, `electron_diffraction`, `spectroscopy`, `imaging`,
  `other`), note and quote. They are not values of the diffraction pattern and
  are never written to standard items such as `_cell`. The per-paper file has
  all of them; a per-phase file has only its figure's.

## Blocks and IDs

The per-paper file has one block for the paper, one pattern block per figure
and one phase block per phase. The IDs are labels XRDreader makes (the IUCr
dictionaries call them arbitrary labels); they carry no information about the
material, only which blocks belong together:

| ID | Labels | Example |
|---|---|---|
| `_pd_diffractogram.id` | the pattern (figure) | `Paper_fig3` |
| `_diffrn.id` (suffix `_D`) | its measurement conditions | `Paper_fig3_D` |
| `_pd_spec.id` (suffix `_spec`) | the specimen measured | `Paper_fig3_spec` |
| `_pd_prep.id` (suffix `_prep`) | the sample it was taken from | `Paper_fig3_prep` |
| `_pd_phase.id` (suffix `_P0`, `_P1`, ...) | a phase in the pattern; `P0` holds values not tied to a named phase | `Paper_fig3_P1` |

Links follow pdCIF: pattern `_pd_diffractogram.spec_id` -> specimen
`_pd_spec.id`; specimen `_pd_spec.prep_id` -> sample `_pd_prep.id`; phase
`_structure.diffrn_id` -> measurement `_diffrn.id`. Each pattern gets its own
specimen and sample IDs: a paper rarely says which figures share a sample.

## One value per block

Items such as `_diffrn.ambient_temperature`, `_pd_prep.temperature`,
`_diffrn_measurement.device_make` or `_space_group.crystal_system` belong to
Set categories: the IUCr dictionaries allow one value per data block. Several
values are therefore written as the dictionaries intend:

- Several measurement temperatures: one pattern block per temperature
  (`Paper_fig1_100K`, `Paper_fig1_300K`).
- Preparation temperatures the caption or legend names as separate samples
  ('annealed at 500, 600 and 700 °C'): one pattern block per sample
  (`Paper_fig3_prep773_15K`; the temperature in K, `.` written `_`).
- Several preparation steps of one sample (dried at 300 °C, annealed at
  500 °C): all steps in the text item `_pd_prep.conditions`; no single
  `_pd_prep.temperature` is chosen.
- A value not tied to a named phase that names its phase in brackets
  ('bcc (Mo)', 'hcp (Re)'): written in that phase's block.
- Several refinement programs: one text value (`EXPGUI, PDFgui`).
- Several paper-level setups the paper does not tie to a figure (a D8
  ADVANCE for some patterns and a D8 Discover for others): one measurement
  block each (`Paper_doc_D1`, `Paper_doc_D2`, own `_diffrn.id`); no pattern
  block links to them, because the paper does not say which figure used which.
- Any other item with several different values for one pattern or phase (two
  diffractometers, two sample forms, several space groups of unnamed phases):
  not written, because the values are not linked to separate blocks; listed in
  `{not_written}` with the reason.

Repeats of the same value are written once.

`{not_written}` (not a CIF file) lists values XRDreader extracted but did not
write to any CIF item, with the reason, for checking.

checkCIF alerts about missing atom coordinates, symmetry operators or bond
geometry are expected: the source papers rarely report them, and XRDreader
writes only values reported in the paper.
"""


def write_both(final_path, out_dir):
    """Write, for one XRDreader document, the per-paper CIF and one CIF per
    phase, each in two versions (DDLm names, and DDL1 names in CIF1_names/),
    plus the values-not-written log and README_CIF.md. Returns the number of
    per-phase files."""
    final_path, out_dir = Path(final_path), Path(out_dir)
    final = json.loads(final_path.read_text(encoding="utf-8"))
    enr = final_path.with_name(ENRICHED_NAME)
    if final_path.name.endswith(PIPELINE_SUFFIX):
        # a pipeline run folder: '<paper>__phase2_enriched.json' next to it
        paper = final_path.name[: -len(PIPELINE_SUFFIX)]
        enr = final_path.with_name(paper + "__phase2_enriched.json")
    enriched = (
        json.loads(enr.read_text(encoding="utf-8")) if enr.exists() else None
    )
    doc = convert_document(final, enriched)
    ddlm_only = set()
    n_split = 0
    for ddl1, folder in ((False, out_dir), (True, out_dir / CIF1_DIR)):
        texts = [("", document_to_cif(doc, ddl1))]
        texts += document_to_split_cifs(doc, ddl1)
        for code, text in texts:
            bad = check_names(text)
            if bad:
                raise ValueError(f"{final_path}: unknown data names {bad}")
            if ddl1:
                ddlm_only |= {
                    t
                    for t in re.findall(r"^\s*(_\S+)", text, re.M)
                    if "." in t and not t.startswith("_xrdreader")
                }
        folder.mkdir(parents=True, exist_ok=True)
        (folder / OUT_NAME).write_text(texts[0][1], encoding="ascii")
        if len(texts) > 1:
            (folder / SPLIT_DIR).mkdir(exist_ok=True)
            for code, text in texts[1:]:
                (folder / SPLIT_DIR / f"{code}.cif").write_text(
                    text, encoding="ascii"
                )
        n_split = len(texts) - 1
    # values extracted but not written to any CIF item, with the reason
    # (for checking XRDreader; not part of the CIF)
    skipped = {
        f"Fig. {fig.get('xrdreader', {}).get('figure_number')}": fig[
            "unassigned"
        ]
        for fig in doc.get("figures", [])
        if fig.get("unassigned")
    }
    (out_dir / NOT_WRITTEN_NAME).write_text(
        json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / README_NAME).write_text(
        README.format(
            per_paper=OUT_NAME,
            per_phase=SPLIT_DIR,
            cif1=CIF1_DIR,
            not_written=NOT_WRITTEN_NAME,
            ddlm_only="\n".join(f"- `{t}`" for t in sorted(ddlm_only))
            or "- none",
        ),
        encoding="utf-8",
    )
    return n_split


# the name Step III gives its output (one per paper)
PIPELINE_SUFFIX = "__phase3_validated_FINAL.json"


def convert_tree(in_root, out_root):
    in_root, out_root = Path(in_root), Path(out_root)
    n = 0
    for final_path in sorted(in_root.rglob(FINAL_NAME)):
        write_both(
            final_path, out_root / final_path.parent.relative_to(in_root)
        )
        n += 1
    # the pipeline's own name: several papers in one results folder
    for final_path in sorted(in_root.rglob("*" + PIPELINE_SUFFIX)):
        paper = final_path.name[: -len(PIPELINE_SUFFIX)]
        write_both(
            final_path,
            out_root / final_path.parent.relative_to(in_root) / paper,
        )
        n += 1
    return n


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = [
        a for a in argv if a != "--ddl1"
    ]  # both versions are always written
    if len(args) != 2:
        print(__doc__)
        return 1
    n = convert_tree(args[0], args[1])
    print(f"{n} CIF files written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
