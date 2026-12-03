"""Metadata values as {value, unit, note, evidence_span} objects (format
v2): normalisation, evidence check, Step II/III handling and CIF conversion."""

from diffai.xrdreader.condition_fields import coerce, mark_evidence
from diffai.xrdreader.phase_III_verifyJSON import build_supported_only
from diffai.xrdreader.schema.convert_legacy import FigureConverter

ANNEAL = {
    "value": "500 °C",
    "note": "annealing, 2 h in air",
    "evidence": "films were annealed at 500 °C for 2 h in air",
}
ANNEAL_V2 = {
    "value": "500",
    "unit": "°C",
    "note": "annealing, 2 h in air",
    "evidence_span": "films were annealed at 500 °C for 2 h in air",
}


def test_coerce_objects_strings_and_lists():
    # an older {value, note, evidence} object -> v2 (unit split off)
    assert coerce("synthesis_temperature", [ANNEAL, "", {"value": ""}]) == [
        ANNEAL_V2
    ]
    assert coerce("synthesis_temperature", [ANNEAL_V2]) == [ANNEAL_V2]
    # an old plain string becomes an object with no note/evidence
    assert coerce("measurement_temperature", "100 K") == [
        {"value": "100", "unit": "K", "note": "", "evidence_span": ""}
    ]
    # every field is a list: two diffractometers stay two values
    two = coerce(
        "diffractometer",
        [
            {"value": "Bruker D8 ADVANCE", "note": "Fig. 3"},
            {"value": "Bruker D8 Discover", "note": "Fig. 6"},
        ],
    )
    assert [e["value"] for e in two] == [
        "Bruker D8 ADVANCE",
        "Bruker D8 Discover",
    ]
    assert coerce("diffractometer", "") == []
    # a non-numeric field is never split ('4a' is a Wyckoff site)
    assert coerce("wyckoff_positions", ["4a"])[0]["value"] == "4a"


def test_evidence_must_be_in_the_pdf():
    pages = ["The films were an-\nnealed at 500 °C for 2 h in air."]
    good = dict(ANNEAL_V2)
    bad = dict(ANNEAL_V2, evidence_span="annealed at 600 °C")
    mark_evidence([good, bad], pages)
    assert good["evidence_found"] is True  # line break and hyphen ignored
    assert bad["evidence_found"] is False


def test_step3_keeps_object_form_and_empty_correction_means_none():
    out = build_supported_only(
        {
            "synthesis_temperature": {  # corrected as plain strings -> objects
                "status": "supported",
                "candidate_value": [ANNEAL_V2],
                "corrected_value": ["500 °C"],
                "evidence_span": "x",
            },
            "diffractometer": {  # [] is "no correction", not "erase"
                "status": "supported",
                "candidate_value": [
                    {
                        "value": "GBC Matrix SSD",
                        "unit": "",
                        "note": "",
                        "evidence_span": "a GBC Matrix SSD",
                    }
                ],
                "corrected_value": [],
                "evidence_span": "x",
            },
        }
    )
    assert out["synthesis_temperature"] == [
        {"value": "500", "unit": "°C", "note": "", "evidence_span": "x"}
    ]
    assert out["diffractometer"][0]["value"] == "GBC Matrix SSD"


def test_converter_uses_value_note_and_per_value_evidence():
    fig = {
        "figure_number": 2,
        "caption": "XRD of the films",
        "xrd_metadata": {
            "synthesis_temperature": [ANNEAL],
            "measurement_temperature": [
                {
                    "value": "100 K",
                    "note": "blue curve",
                    "evidence": "maps at 100 K and 320 K",
                    "evidence_found": False,
                }
            ],
            "instrument": {
                "value": "Bruker D8 Advance",
                "note": "",
                "evidence": "using a Bruker D8 Advance",
            },
        },
    }
    out = FigureConverter(fig, {}).convert()
    prep = out["sample"]["pd_prep_temperature"][0]
    assert prep["value"] == 773.15
    assert prep["reported"] == "500 °C (annealing, 2 h in air)"
    assert prep["context"] == "annealing, 2 h in air"
    assert prep["evidence"]["text"] == ANNEAL["evidence"]
    t = out["measurement"]["diffrn_ambient_temperature"][0]
    assert t["value"] == 100 and t["evidence"]["found_in_pdf"] is False
    dev = out["measurement"]["diffrn_measurement_device_make"][0]
    assert dev["value"] == "Bruker D8 Advance"
    assert dev["evidence"]["text"] == "using a Bruker D8 Advance"


