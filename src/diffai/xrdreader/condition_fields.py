"""Metadata value format (format v2, 2026-11-25), shared by Step II, the
cleaner, Step III, the temperature filter, the panel records and the CIF
converter.

Every metadata field (the 22 original fields and the sample /
measurement-condition fields below) is a LIST of objects, one per value;
an empty field is []:

    {"value": "730-700", "unit": "°C", "note": "chemical vapor transport",
     "evidence_span": "<exact sentence from the PDF>"}

- value:         the value as the paper gives it, without its unit
                 ('730-700', '8.168(2)', 'P2/c', 'powder', 'room temperature')
- unit:          the unit as written ('°C', 'Å', 'K'); '' if none
- note:          context: preparation step, phase, sample, figure/curve
- evidence_span: exact text from the PDF supporting this one value

lattice_parameters: value is a dict of parameters, each {value, unit}.
The agents write all four keys; ``coerce`` only fixes the form (e.g. a unit
left inside value is split off) and never invents a value or unit.
"""

import re
import unicodedata

# field -> (kind, description used in the prompts and the finalize schema)
CONDITION_FIELDS = {
    "measurement_temperature": (
        "list",
        "Temperature(s) at which the XRD patterns were RECORDED (value e.g. "
        "'room temperature', '100 K', '25-800 °C'; note e.g. 'in situ heating', "
        "'Fig. 2a, blue curve'). NOT synthesis, annealing or sintering "
        "temperatures.",
    ),
    "synthesis_temperature": (
        "list",
        "Preparation temperatures of the measured sample (value e.g. '500 °C'; "
        "note = the step, e.g. 'annealing, 2 h in air', 'sintering', "
        "'calcination'). NOT the XRD measurement temperature.",
    ),
    "sample_form": (
        "list",
        "Form of the specimen measured by XRD (value: 'powder', 'thin film', "
        "'single crystal', 'bulk polycrystalline', 'nanoparticles' or "
        "'other: <text>'; note e.g. which sample/figure). Only if stated.",
    ),
    "measurement_pressure": (
        "list",
        "Pressure during the XRD measurement, only if stated (value e.g. "
        "'5.2 GPa', 'ambient').",
    ),
    "measurement_atmosphere": (
        "list",
        "Gas/environment during the XRD measurement, only if stated "
        "(value e.g. 'air', 'vacuum', 'Ar', 'N2 flow').",
    ),
    "diffraction_geometry": (
        "list",
        "Measurement geometry/mode (value e.g. 'Bragg-Brentano theta-2theta', "
        "'grazing incidence', 'transmission', 'Debye-Scherrer capillary', "
        "'single-crystal four-circle'; note e.g. 'omega = 0.5°').",
    ),
    # instrument as three fields (2026-11-25), one CIF item each
    "diffractometer": (
        "list",
        "Make/model of the LABORATORY diffractometer used for the XRD data, as "
        "written (value e.g. 'Bruker D8 Advance', 'Rigaku SmartLab'; note e.g. "
        "detector or which figure). Not a synchrotron or beamline.",
    ),
    "facility": (
        "list",
        "Synchrotron or other large-scale facility where the XRD data were "
        "collected, as written (value e.g. 'SPring-8', 'Advanced Photon "
        "Source'). Empty if only 'synchrotron' is said without a name.",
    ),
    "beamline": (
        "list",
        "Beamline at that facility, as written (value e.g. 'BL02B1', '11-BM').",
    ),
}

