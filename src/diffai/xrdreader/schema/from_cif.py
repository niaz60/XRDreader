"""Read a CIF file into an XRDreader document (the reverse of ``to_cif``).

Usage::

    python -m diffai.xrdreader.schema.from_cif INPUT.cif OUTPUT.json

Works for any CIF 1.1 / CIF 2.0 file with DDL1 (``_cell_length_a``) or DDLm
(``_cell.length_a``) names, e.g. a COD or ICSD entry or a CIF written by
XRDreader itself.

* The result has the format of the pipeline's
  ``04_phase3_validated_FINAL.json`` (same keys, same order).
* A CIF written by XRDreader is read back into its figures (pattern blocks,
  with the phase blocks linked to them, legend and figure details). Any other
  CIF (COD, ICSD, ...) has no published figure: each data block is one
  document with all values at the document level (``methods``) and
  ``figures`` empty; nothing is placed in an invented figure.
* Every item of Tables 1 and 2 (field_map.json and cif_xrdreader.dic) goes
  to its XRDreader field. Atom sites without a Wyckoff letter are kept as
  ``label (x, y, z)``.
* Items are mapped with the same table as the CIF export
  (``field_map.json``, read backwards). Values are kept as written, with
  their standard uncertainty and the CIF unit (e.g. ``8.1680(17) Å``).
* Only what the file states: a value is never derived or completed.
* A second file, ``<output>__cif_import_log.json``, holds what is not part of
  the XRDreader format: the CIF item each field was read from (evidence), and
  every item with no XRDreader field (refinement statistics, symmetry
  operators, displacement parameters, ...), unchanged, so nothing is lost.
"""

import json
import re
import sys
from pathlib import Path

from diffai.xrdreader.condition_fields import (
    CONDITION_FIELDS,
    NUMERIC_FIELDS,
    coerce,
)
from diffai.xrdreader.condition_fields import joined as _joined
from diffai.xrdreader.schema import load_cif_fields
from diffai.xrdreader.schema.convert_legacy import _kelvin, formula_sum
from diffai.xrdreader.schema.to_cif import GREEK, XRD_CATEGORIES

# --------------------------------------------------------------------------
# a small CIF reader (CIF 1.1 and the CIF 2.0 subset used by data files)
# --------------------------------------------------------------------------

_TOKEN = re.compile(
    r"""(?P<semi>^;[^\n]*\n(?:.*?\n)*?;)(?=\s|$)     # ;text field;
      | (?P<q3>'''.*?'''|\"\"\".*?\"\"\")          # CIF2 triple quotes
      | (?P<q>'(?:[^'\n]|'(?=\S))*'(?=\s|$)       # quoted string: a
             |"(?:[^"\n]|"(?=\S))*"(?=\s|$))       # quote ends it only
                                                    # before white space
      | (?P<comment>\#[^\n]*)
      | (?P<word>[^\s]+)""",
    re.M | re.S | re.X,
)


def _tokens(text):
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        s = m.group(kind)
        if kind == "comment":
            continue
        if kind == "semi":
            yield "value", s[1:-1].strip("\n").strip()
        elif kind == "q3":
            yield "value", s[3:-3]
        elif kind == "q":
            yield "value", s[1:-1]
        else:
            low = s.lower()
            if low.startswith("data_"):
                yield "block", s[5:]
            elif low == "loop_":
                yield "loop", s
            elif s.startswith("_"):
                yield "tag", s
            else:
                yield "value", s


def parse_cif(text):
    """[{'name', 'items': {tag: value}, 'loops': [{'tags', 'rows'}]}]."""
    blocks, block = [], None
    toks = list(_tokens(text))
    i = 0
    while i < len(toks):
        kind, s = toks[i]
        if kind == "block":
            block = {"name": s, "items": {}, "loops": []}
            blocks.append(block)
            i += 1
        elif kind == "loop" and block is not None:
            i += 1
            tags = []
            while i < len(toks) and toks[i][0] == "tag":
                tags.append(toks[i][1])
                i += 1
            vals = []
            while i < len(toks) and toks[i][0] == "value":
                vals.append(toks[i][1])
                i += 1
            n = len(tags) or 1
            rows = [vals[j : j + n] for j in range(0, len(vals) - n + 1, n)]
            block["loops"].append({"tags": tags, "rows": rows})
        elif kind == "tag" and block is not None:
            value = (
                toks[i + 1][1]
                if i + 1 < len(toks) and toks[i + 1][0] == "value"
                else None
            )
            block["items"][s] = value
            i += 2 if value is not None else 1
        else:
            i += 1
    return blocks


# --------------------------------------------------------------------------
# CIF name -> XRDreader field (Tables 1 and 2, read backwards)
# --------------------------------------------------------------------------