def test_range_in_value_not_written_but_note_is_ignored():
    # the note mentions another temperature; only the value is parsed
    fig = {
        "figure_number": 1,
        "caption": "",
        "xrd_metadata": {
            "synthesis_temperature": [
                {
                    "value": "730–700 °C",
                    "note": "CVT gradient",
                    "evidence": "",
                },
                {
                    "value": "100 °C",
                    "note": "intercalation, after 730 °C growth",
                    "evidence": "",
                },
            ]
        },
    }
    out = FigureConverter(fig, {}).convert()
    assert [p["value"] for p in out["sample"]["pd_prep_temperature"]] == [
        373.15
    ]
    assert (
        out["unassigned"]["synthesis_temperature"][0]["reported"]
        == "730–700 °C (CVT gradient)"
    )


def test_sample_form_terms_keep_the_wording():
    from diffai.xrdreader.condition_fields import coerce as _coerce

    out = _coerce(
        "sample_form",
        [
            {"value": "powder form", "note": "Fig. 3", "evidence": "q1"},
            {"value": "thin films", "note": "", "evidence": "q2"},
            {"value": "single crystals; powder", "note": "", "evidence": "q3"},
            {"value": "bulk crystal", "note": "", "evidence": "q4"},
            {"value": "other: pellet", "note": "", "evidence": "q5"},
            {
                "value": "single-crystal thin film",
                "note": "",
                "evidence": "q6",
            },
            {"value": "powder", "note": "", "evidence": "q7"},
        ],
    )
    assert [e["value"] for e in out] == [
        "powder",
        "thin film",
        "single crystal",
        "powder",
        "other",
        "other",
        "thin film",
        "powder",
    ]
    assert out[0]["as_reported"] == "powder form (Fig. 3)"
    assert out[4]["as_reported"] == "bulk crystal"  # never guessed
    assert out[5]["as_reported"] == "pellet"
    assert "as_reported" not in out[-1]  # already a term
    assert _coerce("sample_form", out) == out  # running it twice is safe


def test_values_that_do_not_belong_to_the_field_are_dropped():
    def E(v, u="", n=""):
        return {"value": v, "unit": u, "note": n, "evidence_span": "x"}

    fwhm = coerce(
        "fwhm",
        [E("0.3", "eV", "calculated spectra (not XRD)"), E("0.25", "°")],
    )
    assert [e["value"] for e in fwhm] == ["0.25"]
    temps = coerce(
        "measurement_temperature",
        [E("elevated temperatures"), E("room temperature"), E("300", "K")],
    )
    assert [e["value"] for e in temps] == ["room temperature", "300"]
    refs = coerce(
        "database_refs", [E("Materials Project"), E("JCPDS 36-1451")]
    )
    assert [e["value"] for e in refs] == ["JCPDS 36-1451"]


def test_space_group_subscript_restored_from_the_paper_text():
    from diffai.xrdreader.condition_fields import (
        restore_space_group_subscripts,
    )

    def sg(v, text):
        ents = coerce("space_group", [v])
        return restore_space_group_subscripts(ents, text)[0]["value"]

    assert sg("P6/mmc", "space group P63/mmc, a = 3.44 Å") == "P6_3/mmc"
    assert sg("P4/mnm", "(space group P42/mnm, # 136)") == "P4_2/mnm"
    assert sg("P2/c", "space group P2/c") == "P2/c"  # nothing lost
    assert sg("P6/mmm", "a P6/mmm structure") == "P6/mmm"  # written as is


# ---------------------------------------------------------------- review fixes
import pytest  # noqa: E402


def _cv(field, value, unit=""):
    return [
        (e["value"], e["unit"])
        for e in coerce(field, [{"value": value, "unit": unit, "note": "",
                                 "evidence_span": "x"}])
    ]  # fmt: skip


@pytest.mark.parametrize(
    "field, value, unit, out",
    [("fwhm", "0.0035 rad", "", [("0.0035", "rad")]),
     ("fwhm", "2 mrad", "", [("2", "mrad")]),
     ("step_size", "0.02°/step", "", [("0.02", "°/step")]),
     ("step_size", "0.02 ° per step", "", [("0.02", "° per step")]),
     ("scan_range_2theta", "10° to 80°", "", [("10 to 80", "°")]),
     ("scan_range_2theta", "10°–80°", "", [("10 – 80", "°")]),
     ("scan_range_2theta", "10 to 80", "°", [("10 to 80", "°")]),
     ("fwhm", "0.3 eV", "", [])],  # not an angle: still dropped
)  # fmt: skip
def test_angle_fields_keep_rad_per_step_and_ranges(field, value, unit, out):
    assert _cv(field, value, unit) == out