# the 22 original fields (their descriptions are in the Step II prompt)
ORIGINAL_FIELDS = (
    "scan_range_2theta", "step_size", "radiation", "software",
    "context_temperature", "crystal_structure", "space_group",
    "lattice_parameters", "reported_phases", "profile_function",
    "peak_positions_2theta", "fwhm", "formula_units_Z", "chemical_formula",
    "database_refs", "xray_density", "cell_volume", "space_group_number",
    "formula_weight", "radiation_wavelength", "wyckoff_positions",
    "miller_indices",
)  # fmt: skip
ALL_FIELDS = (*ORIGINAL_FIELDS, *CONDITION_FIELDS)
# fields whose values are quantities: a unit left inside value is split off
NUMERIC_FIELDS = {
    "scan_range_2theta", "step_size", "cell_volume", "xray_density",
    "formula_weight", "radiation_wavelength", "peak_positions_2theta", "fwhm",
    "formula_units_Z", "space_group_number", "context_temperature",
    "measurement_temperature", "synthesis_temperature", "measurement_pressure",
}  # fmt: skip

ENTRY_KEYS = ("value", "unit", "note", "evidence_span")

# optional keys (pattern-level assignment): the entry's id, where its quote
# is, the phase it belongs to and where it applies (curve ids from the
# figure structure, or "phase:<name>"), all written by the Step II agent.
# Kept through clean and Step III; pattern_metadata only files the entry
# under those targets. Older entries without them still load.
OPTIONAL_KEYS = ("id", "source", "phase", "applies_to")


def entry_schema(field=None):
    """JSON schema of one {value, unit, note, evidence_span} object
    (lattice_parameters: value is a dict of {value, unit} parameters), with
    the optional id, source, phase and applies_to."""
    props = {k: {"type": "string"} for k in ENTRY_KEYS}
    props["id"] = {"type": "string"}
    props["source"] = {
        "type": "string",
        "enum": ["caption", "plot", "table", "text"],
    }
    props["phase"] = {"type": "string"}
    props["applies_to"] = {
        "type": "array",
        "items": {"type": "string"},
        "description": "curve ids this value belongs to, or 'phase:<name>'",
    }
    if field == "lattice_parameters":
        props["value"] = {
            "type": "object",
            "description": "parameter -> {value, unit}, e.g. "
            "{'a': {'value': '8.168(2)', 'unit': 'Å'}}",
            "additionalProperties": {
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "unit": {"type": "string"},
                },
            },
        }
    return {
        "type": "object",
        "properties": props,
        "required": list(ENTRY_KEYS),
    }


def empty(field):
    return []


def _clean(x):
    return " ".join(str(x or "").split()).strip()


# a number as written (sign, decimals, standard uncertainty) or a range
_NUMBER = (
    r"[-+−]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:\(\d+\))?"
    r"(?:\s*(?:[-–−]|to)\s*[-+−]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:\(\d+\))?)?"
)
_NUMBER_ONE = r"[-+−]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:\(\d+\))?"
_SPLIT = re.compile(rf"^\s*({_NUMBER})\s*([^\d\s(].*)?$")


def split_unit(text):
    """'100 K' -> ('100', 'K'); '8.168(2) Å' -> ('8.168(2)', 'Å');
    'room temperature' -> ('room temperature', '')."""
    t = _clean(text)
    m = _SPLIT.match(t)
    return (m.group(1), _clean(m.group(2))) if m else (t, "")


def _value_unit(value, unit, numeric):
    """A unit the agent left inside value is split off (numeric fields)."""
    value, unit = _clean(value), _clean(unit)
    if numeric and not unit:
        # a range with its unit twice: '10° to 80°' -> '10 to 80', '°'
        m = re.fullmatch(
            rf"({_NUMBER_ONE})\s*([^\d\s(][^\d]*?)\s*(to|-|–|−)\s*"
            rf"({_NUMBER_ONE})\s*\2",
            value,
        )
        if m:
            return f"{m.group(1)} {m.group(3)} {m.group(4)}", _clean(
                m.group(2)
            )
        value, unit = split_unit(value)
    elif unit and value.endswith(unit) and value != unit:
        value = _clean(value[: -len(unit)])
    return value, unit