# CIF markup in values: angstrom, degree, times, then all Greek letters
_MARKUP = [
    (r"\%A", "Å"),
    (r"\%", "°"),
    (r"\\times", "×"),  # as to_cif writes it
    (r"\times", "×"),  # before the Greek codes: '\t' is tau
    *((f"\\{code}", char) for char, code in GREEK.items()),
]


def _plain(value):
    """CIF value -> plain text ('MoK\\a' -> 'MoKα', 'K\\a~1~' -> 'Kα1');
    None for '?' and '.' (not given / not applicable)."""
    if value is None or value in ("?", "."):
        return None
    for code, char in _MARKUP:
        value = value.replace(code, char)
    return re.sub(r"~(.*?)~", r"\1", value).strip() or None


def _canonical():
    """lower-case CIF name (DDLm, DDL1 or deprecated alias) -> field name of
    the schema (cif_fields.json); XRDreader items by their own names."""
    out = {}
    for field, e in load_cif_fields()["fields"].items():
        for n in [
            e["cif_name"],
            *e.get("aliases", []),
            *e.get("deprecated_aliases", []),
        ]:
            out.setdefault(n.lower(), field)
    # the deprecated DDLm _diffrn_radiation.type and its DDL1 name hold the
    # radiation type that newer files give per wavelength
    out["_diffrn_radiation_type"] = "diffrn_radiation_wavelength_type"
    out["_diffrn_radiation.type"] = "diffrn_radiation_wavelength_type"
    for cat, objs in XRD_CATEGORIES.items():
        for obj in objs:
            out[f"_{cat}.{obj}"] = out[f"_{cat}_{obj}"] = f"{cat}_{obj}"
    return out


# single items: field -> (XRDreader field, unit appended to the value)
SINGLE = {
    "chemical_formula_sum": ("chemical_formula", ""),
    "chemical_formula_weight": ("formula_weight", " g/mol"),
    "space_group_crystal_system": ("crystal_structure", ""),
    "space_group_name_h_m_alt": ("space_group", ""),
    # older files: full H-M symbol and the deprecated crystal-system item
    "space_group_name_h_m_full": ("space_group", ""),
    "symmetry_cell_setting": ("crystal_structure", ""),
    "space_group_it_number": ("space_group_number", ""),
    "cell_volume": ("cell_volume", " Å³"),
    "cell_formula_units_z": ("formula_units_Z", ""),
    "exptl_crystal_density_diffrn": ("xray_density", " g/cm³"),
    "pd_phase_name": ("reported_phases", ""),
    "computing_structure_refinement": ("software", ""),
    "pd_proc_ls_profile_function": ("profile_function", ""),
    "diffrn_radiation_wavelength_type": ("radiation", ""),
    "diffrn_radiation_wavelength_value": ("radiation_wavelength", " Å"),
    "pd_meas_2theta_range_inc": ("step_size", "°"),
    # sample / measurement-condition fields ({value, note, evidence})
    "diffrn_ambient_temperature": ("measurement_temperature", " K"),
    "pd_prep_temperature": ("synthesis_temperature", " K"),
    "diffrn_ambient_pressure": ("measurement_pressure", " kPa"),
    "diffrn_ambient_environment": ("measurement_atmosphere", ""),
    "pd_instr_geometry": ("diffraction_geometry", ""),
    "diffrn_measurement_device_make": ("diffractometer", ""),
    "diffrn_source_facility": ("facility", ""),
    "diffrn_source_beamline": ("beamline", ""),
    # Table 2 (XRDreader items)
    "xrdreader_sample_form": ("sample_form", ""),
}
# bounds of the measurement temperature / pressure: read back as a limit
BOUND = {
    "diffrn_ambient_temperature_gt": (
        "measurement_temperature",
        "above ",
        " K",
    ),
    "diffrn_ambient_temperature_lt": (
        "measurement_temperature",
        "below ",
        " K",
    ),
    "diffrn_ambient_pressure_gt": ("measurement_pressure", "above ", " kPa"),
    "diffrn_ambient_pressure_lt": ("measurement_pressure", "below ", " kPa"),
}
LIST_FIELDS = {
    "crystal_structure",
    "space_group",
    "reported_phases",
    "software",
    "database_refs",
}
CELL = {
    "cell_length_a": ("a", " Å"),
    "cell_length_b": ("b", " Å"),
    "cell_length_c": ("c", " Å"),
    "cell_angle_alpha": ("α", "°"),
    "cell_angle_beta": ("β", "°"),
    "cell_angle_gamma": ("γ", "°"),
}
FIGURE = {
    "xrdreader_figure_number": "figure_number",
    "xrdreader_figure_page": "page",
    "xrdreader_figure_caption": "caption",
    "xrdreader_figure_material": "material",
}
# block structure, not data: identifiers that link the blocks, the
# dictionary list and how the file was made
STRUCTURE = {
    "pd_diffractogram_id",
    "pd_diffractogram_diffrn_id",
    "diffrn_id",
    "pd_phase_id",
    "structure_id",
    "structure_phase_id",
    "structure_diffrn_id",
    "cell_structure_id",
    "refln_structure_id",
    "atom_site_structure_id",
    "audit_block_code",
    "audit_creation_method",
    "audit_conform_dict_name",
    "audit_conform_dict_version",
    "diffrn_radiation_wavelength_id",
    "space_group_symop_id",
    "pd_peak_id",
    "database_related_id",
    "pd_refln_phase_id",
    "xrdreader_legend_id",
    "xrdreader_source_evidence_id",
    "xrdreader_other_measurement_id",
    "pd_diffractogram_spec_id",
    "pd_spec_id",
    "pd_spec_prep_id",
    "pd_prep_id",
}
# values of a phase block that belong to that phase: read back with the
# phase's name as their note (format v2 names the phase there), so that
# writing the JSON back to CIF puts each in its own phase block again
PHASE_NOTE_FIELDS = {
    "crystal_structure",
    "space_group",
    "space_group_number",
    "cell_volume",
    "formula_units_Z",
    "xray_density",
    "formula_weight",
}
# the database an entry comes from, when the file names its own code
OWN_CODE = {"_cod_database_code": "COD"}
PLACEHOLDER_LABEL = re.compile(r"^site\d+$")  # XRDreader's row names


