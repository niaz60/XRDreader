"""Convert legacy XRDreader output (the 22-field schema) to the CIF-aligned
schema.

This is a one-time migration for records produced before extraction
targeted the CIF-aligned fields (e.g. the published benchmark). It uses
deterministic rules only, no LLM: the same input always gives the same
output. A broad legacy field (e.g. ``radiation``) is split into the
CIF-defined fields listed for it in ``field_map.json``. Values whose CIF
item cannot be decided from the text are kept under ``unassigned`` with
the reason, never guessed.

Usage::

    python -m diffai.xrdreader.schema.convert_legacy IN_ROOT OUT_ROOT

``IN_ROOT`` is searched for ``04_phase3_validated_FINAL.json`` files (and
the matching ``02_phase2_enriched.json`` for evidence); one
``cif_aligned.json`` per document is written under ``OUT_ROOT`` with the
same relative folder layout, plus ``conversion_summary.json``.
"""

import json
import re
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

from diffai.xrdreader.condition_fields import ORIGINAL_FIELDS
from diffai.xrdreader.condition_fields import entries as _entries
from diffai.xrdreader.condition_fields import joined as _joined
from diffai.xrdreader.condition_fields import plain as _plain_field
from diffai.xrdreader.condition_fields import sample_form_entries
from diffai.xrdreader.schema import load_cif_fields, load_nexus_fields

# the original fields that held one text value (the others held lists, and
# lattice_parameters a dict)
_ONE_VALUE = {
    "scan_range_2theta",
    "step_size",
    "radiation",
    "profile_function",
    "formula_units_Z",
    "chemical_formula",
    "xray_density",
    "cell_volume",
    "space_group_number",
    "formula_weight",
    "radiation_wavelength",
}


def entries(raw, field=None):
    """{value, unit, note, evidence_span} entries with value and unit
    joined back into text ('100 K'); the agent's own value is kept as
    'raw_value' (a numeric field's value is one plain number)."""
    return [
        dict(e, value=_joined(e), raw_value=e.get("value"))
        for e in _entries(raw, field)
    ]


# Format v2, numeric fields: Step II gives value as ONE plain number and its
# unit (prompt). The converter only checks that, it does not search text:
# the whole value must be one plain number (a range only for the scan range),
# and the unit one of a fixed list for the quantity. Anything else is not
# written; it is logged with the reason.
_PLAIN = re.compile(r"^[-−]?\d+(?:\.\d+)?(?:\(\d+\))?(?:[eE][-+]?\d+)?$")
_PLAIN_RANGE = re.compile(
    r"^\d+(?:\.\d+)?\s*(?:-|−|–|—|‒|~|∼|〜|～|to)\s*\d+(?:\.\d+)?$"
)
_NO_NUMBER = re.compile(
    r"^(?:room temperature|RT|ambient(?: temperature)?)$", re.I
)
# Spellings per unit, from the forms papers and PDF text use
# (cif_value_forms/CATALOGUE.md); the CIF unit and factor are in _TO_CIF_UNIT.
_KELVIN = ("K", "kelvin", "Kelvin", "°K", "deg K", "degK")
_CELSIUS = (
    "°C",
    "° C",
    "°c",
    "° c",
    "deg C",
    "degC",
    "oC",
    "o C",
    "C",
    "◦C",
    "◦ C",
    "∘C",
    "˚C",
    "˚ C",
    "degree C",
    "degrees C",
    "degree Celsius",
    "degrees Celsius",
    "Celsius",
    "centigrade",
)
_FAHRENHEIT = ("°F", "deg F", "degF")
_ANGSTROM = (
    "Å",
    "A",
    "˚A",
    "A˚",
    "̊A",
    "A ̊",
    "Aº",
    "A°",
    "å",
    "Ang",
    "Ang.",
    "Angstrom",
    "Angstroms",
    "angstrom",
    "angstroms",
    "Ångström",
    "Ångströms",
    "ångström",
)
_DEGREE = (
    "°",
    "deg",
    "deg.",
    "degree",
    "degrees",
    "°2θ",
    "° 2θ",
    "° (2θ)",
    "°(2θ)",
    "◦",
    "∘",
    "˚",
    "º",
    "o",
)
_PRESSURE = {  # unit -> (CIF unit, 10**k shift or factor)
    "GPa": 6,
    "Gpa": 6,
    "MPa": 3,
    "N/mm2": 3,
    "kPa": 0,
    "Pa": -3,
    "N/m2": -3,
    "N m-2": -3,
    "hPa": -1,
    "mbar": -1,
    "bar": 2,
    "kbar": 5,
    "µbar": -4,
    "ubar": -4,
    "dyn/cm2": -4,
    "atm": 101.325,
    "Torr": 0.133322,
    "torr": 0.133322,
    "mmHg": 0.133322,
    "mm Hg": 0.133322,
    "mTorr": 0.000133322,
    "mtorr": 0.000133322,
    "psi": 6.89476,
    "psia": 6.89476,
    "ksi": 6894.76,
    "kgf/cm2": 98.0665,
    "kg/cm2": 98.0665,
    "inHg": 3.38639,
}
_DENSITY = {
    "g/cm3": 0,
    "g cm-3": 0,
    "g·cm-3": 0,
    "g cm^-3": 0,
    "g/cc": 0,
    "gm/cc": 0,
    "g/mL": 0,
    "g ml-1": 0,
    "Mg/m3": 0,
    "Mg m-3": 0,
    "kg/L": 0,
    "kg/dm3": 0,
    "kg/m3": -3,
    "kg m-3": -3,
}
UNITS = {
    "temperature": set(_KELVIN + _CELSIUS + _FAHRENHEIT),
    "pressure": set(_PRESSURE),
    "length": set(_ANGSTROM) | {"nm", "pm"},
    "angle": set(_DEGREE) | {"rad", "radian", "radians", "mrad", "arcmin",
                             "′", "'", "arcsec", "arc sec", "″", '"'},
    "volume": {"Å3", "A3", "Å^3", "A^3", "A˚3", "˚A3", "nm3", "nm^3", "pm3"},
    "density": set(_DENSITY),
    "mass": {"", "g/mol", "g mol-1", "g·mol-1", "g/mole", "amu", "a.m.u.",
             "u", "Da"},
    "count": {""},
}  # fmt: skip
NUMERIC_KIND = {
    "measurement_temperature": "temperature",
    "synthesis_temperature": "temperature",
    "measurement_pressure": "pressure",
    "radiation_wavelength": "length",
    "cell_volume": "volume",
    "xray_density": "density",
    "formula_weight": "mass",
    "formula_units_Z": "count",
    "space_group_number": "count",
    "step_size": "angle",
    "fwhm": "angle",
    "peak_positions_2theta": "angle",
    "scan_range_2theta": "angle",
}
_LATTICE_KIND = {"a": "length", "b": "length", "c": "length"}  # else: angle
_MAX_KELVIN = 4000.0  # no XRD or preparation temperature is hotter


def _power_of_ten(value):
    """'2 × 10−8' -> '2e-8', '10^-6' -> '1e-6', '10⁻¹⁰' -> '1e-10'; else
    None. A bare '10−6' is not read: it can be 10⁻⁶ with the superscript
    lost, or a range from 10 down to 6 (papers write '730–700 °C')."""
    m = re.fullmatch(r"10\s*([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", str(value or "").strip())
    if m:  # an exponent written as a superscript: '10⁻¹⁰'
        return f"1e{m.group(1).translate(_SUPERSCRIPT)}"
    v = str(value or "").translate(_SUPERSCRIPT).strip()
    v = v.replace("−", "-").replace("–", "-").replace("⁻", "-")
    m = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*[×xX*·]\s*10\s*(?:\^|\*\*)?\s*([-+]?\d+)", v
    )
    if m:
        return f"{m.group(1)}e{m.group(2)}"
    m = re.fullmatch(r"10\s*(?:\^|\*\*)\s*([-+]?\d+)", v)
    if m:
        return f"1e{m.group(1)}"
    return None


_APPROX = re.compile(
    r"^(?:~|∼|≈|≃|≅|ca\.?|c\.|circa|about|approx(?:\.|imately)?|around"
    r"|nearly|roughly|nominally)\s*(?=[-−–]?\d)",
    re.I,
)
_PLUS_MINUS = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(\d+(?:\.\d+)?)$"
)
_SPACES = str.maketrans(
    {c: " " for c in "\u00a0\u202f\u2009\u200a\u2007\u2002\u2003"}
)


def _su_form(v, u):
    """'300', '5' -> '300(5)'; '8.168', '0.002' -> '8.168(2)'; '300', '0.5'
    -> '300.0(5)': the uncertainty in units of the last digit."""
    dv = len(v.split(".")[1]) if "." in v else 0
    d = max(dv, len(u.split(".")[1]) if "." in u else 0)
    if d > dv:
        v += ("" if dv else ".") + "0" * (d - dv)
    su = round(float(u) * 10**d)
    return f"{v}({su})" if su else v


def plain_number(value):
    """A value in the plain form, from the few unambiguous ways of writing
    one number: a leading en dash or spaced minus ('–196', '- 196'), a space
    before the su ('8.3950 (1)'), '±' ('300 ± 5' -> '300(5)'), and an
    approximation word ('about 5', '~5'; the word stays in as_reported).
    Anything else is returned unchanged (the reader then refuses it)."""
    v = (
        str(value)
        .translate(_SPACES)
        .replace("\u200b", "")
        .replace("\ufeff", "")
    )
    v = v.replace("\u00ad", "").strip()
    v = _APPROX.sub("", v)
    v = re.sub(r"^[−–‒—-]\s*(?=\d)", "-", v)
    v = re.sub(r"^(-?\d+(?:\.\d+)?)\s+(\(\d+\))$", r"\1\2", v)
    m = _PLUS_MINUS.match(v)
    if m:
        v = _su_form(m.group(1), m.group(2))
    return v if v != str(value) else value


# a limit of the measurement temperature or pressure: written to the CIF
# bound items _diffrn.ambient_temperature_lt / _gt (and pressure). A range
# ('300–10 K') is not a limit: it is usually a series of patterns
_LIMIT = re.compile(
    r"^(?:(?P<lt><|≤|⩽|≲|below|under|less than|lower than|up to)"
    r"|(?P<gt>>|≥|⩾|≳|above|over|more than|higher than|at least|down to))"
    r"\s*(?P<num>\S.*)$",
    re.I,
)
_LIMIT_FIELDS = ("measurement_temperature", "measurement_pressure")


def limit_entry(field, e):
    """('lt' | 'gt', the entry with its plain number) if a v2 entry of the
    measurement temperature or pressure is a limit ('below 7', '< 10⁻⁶'),
    else None. The paper's form is kept as as_reported."""
    if (
        field not in _LIMIT_FIELDS
        or not isinstance(e, dict)
        or "unit" not in e
    ):
        return None
    m = _LIMIT.match(str(e.get("value") or "").strip())
    if m:
        side = "lt" if m.group("lt") else "gt"
        return side, {
            **e,
            "value": m.group("num").strip(),
            "as_reported": _orig_text(e),
        }
    # value '7' with note 'below (Fig. 2)': the limit word in the note
    n = _LIMIT.match(f"{e.get('note') or ''} {e.get('value')}".strip())
    if n and _PLAIN.match(str(e.get("value") or "").strip()):
        side = "lt" if n.group("lt") else "gt"
        return side, {**e, "as_reported": _orig_text(e)}
    return None


def _orig_text(e, note=True):
    """'about 5 GPa (note)': a v2 entry as the paper wrote it."""
    t = " ".join(
        str(x) for x in (e.get("value"), e.get("unit")) if x not in (None, "")
    )
    return f"{t} ({e['note']})" if note and e.get("note") else t


def normalize_entry(field, e):
    """A v2 numeric entry with its value in the plain form (plain_number);
    the paper's form is kept as as_reported."""
    if not isinstance(e, dict) or "unit" not in e:
        return e
    v = e.get("value")
    if field == "lattice_parameters" and isinstance(v, dict):
        new = {}
        for k, p in v.items():
            if isinstance(p, dict) and isinstance(p.get("value"), str):
                pv = plain_number(p["value"])
                if pv != p["value"]:
                    p = {**p, "value": pv, "as_reported": _orig_text(p, False)}
            new[k] = p
        return {**e, "value": new} if new != v else e
    if field not in NUMERIC_KIND or not isinstance(v, str):
        return e
    pv = plain_number(v)
    return e if pv == v else {**e, "value": pv, "as_reported": _orig_text(e)}


def _to_kelvin(x, unit):
    u = _unit_key(unit)
    if u in {_unit_key(k) for k in _KELVIN}:
        return x
    if u in {_unit_key(f) for f in _FAHRENHEIT}:
        return (x - 32) * 5 / 9 + 273.15
    return x + 273.15


def _unit_key(unit):
    import unicodedata

    u = unicodedata.normalize("NFKC", str(unit or "")).strip()
    return re.sub(r"\s+", " ", u.replace("⁻", "-").replace("−", "-"))


def _number_problem(field, value, unit, kind):
    """Reason not to write one numeric value, or None."""
    v = str(value or "").strip()
    if field == "measurement_pressure":
        v = _power_of_ten(v) or v
    if field in ("measurement_temperature", "measurement_pressure") and (
        _NO_NUMBER.match(v)
    ):
        return None  # 'room temperature', 'ambient': handled by the field
    ok = _PLAIN.match(v) or (
        field == "scan_range_2theta" and _PLAIN_RANGE.match(v)
    )
    if not ok:
        return f"not one plain number: {v!r}"
    allowed = {_unit_key(u) for u in UNITS[kind]}
    if field == "radiation_wavelength" and _unit_key(unit) == "keV":
        return None  # an X-ray energy: λ = hc/E, written as derived
    if _unit_key(unit) not in allowed:
        return f"unit {unit!r} is not accepted for a {kind} value"
    if kind == "temperature":
        x = float(re.sub(r"\(\d+\)", "", v).replace("−", "-"))
        k = _to_kelvin(x, unit)
        if k > _MAX_KELVIN or k < 0:
            return f"implausible temperature: {v} {unit}"
        if _unit_key(unit) == "C" and x <= 20:
            return f"ambiguous: '{v} C' can be a charge rate (C-rate)"
        if re.fullmatch(r"[1-9]\d{0,2}\.\d{3}", v) and (
            _to_kelvin(x * 1000, unit) <= _MAX_KELVIN
        ):  # '1.200 °C': 1.2 or 1200; '293.150 K' can only be 293.15
            return f"ambiguous: in '{v}' the point may separate thousands"
    return None


def numeric_problem(field, e):
    """Reason not to write a format-v2 entry of a numeric field, or None.
    Older plain values (no 'unit' key) are not checked here."""
    if not isinstance(e, dict) or "value" not in e or "unit" not in e:
        return None
    if field == "lattice_parameters" and isinstance(e["value"], dict):
        for key, p in e["value"].items():
            if not isinstance(p, dict):
                return f"lattice parameter {key}: no value and unit"
            kind = _LATTICE_KIND.get(str(key).lower(), "angle")
            why = _number_problem(field, p.get("value"), p.get("unit"), kind)
            if why:
                return f"lattice parameter {key}: {why}"
        return None
    kind = NUMERIC_KIND.get(field)
    if not kind:
        return None
    return _number_problem(field, e.get("value"), e.get("unit"), kind)


SCHEMA_NAME = "xrdreader-cif-aligned"
SCHEMA_VERSION = "0.1"
FINAL_NAME = "04_phase3_validated_FINAL.json"
ENRICHED_NAME = "02_phase2_enriched.json"
OUT_NAME = "cif_aligned.json"

LEGACY_FIELDS = (
    "chemical_formula", "formula_weight", "crystal_structure",
    "space_group_number", "space_group", "lattice_parameters",
    "cell_volume", "formula_units_Z", "database_refs", "xray_density",
    "context_temperature", "radiation", "radiation_wavelength",
    "scan_range_2theta", "step_size", "software", "profile_function",
    "reported_phases", "wyckoff_positions", "peak_positions_2theta",
    "fwhm", "miller_indices",
    # sample / measurement conditions (Step II outputs from 2026-11 on)
    "measurement_temperature", "synthesis_temperature", "sample_form",
    "measurement_pressure", "measurement_atmosphere", "diffraction_geometry",
    "diffractometer", "facility", "beamline",
    "instrument",  # before 2026-11-25: one field, split by split_instrument()
)  # fmt: skip