def coerce_entry(x, field=None, fallback_evidence=""):
    """One {value, unit, note, evidence_span} object from an agent's object,
    an older {value, note, evidence} object or a plain value; None if there
    is no value. Nothing is invented: a missing key is ''."""
    numeric = field in NUMERIC_FIELDS
    if isinstance(x, dict) and ("value" in x or field != "lattice_parameters"):
        v = x.get("value")
        ev = x.get("evidence_span", x.get("evidence"))  # older outputs
        e = {
            "value": "",
            "unit": "",
            "note": _clean(x.get("note")),
            "evidence_span": _clean(ev) or _clean(fallback_evidence),
        }
        if isinstance(v, dict):  # lattice parameters
            e["value"] = {
                k: dict(
                    zip(
                        ("value", "unit"),
                        _value_unit(
                            p.get("value") if isinstance(p, dict) else p,
                            p.get("unit", "") if isinstance(p, dict) else "",
                            True,
                        ),
                    )
                )
                for k, p in v.items()
            }
        else:
            e["value"], e["unit"] = _value_unit(v, x.get("unit"), numeric)
        if "evidence_found" in x:
            e["evidence_found"] = bool(x["evidence_found"])
        if x.get("as_reported"):  # wording before a value was normalised
            e["as_reported"] = _clean(x["as_reported"])
        for k in ("id", "source", "phase"):  # optional (pattern level)
            if _clean(x.get(k)):
                e[k] = _clean(x[k])
        at = x.get("applies_to")
        if isinstance(at, str):
            at = [at]
        if isinstance(at, list):
            e["applies_to"] = [_clean(t) for t in at if _clean(t)]
        # structure details read from a CIF (from_cif): the symmetry
        # operations of a space group; the element and occupancy of an
        # atom site. Kept so that writing the CIF again keeps the structure.
        if isinstance(x.get("symops"), list) and x["symops"]:
            e["symops"] = [_clean(s) for s in x["symops"]]
        for key in ("type_symbol", "occupancy"):
            if x.get(key) not in (None, ""):
                e[key] = _clean(x[key])
    elif isinstance(x, dict):  # a plain lattice dict (older outputs)
        return coerce_entry({"value": x}, field, fallback_evidence)
    elif isinstance(x, (str, int, float)):
        value, unit = _value_unit(x, "", numeric)
        e = {
            "value": value,
            "unit": unit,
            "note": "",
            "evidence_span": _clean(fallback_evidence),
        }
    else:
        return None
    return e if e["value"] not in ("", {}) else None


# fields that are 2-theta angles: a value in another unit (e.g. an energy
# width in eV) is not an XRD value of this field
ANGLE_FIELDS = {
    "fwhm",
    "peak_positions_2theta",
    "scan_range_2theta",
    "step_size",
}
# angle units of the 2θ fields: degrees (also per step: '°/step'),
# radians ('0.0035 rad', converted by the CIF converter), arc seconds
_ANGLE_UNIT = re.compile(
    r"^(|°|º|˚|deg|degrees?|°\s*\(?2θ\)?|°\s*2\s*theta|2θ|arc\s?sec|″|''|"
    r"m?rad|radians?)"
    r"(\s*(?:/|per)\s*step)?$",
    re.I,
)
# a note saying the value is not about the XRD measurement
_NOT_XRD = re.compile(
    r"\bnot\s+(?:for\s+|from\s+|the\s+|an?\s+)*"
    r"(?:XRD|x-?ray\s+diffraction)\b",
    re.I,
)
_TEMPERATURE = re.compile(r"\d|room\s+temp|ambient|\bRT\b", re.I)


def _keep(field, e):
    """Whether a value belongs in `field` (never changes a value)."""
    if _NOT_XRD.search(e.get("note") or ""):
        return False  # the value's own note says it is not for XRD
    if field in ANGLE_FIELDS and not _ANGLE_UNIT.match(e.get("unit") or ""):
        return False  # e.g. FWHM '0.3 eV' of a calculated spectrum
    if field in (
        "measurement_temperature",
        "synthesis_temperature",
    ) and not _TEMPERATURE.search(str(e.get("value"))):
        return False  # 'elevated temperatures': no temperature given
    if field == "database_refs" and not re.search(r"\d", str(e.get("value"))):
        return False  # a database named without an entry code
    return True