class _Block:
    """Values of one CIF data block, by XRDreader field."""

    def __init__(self, block, source, canon, xrdreader_file):
        self.b, self.source, self.canon = block, source, canon
        self.xrdreader_file = xrdreader_file
        self.values, self.evidence, self.unmapped = {}, {}, {}
        self.paper, self.figure, self.legend = {}, {}, []
        self.other = []  # _xrdreader_other_measurement rows
        self.links = {}
        self.notes = {}  # field -> {value: note}
        # field -> {value: {key: ...}}: structure details of a value, kept
        # on its JSON entry (symmetry operations of the space group; element
        # and occupancy of an atom site)
        self.extra = {}
        self.symops = []
        self.curve_of = None  # figure block this curve belongs to
        self._read_items()
        self._read_loops()
        self._phase_notes()
        self._space_group_symops()

    def _space_group_symops(self):
        """The block's symmetry operations go with its space group (they fix
        the setting, e.g. origin choice 2 of 'I 41/a m d :2')."""
        sg = self.values.get("space_group") or []
        for v in sg if isinstance(sg, list) else str(sg).split("; "):
            if self.symops:
                self.extra.setdefault("space_group", {})[v] = {
                    "symops": list(self.symops)
                }

    def _phase_notes(self):
        """An XRDreader phase block (one _pd_phase.name, no figure): its
        phase's name is the note of its phase-scope values."""
        phases = self.values.get("reported_phases") or []
        if not self.xrdreader_file or self.figure or len(phases) != 1:
            return
        for field in PHASE_NOTE_FIELDS & set(self.values):
            v = self.values[field]
            for x in v if isinstance(v, list) else str(v).split("; "):
                self.notes.setdefault(field, {}).setdefault(x, phases[0])

    # -- one value -------------------------------------------------------
    def put(self, field, value, tag, raw=None, note=""):
        ev = f"{self.source}: {tag} {raw if raw is not None else value}"
        if note and field not in CONDITION_FIELDS:
            self.notes.setdefault(field, {})[value] = note
        if field in CONDITION_FIELDS:
            entry = {"value": value, "note": note, "evidence": ev}
            if CONDITION_FIELDS[field][0] == "list":
                self.values.setdefault(field, []).append(entry)
            else:
                old = self.values.get(field)
                if old:  # one-object field given twice: keep both
                    entry = {
                        "value": f"{old['value']}; {value}",
                        "note": "",
                        "evidence": f"{old['evidence']} ... {ev}",
                    }
                self.values[field] = entry
        elif field in LIST_FIELDS:
            if value not in self.values.setdefault(field, []):
                self.values[field].append(value)
        elif field in self.values and self.values[field] != value:
            self.values[field] = f"{self.values[field]}; {value}"
        else:
            self.values[field] = value
        old = self.evidence.get(field)
        self.evidence[field] = f"{old} ... {ev}" if old else ev

    # -- single items ----------------------------------------------------
    def _read_items(self):
        canon, items = self.canon, self.b["items"]
        lower = {k.lower(): (k, v) for k, v in items.items()}
        cell, cell_raw = {}, []
        for low, (tag, raw) in lower.items():
            value = _plain(raw)
            field = canon.get(low)
            if field in STRUCTURE or low.startswith("_audit"):
                if field in (
                    "diffrn_id",
                    "structure_diffrn_id",
                    "pd_diffractogram_diffrn_id",
                ):
                    self.links[field] = raw
                continue
            if value is None:
                continue
            if low in ("_publ_section_title", "_publ_section.title"):
                self.paper["title"] = " ".join(value.split())
            elif low in ("_journal_paper_doi", "_journal.paper_doi"):
                self.paper["doi"] = value
            elif low in (
                "_chemical_name_mineral",
                "_chemical_name_common",
                "_chemical.name_mineral",
                "_chemical.name_common",
            ):
                self.paper.setdefault("main_material", value)
            elif field == "xrdreader_record_source_file":
                self.paper["pdf"] = value
            elif field == "xrdreader_figure_curve_of":
                self.curve_of = value
            elif field == "pd_prep_conditions":
                self._prep_steps(value, tag, raw)
            elif field in FIGURE:
                self.figure[FIGURE[field]] = (
                    int(value) if value.isdigit() else value
                )
            elif low in OWN_CODE:
                self.put("database_refs", f"{OWN_CODE[low]} {value}", tag, raw)
            elif field in CELL:
                name, unit = CELL[field]
                cell[name] = value + unit
                cell_raw.append((tag, raw))
            elif field in SINGLE:
                xf, unit = SINGLE[field]
                self.put(xf, value + unit, tag, raw)
            elif field in BOUND:
                xf, word, unit = BOUND[field]
                self.put(xf, word + value + unit, tag, raw)
            elif field == "pd_meas_2theta_range_min":
                hi = next(
                    (
                        _plain(v)
                        for k, (t, v) in lower.items()
                        if canon.get(k) == "pd_meas_2theta_range_max"
                    ),
                    None,
                )
                if hi:
                    self.put(
                        "scan_range_2theta",
                        f"{value}-{hi}°",
                        tag,
                        f"{raw} (max {hi})",
                    )
            elif field == "pd_meas_2theta_range_max":
                pass  # written with the minimum
            else:
                self.unmapped[tag] = value
        if cell:
            order = [n for n, _ in CELL.values()]  # a, b, c, α, β, γ
            self.values["lattice_parameters"] = {
                k: cell[k] for k in sorted(cell, key=order.index)
            }
            self.evidence["lattice_parameters"] = (
                f"{self.source}: " + ", ".join(f"{t} {v}" for t, v in cell_raw)
            )

    def _prep_steps(self, text, tag, raw):
        """'300 °C (drying, 10 min); 500 °C (annealing)': one preparation
        temperature per step, the bracket as its note. Free text that is
        not a list of temperatures stays one value."""
        steps = [s.strip() for s in text.split(";") if s.strip()]
        parsed = [
            re.match(r"^(-?[\d.]+\s*(?:°C|K|°F))\s*(?:\((.*)\))?$", s)
            for s in steps
        ]
        if not all(parsed):
            self.put("synthesis_temperature", text, tag, raw)
            return
        for m in parsed:
            self.put(
                "synthesis_temperature", m.group(1), tag, raw, m.group(2) or ""
            )

    # -- loops -----------------------------------------------------------
    def _read_loops(self):
        for loop in self.b["loops"]:
            tags = [t.lower() for t in loop["tags"]]
            col = {
                self.canon.get(t): i
                for i, t in enumerate(tags)
                if self.canon.get(t)
            }
            rows = loop["rows"]

            def cell(r, f):
                return _plain(r[col[f]]) if f in col else None

            if tags in (["_publ_author_name"], ["_publ_author.name"]):
                self.paper["author"] = "; ".join(
                    _plain(r[0]) for r in rows if _plain(r[0])
                )
            elif all(f in STRUCTURE for f in col) and len(col) == len(tags):
                continue  # e.g. the _audit_conform dictionary list
            elif (
                "diffrn_radiation_wavelength_value" in col
                or "diffrn_radiation_wavelength_type" in col
            ):
                for r in rows:
                    w = cell(r, "diffrn_radiation_wavelength_value")
                    t = cell(r, "diffrn_radiation_wavelength_type")
                    if w:
                        self.put(
                            "radiation_wavelength",
                            w + " Å",
                            "_diffrn_radiation_wavelength loop",
                            w,
                            # the row's type: which source this one is
                            note=t if t and len(rows) > 1 else "",
                        )
                    if t:
                        self.put(
                            "radiation",
                            t,
                            "_diffrn_radiation_wavelength loop",
                            t,
                        )
            elif "refln_index_h" in col:
                self.values["miller_indices"] = [
                    f"({cell(r, 'refln_index_h')} {cell(r, 'refln_index_k')} "
                    f"{cell(r, 'refln_index_l')})"
                    for r in rows
                ]
                self.evidence["miller_indices"] = f"{self.source}: _refln loop"
            elif (
                "pd_peak_2theta_maximum" in col
                or "pd_peak_width_2theta" in col
            ):
                for key, f in (
                    ("peak_positions_2theta", "pd_peak_2theta_maximum"),
                    ("fwhm", "pd_peak_width_2theta"),
                ):
                    vals = [cell(r, f) + "°" for r in rows if cell(r, f)]
                    if vals:
                        self.values[key] = vals
                        self.evidence[key] = f"{self.source}: _pd_peak loop"
            elif "space_group_symop_operation_xyz" in col:
                self.symops = [
                    cell(r, "space_group_symop_operation_xyz")
                    for r in rows
                    if cell(r, "space_group_symop_operation_xyz")
                ]
            elif "atom_site_label" in col or "atom_site_wyckoff_symbol" in col:
                self._atom_sites(rows, cell)
            elif "database_related_database_id" in col:
                for r in rows:
                    self.put(
                        "database_refs",
                        f"{cell(r, 'database_related_database_id')} "
                        f"{cell(r, 'database_related_entry_code')}",
                        "_database_related loop",
                    )
            elif "xrdreader_legend_label" in col:
                for r in rows:
                    e = {
                        k: cell(r, f"xrdreader_legend_{k}")
                        for k in ("label", "panel", "color", "linestyle")
                    }
                    e = {k: v for k, v in e.items() if v}
                    self.legend.append(
                        e["label"] if list(e) == ["label"] else e
                    )
            elif "xrdreader_source_evidence_data_name" in col:
                for r in rows:
                    name = cell(r, "xrdreader_source_evidence_data_name")
                    self.evidence.setdefault("as_reported", []).append(
                        {
                            "data_name": name,
                            "as_reported": cell(
                                r, "xrdreader_source_evidence_as_reported"
                            ),
                            "quote": cell(
                                r, "xrdreader_source_evidence_quote"
                            ),
                            "derived": cell(
                                r, "xrdreader_source_evidence_derived"
                            ),
                        }
                    )
            elif "xrdreader_other_measurement_value" in col:
                # non-XRD values (RHEED, TEM, ...): back to other_measurements
                for r in rows:
                    e = {
                        k: cell(r, f"xrdreader_other_measurement_{k}")
                        for k in (
                            "quantity",
                            "value",
                            "unit",
                            "method",
                            "note",
                        )
                    }
                    e["evidence_span"] = cell(
                        r, "xrdreader_other_measurement_evidence"
                    )
                    self.other.append(e)
            else:
                self.unmapped["loop: " + ", ".join(loop["tags"])] = rows

    def _atom_sites(self, rows, cell):
        """XRDreader's wyckoff_positions: 'Np1 4e (x, y, z)', or without the
        Wyckoff letter 'Np1 (x, y, z)' when the file gives none (Table 1:
        label, Wyckoff symbol, multiplicity, fractional coordinates)."""
        sites = []
        for r in rows:
            label = cell(r, "atom_site_label")
            if (
                label
                and self.xrdreader_file
                and PLACEHOLDER_LABEL.match(label)
            ):
                label = None  # XRDreader's own row name, not reported
            w = cell(r, "atom_site_wyckoff_symbol")
            mult = cell(r, "atom_site_site_symmetry_multiplicity")
            xyz = [cell(r, f"atom_site_fract_{a}") for a in "xyz"]
            site = " ".join(
                x for x in (label, f"{mult or ''}{w}" if w else None) if x
            )
            if None not in xyz:
                site += f" ({', '.join(xyz)})"
            if site.strip():
                sites.append(site.strip())
                # the element and occupancy of the site, when given
                details = {
                    k: cell(r, f"atom_site_{k}")
                    for k in ("type_symbol", "occupancy")
                    if cell(r, f"atom_site_{k}")
                }
                if details:
                    self.extra.setdefault("wyckoff_positions", {})[
                        site.strip()
                    ] = details
        if sites:
            self.values["wyckoff_positions"] = sites
            self.evidence["wyckoff_positions"] = (
                f"{self.source}: _atom_site loop"
            )