HC_KEV_ANGSTROM = 12.398419843320026  # lambda[A] = hc / E[keV]
REFINEMENT_SOFTWARE = (
    r"topas|gsas|fullprof|maud|jana|rietan|profex|bgmn|rietica|shelxl"
    r"|shelx ?97|winplotr|olex2|expgui|pdfgui"
)
INSTRUMENTS = (
    r"bruker\s+d\d|\bd8\b|d2 phaser|rigaku|smartlab(?! studio)|ultima|"
    r"miniflex|panalytical(?!.*high ?score)|x'?pert\s*(pro|powder|mpd)|"
    r"empyrean|aeris|\bstoe\b|stadi|philips\s*pw|shimadzu\s*xrd|dron-?\d|"
    r"siemens\s*d\d|seifert|inel|huber"
)
DEVICE = {
    "synch": r"synchrotron|beamline|\bAPS\b|ESRF|SPring-8|PETRA|NSLS"
    r"|Diamond Light|\bSLS\b|\bALS\b|SSRL|CHESS|BESSY|DESY"
}
# Synchrotron facilities (names as papers write them) for
# _diffrn_source.facility; the matched text is written as reported.
FACILITY = (
    r"Advanced Photon Source|\bAPS\b|\bESRF\b|European Synchrotron[\w ]*?Facility"
    r"|SPring-?8|PETRA[- ]?(?:III|IV)?|\bDESY\b|NSLS(?:-II)?"
    r"|National Synchrotron Light Source(?: II)?|Diamond Light Source"
    r"|Swiss Light Source|\bSLS\b|Advanced Light Source|\bALS\b"
    r"|\bSSRL\b|Stanford Synchrotron Radiation Light ?source|\bCHESS\b"
    r"|BESSY(?: ?II)?|\bALBA\b|\bSOLEIL\b|\bElettra\b|MAX ?IV"
    r"|Australian Synchrotron|Canadian Light Source|\bCLS\b"
    r"|Pohang Light Source|\bPLS(?:-II)?\b|Shanghai Synchrotron Radiation Facility"
    r"|\bSSRF\b|\bBSRF\b|Photon Factory|\bKEK\b|\bNSRRC\b|Taiwan Photon Source"
    r"|\bTPS\b|\bLNLS\b|\bSirius\b|\bCAMD\b|\bNSRL\b|\bHASYLAB\b"
)
# Beamline names: 'BL02B1', '11-BM', '17-BM-B', 'ID22', 'BM01', 'I11',
# 'P02.1', 'X7B', '2-1', or a word before/after 'beamline'.
BEAMLINE = (
    r"\bBL ?\d+[A-Z]?\d*(?:[-.]\d+)?[A-Z]?\b|\b\d{1,2}-(?:ID|BM)(?:-[A-Z])?\b"
    r"|\b(?:ID|BM)\d{2}[A-Z]?\b|\bI\d{2}(?:-\d)?\b|\bP\d{2}(?:\.\d)?\b"
    r"|\bX\d{1,2}[A-Z]\b|\b\d{1,2}-\d\b"
    r"|(?<=beamline )[A-Z0-9][\w.-]*|[A-Z0-9][\w.-]*(?= beamline)"
)


def split_instrument(text):
    """('lab', text) for a laboratory diffractometer, else
    ('synchrotron', facility or None, beamline or None) with each part
    copied from the reported text (never looked up or completed)."""
    fac = re.search(FACILITY, text, re.I)
    bl = re.search(BEAMLINE, text)
    synch_word = re.search(r"synchrotron|beamline", text, re.I)
    lab = re.search(INSTRUMENTS, text, re.I)
    if not (fac or synch_word or (bl and not lab)):
        return ("lab", text)
    return (
        "synchrotron",
        fac.group(0) if fac else None,
        bl.group(0) if bl else None,
    )


# _database_related.database_id must be one of the CIF enumeration states
CIF_DATABASE_ID = {"JCPDS": "PDF", "ICDD": "PDF", "PDF": "PDF",
                   "ICSD": "ICSD", "ICDS": "ICSD", "COD": "COD",
                   "CSD": "CSD", "CCDC": "CSD"}  # fmt: skip
# _space_group.crystal_system enumeration (rhombohedral -> trigonal)
CRYSTAL_SYSTEM_WORDS = {
    "triclinic": "triclinic", "anorthic": "triclinic",
    "monoclinic": "monoclinic", "orthorhombic": "orthorhombic",
    "tetragonal": "tetragonal", "trigonal": "trigonal",
    "rhombohedral": "trigonal", "hexagonal": "hexagonal", "cubic": "cubic",
}  # fmt: skip
_W = r"(?<![a-z])"  # word start; '_' allowed after (CALPHAD 'FCC_A1')
# abbreviations that name the system (fcc = face-centered cubic, hcp =
# hexagonal close-packed; Ramsdell 2H / 3R / 3C). Structure types (B2, L1_2,
# spinel, ...) and 'body-centered' alone (cubic or tetragonal) are not here
LATTICE_SYSTEM = [
    (rf"{_W}fcc(?![a-z])|{_W}bcc(?![a-z])", "cubic"),
    (rf"{_W}fct(?![a-z])|{_W}bct(?![a-z])", "tetragonal"),
    (rf"{_W}hcp(?![a-z])", "hexagonal"),
    # Ramsdell polytype symbols: 2H-MoS2, 4H-SiC, 3R-, 3C-SiC
    (r"\b\d+h-", "hexagonal"), (r"\b\d+r-", "trigonal"),
    (r"\b3c-", "cubic"),
]  # fmt: skip


SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")

# --------------------------------------------------------------------------
# value helpers
# --------------------------------------------------------------------------

_NUM = r"-?\d+(?:\.\d+)?(?:\s?\(\d+\))?"


def V(value, reported, units=None, **extra):
    """A schema value: normalized value, units, and the text as stored."""
    out = {"value": value}
    if units:
        out["units"] = units
    out["reported"] = reported
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _num(text):
    """First number (with an optional (su)) in text, as a CIF-style
    string."""
    m = re.search(_NUM, str(text).replace("−", "-"))
    return m.group(0).replace(" ", "") if m else None


_TWO_THETA = re.compile(r"[ΔΔ∆]?\s*2\s*[θΘ]|[ΔΔ∆]?\s*2\s*theta|\\q", re.I)


def _num_no_2theta(text):
    """_num after removing the '2θ' / 'Δ2θ' label, whose '2' is not a value."""
    return _num(_TWO_THETA.sub(" ", str(text)))


# laboratory and synchrotron X-ray wavelengths in A (Ag K-beta 0.50 ...
# Cr K-alpha 2.29; hard synchrotron ~0.1); outside this a reported value
# is a unit or transcription error and is not written
XRAY_WAVELENGTH_RANGE = (0.05, 3.0)
# characteristic laboratory K-lines (A): Cu, Mo, Co, Fe, Cr, Ag, Ni
LAB_K_LINES = (
    1.5406,
    1.5444,
    1.5418,
    1.3922,
    0.7093,
    0.7136,
    0.7107,
    0.71073,
    0.6323,
    1.7890,
    1.7929,
    1.7902,
    1.9360,
    1.9373,
    2.2897,
    2.2909,
    0.5594,
    0.5608,
    1.6579,
    1.54,
)
# the K lines of each laboratory anode (Å), for the factor-of-ten check
_K_LINES_BY_ANODE = {
    "Cu": (1.5406, 1.5444, 1.5418, 1.3922),
    "Mo": (0.7093, 0.7136, 0.7107, 0.6323),
    "Co": (1.7890, 1.7929, 1.7902, 1.6208),
    "Fe": (1.9360, 1.9400, 1.9373, 1.7566),
    "Cr": (2.2897, 2.2936, 2.2909, 2.0849),
    "Ag": (0.5594, 0.5638, 0.5608, 0.4970),
    "Ni": (1.6579, 1.6617, 1.6591, 1.5001),
}
_NAMED_ANODE = re.compile(r"(?<![A-Za-z])(Cu|Mo|Co|Fe|Cr|Ag|Ni)\s*-?\s*K")


def _tenth_of_named_line(x, radiation_text):
    """('Cu', 1.5406) if x Å is a tenth of a K line of the anode the
    radiation names ('Cu Kα' with 0.15406 Å: the nm number written with the
    Å unit), else None. Only when the anode line is named: a synchrotron
    wavelength near 0.154 Å is real."""
    for anode in dict.fromkeys(_NAMED_ANODE.findall(radiation_text or "")):
        for line in _K_LINES_BY_ANODE[anode]:
            if abs(x * 10 - line) < 0.002:
                return anode, line
    return None


# a wavelength text that names its own (non-laboratory) source
_OWN_SOURCE = (
    DEVICE["synch"]
    + r"|neutron|\bNPD\b|time[- ]of[- ]flight|\bS-?XRP?D\b|beam\s*line"
)


def _other_anode_line(x, radiation_text):
    """A reason when the radiation names anode K lines ('Cu Kα') and x Å is
    none of them (2.0785 Å with Cu Kα: a neutron wavelength given to the
    X-ray figure). None when no anode is named or x matches one."""
    anodes = list(dict.fromkeys(_NAMED_ANODE.findall(radiation_text or "")))
    if not anodes or any(
        abs(x - line) < 0.01 for a in anodes for line in _K_LINES_BY_ANODE[a]
    ):
        return None
    lines = ", ".join(f"{a} {_K_LINES_BY_ANODE[a][0]} Å" for a in anodes)
    return f"does not match the K lines of the named radiation ({lines})"


# what a figure's own caption / plot notes say about the probe
_NEUTRON = r"neutron|\bNPD\b|time[- ]of[- ]flight"
_SYNCH = DEVICE["synch"] + r"|high[- ]energy x-ray|\bHEXRD\b"
_XRAY = r"x-ray|\bXRD\b|\bXRPD\b|\bPXRD\b"
_LAB = (
    r"conventional|laborator|\blab\b|x-ray tube|sealed tube|"
    r"\b(?:Cu|Co|Mo|Fe|Cr|Ag)\s*-?\s*K\s*-?\s*[αɑa]"
)


def figure_probe(text):
    """'neutron', 'synchrotron', 'mixed' or None from a figure's caption and
    plot notes. The caption describes the figure itself, so it overrides a
    radiation value stored for the document or extracted wrongly."""
    neu = re.search(_NEUTRON, text, re.I)
    syn = re.search(_SYNCH, text, re.I)
    xray = re.search(_XRAY, text, re.I)
    lab = re.search(_LAB, text, re.I)
    if neu and not (xray or syn):
        return "neutron"
    if syn and not (neu or lab):
        return "synchrotron"
    if (neu and (xray or syn)) or (syn and lab):
        return "mixed"
    return None


ROCKING = r"rocking|\bω\b|ω-scan|omega|mosaic"


_RATE = (
    r"(?:°\s*C|K)\s*/\s*(?:s|min|h)\b|K\s*min|°\s*C\s*min|"
    r"\bmin\s*(?:[-−⁻]\s*[1¹]|\^-1)|\brate\b"
)
# a temperature range: "25-800 °C", "900 and 1100 °C", "between 800 and"
_T_RANGE = r"\d\s*(?:°|◦|K|C)?\s*(?:to|and|[-–])\s*-?\d|\bbetween\b"
_LATTICE_TERM = re.compile(
    r"(?<![A-Za-z])(a|b|c|α|β|γ|alpha|beta|gamma|V)\s*[=:]\s*"
    r"(-?\d+(?:\.\d+)?(?:\s?\(\d+\))?)\s*(nm\^?3|nm³|Å\^?3|Å³|A\^?3|nm|Å|A\b|˚A|°|◦|º|deg)?"
)


def _lattice_dict(val):
    """Lattice parameters as a dict, or None if they cannot be read.
    A dict is returned as is; free text such as 'a = 8.165(44) Å,
    b = 6.576(36) Å, ...' is read when every parameter is given once
    (several values for the same parameter, e.g. per sample, are not
    guessed between)."""
    if isinstance(val, dict):
        return val
    if not isinstance(val, str) or not val.strip():
        return None
    out = {}
    for p, num, unit in _LATTICE_TERM.findall(val):
        key = {"α": "alpha", "β": "beta", "γ": "gamma"}.get(p, p)
        key = key.lower() if key != "V" else "V"
        text = f"{num} {unit}".strip()
        if key in out and out[key] != text:
            return None  # the same parameter twice: ambiguous
        out[key] = text
    if not any(k in out for k in ("a", "b", "c")):
        return None
    return out


def _outside_range(field, value):
    """Reason if a numeric value is outside its CIF dictionary range."""
    e = load_cif_fields()["fields"].get(field) or {}
    rng = e.get("range") or ""
    if ":" not in rng or value is None:
        return None
    try:
        x = float(re.sub(r"\(\d+\)", "", str(value)))
    except ValueError:
        return None
    lo, hi = rng.split(":")
    if (lo and x < float(lo)) or (hi and x > float(hi)):
        return f"{value} is outside the CIF range {rng} for this item"
    return None


def _legend(entries):
    """Legend entries as rows {panel, label, color, linestyle}. Step I
    stores plain labels, {label, color, linestyle, ...} or, for a
    multi-panel figure, {panel, entries: [...]}."""
    rows = []
    for e in _as_list(entries):
        if isinstance(e, dict) and isinstance(e.get("entries"), list):
            rows += [
                {"panel": e.get("panel"), **r} for r in _legend(e["entries"])
            ]
        elif isinstance(e, dict):
            row = {
                k: e.get(k)
                for k in ("panel", "label", "color", "linestyle")
                if e.get(k) not in (None, "")
            }
            if row:
                rows.append(row)
        elif str(e).strip():
            rows.append({"label": str(e)})
    return rows


def _kalpha_type(text):
    """'Cu K\\a', 'Co K\\a~1~', ... for the last 'X Kα' named in text."""
    found = re.findall(
        r"\b(Cu|Co|Mo|Ag|Fe|Cr|W|Ga|In)\s*-?\s*K\s*-?\s*"
        r"(?:[αɑá]|a(?![b-z])|alpha)\s*(1\s*,\s*2|1|2)?",
        str(text),
    )
    if not found:
        return None
    sym, sub = found[-1]
    line = {"1": "~1~", "2": "~2~"}.get(sub.replace(" ", ""), "")
    return f"{sym} K\\a" + line


def _float(numstr):
    return float(re.sub(r"\(\d+\)", "", numstr)) if numstr else None


def _scale(numstr, factor):
    """Scale a CIF-style number keeping its su in the last digits."""
    base = re.sub(r"\(\d+\)", "", numstr)
    su = re.search(r"\((\d+)\)", numstr)
    decimals = len(base.split(".")[1]) if "." in base else 0
    shift = round(-__import__("math").log10(factor)) if factor < 1 else 0
    new_dec = max(0, decimals - round(__import__("math").log10(factor)))
    new_dec = max(new_dec, decimals - shift) if factor < 1 else new_dec
    val = f"{float(base) * factor:.{new_dec}f}"
    return val + (f"({su.group(1)})" if su else "")


def _length_angstrom(text):
    n = _num(text)
    if n is None:
        return None, None
    if re.search(r"\bnm\b", str(text)):
        return _scale(n, 10), "converted from nm"
    return n, None


def _as_list(value):
    if value in (None, "", [], {}):
        return []
    return value if isinstance(value, list) else [value]


def _reported(entry):
    """'500 °C (annealing, 2 h)': a condition entry's value with its note.
    A value cut out of a longer one (a facility or beamline from an
    instrument) keeps the full text it was cut from."""
    if entry.get("as_reported"):
        return entry["as_reported"]
    note = entry.get("note")
    return f"{entry['value']} ({note})" if note else entry["value"]