def restore_space_group_subscripts(field_value, text):
    """'P6/mmc' -> 'P6_3/mmc' when the PDF text (PyMuPDF, which keeps
    subscripts) writes the symbol with a screw-axis digit, e.g. 'P63/mmc',
    and never the plain form: the subscript was lost by the other text
    reader. Only the paper's own wording is used."""
    from diffai.xrdreader.schema.convert_legacy import lookup_space_group

    flat = re.sub(r"\s+", "", text or "")
    for e in field_value if isinstance(field_value, list) else []:
        v = re.sub(r"\s+", "", str(e.get("value", "")))
        # a plain symbol (no '_' yet) with a digit that can carry a screw
        # axis: 'P6/mmc', 'P222', 'C222', 'P422' (a barred digit cannot)
        if "_" in v or not re.fullmatch(r"[PCIFRA][-\d/a-z]*", v):
            continue
        if not re.search(r"(?<!-)[2346]", v):
            continue
        # (no check before the symbol: 'flat' has no spaces, so the symbol
        # follows the previous word, 'spacegroupP212121')
        if re.search(re.escape(v) + r"(?![\d_])", flat):
            continue  # the plain form is in the PDF: nothing was lost
        pat, slots = "", []
        for i, c in enumerate(v):
            pat += re.escape(c)
            if c in "2346" and (i == 0 or v[i - 1] != "-"):
                pat += r"(?:_?([1-5]))?"
                slots.append((i, int(c)))
        pat += r"(?![\d_])"
        restored = set()
        for m in re.finditer(pat, flat):
            subs = m.groups()
            if not any(subs):
                continue
            if any(s and not int(s) < n for s, (_, n) in zip(subs, slots)):
                continue  # not a screw axis (m < n)
            out, k = "", 0
            for i, c in enumerate(v):
                out += c
                if k < len(slots) and slots[k][0] == i:
                    if subs[k]:
                        out += "_" + subs[k]
                    k += 1
            if lookup_space_group(out)[0]:
                restored.add(out)
        if len(restored) == 1:
            e["value"] = restored.pop()
    return field_value


def coerce(field, raw, fallback_evidence=""):
    """Any agent output (or older output) for `field` -> its list of
    {value, unit, note, evidence_span} objects. A field-level quote from an
    older output is given to each value that has none."""
    if raw in (None, "", [], {}):
        items = []
    elif isinstance(raw, list):
        items = raw
    else:
        items = [raw]
    out = [
        e
        for e in (coerce_entry(x, field, fallback_evidence) for x in items)
        if e and _keep(field, e)
    ]
    if field == "sample_form":
        out = sample_form_entries(out)
    return out


# sample_form: one term per entry. Keyword match only; wording that does not
# name one of these forms (e.g. 'crystal', 'pellet', 'nanorods') is 'other',
# never guessed. The paper's wording stays in 'as_reported' and the evidence.
SAMPLE_FORMS = (
    ("thin film", r"\bfilms?\b|\bcoatings?\b"),  # also single-crystal films
    ("single crystal", r"\bsingle[- ]?crystal|\bmono[- ]?crystal"),
    ("bulk polycrystalline", r"\bbulk polycrystal|\bpolycrystalline bulk"),
    ("nanoparticles", r"\bnano[- ]?(?:particles?|crystals?|powders?)\b"),
    ("powder", r"\bpowder(?:s|ed)?\b"),
)


def sample_form_term(text):
    """'powder form' -> 'powder', 'thin films' -> 'thin film',
    'bulk crystal' -> 'other'."""
    low = _clean(text).lower()
    if low.startswith("other"):
        return "other"
    for term, pattern in SAMPLE_FORMS:
        if re.search(pattern, low):
            return term
    return "other"