# --------------------------------------------------------------------------
# blocks -> XRDreader documents
# --------------------------------------------------------------------------

FINAL_KEYS = (
    "pdf",
    "title",
    "doi",
    "author",
    "source_type",
    "arxiv_id",
    "doi_source",
    "published_doi",
    "methods",
    "figures",
    "main_material",
)


def _merge(into, values, notes=None, extra=None):
    """Add one block's values to a methods / xrd_metadata dict; notes
    ({field: {value: note}}) are kept in into["_notes"] (a value given two
    different notes keeps none)."""
    for field, by_value in (notes or {}).items():
        mine = into.setdefault("_notes", {}).setdefault(field, {})
        for value, note in by_value.items():
            mine[value] = note if mine.get(value, note) == note else ""
    for field, by_value in (extra or {}).items():
        mine = into.setdefault("_extra", {}).setdefault(field, {})
        for value, details in by_value.items():
            mine.setdefault(value, details)
    for k, v in values.items():
        if k == "lattice_parameters":
            # kept per phase; written as one dict, or grouped by phase name
            # when a figure has several phases (see _finish)
            phase = (values.get("reported_phases") or [None])[0]
            into.setdefault("_lattices", []).append((phase, v))
            continue
        if k not in into:
            into[k] = v
        elif isinstance(into[k], list):
            into[k] += [
                x
                for x in (v if isinstance(v, list) else [v])
                if x not in into[k]
            ]
        elif into[k] != v:
            into[k] = f"{into[k]}; {v}"