def _text(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


_KPA = {
    "gpa": 1e6,
    "mpa": 1e3,
    "kpa": 1.0,
    "pa": 1e-3,
    "bar": 100.0,
    "mbar": 0.1,
    "atm": 101.325,
    "torr": 0.133322,
}


_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_PRESSURE_UNIT = r"(GPa|MPa|kPa|Pa|mbar|bar|atm|Torr)\b"


def pressure_range(text):
    """True if the text gives a pressure range ('10–30 GPa', '0 to 5 GPa'),
    not one pressure: it is not written as one value."""
    t = str(text or "").replace("−", "-").replace("–", "-")
    if re.search(r"[×*·]\s*10|(?<![A-Za-z])[xX]\s*10|10\s*(?:\^|\*\*)", t):
        return False  # a power of ten: '2 x 10-8 mbar'
    return bool(
        re.search(
            r"(?<![\d.])\d+(?:\.\d+)?\s*(?:-|to)\s*\d+(?:\.\d+)?\s*"
            + _PRESSURE_UNIT,
            t,
            re.I,
        )
    )


def _kilopascal(text):
    """'5.2 GPa' -> 5200000.0 (kPa); '2 × 10⁻⁸ mbar', '2 x 10^-8 mbar',
    '1.5×10−6 Torr', '10^-8 mbar', '2e-8 mbar' are read with their power of
    ten. None without a number and unit, for a range ('10–30 GPa'), or with
    a power of ten that cannot be read (never the exponent alone: '10^-8
    mbar' is not 8 mbar)."""
    t = str(text or "")
    # a superscript exponent is a power: '10⁻⁸' -> '10^-8'
    t = re.sub(
        r"10\s*([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)",
        lambda m: "10^" + m.group(1).translate(_SUPERSCRIPT),
        t,
    ).translate(_SUPERSCRIPT)
    t = t.replace("−", "-").replace("–", "-")
    # mantissa x 10 ^ exponent ('2 x 10-8', '2 × 10^-8') or 10 ^ exponent
    # ('10^-8'); a bare '10-30 GPa' is a range, not 10^-30
    m = re.search(
        r"(?:(?<![\d.])(\d+(?:\.\d+)?)\s*[×xX*·]\s*)?(?<![\d.])10\s*"
        r"(\^|\*\*|E)?\s*([-+]?\s*\d+)\s*" + _PRESSURE_UNIT,
        t,
        re.I,
    )
    if m and (m.group(1) or m.group(2)):
        mant = float(m.group(1)) if m.group(1) else 1.0
        exp = int(re.sub(r"\s", "", m.group(3)))
        v = mant * 10.0**exp
        return float(f"{v * _KPA[m.group(4).lower()]:.6g}")
    if pressure_range(t):
        return None
    if re.search(
        r"(?:[×*·]|(?<![A-Za-z])[xX])\s*10\s*(?:\^|\*\*|[-+]|\d)"
        r"|10\s*(?:\^|\*\*)",
        t,
    ):
        return (
            None  # a power of ten not read: no value rather than a wrong one
        )
    m = re.search(
        # an optional standard uncertainty after the number: '30(1) GPa'
        r"(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\(\d+\))?\s*" + _PRESSURE_UNIT,
        t,
        re.I,
    )
    if not m:
        return None
    return float(f"{float(m.group(1)) * _KPA[m.group(2).lower()]:.6g}")


def _kelvin(text):
    """'−100 °C' -> 173.15. A minus may be '-', '−' (U+2212) or '–'; a dash
    between two numbers ('25–100 °C') is a range, not a sign."""
    m = re.search(
        # an optional standard uncertainty: '571(2) K'
        r"((?<![\d.])(?<![\d.]\s)[-−–])?(\d+(?:\.\d+)?)(?:\(\d+\))?"
        r"\s*(?:°|◦|º|˚|o\s*)?\s*(C\b|K\b|℃)",
        text,
    )
    if not m:
        return None
    v = float(m.group(2)) * (-1 if m.group(1) else 1)
    if m.group(3) == "K":
        return round(v, 2)
    return round(v + 273.15, 2)


def _with_su(kelvin, text):
    """The temperature in K with the paper's standard uncertainty in CIF
    form ('300(5) K' -> '300(5)', '27(2) °C' -> '300(2)'), or None when the
    paper gives no uncertainty. The uncertainty is the same in K and °C."""
    m = re.search(r"(\d+)(?:\.(\d+))?\((\d+)\)", str(text))
    if kelvin is None or not m:
        return None
    d = len(m.group(2) or "")
    return f"{kelvin:.{d}f}({m.group(3)})"


def _miller_indices(text):
    """'(0 0 12)' -> ['0', '0', '12']; '(002)' -> ['0', '0', '2'];
    '(1 1 -2 0)' / '(11-20)' -> ['1', '1', '0'] (hkil -> hkl);
    'α(110)', 'Fe3O4 (311)' -> the indices in brackets. Indices written apart
    (spaces or commas) may have several digits; written together each digit
    is one index. Four indices must satisfy i = -(h+k), else None. Any other
    count is returned as is (the caller drops it)."""
    t = re.sub(r"^[A-Za-z][\w()-]*\s*:", "", str(text))
    t = t.replace("−", "-").replace("–", "-")
    t = re.sub(r"(\d)[̄̅]", r"-\1", t)  # 1̄ (combining bar) -> -1
    t = re.sub(r"¯\s*(\d)", r"-\1", t)  # ¯2 (macron before) -> -2
    groups = re.findall(r"[(\[{]\s*([-\d\s,]+?)\s*[)\]}]", t)
    if len(groups) > 1:
        return []  # several reflections in one value: dropped
    core = groups[-1] if groups else re.sub(r"[^\d\-\s,]", "", t)
    if re.search(r"\d[\s,]+-?\d", core.strip()):
        idx = re.findall(r"-?\d+", core)
    else:
        idx = re.findall(r"-?\d", core)
    if len(idx) == 4:
        h, k, i, l_ = (int(x) for x in idx)
        # i = -(h+k); a PDF often loses the bar ('(1010)' for (10-10)),
        # so |i| = |h+k| is accepted too. '(0012)' (i = 1, h+k = 0) is not
        # an hkil
        if i != -(h + k) and abs(i) != abs(h + k):
            return None
        if i == 0 and h + k != 0:
            return None
        idx = [idx[0], idx[1], idx[3]]
    return idx


# --------------------------------------------------------------------------
# space groups (reuse the full ITA table of Step III)
# --------------------------------------------------------------------------


def _sg_table():
    from diffai.xrdreader import phase_III_verifyJSON as p3

    return p3._SG_TO_NUM, p3._normalize_sg_symbol


_SCREWS = {"21", "31", "32", "41", "42", "43", "61", "62", "63", "64", "65"}


# accepted unit -> (unit the converter writes, power of ten or factor)
_TO_CIF_UNIT = {
    "temperature": {**{u: ("K", 0) for u in _KELVIN},
                    **{u: ("°C", 0) for u in _CELSIUS},
                    **{u: ("°C", "F") for u in _FAHRENHEIT}},
    "pressure": {u: ("kPa", f) for u, f in _PRESSURE.items()},
    "length": {**{u: ("Å", 0) for u in _ANGSTROM}, "nm": ("Å", 1),
               "pm": ("Å", -2)},
    "volume": {"Å3": ("Å3", 0), "A3": ("Å3", 0), "Å^3": ("Å3", 0),
               "A^3": ("Å3", 0), "A˚3": ("Å3", 0), "˚A3": ("Å3", 0),
               "nm3": ("Å3", 3), "nm^3": ("Å3", 3), "pm3": ("Å3", -6)},
    "density": {u: ("g/cm3", k) for u, k in _DENSITY.items()},
    "angle": {**{u: ("°", 0) for u in _DEGREE},
              "rad": ("°", 57.29577951308232),
              "radian": ("°", 57.29577951308232),
              "radians": ("°", 57.29577951308232),
              "mrad": ("°", 0.05729577951308232),
              "arcmin": ("°", 1 / 60), "′": ("°", 1 / 60), "'": ("°", 1 / 60),
              "arcsec": ("°", 1 / 3600), "arc sec": ("°", 1 / 3600),
              "″": ("°", 1 / 3600), '"': ("°", 1 / 3600)},
}  # fmt: skip


def _shift(value, k):
    """'543.1(2)' moved by 10**k as text: _shift('543.1(2)', -2) = '5.431(2)';
    the standard uncertainty keeps its meaning."""
    m = re.match(r"^([-−]?)(\d+)(?:\.(\d+))?(\(\d+\))?$", value)
    if not m:
        return None
    sign, ip, fp, su = (
        m.group(1).replace("−", "-"),
        m.group(2),
        m.group(3) or "",
        m.group(4),
    )
    digits, point = ip + fp, len(ip) + k
    if point <= 0:
        digits, point = "0" * (1 - point) + digits, 1
    pad = max(0, point - len(digits))
    digits += "0" * pad
    if su and pad:  # trailing zeros added: the uncertainty grows with them
        su = f"({int(su[1:-1]) * 10 ** pad})"
    ints, frac = digits[:point].lstrip("0") or "0", digits[point:]
    return sign + ints + ("." + frac if frac else "") + (su or "")


def _to_cif_number(value, unit, kind):
    """(value, unit) in the unit the converter writes, or None."""
    table = _TO_CIF_UNIT.get(kind)
    if not table:
        return value, unit
    hit = {_unit_key(u): t for u, t in table.items()}.get(_unit_key(unit))
    if not hit:
        return None
    target, f = hit
    v = str(value).strip().replace("−", "-")
    if kind == "pressure":
        v = _power_of_ten(v) or v
    if isinstance(f, int):
        out = _shift(v, f) if "e" not in v.lower() else None
        if out is None:  # e-notation: a plain float
            out = f"{float(v) * 10.0**f:.6g}"
        return out, target
    x = float(re.sub(r"\(\d+\)", "", v))  # a non-decimal factor: su dropped
    if f == "F":  # Fahrenheit -> Celsius, two decimals
        return f"{(x - 32) * 5 / 9:.2f}".rstrip("0").rstrip("."), target
    if (
        kind == "angle" and f > 0.05
    ):  # rad: four decimals (0.0052 rad = 0.2979)
        return f"{x * f:.4f}".rstrip("0").rstrip("."), target
    return f"{x * f:.6g}", target


def to_cif_units(field, e):
    """A checked v2 numeric entry with value and unit in the CIF unit; the
    paper's form stays as as_reported."""
    if not isinstance(e, dict) or "unit" not in e:
        return e
    note = e.get("note")
    orig = e.get("as_reported") or _orig_text(e)
    if field == "lattice_parameters" and isinstance(e.get("value"), dict):
        new = {}
        for key, p in e["value"].items():
            kind = _LATTICE_KIND.get(str(key).lower(), "angle")
            got = _to_cif_number(p.get("value"), p.get("unit"), kind)
            if got is None:
                return e
            new[key] = {
                "value": got[0],
                "unit": got[1],
                "as_reported": p.get("as_reported") or _orig_text(p, False),
            }
        return {**e, "value": new}
    kind = NUMERIC_KIND.get(field)
    if (
        not kind
        or kind in ("mass", "count")
        or not re.search(r"\d", str(e.get("value")))
    ):
        return e
    if field == "scan_range_2theta":
        return e  # a range: unit already checked
    got = _to_cif_number(e.get("value"), e.get("unit"), kind)
    if got is None or (got[0], got[1]) == (e.get("value"), e.get("unit")):
        return e  # (an as_reported set by normalize_entry stays)
    del note
    return {**e, "value": got[0], "unit": got[1], "as_reported": orig}


# The agent's own doubt (format v2): when it keeps a value that is not this
# work's X-ray diffraction value, its note starts with one of these tags
# (prompt). Only the tag is tested, not free text; 'not measured' is kept as
# the one plain phrase older outputs use. Not for fields where a card or
# reference IS the value.
DOUBT_TAGS = ("reference:", "calculated:", "other technique:")
# 'not measured' ending a phrase ('ZnO card values (not measured)'), not
# 'furnace temperature not measured independently'
_NOT_MEASURED = re.compile(r"\bnot measured\b(?!\s+\w)", re.I)
_DOUBT_EXEMPT = {"database_refs", "reported_phases"}
# a tag that does not drop the value of this field: the X-ray density is
# calculated from the cell by definition
_TAG_KEEPS = {"xray_density": ("calculated:",)}
# ... unless the note names a theory calculation
_THEORY = re.compile(
    r"\b(?:DFT|first[- ]principles|ab[- ]initio|PBE|LDA|GGA|simulat\w*|"
    r"theor\w*|relaxed|optimi[sz]ed|molecular dynamics)\b",
    re.I,
)


def doubtful_entry(field, e):
    """Reason not to write a v2 entry, from the agent's note, or None."""
    if field in _DOUBT_EXEMPT or not isinstance(e, dict) or "value" not in e:
        return None
    note = str(e.get("note") or "").strip()
    if note.lower().startswith(
        _TAG_KEEPS.get(field, ())
    ) and not _THEORY.search(note):
        return None  # e.g. the X-ray density calculated from the cell
    if note.lower().startswith(DOUBT_TAGS) or _NOT_MEASURED.search(note):
        return (
            "the agent's note marks it as not this work's XRD value: " + note
        )
    return None


def screw_brackets(text, sep="_"):
    """'P2(1)/c' -> 'P2_1/c', 'P6(3)/mmc' -> 'P6_3/mmc', 'P3(1)21' ->
    'P3_121'. Only a real screw axis n(m) (n = 2, 3, 4, 6 and 0 < m < n,
    written right after its digit) is changed; a symbol with its own number
    in brackets ('P-1 (2)', 'P2 (3)', 'C2 (5)', 'P2_1 (4)') is left as is."""

    def rep(m):
        n, k = int(m.group(1)), int(m.group(2))
        if n in (2, 3, 4, 6) and 0 < k < n:
            return f"{n}{sep}{k}"
        return m.group(0)

    return re.sub(r"(?<![\d_])(\d)\((\d)\)", rep, str(text))


def _sg_candidates(symbol):
    s = unicodedata.normalize("NFKC", symbol).translate(SUBSCRIPTS)
    # NFKC turns the macron '¯' into ' ' + U+0304; overline is U+0305
    s = s.replace(" ̄", "¯").replace("̄", "¯").replace("̅", "¯")
    s = re.sub(r"(\d)¯", r"-\1", s)  # bar after a digit belongs to it
    s = re.sub(r"¯(\d)", r"-\1", s)
    # 'P2(1)/c', 'P6(3)/mmc': a screw axis written with brackets (before
    # the spaces go: 'P2 (3)' is P2 with its number, not P2_3)
    s = re.sub(r"\s+", "", screw_brackets(s)).replace("−", "-")
    # ':H' (hexagonal axes) is the setting the plain R symbol already means;
    # other suffixes (':R', origin ':1'/':2') change the setting: not removed
    s = re.sub(r":H$", "", s, flags=re.I)
    yield s
    # P63/mmc -> P6_3/mmc (screw axes written without underscore)
    yield re.sub(
        r"(?<![\d_])(\d)(\d)(?=/|[a-zA-Z]|$)",
        lambda m: (
            m.group(1) + "_" + m.group(2)
            if m.group(0) in _SCREWS
            else m.group(0)
        ),
        s,
    )
    yield s.replace("_", "")


def lookup_space_group(symbol):
    """Return (ITA number, symbol to report) or (None, None).

    The reported symbol keeps the author's setting (e.g. 'Cmca', 'P21/n');
    only spelling slips that do not change the setting (missing bar or
    screw underscore, e.g. 'Fm3m') are replaced by the standard symbol.
    """
    table, norm = _sg_table()
    standard = {}
    for key, num in table.items():  # first key per number = standard
        standard.setdefault(num, key)
    for cand in _sg_candidates(symbol):
        cand = norm(cand)
        if cand in table:
            num = table[cand]
            std = standard[num]
            same = re.sub(r"[-_]", "", std) == re.sub(r"[-_]", "", cand)
            return num, std if same else cand
    return None, None


def cif_hm(symbol):
    """'P6_3/mmc' -> 'P 63/m m c' (CIF spacing, screw without '_')."""
    lattice, rest = symbol[0], symbol[1:]
    parts = re.findall(r"-?\d(?:_\d)?(?:/[a-z])?|[a-z]", rest)
    return " ".join([lattice] + [p.replace("_", "") for p in parts])


@lru_cache(maxsize=1)
def _sg_notations():
    """Indexes of space_groups.json: full H-M, Schoenflies and Hall."""
    path = Path(__file__).with_name("space_groups.json")
    settings = json.loads(path.read_text(encoding="utf-8"))["settings"]
    full, schoen, hall, short = {}, {}, {}, {}
    for s in settings:
        full.setdefault(re.sub(r"[\s_]", "", s["full"]), s)
        short.setdefault(re.sub(r"[\s_]", "", s["short"]), s)
        hall.setdefault(s["hall"].replace(" ", "").lower(), s)
        # Schoenflies -> the ITA standard (first) setting of that number
        schoen.setdefault(_schoen_key(s["schoenflies"]), s)
    return full, schoen, hall, short


def _schoen_key(symbol):
    return re.sub(r"[\s^_.{}]", "", symbol.translate(SUPERSCRIPTS)).lower()


def lookup_other_notation(symbol):
    """Full H-M, Schoenflies or Hall symbol -> (number, short H-M, note)."""
    full, schoen, hall, short = _sg_notations()
    s = unicodedata.normalize("NFKC", symbol).translate(SUBSCRIPTS)
    s = s.replace("−", "-")
    for key, table, how in (
        (re.sub(r"[\s_]", "", s), short, "symbol of a non-standard setting"),
        (re.sub(r"[\s_]", "", s), full, "full Hermann-Mauguin symbol"),
        (_schoen_key(s), schoen, "Schoenflies symbol"),
        (s.replace(" ", "").lower(), hall, "Hall symbol"),
    ):
        hit = table.get(key)
        if hit:
            return hit["number"], hit["short"], f"converted from the {how}"
    return None, None, None


def _fraction(text):
    """'1/4' -> '0.25', '0.3333' -> '0.3333'; symbolic ('x') -> None."""
    t = text.strip().replace("−", "-")
    if re.fullmatch(r"-?\d+/\d+", t):
        a, b = t.split("/")
        return f"{int(a) / int(b):.4f}".rstrip("0").rstrip(".") or "0"
    if re.fullmatch(_NUM, t):
        return t
    if re.fullmatch(r"-?\.\d+(\(\d+\))?", t):  # '.25', '.69395(10)' (CIF)
        return t
    return None


# --------------------------------------------------------------------------
# the converter
# --------------------------------------------------------------------------


ELEMENTS = set(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe "
    "Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In "
    "Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf "
    "Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am "
    "Cm Bk Cf Es Fm Md No Lr D".split()
)


# words that do not name a beamline: 'synchrotron beamline' is not a name
_GENERIC_BEAMLINE = re.compile(
    r"\b(?:the|a|an|synchrotron|beam\s*line|beamlines?|end\s*station|station|"
    r"x-?ray|powder|diffraction|diffractometer|high[- ]energy|hard|"
    r"facility|source|light|not specified|unknown)\b",
    re.I,
)
# fields whose value belongs to one phase
PHASE_FIELDS = (
    "chemical_formula", "formula_weight", "crystal_structure", "space_group",
    "space_group_number", "lattice_parameters", "cell_volume",
    "formula_units_Z", "xray_density", "wyckoff_positions",
)  # fmt: skip
_FORMULA_TOKEN = re.compile(
    r"(?<![A-Za-z])((?:[A-Z][a-z]?[\d.]*){2,})(?![a-z])"
)
_SUBSCRIPT_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def formulas_in(text):
    """Chemical formulas named in a text ('ZnO', 'Cu10Sn3', 'Fe2O3'): two or
    more element symbols, each with an optional count. Lower-cased, without
    dots, for comparing."""
    out = set()
    t = str(text or "").translate(_SUBSCRIPT_DIGITS)
    for m in _FORMULA_TOKEN.finditer(t):
        tok = m.group(1).rstrip(".")
        parts = re.findall(r"([A-Z][a-z]?)[\d.]*", tok)
        if len(parts) >= 2 and all(x in ELEMENTS for x in parts):
            out.add(tok.lower())
    return out


# measurement items whose several paper-level values (not tied to a figure)
# get one measurement block each in the per-paper CIF
UNLINKED_FIELDS = (
    "diffrn_measurement_device_make", "diffrn_source_facility",
    "diffrn_source_beamline", "pd_instr_geometry",
    "diffrn_ambient_environment", "diffrn_ambient_pressure",
)  # fmt: skip
# lattice words that look like formulas ('cubic (FCC)'): never a phase
_LATTICE_ABBREVIATIONS = {
    "FCC",
    "BCC",
    "HCP",
    "FCT",
    "BCT",
    "SC",
    "BCO",
    "FCO",
}
# Set-category items written once per pattern / phase block
SINGLE_MEASUREMENT_FIELDS = (
    "xrdreader_sample_form", "diffrn_ambient_pressure",
    "diffrn_ambient_environment", "diffrn_measurement_device_make",
    "diffrn_source_facility", "diffrn_source_beamline", "pd_instr_geometry",
    "pd_proc_ls_profile_function",
)  # fmt: skip
# text items that name every program used ('SHELXL and Olex2' in IUCr CIFs)
LIST_TEXT_FIELDS = ("computing_structure_refinement",)
# one scan: min, max and step are kept or dropped together
SCAN_RANGE_FIELDS = (
    "pd_meas_2theta_range_min", "pd_meas_2theta_range_max",
    "pd_meas_2theta_range_inc",
)  # fmt: skip
SINGLE_PHASE_FIELDS = (
    "chemical_formula_sum", "chemical_formula_weight", "cell_length_a",
    "cell_length_b", "cell_length_c", "cell_angle_alpha", "cell_angle_beta",
    "cell_angle_gamma", "cell_volume", "cell_formula_units_z",
    "space_group_crystal_system", "space_group_it_number",
    "space_group_name_h_m_alt", "exptl_crystal_density_diffrn",
    "pd_proc_ls_profile_function",
)  # fmt: skip


@lru_cache(maxsize=1)
def _legacy_of():
    """Schema field -> XRDreader field it comes from (for the log)."""
    from diffai.xrdreader.schema import load_field_map

    fm = load_field_map()
    return {
        e["field"]: e["legacy"]
        for e in fm["fields"] + fm.get("xrdreader_extensions", [])
        if e.get("legacy")
    }


def _same_key(value):
    # 'pseudo-Voigt' and 'pseudo Voigt' are the same value
    return re.sub(r"[\W_]+", "", str(value).lower())


def _distinct(entry):
    """The values of an entry, each different value once."""
    items = entry if isinstance(entry, list) else [entry]
    out, seen = [], set()
    for v in items:
        if not isinstance(v, dict) or "value" not in v:
            continue
        key = _same_key(v["value"])
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out


def _count_atoms(text):
    """Atom counts of one formula part ('Ca10(PO4)6(OH)2'), or None."""
    stack, last = [Counter()], None
    for m in re.finditer(
        r"([A-Z][a-z]?)|([(\[])|([)\]])|(\d+/\d+|\d*\.?\d+)|(.)", text
    ):
        el, opn, cls, num, bad = m.groups()
        if bad or (el and el not in ELEMENTS):
            return None
        if el:
            stack[-1][el] += 1
            last = ("el", el)
        elif opn:
            stack.append(Counter())
            last = None
        elif cls:
            if len(stack) == 1:
                return None
            group = stack.pop()
            stack[-1].update(group)
            last = ("grp", group)
        elif num:
            a, _, b = num.partition("/")  # 'Cu1/3' -> 0.3333
            n = float(a) / float(b) if b else float(a)
            if last is None:
                return None
            if last[0] == "el":
                stack[-1][last[1]] += n - 1
            else:
                for e, c in last[1].items():
                    stack[-1][e] += c * (n - 1)
            last = None
    if len(stack) != 1 or not stack[0]:
        return None
    return stack[0]


def formula_sum(text):
    """Reported formula -> CIF _chemical_formula.sum (Hill order).

    Returns None when the text is not one fully specified formula.
    """
    s = _text(text).translate(SUBSCRIPTS)
    note = re.search(r"\s\(([a-z][^)]*)\)?\s*$", s)  # "TiO2 (anatase)"
    if note:
        if re.search(
            r"example|precursor|reagent|substrate|reference|"
            r"standard|impurit|\bnot\b|\bno\b|assumed|expected|"
            r"varied|library|series|system",
            note[1],
        ):
            return None  # the formula is not the measured sample
        s = s[: note.start()]
    s = re.sub(r"(\d)\(\d+\)", r"\1", s)  # drop s.u.: 0.795(7) -> 0.795
    s = s.replace(" ", "")
    total = Counter()
    for i, part in enumerate(re.split(r"[·•*]", s)):
        # a leading multiplier only after '·' (CuSO4·5H2O); at the start it
        # is a grade name ('10Cr15CoMoV'), not a formula
        m = re.match(r"(\d*\.?\d+)(?=[A-Z(])", part) if i else None
        if not i and re.match(r"\d", part):
            return None
        mult = float(m.group(1)) if m else 1.0
        counts = _count_atoms(part[m.end() :] if m else part)
        if counts is None:
            return None
        for e, c in counts.items():
            total[e] += c * mult
    if "C" in total:
        order = ["C"] + (["H"] if "H" in total else [])
        order += sorted(e for e in total if e not in ("C", "H"))
    else:
        order = sorted(total)

    def num(c):
        c = round(c, 4)
        return "" if c == 1 else f"{c:g}"

    return " ".join(e + num(total[e]) for e in order)


class FigureConverter:
    """Convert one legacy figure record into CIF-aligned sections."""

    def __init__(self, fig, methods, evidence=None, from_cif=False):
        self.from_cif = from_cif  # document read from a CIF (from_cif.py)
        self.fig = fig
        self.meta = fig.get("xrd_metadata") or {}
        self.methods = methods or {}
        self.evidence = evidence or {}
        self.phases = {}  # phase name -> section
        self.figure_phase = {}  # values not tied to a named phase
        self._doubt_logged = set()  # doubtful entries already logged
        self._paper_form = {}  # field -> {text in CIF unit: paper's text}
        self._entries_of = {}  # field -> [(joined text, paper text, quote)]
        self._notes_of = {}  # field -> {joined text: the entry's note}
        # field -> {joined text: structure details read from a CIF}
        # (symops of a space group; type_symbol, occupancy of an atom site)
        self._extra_of = {}
        self._limits = {}  # field -> [('lt' | 'gt', entry, level)]
        # (field, level) with an own value that can't be written (a range):
        # no fallback to the paper-level value for it
        self._own_value = set()
        self._fig_formulas = None  # formulas this figure names
        # paper-level setups with several values (two instruments)
        self.paper_setups = []
        self.measurement, self.sample, self.document = {}, {}, {}
        self.unassigned = {}

    # -- helpers ---------------------------------------------------------
    def legacy(self, field):
        """(value, level): figure-level value, else document-level. Format
        v2 entries the agent itself marked as not this work's XRD value are
        left out first (see doubtful_entry), with the reason logged."""
        for src, level in ((self.meta, "figure"), (self.methods, "document")):
            v = src.get(field)
            if v in (None, "", [], {}):
                continue
            v = self._without_doubtful(field, v, level)
            if level == "document" and field in PHASE_FIELDS:
                v = self._this_figures_phases(field, v)
            if v in (None, "", [], {}):
                if (field, level) in self._own_value or any(
                    lv == level for _s, _e, lv in self._limits.get(field, [])
                ):
                    # this level states its own value (a limit, or one that
                    # can't be written, e.g. a range): no paper-level value
                    return None, None
                continue  # all tagged as not this work's: the paper's value
            return self._original(field, v), level
        return None, None

    def _figure_formulas(self):
        """Formulas this figure names: caption, plotted material, plot notes
        and its own phase / formula fields."""
        if self._fig_formulas is None:
            plot = self.fig.get("plot_info") or {}
            own = [
                self.meta.get(f)
                for f in (
                    "reported_phases",
                    "chemical_formula",
                    "phase_labels",
                )
            ]
            text = " ".join(
                _text(x)
                for x in (
                    self.fig.get("caption"),
                    self.fig.get("material"),
                    plot.get("notes"),
                    *own,
                )
                if x
            )
            self._fig_formulas = formulas_in(text)
        return self._fig_formulas

    def _this_figures_phases(self, field, v):
        """Paper-level entries of a phase field without those tied to a
        phase this figure does not mention (the formula in the value or the
        agent's note). Entries tied to no phase are kept."""
        if not isinstance(v, list):
            return v
        mine = self._figure_formulas()
        if not mine:
            return v  # the figure names no phase: nothing to compare
        kept = []
        for e in v:
            if not isinstance(e, dict):
                kept.append(e)
                continue
            named = formulas_in(
                f"{_text(e.get('value'))} {e.get('note') or ''}"
            )
            if named and not named & mine:
                key = (field, "document", id(e))
                if key not in self._doubt_logged:
                    self._doubt_logged.add(key)
                    self.drop(
                        field,
                        "document",
                        _orig_text(e) if "unit" in e else _reported(e),
                        "a paper-level value for another phase ("
                        + ", ".join(sorted(named))
                        + "); this figure names "
                        + ", ".join(sorted(mine)),
                    )
                continue
            kept.append(e)
        return kept

    def _without_doubtful(self, field, v, level):
        if not isinstance(v, list):
            return v
        kept = []
        for e0 in v:
            e = normalize_entry(field, e0)
            lim = limit_entry(field, e)
            if lim:  # 'below 7 K': a bound, kept apart (_write_limits)
                e = normalize_entry(field, lim[1])
            doubt = doubtful_entry(field, e)
            why = doubt or numeric_problem(field, e)
            if why and not doubt:  # its own value, just not writable
                self._own_value.add((field, level))
            if not why and lim:
                key = (field, level, id(e0))
                if key not in self._doubt_logged:
                    self._doubt_logged.add(key)
                    self._limits.setdefault(field, []).append(
                        (lim[0], to_cif_units(field, e), level)
                    )
                continue
            if not why:
                kept.append(to_cif_units(field, e))
                continue
            key = (field, level, id(e0))
            if key not in self._doubt_logged:
                self._doubt_logged.add(key)
                flat = (
                    isinstance(e0, dict)
                    and "unit" in e0
                    and not isinstance(e0.get("value"), dict)
                )
                self.drop(
                    field, level, _orig_text(e0) if flat else _reported(e), why
                )
        return kept

    def _original(self, field, v):
        """Format v2: an original field given as {value, unit, note,
        evidence_span} objects -> its older plain form (text with unit; a
        list; a dict for lattice_parameters); the per-value quotes become
        the field's evidence. Older plain values are returned unchanged."""
        if field not in ORIGINAL_FIELDS:
            return v
        objs = v if isinstance(v, list) else [v]
        if not any(
            isinstance(o, dict) and "value" in o and "unit" in o for o in objs
        ):
            return v
        quotes = " ... ".join(
            dict.fromkeys(
                o["evidence_span"]
                for o in objs
                if isinstance(o, dict) and o.get("evidence_span")
            )
        )
        if quotes and not self.evidence.get(field):
            self.evidence[field] = quotes
        forms = self._paper_form.setdefault(field, {})
        for o in objs:
            if not isinstance(o, dict):
                continue
            ov = o.get("value")
            if isinstance(ov, dict):
                for p in ov.values():
                    if isinstance(p, dict) and p.get("as_reported"):
                        forms[
                            _joined(
                                {
                                    "value": p.get("value"),
                                    "unit": p.get("unit"),
                                }
                            )
                        ] = p["as_reported"]
            elif o.get("as_reported"):
                forms[_joined(o)] = o["as_reported"].removesuffix(
                    f" ({o.get('note')})"
                )
        # each entry's own text and quote, for a value written from one of
        # several entries joined into one text ('1.5418 Å; 0.35288 Å')
        self._entries_of[field] = [
            (
                _joined(o),
                str(o.get("as_reported") or _joined(o)).removesuffix(
                    f" ({o.get('note')})"
                ),
                o.get("evidence_span"),
            )
            for o in objs
            if isinstance(o, dict) and not isinstance(o.get("value"), dict)
        ]
        # each entry's note (format v2 names the phase or source there)
        self._notes_of[field] = {
            _joined(o): o["note"]
            for o in objs
            if isinstance(o, dict)
            and not isinstance(o.get("value"), dict)
            and o.get("note")
        }
        self._extra_of[field] = {
            _joined(o): {
                k: o[k]
                for k in ("symops", "type_symbol", "occupancy")
                if o.get(k)
            }
            for o in objs
            if isinstance(o, dict)
            and not isinstance(o.get("value"), dict)
            and any(o.get(k) for k in ("symops", "type_symbol", "occupancy"))
        }
        p = _plain_field(field, v)
        return "; ".join(p) if field in _ONE_VALUE else p

    def _own_entry(self, legacy, value, reported):
        """(paper text, quote) of the one entry a value written from a joined
        text came from, or None."""
        parts = str(reported).split("; ")
        first = re.compile(r"[-−]?\d+(?:\.\d+)?")

        def same(text):
            m = first.search(text)
            try:
                return m and abs(float(m.group(0)) - float(value)) < 1e-9
            except (TypeError, ValueError):
                return str(value) in text

        hits = [
            (paper, quote)
            for joined, paper, quote in self._entries_of.get(legacy, [])
            if joined in parts and same(joined)
        ]
        return hits[0] if len(hits) == 1 else None

    def _ev(self, field, level):
        ev = self.evidence.get(field)
        out = {"legacy_field": field, "level": level}
        if ev:
            out["text"] = ev
        return out

    def put(self, section, field, val, legacy, level, many=False):
        paper = self._paper_form.get(legacy, {}).get(str(val.get("reported")))
        if paper:  # a converted original-field value: the paper's form
            val["reported"] = paper
        own = None
        if "; " in str(val.get("reported")):  # one of several joined entries
            own = self._own_entry(legacy, val.get("value"), val["reported"])
            if own:
                val["reported"] = own[0]
        bad = _outside_range(field, val.get("value"))
        if bad:  # e.g. a 'FWHM' of 3140 km/s is not a 2-theta width
            self.drop(legacy, level, val.get("reported"), bad)
            return
        val["evidence"] = self._ev(legacy, level)
        if own and own[1]:
            val["evidence"]["text"] = own[1]
        if many:
            section.setdefault(field, []).append(val)
        else:
            section[field] = val

    def _context(self, field):
        """Caption, plot notes and the field's evidence for this figure."""
        notes = (self.fig.get("plot_info") or {}).get("notes")
        return " ".join(
            str(x)
            for x in (self.fig.get("caption"), notes, self.evidence.get(field))
            if x
        )

    def _probe(self):
        """Probe named by the figure's own caption and plot notes."""
        notes = (self.fig.get("plot_info") or {}).get("notes")
        return figure_probe(
            " ".join(str(x) for x in (self.fig.get("caption"), notes) if x)
        )

    def _neutron_wavelengths(self, w, lvl):
        """Neutron figure: write only wavelengths labeled neutron or given
        in the caption / notes; X-ray values in the same text are skipped."""
        notes = (self.fig.get("plot_info") or {}).get("notes")
        ctx = " ".join(str(x) for x in (self.fig.get("caption"), notes) if x)
        i = 0
        for seg in re.split(r";", w):
            for m in re.finditer(r"(\d+\.\d+)\s*(nm|Å|A\b|˚A)", seg):
                n, unit = m.groups()
                value = _scale(n, 10) if unit == "nm" else n
                if re.search(
                    r"K\s*-?\s*[αɑa]\b|x-ray|single[- ]crystal|XRD", seg, re.I
                ):
                    self.drop(
                        "radiation_wavelength",
                        lvl,
                        seg.strip(),
                        "an X-ray wavelength; the figure shows neutron "
                        "data",
                    )
                elif re.search(_NEUTRON, seg, re.I) or re.search(
                    rf"(?<![\d.]){re.escape(n)}(?!\d)", ctx
                ):
                    i += 1
                    self.put(
                        self.measurement,
                        "diffrn_radiation_wavelength_value",
                        V(
                            value,
                            w,
                            "Å",
                            wavelength_id=str(i),
                            wavelength_type="neutron",
                        ),
                        "radiation_wavelength",
                        lvl,
                        many=True,
                    )
                else:
                    self.drop(
                        "radiation_wavelength",
                        lvl,
                        seg.strip(),
                        "not confirmed as a neutron wavelength by the "
                        "caption",
                    )

    def _fwhm_context(self):
        """Context used to recognize rocking-curve (omega-scan) widths."""
        return self._context("fwhm")

    # -- one value per CIF block -------------------------------------------
    # IUCr puts _diffrn, _pd_prep, _pd_instr, _cell, _space_group, ... in Set
    # categories: one value per data block. Several different values mean
    # several samples, setups or phases, so they are sorted out here.

    def _one_value_per_block(self):
        for sec in (self.measurement, self.sample, self.document):
            self._prep_temperatures(sec)
            self._join_programs(sec)
            for field in SINGLE_MEASUREMENT_FIELDS:
                self._only_one(sec, field, "measurement")
            # min / max / step of one scan: all or none
            scan = [f for f in SCAN_RANGE_FIELDS if f in sec]
            if any(len(_distinct(sec[f])) > 1 for f in scan):
                for f in scan:
                    self._several(sec, f, "measurement")
        self._to_phases_named_in_brackets()
        for sec in [*self.phases.values(), self.figure_phase]:
            for field in SINGLE_PHASE_FIELDS:
                self._only_one(sec, field, "phase")

    def _join_programs(self, sec):
        # refinement software is free text: 'EXPGUI, PDFgui' is one value
        for field in LIST_TEXT_FIELDS:
            vals = _distinct(sec.get(field, []))
            if len(vals) > 1:
                sec[field] = [
                    {
                        **vals[0],
                        "value": ", ".join(str(v["value"]) for v in vals),
                        "reported": "; ".join(
                            str(v.get("reported")) for v in vals
                        ),
                    }
                ]

    def _prep_temperatures(self, sec):
        """One temperature: written. Several, each a curve the caption or
        legend names ('annealed at 500, 600 and 700 °C'): one sample block
        each (to_cif). Otherwise they are steps of one sample: all go to
        _pd_prep.conditions and no single temperature is picked."""
        from diffai.xrdreader.temperature_filter import (
            figure_temperatures,
            matches,
        )

        if "pd_prep_temperature" not in sec:
            return
        vals = _distinct(sec["pd_prep_temperature"])
        sec["pd_prep_temperature"] = vals
        if len(vals) < 2:
            return
        plot = self.fig.get("plot_info") or {}
        named, rt = figure_temperatures(
            self.fig.get("caption"), plot.get("legend_entries")
        )
        if all(
            v.get("value") is not None and matches(str(v["value"]), named, rt)
            for v in vals
        ):
            for v in vals:
                v["one_block_per_value"] = True
            return
        del sec["pd_prep_temperature"]
        steps = "; ".join(str(v.get("reported") or v["value"]) for v in vals)
        # steps read from one sentence share its quote: give it once
        quotes = dict.fromkeys(
            (v.get("evidence") or {}).get("text") for v in vals
        )
        sec["pd_prep_conditions"] = V(
            steps,
            steps,
            evidence={"text": " ... ".join(q for q in quotes if q) or None},
            note="preparation steps; several temperatures, so no single "
            "_pd_prep.temperature",
        )

    def _to_phases_named_in_brackets(self):
        """'bcc (Mo)' and 'hcp (Re)' with no phase attached: each goes to the
        phase in its brackets, unless that phase already has another
        value for the field."""
        sec = self.figure_phase
        for field in SINGLE_PHASE_FIELDS:
            vals = _distinct(sec.get(field, []))
            if len(vals) < 2:
                continue
            left = []
            for v in vals:
                target = self._bracket_phase(str(v.get("reported") or ""))
                own = _distinct(target.get(field, [])) if target else []
                if target is None or (own and _distinct(own + [v]) != own):
                    left.append(v)
                else:
                    target[field] = own or [v]
            if left:
                sec[field] = left
            else:
                sec.pop(field)

    def _bracket_phase(self, text):
        """The phase a bracket names, or None. It must be an element or a
        formula the figure itself mentions; '(FCC)' or '(14)' is not."""
        fig_text = self._figure_text()
        for inner in re.findall(r"\(([^()]+)\)", text):
            name = inner.strip()
            if name.upper() in _LATTICE_ABBREVIATIONS:
                continue
            if not (name in ELEMENTS or formulas_in(name) == {name.lower()}):
                continue
            if not re.search(
                rf"(?<![A-Za-z]){re.escape(name)}(?![a-z])", fig_text
            ):
                continue
            # prefer a phase already listed under that name ('Mo, bcc, ...')
            for pname, phase in self.phases.items():
                if re.match(rf"{re.escape(name)}(?![A-Za-z0-9])", pname):
                    return phase
            return self.phase_for(name) or self.phase(name)
        return None

    def _figure_text(self):
        """Caption, material, plot notes, legend and phase lists, as text."""
        plot = self.fig.get("plot_info") or {}
        parts = (
            self.fig.get("caption"),
            self.fig.get("material"),
            plot.get("notes"),
            plot.get("legend_entries"),
            plot.get("reported_phases"),
            self.meta.get("reported_phases"),
            self.meta.get("phase_labels"),
        )
        return " ".join(_text(x) for x in parts if x)

    def _only_one(self, sec, field, what):
        # repeats are written once; different values go to _several()
        if not isinstance(sec.get(field), list):
            return
        vals = _distinct(sec[field])
        if len(vals) > 1:
            self._several(sec, field, what)
        else:
            sec[field] = vals

    def _several(self, sec, field, what):
        """Several different values for one block: not written. Paper-level
        setups (a D8 ADVANCE and a D8 Discover) are kept for blocks of their
        own (convert_document); the rest are logged."""
        vals = _distinct(sec.pop(field))
        if field in UNLINKED_FIELDS:
            paper = [
                v
                for v in vals
                if (v.get("evidence") or {}).get("level") == "document"
            ]
            self.paper_setups += [(field, v) for v in paper]
            vals = [v for v in vals if v not in paper]
        listed = "; ".join(
            str(v.get("reported") or v.get("value")) for v in vals
        )
        where = "phases" if what == "phase" else "patterns"
        for v in vals:
            self.unassigned.setdefault(
                _legacy_of().get(field, field), []
            ).append(
                {
                    "reported": v.get("reported"),
                    "reason": f"several values for one {what} ({listed}): a "
                    f"CIF data block holds one, and they are not linked to "
                    f"separate {where}",
                    "evidence": v.get("evidence") or {},
                }
            )

    def drop(self, legacy, level, reported, reason):
        self.unassigned.setdefault(legacy, []).append(
            {
                "reported": reported,
                "reason": reason,
                "evidence": self._ev(legacy, level),
            }
        )

    def phase(self, name):
        name = name.strip()
        if name not in self.phases:
            self.phases[name] = {
                "pd_phase_id": f"P{len(self.phases) + 1}",
                "pd_phase_name": V(name, name),
            }
        return self.phases[name]

    def phase_for(self, text):
        """Section of a named phase mentioned in text, else None."""
        low = str(text).lower()
        for name, sec in sorted(self.phases.items(), key=lambda x: -len(x[0])):
            if len(name) > 1 and name.lower() in low:
                return sec
        return None

    def extra_of(self, field, item):
        """Structure details of the format-v2 entry written as item, read
        from a CIF (symops; type_symbol, occupancy), or {}."""
        return self._extra_of.get(field, {}).get(
            " ".join(str(item).split()), {}
        )

    def note_of(self, field, item):
        """The note of the format-v2 entry written as item, or ''."""
        return self._notes_of.get(field, {}).get(
            " ".join(str(item).split()), ""
        )

    def section_for(self, field, item):
        """The phase named in the value itself, else the phase its note
        names (format v2: 'note' gives the phase), else the figure's."""
        return (
            self.phase_for(item)
            or self.phase_for(self.note_of(field, item))
            or self.figure_phase
        )

    # -- fields ----------------------------------------------------------
    def reported_phases(self):
        # one CIF item: _pd_phase.name (cards and % stay in 'reported')
        val, lvl = self.legacy("reported_phases")
        for item in _as_list(val):
            item = _text(item)
            if re.search(r"\bcells?\b|tissue|reflection|\bpeak", item, re.I):
                self.drop("reported_phases", lvl, item, "not a phase")
                continue
            name = re.sub(r"\(?\s*(JCPDS|ICDD|PDF)[^)]*\)?", "", item)
            name = re.sub(r"\d+(\.\d+)?\s*(wt\.?\s*)?%", "", name).strip()
            name = re.sub(r"\s*\(.*\)$", "", name).strip() or item
            sec = self.phase(name)
            sec["pd_phase_name"]["reported"] = item
            sec["pd_phase_name"]["evidence"] = self._ev("reported_phases", lvl)

    def lattice(self):
        val, lvl = self.legacy("lattice_parameters")
        parsed = _lattice_dict(val)
        if parsed is None and lvl == "figure":
            # the figure's value is not convertible: use the document's
            doc = _lattice_dict(self.methods.get("lattice_parameters"))
            if doc is not None:
                self.drop(
                    "lattice_parameters",
                    lvl,
                    _text(val),
                    "not a parameter list; the document-level "
                    "lattice parameters are written instead",
                )
                parsed, lvl = doc, "document"
        if parsed is None:
            if val:
                self.drop(
                    "lattice_parameters",
                    lvl,
                    _text(val),
                    "not a parameter list",
                )
            return
        val = parsed
        groups = {k: v for k, v in val.items() if isinstance(v, dict)}
        if not groups:
            groups = {None: val}
        for gname, params in groups.items():
            for key, raw in params.items():
                raw_s = _text(raw)
                k = (
                    key.lower()
                    .replace("α", "alpha")
                    .replace("β", "beta")
                    .replace("γ", "gamma")
                )
                m = re.match(
                    r"^(a|b|c|alpha|beta|gamma|v)(?:[_\s(]+(.+?)" r"\)?)?$", k
                )
                tail = re.match(r"^(.+?)\s+(a|b|c|alpha|beta|gamma)$", k)
                if not m and tail:
                    # 'Cu (Fm-3m) a' -> phase 'Cu', parameter 'a'
                    pname = re.sub(r"\s*\(.*\)", "", key[: len(tail.group(1))])
                    m = re.match(r"^(\w+)()$", tail.group(2))
                    gname = gname or pname.strip()
                if not m:
                    self.drop(
                        "lattice_parameters",
                        lvl,
                        f"{key}: {raw_s}",
                        "unknown parameter key",
                    )
                    continue
                pname = gname or (
                    m.group(2) and key[len(m.group(1)) :].strip("_() ")
                )
                if re.search(r"LaB6|standard reference|SRM", raw_s, re.I):
                    self.drop(
                        "lattice_parameters",
                        lvl,
                        f"{key}: {raw_s}",
                        "calibrant, not the sample",
                    )
                    continue
                sec = self.phase(pname) if pname else self.figure_phase
                p = m.group(1)
                if p == "v":
                    n = _num(raw_s)
                    if n:
                        self.put(
                            sec,
                            "cell_volume",
                            V(n, raw_s, "Å^3"),
                            "lattice_parameters",
                            lvl,
                        )
                    continue
                if p in ("a", "b", "c"):
                    n, note = _length_angstrom(raw_s)
                    if n is None:
                        self.drop(
                            "lattice_parameters", lvl, raw_s, "no number"
                        )
                        continue
                    self.put(
                        sec,
                        f"cell_length_{p}",
                        V(n, raw_s, "Å", note=note),
                        "lattice_parameters",
                        lvl,
                    )
                else:
                    n = _num(raw_s)
                    if n:
                        self.put(
                            sec,
                            f"cell_angle_{p}",
                            V(n, raw_s, "°"),
                            "lattice_parameters",
                            lvl,
                        )

    def crystal_structure(self):
        # one CIF item: _space_group.crystal_system
        val, lvl = self.legacy("crystal_structure")
        for item in _as_list(val):
            item = _text(item)
            # '(hexagonal axes)' names the cell setting, not the system
            low = re.sub(
                r"\([^)]*\b(?:axes|setting)\b[^)]*\)", "", item.lower()
            )
            words = "|".join(CRYSTAL_SYSTEM_WORDS)
            if re.search(
                rf"\b(?:pseudo|non|nearly|quasi|almost|near|not|approximately)"
                rf"[\s\-\u00ad\u2010\u2011]*(?:{words})"
                rf"|(?:{words})[\s\-\u00ad\u2010\u2011]*like\b",
                low,
            ):
                self.drop(
                    "crystal_structure",
                    lvl,
                    item,
                    "the system word is qualified (pseudo-, non-, nearly, "
                    "almost, not, ...-like): not that system",
                )
                continue
            systems = {CRYSTAL_SYSTEM_WORDS[w] for w in re.findall(words, low)}
            how = None
            # only a system the paper states: its word, or a lattice
            # abbreviation of it (fcc = face-centered cubic, hcp = hexagonal
            # close-packed). Not derived from a space-group symbol or a
            # structure type (spinel, NASICON-type, ...): the paper does not
            # state it, and names can mislead (hausmannite is a tetragonal
            # spinel)
            if not systems:
                for pat, system in LATTICE_SYSTEM:
                    if re.search(pat, low):
                        systems.add(system)
            if len(systems) == 1:
                sec = self.section_for("crystal_structure", item)
                self.put(
                    sec,
                    "space_group_crystal_system",
                    V(systems.pop(), item, note=how),
                    "crystal_structure",
                    lvl,
                    many=True,
                )
            else:
                self.drop(
                    "crystal_structure",
                    lvl,
                    item,
                    (
                        "several crystal systems"
                        if systems
                        else "crystal system not stated (not derived from a "
                        "structure type or space-group symbol)"
                    ),
                )

    def space_group(self):
        # one CIF item: _space_group.name_H-M_alt (short H-M symbol);
        # full H-M, Schoenflies and Hall symbols are converted to it
        val, lvl = self.legacy("space_group")
        for item in _as_list(val):
            item = _text(item)
            # '(cid:2)' is the overbar glyph of the PDF font: Fm3(cid:2)m
            fixed = re.sub(r"(\d)\(cid:2\)", r"-\1", item)
            if re.search(r"cid:|\s=\w", fixed):
                self.drop("space_group", lvl, item, "PDF glyph error")
                continue
            if re.search(r"expected|assumed|magnetic", item, re.I):
                self.drop(
                    "space_group",
                    lvl,
                    item,
                    "not stated as the sample's space group",
                )
                continue
            sec = self.section_for("space_group", item)
            fixed = screw_brackets(fixed)  # 'P2(1)/c' -> 'P2_1/c' (not P2/c)
            core = re.sub(r"\((?:No\.?\s*)?\d+\)|\(for .*?\)", "", fixed)
            core = core.split("(")[0].strip()
            # a setting written after the symbol ('I 41/a m d :2', origin
            # choice 2; ':H' hexagonal axes) is kept in the written symbol
            setting = re.search(r"\s*:\s*([12HRhr])\s*$", core)
            if setting:
                core = core[: setting.start()].strip()
            number, canon = lookup_space_group(core)
            note = None
            if number is None:
                number, canon, note = lookup_other_notation(core)
            symops = self.extra_of("space_group", item).get("symops")
            if number is None and symops:
                # a symbol of a setting not in the tables ('C 1'), read from
                # a CIF together with its symmetry operations: written as
                # given, with those operations
                self.put(
                    sec,
                    "space_group_name_h_m_alt",
                    V(core, item, note="setting as given in the CIF"),
                    "space_group",
                    lvl,
                    many=True,
                )
                sec.setdefault("symops", symops)
                continue
            if number is None:
                self.drop(
                    "space_group",
                    lvl,
                    item,
                    "symbol not found in any notation",
                )
                continue
            if symops:
                sec.setdefault("symops", symops)
            symbol = cif_hm(canon)
            if setting:
                symbol += " :" + setting.group(1).upper()
            self.put(
                sec,
                "space_group_name_h_m_alt",
                V(symbol, item, it_number=number, note=note),
                "space_group",
                lvl,
                many=True,
            )

    def space_group_number(self):
        val, lvl = self.legacy("space_group_number")
        if val is None:
            return
        if isinstance(val, dict):
            items = [f"{v} ({k})" for k, v in val.items()]
        else:
            items = [_text(x) for x in _as_list(val)]
        # format v2: a number the space-group check derived from a reported
        # symbol (marked "derived") is written, with a note
        raw = self.meta.get("space_group_number") or self.methods.get(
            "space_group_number"
        )
        derived = {
            str(e.get("value"))
            for e in (raw if isinstance(raw, list) else [raw])
            if isinstance(e, dict) and e.get("derived")
        }
        # format v2: one number per object (the plain form joins them,
        # '186; 225', which reads as "several numbers")
        if isinstance(raw, list) and all(
            isinstance(e, dict) and "value" in e for e in raw
        ):
            items = [str(e["value"]) for e in raw if str(e["value"]).strip()]
        # a number the space-group check found not to match the reported
        # symbol: not written next to that symbol (a CIF with two different
        # groups); listed as not written with the check's message
        mismatch = {
            str(e.get("value")): e["space_group_check"]
            for e in (raw if isinstance(raw, list) else [raw])
            if isinstance(e, dict)
            and str(e.get("space_group_check", "")).startswith("MISMATCH")
        }
        for item in items:
            if item in mismatch:
                self.drop(
                    "space_group_number",
                    lvl,
                    item,
                    mismatch[item],
                )
                continue
            nums = sorted(
                {
                    int(n)
                    for n in re.findall(r"\b\d{1,3}\b", item)
                    if 1 <= int(n) <= 230
                }
            )
            if item in derived and len(nums) == 1:
                sec = self._section_of_symbol(nums[0], item)
                self.put(
                    sec,
                    "space_group_it_number",
                    V(
                        nums[0],
                        item,
                        note="derived from the space-group symbol",
                    ),
                    "space_group_number",
                    lvl,
                    many=True,
                )
            elif re.search(r"consistency|derived|inferred", item, re.I):
                self.drop(
                    "space_group_number",
                    lvl,
                    item,
                    "added by the validator, not stated in the paper",
                )
            elif len(nums) == 1:
                sec = self._section_of_symbol(nums[0], item)
                self.put(
                    sec,
                    "space_group_it_number",
                    V(nums[0], item),
                    "space_group_number",
                    lvl,
                    many=True,
                )
            else:
                self.drop(
                    "space_group_number",
                    lvl,
                    item,
                    "several numbers; phase link unclear",
                )
        # a section with several symbols writes the first one: its number
        # first, so the CIF's IT number and H-M symbol are the same group
        for sec in [*self.phases.values(), self.figure_phase]:
            syms = sec.get("space_group_name_h_m_alt") or []
            nums = sec.get("space_group_it_number")
            if isinstance(syms, list) and syms and isinstance(nums, list):
                first = syms[0].get("it_number")
                nums.sort(key=lambda v: v.get("value") != first)

    def _section_of_symbol(self, number, item):
        """The phase section whose space-group symbol has this number (so
        the number goes with its own symbol), else the usual section."""
        for sec in [*self.phases.values(), self.figure_phase]:
            syms = sec.get("space_group_name_h_m_alt") or []
            for v in syms if isinstance(syms, list) else [syms]:
                if isinstance(v, dict) and v.get("it_number") == number:
                    return sec
        return self.section_for("space_group_number", item)

    def chemical_formula(self):
        # every written form (IUPAC, structural, hydrate, refined with
        # s.u.) is parsed into the one CIF item _chemical_formula.sum
        val, lvl = self.legacy("chemical_formula")
        for item in _as_list(val):
            item = _text(item)
            total = formula_sum(item)
            if total:
                self.put(
                    self.figure_phase,
                    "chemical_formula_sum",
                    V(total, item),
                    "chemical_formula",
                    lvl,
                    many=True,
                )
            else:
                self.drop(
                    "chemical_formula",
                    lvl,
                    item,
                    "not a single chemical formula (alloy %, name, "
                    "list, variable x, or note)",
                )

    def simple_numbers(self):
        for legacy, field, units in (
            ("formula_weight", "chemical_formula_weight", "g/mol"),
            ("cell_volume", "cell_volume", "Å^3"),
            ("formula_units_Z", "cell_formula_units_z", None),
        ):
            val, lvl = self.legacy(legacy)
            items = _as_list(val)
            # format v2: several values, each with the phase it belongs to
            # in its note -> one value per phase section (the plain form
            # joins them, '136.3 Å3; 62.4 Å3': use the entries)
            entries = [j for j, _r, _q in self._entries_of.get(legacy, [])]
            if len(items) == 1 and len(entries) > 1:
                one_each = [
                    self.phase_for(self.note_of(legacy, j)) for j in entries
                ]
                if None not in one_each and len(
                    {id(x) for x in one_each}
                ) == len(one_each):
                    items = entries
            secs = [
                (
                    self.phase_for(self.note_of(legacy, x))
                    if isinstance(x, (str, int, float))
                    else None
                )
                for x in items
            ]
            if len(items) == 1:
                secs = [self.figure_phase]
            elif None in secs or len({id(x) for x in secs}) < len(secs):
                secs = []  # not one phase each: nothing is written
            written = set()
            for i, (item, sec) in enumerate(zip(items, secs)):
                if not isinstance(item, (str, int, float)):
                    continue
                item = str(item)
                bare = re.sub(
                    r"(Å|A|nm)\s*\^?\s*3|g\s*/\s*mol|Z\s*=", "", item
                )
                nums = re.findall(_NUM, bare.replace(" (", "("))
                if len(nums) == 1 and not re.search(
                    r"general|vs\.?|statement", item, re.I
                ):
                    n, note = nums[0], None
                    if legacy == "cell_volume" and re.search(
                        r"nm\s*\^?\s*3|nm³", item
                    ):
                        n, note = _scale(n, 1000), "converted from nm^3"
                    self.put(
                        sec,
                        field,
                        V(
                            (
                                int(n)
                                if legacy == "formula_units_Z" and n.isdigit()
                                else n
                            ),
                            item,
                            units,
                            note=note,
                        ),
                        legacy,
                        lvl,
                    )  # Z may be 0.5
                    written.add(i)
            for i, item in enumerate(items):
                if i not in written:
                    self.drop(
                        legacy,
                        lvl,
                        _text(item),
                        "several values or not a single number",
                    )

    def density(self):
        # one CIF item: _exptl_crystal.density_diffrn (Mg/m^3 = g/cm^3)
        val, lvl = self.legacy("xray_density")
        for item in _as_list(val):
            item = _text(item)
            n = _num(item)
            if not n:
                self.drop("xray_density", lvl, item, "no number")
            elif re.search(
                r"measur|effective|pycnom|archimed|bulk|relative", item, re.I
            ):
                self.drop(
                    "xray_density",
                    lvl,
                    item,
                    "measured density, not the X-ray density",
                )
            else:
                note = None
                if re.search(r"kg\s*/?\s*m\s*\^?\s*[-−]?3|kg\s*m", item):
                    n, note = f"{_float(n) / 1000:g}", "converted from kg/m^3"
                self.put(
                    self.section_for("xray_density", item),
                    "exptl_crystal_density_diffrn",
                    V(n, item, "g/cm^3", note=note),
                    "xray_density",
                    lvl,
                )

    def _own_temperatures(self, field, val, lvl):
        """Values of `field` this figure's caption/legend allows; the rest
        are left unassigned (they may belong to another figure)."""
        from diffai.xrdreader.temperature_filter import (
            figure_temperatures,
            filter_figure_temperatures,
        )

        if self.from_cif:
            # read from a CIF block that already assigns these values to
            # this pattern: the caption check (for Step II output) does not
            # apply
            return entries(val)
        ents = entries(val)
        plot = self.fig.get("plot_info") or {}
        kept, dropped = filter_figure_temperatures(
            field,
            ents,
            self.fig.get("caption"),
            plot.get("legend_entries"),
        )
        if lvl == "figure":
            # the agent placed the value in this figure, but the caption /
            # legend names other temperatures ('10 K' under 'measured at
            # 100 K and 300 K'): not written, logged
            for e in dropped:
                self.drop(
                    field,
                    lvl,
                    _reported(e),
                    "not among the temperatures this figure's caption or "
                    "legend states",
                )
        else:
            # a paper-level value the figure only inherits: kept out where
            # the caption / legend names other temperatures (NbSe2: 10 K is
            # not a temperature of the 100 K / 320 K figure)
            for e in dropped:
                self.drop(
                    field,
                    lvl,
                    _reported(e),
                    "a paper-level value; not among the temperatures this "
                    "figure's caption or legend states",
                )
        nums, rt = figure_temperatures(
            self.fig.get("caption"), plot.get("legend_entries"), field
        )
        distinct = {
            _kelvin(e["value"])
            for e in kept
            if not re.search(_T_RANGE, e["value"], re.I)
        }
        if lvl == "document" and not (nums or rt) and len(distinct) > 1:
            # several paper-level values (e.g. films grown at 800 and
            # 1200 C) and nothing in the figure says which one it shows
            for e in kept:
                self.drop(
                    field,
                    lvl,
                    _reported(e),
                    "the paper reports "
                    "several values; the figure's caption/legend does "
                    "not say which applies",
                )
            return []
        return kept

    def put_entry(
        self,
        section,
        field,
        value,
        e,
        legacy,
        level,
        units=None,
        many=False,
        note=None,
        cif_value=None,
    ):
        """put() for a {value, note, evidence} entry: 'reported' is the
        value with its note; the entry's own quote is the evidence.
        cif_value: the value as the CIF writes it, with its uncertainty
        ('300(5)'), when that differs from the plain number."""
        val = V(
            value,
            _reported(e),
            units,
            note=note,
            context=e.get("note") or None,
            cif_value=cif_value,
        )
        self.put(section, field, val, legacy, level, many=many)
        stored = section.get(field)
        stored = stored[-1] if isinstance(stored, list) and stored else stored
        if stored is val and e.get("evidence_span"):
            val["evidence"]["text"] = e["evidence_span"]
            if e.get("evidence_found") is False:
                val["evidence"]["found_in_pdf"] = False

    def temperature(self):
        # one CIF item: _diffrn.ambient_temperature (K), only from the
        # measurement_temperature field. The catch-all context_temperature
        # (every temperature the paper mentions) is never used: its values
        # have no stated role, and guessing one wrote heating rates and
        # transition temperatures as measurement temperatures
        val, lvl = self.legacy("measurement_temperature")
        if val is not None:
            for e in self._own_temperatures(
                "measurement_temperature", val, lvl
            ):
                v = e["value"]
                k = _kelvin(v)
                if (
                    re.search(r"room temp|ambient|\brt\b", v, re.I)
                    and k is None
                ):
                    self.put_entry(
                        self.measurement,
                        "diffrn_ambient_temperature",
                        None,
                        e,
                        "measurement_temperature",
                        lvl,
                        "K",
                        many=True,
                        note="room temperature; no number given",
                    )
                elif k is None:
                    self.drop(
                        "measurement_temperature",
                        lvl,
                        _reported(e),
                        "no temperature value",
                    )
                elif re.search(_T_RANGE, v, re.I) or re.search(_RATE, v, re.I):
                    self.drop(
                        "measurement_temperature",
                        lvl,
                        _reported(e),
                        "a temperature range (series of patterns), "
                        "not one value",
                    )
                else:
                    self.put_entry(
                        self.measurement,
                        "diffrn_ambient_temperature",
                        k,
                        e,
                        "measurement_temperature",
                        lvl,
                        "K",
                        many=True,
                        note=e.get("flag"),
                        cif_value=_with_su(k, v),
                    )
        self._write_limits(
            "measurement_temperature",
            "diffrn_ambient_temperature",
            _kelvin,
            "K",
        )

    def _write_limits(self, legacy, item, number, units):
        """The limits of a measurement temperature or pressure ('below 7 K')
        to the CIF bound items <item>_lt / <item>_gt, in the CIF unit."""
        for side, e, lvl in self._limits.get(legacy, []):
            ent = entries([e], legacy)[0]
            x = number(ent["value"])
            if x is None:
                self.drop(
                    legacy, lvl, _reported(ent), "no number in the limit"
                )
                continue
            self.put_entry(
                self.measurement,
                f"{item}_{side}",
                x,
                ent,
                legacy,
                lvl,
                units,
                many=True,
            )

    def conditions(self):
        """Sample and measurement conditions (outputs from 2026-11 on):
        one CIF item each."""
        # _pd_prep.temperature (K): preparation temperature, step kept
        # in 'reported'
        val, lvl = self.legacy("synthesis_temperature")
        for e in self._own_temperatures("synthesis_temperature", val, lvl):
            v = e["value"]
            k = _kelvin(v)
            if k is None:
                self.drop(
                    "synthesis_temperature",
                    lvl,
                    _reported(e),
                    "no temperature value",
                )
            elif re.search(_RATE, v, re.I):
                self.drop(
                    "synthesis_temperature",
                    lvl,
                    _reported(e),
                    "a heating or cooling rate, not a temperature",
                )
            elif re.search(_T_RANGE, v, re.I):
                self.drop(
                    "synthesis_temperature",
                    lvl,
                    _reported(e),
                    "a temperature range, not one value",
                )
            else:
                self.put_entry(
                    self.sample,
                    "pd_prep_temperature",
                    k,
                    e,
                    "synthesis_temperature",
                    lvl,
                    "K",
                    many=True,
                    note=e.get("flag"),
                    cif_value=_with_su(k, v),
                )
        # _diffrn.ambient_pressure (kPa)
        val, lvl = self.legacy("measurement_pressure")
        for e in entries(val):
            kpa = _kilopascal(e["value"])
            if kpa is None and re.search(
                r"ambient|atmospher", e["value"], re.I
            ):
                self.put_entry(
                    self.measurement,
                    "diffrn_ambient_pressure",
                    None,
                    e,
                    "measurement_pressure",
                    lvl,
                    "kPa",
                    many=True,
                    note="ambient pressure; no number given",
                )
            elif kpa is None:
                self.drop(
                    "measurement_pressure",
                    lvl,
                    _reported(e),
                    (
                        "a pressure range, not one value"
                        if pressure_range(e["value"] + " " + e.get("unit", ""))
                        else "no pressure value with a unit"
                    ),
                )
            else:
                self.put_entry(
                    self.measurement,
                    "diffrn_ambient_pressure",
                    kpa,
                    e,
                    "measurement_pressure",
                    lvl,
                    "kPa",
                    many=True,
                )
        self._write_limits(
            "measurement_pressure",
            "diffrn_ambient_pressure",
            _kilopascal,
            "kPa",
        )
        # text items: the value as reported (one CIF item each; several
        # reported values are joined)
        for legacy, field, section in (
            (
                "measurement_atmosphere",
                "diffrn_ambient_environment",
                self.measurement,
            ),
            ("diffraction_geometry", "pd_instr_geometry", self.measurement),
            ("sample_form", "xrdreader_sample_form", self.sample),
        ):
            val, lvl = self.legacy(legacy)
            ents = entries(val)
            if legacy == "sample_form":  # one term each (older outputs too)
                ents = sample_form_entries(ents)
            self._put_joined(section, field, ents, legacy, lvl)
        # instrument (CIF dictionary: a laboratory goniometer make, or a
        # large-scale facility + beamline): newer outputs have one field per
        # item, 1:1; older outputs have one 'instrument' text, split here
        new_fields = (
            ("diffractometer", "diffrn_measurement_device_make"),
            ("facility", "diffrn_source_facility"),
            ("beamline", "diffrn_source_beamline"),
        )
        if any(f in self.meta or f in self.methods for f, _ in new_fields):
            for legacy, field in new_fields:
                val, lvl = self.legacy(legacy)
                ents = entries(val)
                if legacy == "beamline":
                    named = [
                        e
                        for e in ents
                        if _GENERIC_BEAMLINE.sub("", e["value"]).strip(
                            " ,;-()"
                        )
                    ]
                    for e in ents:
                        if e not in named:
                            self.drop(
                                legacy, lvl, _reported(e), "no beamline name"
                            )
                    ents = named
                self._put_joined(self.measurement, field, ents, legacy, lvl)
            return
        self._legacy_instrument()

    def _legacy_instrument(self):
        """Outputs before 2026-11-25: one 'instrument' text, split into a
        laboratory diffractometer or a synchrotron facility + beamline."""
        val, lvl = self.legacy("instrument")
        lab, fac, bl = [], [], []
        for e in entries(val):
            kind, *parts = split_instrument(e["value"])
            if kind == "lab":
                lab.append(e)
                continue
            f, b = parts
            if f is None and b is None:
                self.drop(
                    "instrument",
                    lvl,
                    _reported(e),
                    "synchrotron named without a facility or beamline",
                )
            if f:
                fac.append({**e, "value": f, "as_reported": _reported(e)})
            if b:
                bl.append({**e, "value": b, "as_reported": _reported(e)})
        self._put_joined(
            self.measurement,
            "diffrn_measurement_device_make",
            lab,
            "instrument",
            lvl,
        )
        self._put_joined(
            self.measurement, "diffrn_source_facility", fac, "instrument", lvl
        )
        self._put_joined(
            self.measurement, "diffrn_source_beamline", bl, "instrument", lvl
        )

    def _put_joined(self, section, field, ents, legacy, lvl):
        """A text item: each reported entry is its own value, in the agent's
        order (a single-valued CIF item writes the first one and lists the
        others as also reported). Entries are never glued into one text
        ('Bruker D8 Discover; Bruker D8 ADVANCE' is not one instrument)."""
        seen = set()
        for e in ents:
            if e["value"] in seen:
                continue
            seen.add(e["value"])
            self.put_entry(
                section, field, e["value"], e, legacy, lvl, many=True
            )

    def radiation(self):
        # one CIF item: _diffrn_radiation_wavelength.type, written as in
        # CIF practice: 'Cu K\a', 'Cu K\a~1~', 'Mo K\b', 'synchrotron',
        # 'neutron'. Filter, monochromator and beamline stay in 'reported'.
        val, lvl = self.legacy("radiation")
        probe = self._probe()
        if probe in ("neutron", "synchrotron"):
            self.put(
                self.measurement,
                "diffrn_radiation_wavelength_type",
                V(probe, f"{probe} (from the figure caption)"),
                "radiation",
                "figure",
            )
            if val and not re.search(probe, _text(val), re.I):
                self.drop(
                    "radiation",
                    lvl,
                    _text(val),
                    f"contradicts the figure caption ({probe} data)",
                )
            return
        if probe == "mixed":
            if val:
                self.drop(
                    "radiation",
                    lvl,
                    _text(val),
                    "the figure combines different sources (caption); "
                    "type not assigned",
                )
            return
        if not val:
            return
        r = _text(val)
        el = re.search(
            r"\b(Cu|Co|Mo|Ag|Fe|Cr|W|Ga|In)(?=\b|K|\s*-?\s*K)"
            r"(?![a-z])(?!\s*-?\s*filter)|copper|cobalt|molybdenum|"
            r"silver",
            r,
        ) or re.search(
            r"(?<=[αɑ])\s*(Cu|Co|Mo|Ag|Fe|Cr)\b", r
        )  # 'KαCu'
        # K-alpha spellings: Kα, K-α, Ka, Kɑ, kα, K alpha, Ká (PDF glyph)
        line = re.search(
            r"[Kk]\s*-?\s*(?:[αɑá]|a(?![b-z])|alpha)\s*"
            r"(1\s*,\s*2|1\s*\+\s*2|1|2)?|(Kβ|K\s*-?\s*beta)",
            r,
        )
        value = None
        sources = {
            _kalpha_type(part)
            for part in re.split(
                r"\band\b|;|/|,(?=\s*(?:Cu|Co|Mo|Ag|Fe|Cr)\b)", r
            )
        }
        sources.discard(None)
        if len(sources) > 1:
            self.drop(
                "radiation",
                lvl,
                r,
                "several X-ray sources; the type is written with each "
                "wavelength where the paper pairs them",
            )
            return
        if el and line:
            sym = {
                "copper": "Cu",
                "cobalt": "Co",
                "molybdenum": "Mo",
                "silver": "Ag",
            }.get(el.group(0).lower(), el.group(0))
            if line.lastindex == 2 and line.group(2):
                value = f"{sym} K\\b"
            else:
                sub = (line.group(1) or "").replace(" ", "")
                value = f"{sym} K\\a" + ({"1": "~1~", "2": "~2~"}.get(sub, ""))
        elif re.search(DEVICE["synch"], r, re.I):
            value = "synchrotron"
        elif re.search(r"neutron", r, re.I):
            value = "neutron"
        if value:
            self.put(
                self.measurement,
                "diffrn_radiation_wavelength_type",
                V(value, r),
                "radiation",
                lvl,
            )
        else:
            self.drop(
                "radiation",
                lvl,
                r,
                (
                    "anode element given without its emission line"
                    if el
                    else "no source element or source type"
                ),
            )

    def wavelength(self):
        val, lvl = self.legacy("radiation_wavelength")
        if not val:
            # no wavelength field: a wavelength stated in the radiation
            # text, e.g. 'Mo-source (λ = 0.71073 Å)'
            rad, rlvl = self.legacy("radiation")
            m = re.search(
                r"(?:λ|lambda|wavelength)[^0-9]{0,12}"
                r"(\d+\.\d+\s*(?:nm|Å|A\b|˚A))",
                _text(rad or ""),
                re.I,
            )
            if not m:
                return
            val, lvl = m.group(1), rlvl
        w = _text(val)
        probe = self._probe()
        if probe == "neutron":
            self._neutron_wavelengths(w, lvl)
            return
        if re.search(r"neutron|npd", w, re.I):
            self.drop(
                "radiation_wavelength", lvl, w, "includes neutron wavelengths"
            )
            return
        if probe == "synchrotron":
            lab = [
                n
                for n, _ in re.findall(r"(\d+\.\d+)\s*(nm|Å|A\b|˚A)", w)
                if any(
                    abs(float(n) * (10 if "nm" in w else 1) - x) < 0.002
                    for x in LAB_K_LINES
                )
            ]
            if lab:
                self.drop(
                    "radiation_wavelength",
                    lvl,
                    w,
                    "a laboratory K-line wavelength, but the figure "
                    "caption shows synchrotron data",
                )
                return
        # an optional standard uncertainty: '0.7000(2) Å'
        found = list(
            re.finditer(r"(\d+\.\d+)(?:\(\d+\))?\s*(nm|Å|A\b|˚A|ångström)", w)
        )
        lams = [m.groups() for m in found]
        kev = re.findall(r"(\d+(?:\.\d+)?)\s*keV", w)

        def angstrom(n, unit):
            return _scale(n, 10) if unit == "nm" else n

        rad_text = _text(self.legacy("radiation")[0] or "") + " " + w

        def implausible(value):
            """Why the wavelength is a unit error, or None."""
            x = _float(value)
            if not XRAY_WAVELENGTH_RANGE[0] <= x <= XRAY_WAVELENGTH_RANGE[1]:
                return (
                    f"implausible X-ray wavelength as reported "
                    f"({value} Å; likely a unit error)"
                )
            line = _tenth_of_named_line(x, rad_text)
            if line:
                return (
                    f"{value} Å is a tenth of the {line[0]} K line "
                    f"({line[1]} Å): the nm number with the Å unit"
                )
            if re.search(_OWN_SOURCE, w, re.I):
                return None  # '0.7765 Å (S-XRPD)': names its own source
            return _other_anode_line(x, rad_text)

        if len(lams) == 1:
            n, unit = lams[0]
            value = angstrom(n, unit)
            why = implausible(value)
            if why:
                self.drop("radiation_wavelength", lvl, w, why)
                return
            self.put(
                self.measurement,
                "diffrn_radiation_wavelength_value",
                V(
                    value,
                    w,
                    "Å",
                    note="converted from nm" if unit == "nm" else None,
                ),
                "radiation_wavelength",
                lvl,
            )
        elif not lams and len(kev) == 1:
            lam = HC_KEV_ANGSTROM / float(kev[0])
            self.put(
                self.measurement,
                "diffrn_radiation_wavelength_value",
                V(
                    f"{lam:.4f}",
                    w,
                    "Å",
                    note=f"derived from {kev[0]} keV (λ = hc/E)",
                ),
                "radiation_wavelength",
                lvl,
            )
        elif len(lams) > 1 and "–" not in w and " to " not in w:
            start = 0
            for i, (m, (n, unit)) in enumerate(zip(found, lams), 1):
                value = angstrom(n, unit)
                # the source named just before this wavelength, if any
                src = _kalpha_type(w[start : m.start()]) or _kalpha_type(
                    self.note_of("radiation_wavelength", m.group(0))
                )  # format v2: the source in this wavelength's note
                start = m.end()
                why = implausible(value)
                if why:
                    self.drop("radiation_wavelength", lvl, m.group(0), why)
                    continue
                self.put(
                    self.measurement,
                    "diffrn_radiation_wavelength_value",
                    V(
                        value,
                        w,
                        "Å",
                        wavelength_id=str(i),
                        wavelength_type=src,
                    ),
                    "radiation_wavelength",
                    lvl,
                    many=True,
                )
        else:
            self.drop(
                "radiation_wavelength", lvl, w, "range or no wavelength value"
            )

    def scan(self):
        val, lvl = self.legacy("scan_range_2theta")
        if val:
            sr = _text(val)
            s = re.sub(
                r"2\s*[θΘ]|2\s*theta|\b(fig\.?|figure)\s*\d+",
                "",
                sr,
                flags=re.I,
            ).replace("−", "-")
            nums = re.findall(r"\d+(?:\.\d+)?", s)
            neg = re.search(r"(to|[-–])\s*-\s*\d", s)
            if re.search(r"magnif|zoom|inset|shown|panel", sr, re.I):
                self.drop(
                    "scan_range_2theta",
                    lvl,
                    sr,
                    "plotted range, not the measured range",
                )
            elif (
                len(nums) == 2 and not neg and float(nums[1]) > float(nums[0])
            ):
                self.put(
                    self.measurement,
                    "pd_meas_2theta_range_min",
                    V(float(nums[0]), sr, "°"),
                    "scan_range_2theta",
                    lvl,
                )
                self.put(
                    self.measurement,
                    "pd_meas_2theta_range_max",
                    V(float(nums[1]), sr, "°"),
                    "scan_range_2theta",
                    lvl,
                )
            else:
                self.drop(
                    "scan_range_2theta",
                    lvl,
                    sr,
                    "several ranges or unreadable",
                )
        val, lvl = self.legacy("step_size")
        if val:
            st = _text(val)
            if re.search(
                r"per min|/\s*min|/\s*s\b|µm|um\b|mm\b|voxel|" r"azimuth|°/$",
                st,
                re.I,
            ):
                self.drop("step_size", lvl, st, "scan speed or a non-2θ step")
            elif _num_no_2theta(st):
                self.put(
                    self.measurement,
                    "pd_meas_2theta_range_inc",
                    V(_num_no_2theta(st), st, "°"),
                    "step_size",
                    lvl,
                )
            else:
                self.drop("step_size", lvl, st, "no value")

    def software(self):
        # one CIF item: _computing.structure_refinement. CIF has no
        # general 'software' item, so other programs stay unassigned.
        val, lvl = self.legacy("software")
        for item in _as_list(val):
            item = _text(item)
            low = item.lower()
            if re.search(REFINEMENT_SOFTWARE, low):
                self.put(
                    self.document,
                    "computing_structure_refinement",
                    V(item, item),
                    "software",
                    lvl,
                    many=True,
                )
            elif re.search(INSTRUMENTS, low):
                self.drop(
                    "software", lvl, item, "a diffractometer, not software"
                )
            else:
                self.drop(
                    "software",
                    lvl,
                    item,
                    "not refinement software (CIF has no general "
                    "software item)",
                )

    def profile(self):
        # one CIF item: _pd_proc_ls.profile_function (free text, kept whole)
        val, lvl = self.legacy("profile_function")
        if not val:
            return
        p = _text(val)
        if re.search(r"pawley|le ?bail", p, re.I) and not re.search(
            r"voigt|gauss|lorentz|pearson", p, re.I
        ):
            self.drop("profile_function", lvl, p, "a method, not a function")
            return
        self.put(
            self.figure_phase,
            "pd_proc_ls_profile_function",
            V(p, p),
            "profile_function",
            lvl,
        )

    def database_refs(self):
        # one CIF item: _database_related (database_id + entry_code), with
        # database_id from the CIF list (PDF, ICSD, COD, CSD, ...)
        val, lvl = self.legacy("database_refs")
        for item in _as_list(val):
            item = _text(item)
            code = re.search(
                r"CSD-?\s?\d{5,7}|CCDC\s?\d{5,7}|"
                r"\d{2,3}\s?[-–]\s?\d{3,4}(?:[-–]\d{4})?|"
                r"\b\d{5,7}\b",
                item,
            )
            db = re.search(
                r"JCPDS|ICDD|PDF|COD|ICSD|ICDS|CSD|CCDC|AMCSD|"
                r"RRUFF|Materials Project|\bmp-\d+",
                item,
                re.I,
            )
            note = None
            if (
                code
                and not db
                and re.fullmatch(r"\s*\d{2}-\d{3}-\d{4}\s*", item)
            ):
                dbn, note = "PDF", "database inferred from the code format"
            elif not (code and db):
                self.drop(
                    "database_refs",
                    lvl,
                    item,
                    (
                        "database named without an entry code"
                        if db
                        else "not a database reference"
                    ),
                )
                continue
            else:
                dbn = CIF_DATABASE_ID.get(db.group(0).upper())
                if dbn is None:
                    self.drop(
                        "database_refs",
                        lvl,
                        item,
                        "database not in the CIF list of database IDs",
                    )
                    continue
            entry = re.sub(
                r"^(CSD|CCDC)-?", "", code.group(0).replace(" ", "")
            )
            sec = self.phase_for(item) or self.figure_phase
            self.put(
                sec,
                "database_related",
                V({"database_id": dbn, "entry_code": entry}, item, note=note),
                "database_refs",
                lvl,
                many=True,
            )

    def wyckoff(self):
        # one CIF loop: _atom_site (label, Wyckoff symbol, multiplicity,
        # fractional coordinates when all three are numbers)
        val, lvl = self.legacy("wyckoff_positions")
        for item in _as_list(val):
            for part in re.split(
                r";\s*|,\s*(?=[A-Z][a-z]?\d*\s*:)", _text(item)
            ):
                m = re.search(
                    r"(?:\b([A-Z][a-z]?\d*)\s*:?\s+)?(\d+)\s?"
                    r"([a-z])\b(?:\s*\(([^)]*)\))?",
                    part,
                )
                if not m:
                    # an atom site with coordinates but no Wyckoff letter
                    # ('Np1 (0.5000, 0.2046(5), 0.2500)', e.g. read from a
                    # CIF that gives none): label + coordinates only
                    # up to the last ')': coordinates may carry their own
                    # standard uncertainty, '0.2046(5)'
                    # (CIF labels may contain '-', e.g. 'O-h1')
                    s = re.match(r"^\s*([A-Za-z][^\s(]*)\s*\((.*)\)\s*$", part)
                    xyz = [
                        _fraction(c)
                        for c in (s.group(2).split(",") if s else [])
                    ]
                    if not s or len(xyz) != 3 or None in xyz:
                        self.drop(
                            "wyckoff_positions", lvl, part, "no Wyckoff letter"
                        )
                        continue
                    site = {
                        "atom_site_label": s.group(1),
                        "reported": part,
                        "evidence": self._ev("wyckoff_positions", lvl),
                    }
                    for axis, c in zip("xyz", xyz):
                        site[f"atom_site_fract_{axis}"] = c
                    for k, v in self.extra_of(
                        "wyckoff_positions", part
                    ).items():
                        site[f"atom_site_{k}"] = v
                    sec = self.phase_for(part) or self.figure_phase
                    sec.setdefault("atom_sites", []).append(site)
                    continue
                sec = self.phase_for(part) or self.figure_phase
                site = {
                    "atom_site_wyckoff_symbol": m.group(3),
                    "atom_site_site_symmetry_multiplicity": int(m.group(2)),
                    "reported": part,
                    "evidence": self._ev("wyckoff_positions", lvl),
                }
                if m.group(1) and not re.fullmatch(
                    r"(BCC|HCP|FCC)", m.group(1)
                ):
                    site["atom_site_label"] = m.group(1)
                xyz = [_fraction(c) for c in (m.group(4) or "").split(",")]
                if len(xyz) == 3 and None not in xyz:
                    for axis, c in zip("xyz", xyz):
                        site[f"atom_site_fract_{axis}"] = c
                for k, v in self.extra_of("wyckoff_positions", part).items():
                    site[f"atom_site_{k}"] = v
                sec.setdefault("atom_sites", []).append(site)

    def peaks(self):
        val, lvl = self.legacy("peak_positions_2theta")
        for item in _as_list(val):
            p = _text(item)
            lab = re.match(r"\s*([A-Za-z][\w()-]*)\s*:\s*", p)
            body = p[lab.end() :] if lab else p
            if re.search(r"artifact|artefact|filter|substrate", p, re.I):
                self.drop("peak_positions_2theta", lvl, p, "not a sample peak")
            elif re.search(r"\d\s*[-–]\s*\d", body) and not re.search(
                r"\(\d+\)", body
            ):
                self.drop(
                    "peak_positions_2theta", lvl, p, "a range, not a position"
                )
            elif _num_no_2theta(body):
                sec = self.phase(lab.group(1)) if lab else self.figure_phase
                self.put(
                    sec,
                    "pd_peak_2theta_maximum",
                    V(
                        _num_no_2theta(body),
                        p,
                        "°",
                        approximate=bool(re.search(r"[~≈]|approx", p)) or None,
                    ),
                    "peak_positions_2theta",
                    lvl,
                    many=True,
                )

    def fwhm(self):
        val, lvl = self.legacy("fwhm")
        for item in _as_list(val):
            f = _text(item)
            lab = re.match(r"\s*([A-Za-z][\w()-]*)\s*:\s*", f)
            body = f[lab.end() :] if lab else f
            if re.search(ROCKING, f, re.I):
                self.drop("fwhm", lvl, f, "rocking-curve width, not 2θ")
                continue
            if re.search(ROCKING, self._fwhm_context(), re.I):
                self.drop(
                    "fwhm",
                    lvl,
                    f,
                    "rocking-curve width (from the "
                    "caption or evidence), not 2θ; no pdCIF item",
                )
                continue
            if re.search(r"q[zxy]?\b|Å\s*[−-]1", f):
                self.drop("fwhm", lvl, f, "reciprocal-space width")
                continue
            if re.search(
                r"\b(around|at|near)\s+~?\d", _TWO_THETA.sub(" ", body)
            ):
                self.drop("fwhm", lvl, f, "names the peak position, no width")
                continue
            n = _num_no_2theta(body)
            if not n:
                self.drop("fwhm", lvl, f, "no value")
                continue
            sec = self.phase(lab.group(1)) if lab else self.figure_phase
            if re.search(r"\brad\b", body):
                deg = f"{_float(n) * 180 / 3.141592653589793:.4f}"
                self.put(
                    sec,
                    "pd_peak_width_2theta",
                    V(deg, f, "°", note="converted from rad"),
                    "fwhm",
                    lvl,
                    many=True,
                )
            else:
                self.put(
                    sec,
                    "pd_peak_width_2theta",
                    V(n, f, "°", units_assumed=None if "°" in body else True),
                    "fwhm",
                    lvl,
                    many=True,
                )

    def miller(self):
        val, lvl = self.legacy("miller_indices")
        for item in _as_list(val):
            h = _text(item)
            if re.search(r"\b(Ge|Si)\(|MgO|sapphire|Al2O3|substrate|\[", h):
                self.drop(
                    "miller_indices",
                    lvl,
                    h,
                    "monochromator, substrate or direction",
                )
                continue
            lab = (
                re.match(r"\s*([A-Za-z][\w()-]*)\s*:\s*", h)
                or re.search(r"\)\s*([a-zA-Zγαβεδ]+)\s*$", h)
                or re.match(r"\s*([γαβεδ])\s*\(", h)
            )
            idx = _miller_indices(h)
            if idx is None:
                self.drop(
                    "miller_indices",
                    lvl,
                    h,
                    "four indices with i != -(h+k): not a valid hkil",
                )
                continue
            if len(idx) != 3:
                self.drop(
                    "miller_indices",
                    lvl,
                    h,
                    "not three indices (family or general)",
                )
                continue
            sec = self.phase(lab.group(1)) if lab else self.figure_phase
            refl = {
                "refln_index_h": int(idx[0]),
                "refln_index_k": int(idx[1]),
                "refln_index_l": int(idx[2]),
                "reported": h,
                "evidence": self._ev("miller_indices", lvl),
            }
            sec.setdefault("reflections", []).append(refl)

    # -- assemble --------------------------------------------------------
    def convert(self):
        self.reported_phases()
        self.lattice()
        for step in (
            self.crystal_structure,
            self.space_group,
            self.space_group_number,
            self.chemical_formula,
            self.simple_numbers,
            self.density,
            self.temperature,
            self.conditions,
            self.radiation,
            self.wavelength,
            self.scan,
            self.software,
            self.profile,
            self.database_refs,
            self.wyckoff,
            self.peaks,
            self.fwhm,
            self.miller,
        ):
            step()
        self._one_value_per_block()
        phases = list(self.phases.values())
        if self.figure_phase:
            if len(phases) == 1:
                for k, v in self.figure_phase.items():
                    phases[0].setdefault(k, v)
            else:
                phases.insert(
                    0,
                    {
                        "pd_phase_id": "P0",
                        "note": (
                            "values not tied to a named phase"
                            if phases
                            else "single, unnamed phase"
                        ),
                        **self.figure_phase,
                    },
                )
        for sec in phases:
            pid = sec["pd_phase_id"]
            for r in sec.get("reflections", []):
                r["pd_refln_phase_id"] = pid
        plot = self.fig.get("plot_info") or {}
        out = {
            "xrdreader": {
                "figure_number": self.fig.get("figure_number"),
                "page": self.fig.get("page"),
                "caption": self.fig.get("caption"),
                "plotted_material": self.fig.get("material"),
                "curve_labels": [
                    e.get("label") if isinstance(e, dict) else e
                    for e in plot.get("legend_entries") or []
                ],
                "legend": _legend(plot.get("legend_entries")),
            },
            "phases": phases,
            "measurement": self.measurement,
            "sample": self.sample,
            "document": self.document,
        }
        if self.unassigned:
            out["unassigned"] = self.unassigned
        if self.paper_setups:
            out["paper_setups"] = self.paper_setups
        return out


# --------------------------------------------------------------------------
# documents and folders
# --------------------------------------------------------------------------


def _evidence_by_figure(enriched):
    """{figure_number or 'global': {legacy_field: evidence_span}}."""
    out = {}
    if not enriched:
        return out
    glob_v = (enriched.get("global_xrd_text") or {}).get("verified") or {}
    out["global"] = {
        k: v.get("evidence_span")
        for k, v in glob_v.items()
        if isinstance(v, dict) and v.get("evidence_span")
    }
    for f in enriched.get("xrd_figures") or []:
        ver = (f.get("phase2_xrd_text") or {}).get("verified") or {}
        spans = {
            k: v.get("evidence_span")
            for k, v in ver.items()
            if isinstance(v, dict) and v.get("evidence_span")
        }
        key = str(f.get("matched_fig_num"))
        out.setdefault(key, {}).update(spans)
    return out


def convert_figures(final, ev):
    """Converted figures. A document with no XRD figure but with
    document-level metadata gets one figure-less record (figure_number
    None), so its values are not lost."""
    methods = final.get("methods") or {}
    from_cif = final.get("source_type") == "cif"
    figures = []
    for fig in final.get("figures") or []:
        spans = {
            **ev.get("global", {}),
            **ev.get(str(fig.get("figure_number")), {}),
        }
        figures.append(
            FigureConverter(fig, methods, spans, from_cif).convert()
        )
    if not figures and any(
        v not in (None, "", [], {}) for v in methods.values()
    ):
        rec = FigureConverter(
            {"figure_number": None}, methods, ev.get("global", {}), from_cif
        ).convert()
        rec["xrdreader"]["document_level"] = True
        figures.append(rec)
    return figures


def convert_document(final, enriched=None):
    """Convert one legacy FINAL document to the CIF-aligned schema."""
    ev = _evidence_by_figure(enriched)
    figures = convert_figures(final, ev)
    cif = load_cif_fields()["provenance"]
    nx = load_nexus_fields()["provenance"]["nexus_definitions"]
    return {
        "schema": {
            "name": SCHEMA_NAME,
            "version": SCHEMA_VERSION,
            "cif_dictionaries": {
                k: v["version"] for k, v in cif.items() if k.endswith(".dic")
            },
            "nexus_definitions": nx["version"],
            "converted_from": "legacy 22-field XRDreader output",
        },
        "xrdreader": {
            k: final.get(k)
            for k in (
                "pdf",
                "title",
                "doi",
                "published_doi",
                "arxiv_id",
                "main_material",
            )
            if final.get(k) not in (None, "")
        },
        "figures": figures,
        **_unlinked_setups(figures),
        **_other_measurements(final),
    }


def _unlinked_setups(figures):
    """Paper-level setups no figure is tied to (two diffractometers), once
    each, for measurement blocks of their own (to_cif)."""
    out, seen = [], set()
    for fig in figures:
        for field, v in fig.pop("paper_setups", []):
            key = (field, _same_key(v["value"]))
            if key not in seen:
                seen.add(key)
                out.append({"field": field, "value": v})
    return {"unlinked_measurements": out} if out else {}


def _other_measurements(final):
    """Non-XRD values (RHEED, TEM, ...) of the paper and of every figure, as
    one list for the paper block (written in the XRDreader loop
    _xrdreader_other_measurement, never in a standard CIF item). A figure's
    value names its figure in note. When the paper level and a figure give
    the same measurement, the figure's entry is kept (it says which figure,
    so the figure's per-phase CIF has it too)."""
    from diffai.xrdreader.condition_fields import (
        OTHER_FIELD,
        coerce_other,
        merge_other,
    )

    lists = []
    for fig in final.get("figures") or []:
        ents = coerce_other((fig.get("xrd_metadata") or {}).get(OTHER_FIELD))
        where = f"Fig. {fig.get('figure_number')}"
        for e in ents:
            e["note"] = f"{where}; {e['note']}" if e["note"] else where
        lists.append(ents)
    lists.append(coerce_other((final.get("methods") or {}).get(OTHER_FIELD)))
    merged = merge_other(*lists)
    return {OTHER_FIELD: merged} if merged else {}


def count_values(doc):
    """Assigned values per field and unassigned values per legacy field."""
    assigned, unassigned = Counter(), Counter()

    def walk(section):
        for k, v in section.items():
            if k in ("xrdreader", "note", "pd_phase_id"):
                continue
            items = v if isinstance(v, list) else [v]
            for it in items:
                if isinstance(it, dict):
                    assigned[k] += 1

    for fig in doc["figures"]:
        for ph in fig["phases"]:
            walk(ph)
        for sec in ("measurement", "sample", "document"):
            walk(fig[sec])
        for legacy, items in fig.get("unassigned", {}).items():
            unassigned[legacy] += len(items)
    return assigned, unassigned


def convert_tree(in_root, out_root):
    in_root, out_root = Path(in_root), Path(out_root)
    total_a, total_u, n_docs = Counter(), Counter(), 0
    for final_path in sorted(in_root.rglob(FINAL_NAME)):
        final = json.loads(final_path.read_text(encoding="utf-8"))
        enr_path = final_path.with_name(ENRICHED_NAME)
        enriched = (
            json.loads(enr_path.read_text(encoding="utf-8"))
            if enr_path.exists()
            else None
        )
        doc = convert_document(final, enriched)
        rel = final_path.parent.relative_to(in_root)
        out_dir = out_root / rel
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / OUT_NAME).write_text(
            json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        a, u = count_values(doc)
        total_a.update(a)
        total_u.update(u)
        n_docs += 1
    summary = {
        "documents": n_docs,
        "assigned_values": sum(total_a.values()),
        "unassigned_values": sum(total_u.values()),
        "assigned_by_field": dict(total_a.most_common()),
        "unassigned_by_legacy_field": dict(total_u.most_common()),
    }
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "conversion_summary.json").write_text(
        json.dumps(summary, indent=1) + "\n", encoding="utf-8"
    )
    return summary


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 1
    s = convert_tree(argv[0], argv[1])
    print(
        f"{s['documents']} documents: {s['assigned_values']} values "
        f"assigned, {s['unassigned_values']} unassigned"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