def sample_form_entries(ents):
    """Split 'a; b' values, set each value to its term, keep the wording."""
    out = []
    for e in ents:
        for part in [p.strip() for p in e["value"].split(";") if p.strip()]:
            term = sample_form_term(part)
            new = {**e, "value": term}
            if part.lower() != term:
                wording = re.sub(r"^other\s*:\s*", "", part, flags=re.I)
                new["as_reported"] = e.get("as_reported") or (
                    f"{wording} ({e['note']})" if e["note"] else wording
                )
            out.append(new)
    return out


def entries(raw, field=None):
    """List of entries from a field value (objects, older objects, or old
    plain values)."""
    return coerce(field, raw)


def joined(e):
    """The value with its unit as text ('100 K'); lattice: each parameter
    joined ({'a': '8.168(2) Å'}). For readers that parse text."""
    if not isinstance(e, dict):
        return _clean(e)
    v = e.get("value")
    if isinstance(v, dict):
        return {
            k: (
                _clean(f"{p.get('value', '')} {p.get('unit', '')}")
                if isinstance(p, dict)
                else _clean(p)
            )
            for k, p in v.items()
        }
    return _clean(f"{v} {e.get('unit') or ''}")


def entry_value(x):
    """The value text (with unit) of an entry, or of an old plain value."""
    return joined(x)


def plain(field, raw):
    """The field in the older plain form (text with unit; a list; a dict for
    lattice_parameters), for checks that read text."""
    ents = coerce(field, raw)
    if field == "lattice_parameters":
        if len(ents) == 1:
            return joined(ents[0])
        return {
            (e["note"] or f"phase {i}"): joined(e)
            for i, e in enumerate(ents, 1)
        }
    return [joined(e) for e in ents]


def _squash(text):
    """Lower-case text without spaces, hyphens or line-break artefacts, for
    matching an evidence quote against PDF text."""
    t = unicodedata.normalize("NFKC", str(text)).lower()
    return re.sub(r"[\s\-‐‑–—]+", "", t)


def mark_evidence(field_value, pages_text):
    """Add evidence_found (True/False) to every entry that has an
    evidence_span. The quote must appear in the PDF text (ignoring
    spaces/hyphens); '...' joins are checked part by part."""
    corpus = _squash("\n".join(pages_text or []))
    for e in field_value if isinstance(field_value, list) else [field_value]:
        if not isinstance(e, dict) or not e.get("evidence_span"):
            continue
        parts = [
            p for p in re.split(r"\.\.\.|…", e["evidence_span"]) if p.strip()
        ]
        e["evidence_found"] = bool(parts) and all(
            _squash(p) in corpus for p in parts
        )
    return field_value


# --------------------------------------------------------------------------
# other_measurements (2026-11-27): structural values the paper gives from a
# technique that is NOT X-ray (or neutron) diffraction, e.g. a lattice
# parameter from RHEED or a d-spacing from HRTEM. They are kept, labelled
# with their method, instead of being put in an XRD field or lost. Not an
# XRD field: not in ALL_FIELDS, not checked as XRD by Step III, never written
# to a standard CIF item; the CIF has them in XRDreader's own loop
# _xrdreader_other_measurement (cif_xrdreader.dic).
# --------------------------------------------------------------------------
OTHER_FIELD = "other_measurements"
OTHER_KEYS = ("quantity", "value", "unit", "method", "note", "evidence_span")
OTHER_DESCRIPTION = (
    "Structural values the paper reports from a technique that is NOT X-ray "
    "or neutron diffraction (RHEED, LEED, electron diffraction/SAED, "
    "TEM/HRTEM, STM, AFM, Raman, EXAFS, ...): lattice parameters, "
    "d-spacings, crystal structure, phase, space group, cell volume, "
    "density, MEASURED IN THIS WORK (not a substrate, bulk/literature or "
    "database-card value quoted from elsewhere). One object per value: quantity (e.g. 'lattice parameter a', "
    "'d-spacing (002)'), value and unit as written, method (the technique, "
    "as written), note (context), evidence_span (exact PDF text). "
    "Calculated (DFT) values are not measurements: leave them out. [] if "
    "none."
)
# a method that is X-ray / neutron diffraction: the value belongs in the
# XRD fields, not here
# (XRD, PXRD, HRXRD, GIXRD, SCXRD, XRPD, 'in situ XRD', 'X-ray diffraction
# (XRD)', 'TOF neutron diffraction', NPD, (GI)WAXS, Rietveld ...)
_DIFFRACTION_METHOD = re.compile(
    r"\b[a-z]*xrd\b|\bxrpd\b|\bnpd\b|\b(?:gi)?waxs\b|rietveld|"
    r"(?:x-?ray|neutron)[\w\s-]*diffraction",
    re.I,
)