def _finish(values):
    """Lattice parameters: one (phase, parameters) per phase."""
    lat = []
    for phase, p in values.pop("_lattices", []):  # repeated in split blocks
        if (phase, p) not in lat:
            lat.append((phase, p))
    if len({json.dumps(p, sort_keys=True) for _, p in lat}) == 1:
        lat = lat[:1]  # the same cell repeated: one value
    if lat:
        values["lattice_parameters"] = lat
    return values


# fields whose values from several CIF items / blocks were joined with
# '; ': one v2 object each again ('1.5406 Å; 1.5444 Å' is two wavelengths,
# not 1.5406 with the unit 'Å; 1.5444 Å')
_SPLIT_JOINED = set(NUMERIC_FIELDS) | {
    "space_group",
    "space_group_number",
    "radiation",
    "crystal_structure",
}


def _tag_key(tag):
    return str(tag or "").strip().lower().replace(".", "_")


def _paper_quotes(rows):
    """data name -> rows of _xrdreader_source_evidence (as reported, the
    paper's quote, derived yes/no) of one figure / the paper."""
    out = {}
    for r in rows or []:
        out.setdefault(_tag_key(r.get("data_name")), []).append(r)
    return out


# -- the paper's wording and quote, back from _xrdreader_source_evidence --
# A CIF holds the standard form of a value (303.15 K, 'Np2 O5', 'P 2/c');
# an XRDreader CIF also keeps, per value, the paper's form ('30 °C (room
# temperature)'), its quote and whether it was derived. They are put back
# so that CIF -> JSON -> CIF gives the same file.

_TEMPERATURES = ("measurement_temperature", "synthesis_temperature")


def _split_reported(text):
    """'30 °C (room temperature (Fig. 3))' -> ('30 °C', 'room temperature
    (Fig. 3)'); to_cif writes a value as reported as 'value (note)'."""
    text = str(text or "").strip()
    i = text.find(" (")
    if i > 0 and text.endswith(")"):
        return text[:i].strip(), text[i + 2 : -1].strip()
    return text, ""


def _sg_key(text):
    # 'P 2/c' = 'P2/c', 'P6_3' = 'P63'; the minus (bar) and '/' are kept
    return re.sub(r"[^a-z0-9/\-]+", "", str(text).lower().replace("−", "-"))


def _key(text):
    # 'Co-Kα' = 'Co Kα', 'P2/c' = 'P 2/c', 'thin films' = 'thin film'
    return re.sub(r"[\W_]+", "", str(text).lower()).removesuffix("s")


def _same_value(entry, field, reported):
    """Is 'reported' (the paper's form) the value of this entry?"""
    val = str(entry.get("value"))
    unit = str(entry.get("unit") or "")
    if field == "space_group":
        # the bar is part of the symbol: 'R -3 c' (167) is not 'R 3c' (161),
        # e.g. when the PDF text lost the overbar
        return _sg_key(reported) == _sg_key(val)
    if _key(reported) in (_key(val), _key(f"{val} {unit}")):
        return True
    if field in _TEMPERATURES:  # compared in K
        k = _kelvin(f"{val} {unit}")
        return k is not None and k == _kelvin(reported.replace("°c", "°C"))
    if field == "sample_form" and val == "other":
        return True  # a form not in the list ('crystal') is written 'other'
    if (
        field == "chemical_formula"
    ):  # '(ZnO)0.5 (ZrO2)0.5' = 'O1.5 Zn0.5 Zr0.5'
        try:
            return _key(formula_sum(reported) or "") == _key(val)
        except Exception:  # not a formula
            return False
    return False


def _first_value(entry):
    # a lattice is matched by its first length
    val = entry.get("value")
    if isinstance(val, dict) and val:
        val = next(iter(val.values())).get("value")
    return str(val)