def is_diffraction_method(method):
    """True if the method IS X-ray / neutron diffraction: 'XRD', 'in situ
    XRD', 'X-ray diffraction (XRD)', 'XRD and Rietveld'. Remarks in brackets
    do not count ('RHEED (not XRD)', 'HRTEM (consistent with XRD)'), and a
    method with another technique in it is not ('XRD and TEM', 'energy-
    dispersive X-ray spectroscopy and electron diffraction')."""
    m = re.sub(r"\([^()]*\)", " ", str(method or ""))
    parts = [p for p in re.split(r",|;|\+|&|\band\b|\bor\b", m) if p.strip()]
    return bool(parts) and all(_DIFFRACTION_METHOD.search(p) for p in parts)


# units an other_measurements value may carry; anything else after the
# number is part of the value ('2H', '4H-SiC', "1T'", '7×7')
_OTHER_UNIT = re.compile(
    r"(?:Å|\u212b|nm|pm|µm|μm|mm|cm|°|º|deg|%|K|°C|℃|eV|meV|keV|"
    r"cm-1|cm⁻¹|cm\^-1|g/cm3|g/cm³|g cm-3|g cm⁻³|g·cm⁻³|"
    r"[Å\u212b]3|[Å\u212b]³|[Å\u212b]\^3|nm3|nm³|mrad|rad|GPa|MPa)"
)


# method -> class, for filtering in a database (code only, no LLM). Order
# matters: 'RHEED' contains 'EED', 'SAED in a TEM' is electron diffraction,
# 'reflection high-energy electron diffraction' is RHEED (surface), and
# spectroscopy comes before imaging ('TEM-EDX', 'Raman microscopy').
METHOD_CLASSES = (
    (
        "surface_diffraction",
        r"\bR?HEED\b|\bLEED\b|surface (?:x-?ray )?diffr|"
        r"(?:high|low)[- ]energy electron diffr",
    ),
    (
        "electron_diffraction",
        r"\bSAED\b|\bCBED\b|\bNBED\b|\b3D[- ]?ED\b|\bPED\b|\bMicroED\b|"
        r"\bEBSD\b|\bTKD\b|electron back-?scatter|electron diffraction|\bED\b",
    ),
    (
        "spectroscopy",
        r"raman|\bXPS\b|EXAFS|XANES|\bXAS\b|\bXAFS\b|FTIR|\bIR\b|"
        r"m[oö]ssbauer|\bNMR\b|\bEELS\b|\bEDX\b|\bEDS\b|spectroscop",
    ),
    (
        "imaging",
        r"\bH?R?S?TEM\b|\bSTEM\b|\bHAADF\b|\bSTM\b|\bAFM\b|\bSEM\b|"
        r"microscop|lattice fringe",
    ),
)


def method_class(method):
    """'RHEED' -> 'surface_diffraction', 'HRTEM' -> 'imaging',
    'Raman' -> 'spectroscopy', anything else -> 'other'."""
    for cls, pattern in METHOD_CLASSES:
        if re.search(pattern, str(method or ""), re.I):
            return cls
    return "other"


def other_entry_schema():
    """JSON schema of one other_measurements object."""
    return {
        "type": "object",
        "properties": {k: {"type": "string"} for k in OTHER_KEYS},
        "required": list(OTHER_KEYS),
    }