def _source_row(entry, field, quotes):
    """The one evidence row of this value, or None."""
    ev = entry.get("evidence_span") or ""
    m = re.search(r":\s*(_[\w.\-\[\]]+)", ev)
    if not m:
        return None
    tag = _tag_key(m.group(1))
    rows = quotes.get(tag)
    if not rows and " loop " in ev:
        # '_diffrn_radiation_wavelength loop 0.71073': rows of that table
        rows = [r for k, v in quotes.items() if k.startswith(tag) for r in v]
    # a split figure repeats its rows in every curve block: keep one each
    rows = list(
        {
            (r.get("as_reported"), r.get("quote"), r.get("derived")): r
            for r in rows or []
        }.values()
    )
    if len(rows) > 1:
        # the row reported as this value; 'ZnO' is in 'Na-ZnO' too, so an
        # exact match wins over a substring
        same = [
            r
            for r in rows
            if _same_value(entry, field, _split_reported(r["as_reported"])[0])
        ]
        val = _first_value(entry)
        rows = same or [
            r for r in rows if val in str(r.get("as_reported") or "")
        ]
    return rows[0] if len(rows) == 1 else None


def _with_paper_quote(entry, field, quotes):
    """Quote, wording, note and 'derived' of the paper, when the CIF has
    them for this value."""
    r = _source_row(entry, field, quotes)
    if r is None:
        return entry
    if r.get("quote"):
        entry["evidence_span"] = r["quote"]
    reported, note = _split_reported(r.get("as_reported"))
    if _same_value(entry, field, reported):
        if field in _TEMPERATURES:
            # '30 °C', not the CIF's 303.15 K
            num = re.match(
                r"^(-?[\d.]+(?:\(\d+\))?)\s*([^\d\s-].*)$", reported
            )
            if num:
                entry["value"], entry["unit"] = num.group(1), num.group(2)
        elif not entry.get("unit") and isinstance(entry.get("value"), str):
            entry["value"] = reported  # 'Np2O5', 'P2/c'
        if note and not entry.get("note"):
            entry["note"] = note
    if str(r.get("derived") or "").lower() == "yes":
        entry["derived"] = True
        if field == "space_group_number" and not entry.get("note"):
            entry["note"] = "derived from the space-group symbol"
    return entry


def _to_v2(values, evidence, as_reported=None):
    """Format v2: every field a list of {value, unit, note, evidence_span};
    the evidence is the CIF item(s) the field was read from, or the paper's
    quote that an XRDreader CIF keeps for it. Several lattices: one object
    each, the phase (if named) in note."""
    quotes = _paper_quotes(as_reported)
    notes = values.pop("_notes", {})
    extra = values.pop("_extra", {})
    out = {}
    for k, v in values.items():
        ev = evidence.get(k) if isinstance(evidence.get(k), str) else ""
        if k == "lattice_parameters":
            out[k] = [
                _with_paper_quote(o, k, quotes)
                for phase, p in v
                for o in coerce(k, {"value": p, "note": phase or ""}, ev)
            ]
            continue
        if k in _SPLIT_JOINED and isinstance(v, str) and "; " in v:
            parts = v.split("; ")
            evs = ev.split(" ... ")
            if len(evs) != len(parts):
                evs = [ev] * len(parts)
            out[k] = [
                o for part, e in zip(parts, evs) for o in coerce(k, part, e)
            ]
        else:
            out[k] = coerce(k, v, ev)
        out[k] = [_with_paper_quote(o, k, quotes) for o in out[k]]
        if notes.get(k):
            by_key = {_note_key(x): n for x, n in notes[k].items()}
            for o in out[k]:
                n = by_key.get(_note_key(_joined(o)))
                if n and not o.get("note"):
                    o["note"] = n
        if extra.get(k):
            by_key = {_note_key(x): d for x, d in extra[k].items()}
            for o in out[k]:
                o.update(by_key.get(_note_key(_joined(o)), {}))
    return out


def _note_key(text):
    return re.sub(r"\s+", "", str(text)).lower()


# curve blocks of files written before _xrdreader_figure.curve_of existed
# ("Paper_fig3_300K", "Paper_fig3_prep773_15K")
_CURVE_SUFFIX = re.compile(r"_(?:prep)?\d+(?:_\d+)?K(?:_\d+)?$")