def coerce_other(raw, dropped=None):
    """Any agent output for other_measurements -> its list of
    {quantity, value, unit, method, note, evidence_span} objects. An entry
    needs a value and a method; one whose method is X-ray/neutron
    diffraction is dropped (it is an XRD value) and, if a list is given,
    added to `dropped` so the caller can log it. Nothing is invented."""
    if isinstance(raw, dict) and isinstance(raw.get("value"), list):
        raw = raw["value"]  # {"value": [...]} as the other fields
    items = raw if isinstance(raw, list) else ([raw] if raw else [])
    out = []
    for x in items:
        if not isinstance(x, dict):
            continue
        e = {k: _clean(x.get(k)) for k in OTHER_KEYS}
        if not e["evidence_span"]:
            e["evidence_span"] = _clean(x.get("evidence"))
        if not e["value"] or not e["method"]:
            continue
        if is_diffraction_method(e["method"]):
            if dropped is not None:
                dropped.append(e)
            continue
        if e["value"] and not e["unit"]:
            v, u = split_unit(e["value"])
            # a point group ('4mm', '6mm', '3m') is not 4 millimetres
            point_group = re.fullmatch(r"-?\d(?:mm?|/mmm|/m)", e["value"])
            if u and _OTHER_UNIT.fullmatch(u) and not point_group:
                e["value"], e["unit"] = v, u
        e["method_class"] = method_class(e["method"])  # from code, not the LLM
        if "evidence_found" in x:
            e["evidence_found"] = bool(x["evidence_found"])
        out.append(e)
    return merge_other(out)


# what tells two measurements apart: a formula ('MoS2', 'Fe3O4') or a
# reflection ('(311)', '(0 0 2)')
_FORMULA = re.compile(r"\b(?:[A-Z][a-z]?\d*){2,}\b")
_HKL = re.compile(r"\(\s*-?\d\s*-?\d\s*-?\d\s*\)")


def _labels(e):
    import unicodedata

    # NFKC: 'MoS₂' -> 'MoS2'
    text = unicodedata.normalize(
        "NFKC", f"{e.get('quantity', '')} {e.get('note', '')}"
    )
    out = {re.sub(r"\s", "", h) for h in _HKL.findall(text)}
    out |= {f for f in _FORMULA.findall(text) if _is_formula(f)}
    return out


_ELEMENTS = set(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co "
    "Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb "
    "Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re "
    "Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es "
    "Fm Md No Lr".split()
)


def _is_formula(token):
    """'MoS2', 'Fe3O4', 'GaN', 'AlN' are formulas; 'RHEED', 'HRTEM', 'SAED'
    are not (a part that is no element symbol)."""
    parts = re.findall(r"([A-Z][a-z]?)\d*", token)
    return len(parts) >= 2 and all(p in _ELEMENTS for p in parts)


def _quote_key(e):
    return re.sub(r"\W+", "", _clean(e.get("evidence_span")).lower())


def _same_measurement(a, b):
    """Same value, unit and method, the quotes overlap (one contains the
    other) and neither names a material or reflection the other does not
    have: 'lattice constant a' / 'in-plane lattice constant a' from the same
    RHEED sentence are one; 0.25 nm for Fe3O4 (311) and for Fe2O3 (110) are
    two."""
    key = ("value", "unit", "method")
    if any(_clean(a.get(k)).lower() != _clean(b.get(k)).lower() for k in key):
        return False
    qa, qb = _quote_key(a), _quote_key(b)
    if qa and qb and qa not in qb and qb not in qa:
        return False
    la, lb = _labels(a), _labels(b)
    return la <= lb or lb <= la


def merge_other(*lists):
    """Join lists of other_measurements entries, without repeats (see
    _same_measurement); the first entry (paper level first) is kept."""
    out = []
    for lst in lists:
        for e in lst or []:
            if not isinstance(e, dict):
                continue
            if any(_same_measurement(e, k) for k in out):
                continue
            out.append(e)
    return out