def _document(blocks, source):
    """XRDreader document + import log from the blocks of one file.

    XRDreader's own CIFs (paper block, one block per pattern = figure, one
    per phase linked to its pattern) are put back into figures; any other
    CIF has no figure, so its values go to the document level."""
    doc = {k: "" for k in FINAL_KEYS}
    doc.update({"source_type": "cif", "methods": {}, "figures": []})
    log = {
        "source_cif": source,
        "blocks": [b.b["name"] for b in blocks],
        "evidence": {},
        "cif_unmapped": {},
    }
    figures, by_diffrn = {}, {}
    names = {b.b["name"] for b in blocks}
    for blk in blocks:
        for k, v in blk.paper.items():
            doc[k] = doc[k] or v
        if blk.figure.get("figure_number") is not None:
            num = blk.figure["figure_number"]
            # one figure per pattern block; a curve block joins its figure
            # (curve_of; older files: the name with a temperature suffix,
            # 'Paper_fig3_300K')
            name = blk.b["name"]
            base = _CURVE_SUFFIX.sub("", name)
            key = blk.fig_key = blk.curve_of or (
                base if base in names else name
            )
            fig = figures.setdefault(
                key,
                {
                    "figure_number": num,
                    "page": blk.figure.get("page"),
                    "caption": blk.figure.get("caption", ""),
                    "material": blk.figure.get("material", ""),
                    "xrd_metadata": {},
                    "plot_info": {"legend_entries": []},
                },
            )
            for e in blk.legend:
                if e not in fig["plot_info"]["legend_entries"]:
                    fig["plot_info"]["legend_entries"].append(e)
            if blk.links.get("diffrn_id"):
                by_diffrn[blk.links["diffrn_id"]] = fig
    # evidence per figure (and paper): a figure's value is never given
    # another figure's evidence
    own_ev = {}
    for blk in blocks:
        target = doc["methods"]
        link = (
            blk.links.get("structure_diffrn_id")
            or blk.links.get("pd_diffractogram_diffrn_id")
            or blk.links.get("diffrn_id")
        )
        if blk.figure.get("figure_number") is not None:
            target = figures[blk.fig_key]["xrd_metadata"]
        elif link in by_diffrn:
            target = by_diffrn[link]["xrd_metadata"]
        _merge(target, blk.values, blk.notes, blk.extra)
        ev = own_ev.setdefault(id(target), {})
        for k, v in blk.evidence.items():
            if k == "as_reported":
                log["evidence"].setdefault("as_reported", []).extend(v)
                ev.setdefault("as_reported", []).extend(v)
            else:
                log["evidence"].setdefault(k, v)
                ev[k] = f"{ev[k]} ... {v}" if ev.get(k) else v
        log["cif_unmapped"].update(blk.unmapped)
    ev = own_ev.get(id(doc["methods"]), {})
    doc["methods"] = _to_v2(_finish(doc["methods"]), ev, ev.get("as_reported"))
    from diffai.xrdreader.condition_fields import (
        OTHER_FIELD,
        coerce_other,
        merge_other,
    )

    other = merge_other(*(coerce_other(b.other) for b in blocks))
    if other:
        doc["methods"][OTHER_FIELD] = other
    for fig in figures.values():
        ev = own_ev.get(id(fig["xrd_metadata"]), {})
        fig["xrd_metadata"] = _to_v2(
            _finish(fig["xrd_metadata"]), ev, ev.get("as_reported")
        )
    doc["figures"] = [figures[k] for k in figures]
    doc["doi_source"] = "cif" if doc["doi"] else ""
    return doc, log


def cif_to_documents(path):
    """[(XRDreader document, import log)] for a CIF file. A file written by
    XRDreader (it declares cif_xrdreader.dic) is one document; in any other
    file each data block is one document (e.g. several COD structures)."""
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    raw = [b for b in parse_cif(text) if b["items"] or b["loops"]]
    xrd_file = "cif_xrdreader.dic" in text
    canon = _canonical()
    blocks = [_Block(b, path.name, canon, xrd_file) for b in raw]
    if xrd_file:
        return [_document(blocks, path.name)]
    return [_document([b], path.name) for b in blocks]


def block_to_document(block, source):
    """One CIF data block -> (XRDreader document, import log)."""
    return _document([_Block(block, source, _canonical(), False)], source)


def as_enriched(log):
    """The import log's evidence in the Step II layout, so that
    ``to_cif.legacy_to_cif(doc, as_enriched(log))`` writes it back."""
    ev = {
        k: v for k, v in log.get("evidence", {}).items() if isinstance(v, str)
    }
    return {
        "global_xrd_text": {
            "verified": {k: {"evidence_span": v} for k, v in ev.items()}
        }
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 1
    pairs = cif_to_documents(argv[0])
    out = Path(argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    for i, (doc, log) in enumerate(pairs):
        stem = out.stem if len(pairs) == 1 else f"{out.stem}_{i + 1}"
        target = out.with_name(stem + out.suffix)
        target.write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        out.with_name(stem + "__cif_import_log.json").write_text(
            json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"written: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
