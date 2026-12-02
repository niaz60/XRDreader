"""other_measurements: structural values from a technique that is NOT X-ray
or neutron diffraction (RHEED, TEM, ...). Kept apart from the XRD fields,
not verified as XRD by Step III, written to the CIF only in the loop
_xrdreader_other_measurement (never a standard item). No LLM: the agents
are replaced by scripted replies."""

import fitz
import pytest

from diffai.xrdreader import phase_II_enrichJSON as p2
from diffai.xrdreader import phase_III_verifyJSON as p3
from diffai.xrdreader import tool_calling
from diffai.xrdreader.condition_fields import (
    ALL_FIELDS,
    OTHER_FIELD,
    coerce_other,
    merge_other,
)
from diffai.xrdreader.schema.convert_legacy import FigureConverter

RHEED = "RHEED streaks give an in-plane lattice parameter a = 3.16 Å"
TEXT = (
    "XRD patterns were collected with Cu Kα radiation. "
    + RHEED
    + ". HRTEM shows a d-spacing of 0.62 nm for the (002) planes."
)


def OM(quantity, value, unit, method, quote="", note=""):
    return {
        "quantity": quantity,
        "value": value,
        "unit": unit,
        "method": method,
        "note": note,
        "evidence_span": quote,
    }


# ---------------------------------------------------------------- coerce_other
def test_valid_entry_kept_as_is():
    (e,) = coerce_other(
        [OM("lattice parameter a", "3.16", "Å", "RHEED", RHEED)]
    )
    assert (e["quantity"], e["value"], e["unit"], e["method"]) == (
        "lattice parameter a",
        "3.16",
        "Å",
        "RHEED",
    )
    assert e["evidence_span"] == RHEED


def test_unit_left_in_value_is_split_off():
    (e,) = coerce_other([OM("d-spacing (002)", "0.62 nm", "", "HRTEM")])
    assert (e["value"], e["unit"]) == ("0.62", "nm")


@pytest.mark.parametrize(
    "method",
    ["XRD", "PXRD", "X-ray diffraction", "powder X-ray diffraction",
     "neutron diffraction", "synchrotron X-ray diffraction", "Rietveld refinement"],
)  # fmt: skip
def test_diffraction_method_is_not_other(method):
    # an XRD value belongs in the XRD fields, not here
    assert coerce_other([OM("lattice parameter a", "3.16", "Å", method)]) == []


@pytest.mark.parametrize(
    "method", ["RHEED", "LEED", "SAED", "HRTEM", "electron diffraction",
               "Raman", "EXAFS", "STM"],
)  # fmt: skip
def test_non_xrd_methods_are_kept(method):
    (e,) = coerce_other([OM("phase", "2H", "", method)])
    assert (e["value"], e["unit"]) == ("2H", "")


def test_entry_without_method_or_value_dropped():
    assert (
        coerce_other([OM("a", "3.16", "Å", ""), OM("a", "", "Å", "RHEED")])
        == []
    )


def test_other_shapes():
    one = OM("a", "3.16", "Å", "RHEED")
    assert len(coerce_other({"value": [one]})) == 1  # like the other fields
    assert len(coerce_other(one)) == 1  # one object
    assert coerce_other(None) == [] and coerce_other("text") == []


def test_duplicates_merged():
    a = OM("lattice parameter a", "3.16", "Å", "RHEED", RHEED)
    assert len(coerce_other([a, dict(a, note="again")])) == 1
    assert (
        len(merge_other([a], [dict(a)], [OM("c", "12.3", "Å", "RHEED")])) == 2
    )


def test_same_measurement_worded_differently_is_one_row():
    # MoS2 live run: Step II (paper), Step II (Fig. 1) and Step III wrote the
    # same RHEED value with three wordings of the quantity
    rows = merge_other(
        [OM("lattice constant a", "3.164", "Å", "RHEED")],
        [OM("lattice constant a (in-plane)", "3.164", "Å", "RHEED")],
        [OM("in-plane lattice constant a", "3.164", "Å", "RHEED")],
    )
    assert [r["quantity"] for r in rows] == ["lattice constant a"]
    # same number by another method is another measurement
    assert len(merge_other(rows, [OM("a", "3.164", "Å", "SAED")])) == 2


def test_not_an_xrd_field():
    assert OTHER_FIELD not in ALL_FIELDS


# ---------------------------------------------------------------- Step II
class FakeCaller:
    script = []
    offered = []
    user_messages = []

    def __init__(self, *a, **k):
        pass

    def set_system(self, *a, **k):
        pass

    def add_user_message(self, text, *a, **k):
        FakeCaller.user_messages.append(str(text))

    def add_tool_result(self, *a, **k):
        pass

    def add_tool_result_with_image(self, *a, **k):
        pass

    def get_last_call_usage(self):
        return {"input_tokens": 0, "output_tokens": 0}

    def call(self, tools, force_tool=None):
        FakeCaller.offered.append(tools)
        return FakeCaller.script.pop(0)


def _finalize(args):
    return ([{"name": "finalize", "arguments": args, "call_id": "f"}], "")


@pytest.fixture
def doc(monkeypatch):
    monkeypatch.setattr(tool_calling, "ToolCaller", FakeCaller)
    FakeCaller.offered, FakeCaller.user_messages = [], []
    d = fitz.open()
    d.new_page().insert_text((40, 72), TEXT[:90])
    d[0].insert_text((40, 100), TEXT[90:])
    return d


def test_step2_finalize_schema_and_prompt():
    (fin,) = [t for t in p2.PHASE2_AGENT_TOOLS if t["name"] == "finalize"]
    prop = fin["parameters"]["properties"][OTHER_FIELD]
    assert prop["type"] == "array"
    assert set(prop["items"]["properties"]) == {
        "quantity", "value", "unit", "method", "note", "evidence_span"
    }  # fmt: skip
    assert OTHER_FIELD in fin["parameters"]["required"]
    prompt = p2.PHASE2_AGENT_SYSTEM_PROMPT.format(
        max_steps=5
    )  # no brace error
    assert "other_measurements" in prompt and "RHEED" in prompt


def test_step2_saves_other_measurements(doc):
    FakeCaller.script = [
        _finalize(
            {
                "radiation": {"value": [{"value": "Cu Kα", "unit": "",
                              "note": "", "evidence_span": "Cu Kα radiation"}]},
                OTHER_FIELD: [
                    OM("lattice parameter a", "3.16", "Å", "RHEED", RHEED),
                    OM("lattice parameter a", "3.17", "Å", "XRD"),  # an XRD value
                ],
            }
        )
    ]  # fmt: skip
    out = p2.run_phase2_verify_agent({}, doc, [TEXT], scope_label="figure")
    (e,) = out[OTHER_FIELD]["value"]
    assert e["method"] == "RHEED" and e["value"] == "3.16"
    assert e["evidence_found"] is True
    assert out["lattice_parameters"]["value"] == []  # not put in an XRD field


def test_step2_no_other_measurements_gives_empty_list(doc):
    FakeCaller.script = [_finalize({})]
    out = p2.run_phase2_verify_agent({}, doc, [TEXT], scope_label="figure")
    assert out[OTHER_FIELD] == {"value": []}


def test_cleaner_passes_it_through():
    from diffai.xrdreader.JSON_cleaner import extract_verified_block

    other = [OM("a", "3.16", "Å", "RHEED")]
    assert extract_verified_block({OTHER_FIELD: {"value": other}}) == {
        OTHER_FIELD: other
    }


# ---------------------------------------------------------------- Step III
LATTICE = [
    {
        "value": {"a": {"value": "3.16", "unit": "Å"}},
        "unit": "",
        "note": "",
        "evidence_span": RHEED,
    }
]
STEP2_OTHER = [OM("d-spacing (002)", "0.62", "nm", "HRTEM", "HRTEM shows")]


def test_step3_schema_and_prompt():
    (fin,) = [t for t in p3.PHASE3_AGENT_TOOLS if t["name"] == "finalize"]
    props = fin["parameters"]["properties"]
    assert OTHER_FIELD in props
    assert fin["parameters"]["required"] == ["verified_fields"]  # optional
    prompt = p3.PHASE3_AGENT_SYSTEM_PROMPT.format(max_steps=5)
    assert "other_measurements" in prompt


def test_step3_moves_rheed_value_out_of_lattice(doc):
    candidate = {
        "radiation": [{"value": "Cu Kα", "unit": "", "note": "",
                       "evidence_span": "Cu Kα radiation"}],
        "lattice_parameters": LATTICE,
        OTHER_FIELD: STEP2_OTHER,
    }  # fmt: skip
    FakeCaller.script = [
        _finalize(
            {
                "verified_fields": {
                    "radiation": {
                        "candidate_value": candidate["radiation"],
                        "status": "supported",
                        "corrected_value": [],
                        "evidence_span": "Cu Kα radiation",
                    },
                    "lattice_parameters": {
                        "candidate_value": LATTICE,
                        "status": "unsupported",
                        "corrected_value": [],
                        "evidence_span": RHEED,
                    },
                },
                OTHER_FIELD: [
                    OM("lattice parameter a", "3.16", "Å", "RHEED", RHEED)
                ],
            }
        )
    ]
    res = p3.verify_global_block(
        {"global": candidate}, [TEXT], doc=doc, pdf_path=""
    )
    fs = res["final_supported"]
    assert "lattice_parameters" not in fs  # removed from the XRD field
    assert [e["method"] for e in fs[OTHER_FIELD]] == ["HRTEM", "RHEED"]
    assert (
        res["log"]["other_measurements_moved_by_step3"][0]["value"] == "3.16"
    )
    # Step III's agent never saw other_measurements as an XRD field
    assert not any(OTHER_FIELD in m for m in FakeCaller.user_messages)


def test_step3_keeps_step2_other_when_agent_adds_none(doc):
    candidate = {"radiation": [{"value": "Cu Kα", "unit": "", "note": "",
                                "evidence_span": "Cu Kα radiation"}],
                 OTHER_FIELD: STEP2_OTHER}  # fmt: skip
    FakeCaller.script = [
        _finalize(
            {
                "verified_fields": {
                    "radiation": {
                        "candidate_value": candidate["radiation"],
                        "status": "supported",
                        "corrected_value": [],
                        "evidence_span": "Cu Kα radiation",
                    }
                }
            }
        )
    ]
    res = p3.verify_global_block({"global": candidate}, [TEXT], doc=doc)
    (e,) = res["final_supported"][OTHER_FIELD]
    assert (e["value"], e["method"]) == ("0.62", "HRTEM")
    assert "other_measurements_moved_by_step3" not in res["log"]


def test_step3_block_with_only_other_skips_the_agent(doc):
    FakeCaller.script = []  # any agent call would fail
    res = p3.verify_global_block(
        {"global": {OTHER_FIELD: STEP2_OTHER}}, [TEXT], doc=doc
    )
    assert list(res["final_supported"]) == [OTHER_FIELD]


def test_prompts_keep_only_values_measured_in_this_work():
    p2_prompt = p2.PHASE2_AGENT_SYSTEM_PROMPT.format(max_steps=5)
    p3_prompt = p3.PHASE3_AGENT_SYSTEM_PROMPT.format(max_steps=5)
    assert "MEASURED IN THIS WORK" in p2_prompt
    assert "measured in this work" in p3_prompt


# ---------------------------------------------------------------- method_class
@pytest.mark.parametrize(
    "method, cls",
    [
        ("RHEED", "surface_diffraction"),
        ("LEED", "surface_diffraction"),
        ("SAED", "electron_diffraction"),
        ("SAED in TEM", "electron_diffraction"),
        ("electron diffraction", "electron_diffraction"),
        ("HRTEM", "imaging"),
        ("TEM", "imaging"),
        ("STEM-HAADF", "imaging"),
        ("STM", "imaging"),
        ("AFM", "imaging"),
        ("lattice fringes", "imaging"),
        ("Raman", "spectroscopy"),
        ("XPS", "spectroscopy"),
        ("EXAFS", "spectroscopy"),
        ("ellipsometry", "other"),
    ],
)
def test_method_class(method, cls):
    from diffai.xrdreader.condition_fields import method_class

    assert method_class(method) == cls


def test_method_class_set_by_code_not_by_the_llm():
    # whatever the agent writes, the class comes from the method
    (e,) = coerce_other([dict(OM("a", "3.16", "Å", "RHEED"),
                              method_class="imaging")])  # fmt: skip
    assert e["method_class"] == "surface_diffraction"


# ---------------------------------------------------------------- CIF
FINAL = {
    "pdf": "x.pdf",
    "title": "MoS2 films",
    "methods": {
        "radiation": [{"value": "Cu Kα", "unit": "", "note": "",
                       "evidence_span": "Cu Kα radiation"}],
        OTHER_FIELD: [OM("lattice parameter a", "3.16", "Å", "RHEED", RHEED)],
    },
    "figures": [
        {
            "figure_number": 2,
            "page": 3,
            "caption": "XRD pattern",
            "xrd_metadata": {
                "space_group": [{"value": "P6_3/mmc", "unit": "", "note": "",
                                 "evidence_span": "space group P63/mmc"}],
                "space_group_number": [{
                    "value": "194", "unit": "", "derived": True,
                    "note": "derived from space group P6_3/mmc "
                            "(not stated in the paper)",
                    "evidence_span": "space group P63/mmc"}],
                "lattice_parameters": [{
                    "value": {"a": {"value": "3.161", "unit": "Å"}},
                    "unit": "", "note": "", "evidence_span": "a = 3.161 Å"}],
                OTHER_FIELD: [OM("d-spacing (002)", "0.62", "nm", "HRTEM",
                                 "HRTEM shows a d-spacing of 0.62 nm")],
            },
        }
    ],
}  # fmt: skip


def _cif(ddl1=False):
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.to_cif import document_to_cif

    return document_to_cif(convert_document(FINAL), ddl1=ddl1)


def test_figure_converter_does_not_put_it_in_xrd_items():
    fig = FINAL["figures"][0]
    out = FigureConverter(fig, FINAL["methods"]).convert()
    assert "3.16 " not in str(out["phases"]) and "0.62" not in str(out)
    assert OTHER_FIELD not in out.get("unassigned", {})


@pytest.mark.parametrize("ddl1", [False, True])
def test_cif_has_other_measurement_loop_in_the_paper_block(ddl1):
    import gemmi

    text = _cif(ddl1)
    doc = gemmi.cif.read_string(text)
    sep = "_" if ddl1 else "."
    paper = doc[0]
    tab = paper.find(f"_xrdreader_other_measurement{sep}", ["method", "value"])
    rows = {(r[0], r[1]) for r in tab}
    assert rows == {("RHEED", "3.16"), ("HRTEM", "0.62")}
    cls = paper.find_loop(f"_xrdreader_other_measurement{sep}method_class")
    assert {gemmi.cif.as_string(c) for c in cls} == {
        "surface_diffraction",
        "imaging",
    }
    # never as a cell length: the XRD cell is the XRD value only
    for b in doc:
        for tag in ("_cell.length_a", "_cell_length_a"):
            v = b.find_value(tag)
            assert v in (None, "3.161")


def test_derived_marker_is_machine_readable():
    import gemmi

    doc = gemmi.cif.read_string(_cif())
    found = {}
    for b in doc:
        tab = b.find("_xrdreader_source_evidence.", ["data_name", "derived"])
        for r in tab:
            found[gemmi.cif.as_string(r[0])] = r[1]
    assert found["_space_group.IT_number"] == "yes"
    assert found["_space_group.name_H-M_alt"] == "no"


def test_cif_round_trip_keeps_other_measurements(tmp_path):
    from diffai.xrdreader.schema.from_cif import cif_to_documents

    f = tmp_path / "x.cif"
    f.write_text(_cif(), encoding="utf-8")
    ((doc, _log),) = cif_to_documents(f)
    got = {(e["method"], e["value"], e["unit"])
           for e in doc["methods"][OTHER_FIELD]}  # fmt: skip
    assert got == {("RHEED", "3.16", "Å"), ("HRTEM", "0.62", "nm")}
    assert all(
        OTHER_FIELD not in fig["xrd_metadata"] for fig in doc["figures"]
    )


def test_figure_value_names_its_figure():
    from diffai.xrdreader.schema.convert_legacy import convert_document

    ents = convert_document(FINAL)[OTHER_FIELD]
    hrtem = [e for e in ents if e["method"] == "HRTEM"][0]
    assert hrtem["note"].startswith("Fig. 2")


def test_no_other_measurements_no_loop():
    final = {**FINAL, "methods": {}, "figures": []}
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.to_cif import document_to_cif

    assert "_xrdreader_other_measurement" not in document_to_cif(
        convert_document(final)
    )


# ---------------------------------------------------------------- review fixes
@pytest.mark.parametrize("value", ["2H", "4H-SiC", "1T'", "7×7", "3R"])
def test_label_values_are_not_split(value):
    (e,) = coerce_other([OM("polytype", value, "", "Raman")])
    assert (e["value"], e["unit"]) == (value, "")


@pytest.mark.parametrize(
    "value, unit", [("3.164 Å", ("3.164", "Å")), ("0.62 nm", ("0.62", "nm")),
                    ("0.25nm", ("0.25", "nm")), ("520 cm-1", ("520", "cm-1"))]
)  # fmt: skip
def test_real_units_are_split(value, unit):
    (e,) = coerce_other([OM("d", value, "", "HRTEM")])
    assert (e["value"], e["unit"]) == unit


@pytest.mark.parametrize(
    "method",
    ["HRXRD", "GIXRD", "XRPD", "PXRD", "powder XRD", "SCXRD",
     "X-ray diffraction (XRD)", "in situ XRD", "synchrotron XRD",
     "TOF neutron diffraction", "high-resolution X-ray diffraction", "GIWAXS"],
)  # fmt: skip
def test_xrd_spellings_are_not_other_measurements(method):
    assert coerce_other([OM("a", "3.1", "Å", method)]) == []


def test_different_materials_same_value_are_two_rows():
    a = OM("d-spacing Fe3O4 (311)", "0.25", "nm", "HRTEM")
    b = OM("d-spacing α-Fe2O3 (110)", "0.25", "nm", "HRTEM")
    assert len(merge_other(coerce_other([a]), coerce_other([b]))) == 2
    c = dict(OM("a", "3.16", "Å", "RHEED"), note="MoS2")
    d = dict(OM("a", "3.16", "Å", "RHEED"), note="WS2")
    assert len(merge_other(coerce_other([c]), coerce_other([d]))) == 2


def test_different_sentences_same_value_are_two_rows():
    a = OM("a", "3.16", "Å", "RHEED", "film A has a = 3.16 Å")
    b = OM("a", "3.16", "Å", "RHEED", "after annealing, a = 3.16 Å again")
    assert len(merge_other([a], [b])) == 2


# ---------------------------------------------------------------- review round 3
@pytest.mark.parametrize(
    "method",
    ["RHEED (not XRD)", "HRTEM (consistent with XRD)",
     "energy-dispersive X-ray spectroscopy and electron diffraction",
     "XRD and TEM", "SAED, compared with XRD"],
)  # fmt: skip
def test_method_mentioning_xrd_is_kept(method):
    assert len(coerce_other([OM("a", "3.1", "Å", method)])) == 1


@pytest.mark.parametrize(
    "method",
    ["XRD (Bruker D8)", "powder XRD and Rietveld refinement",
     "X-ray diffraction (XRD)"],
)  # fmt: skip
def test_xrd_method_with_remarks_is_dropped(method):
    assert coerce_other([OM("a", "3.1", "Å", method)]) == []


@pytest.mark.parametrize("value", ["4mm", "6mm", "2mm", "3m", "6/mmm", "4/m"])
def test_point_groups_are_not_split(value):
    (e,) = coerce_other([OM("point group", value, "", "CBED")])
    assert (e["value"], e["unit"]) == (value, "")


def test_angstrom_sign_is_a_unit():
    # U+212B (ANGSTROM SIGN), not U+00C5
    (e,) = coerce_other([OM("a", "3.1 \u212b", "", "RHEED")])
    assert (e["value"], e["unit"]) == ("3.1", "\u212b")


def test_formulas_without_digits_tell_rows_apart():
    a = dict(OM("a", "3.19", "Å", "RHEED"), note="GaN")
    b = dict(OM("a", "3.19", "Å", "RHEED"), note="AlN")
    assert len(merge_other([a], [b])) == 2
    # technique names are not formulas
    c = dict(OM("a", "3.19", "Å", "RHEED"), note="RHEED streaks")
    assert len(merge_other([a], [c])) == 1


# ---------------------------------------------------------------- review fixes (rest)
@pytest.mark.parametrize(
    "method, cls",
    [("reflection high-energy electron diffraction", "surface_diffraction"),
     ("low-energy electron diffraction", "surface_diffraction"),
     ("EBSD", "electron_diffraction"),
     ("electron backscatter diffraction", "electron_diffraction"),
     ("MicroED", "electron_diffraction"),
     ("TEM-EDX", "spectroscopy"), ("STEM-EDS", "spectroscopy"),
     ("Raman microscopy", "spectroscopy"),
     ("lattice fringes in HRTEM", "imaging")],
)  # fmt: skip
def test_method_class_more_spellings(method, cls):
    from diffai.xrdreader.condition_fields import method_class

    assert method_class(method) == cls


def test_method_classes_are_valid_cif_codes():
    # DDLm Code / enumeration states: no white space
    import re as _re
    from pathlib import Path

    from diffai.xrdreader.condition_fields import METHOD_CLASSES

    assert all(" " not in c for c, _ in METHOD_CLASSES)
    dic = (
        Path(p2.__file__).parent / "schema" / "cif_xrdreader.dic"
    ).read_text()
    block = dic.split("save_xrdreader_other_measurement.method_class")[1]
    states = _re.search(r"_enumeration_set.state\n((?:  .*\n)+)", block)
    assert {s.strip() for s in states.group(1).splitlines()} == {
        c for c, _ in METHOD_CLASSES} | {"other"}  # fmt: skip


def test_xrd_method_value_is_logged_when_dropped():
    dropped = []
    assert coerce_other([OM("a", "3.1", "Å", "XRD")], dropped) == []
    assert [e["method"] for e in dropped] == ["XRD"]


def test_step3_logs_values_dropped_for_an_xrd_method():
    log = {}
    p3._add_other(
        {}, log, [], {OTHER_FIELD: [OM("a", "3.1", "Å", "powder XRD")]}
    )
    assert (
        log["other_measurements_dropped_xrd_method"][0]["method"]
        == "powder XRD"
    )


def test_web_formula_hints_skip_methods_and_non_xrd_values():
    # the web app's packages (OpenCV, Streamlit) are not in the CI test
    # environment (requirements/conda.txt): skipped there, run locally
    pytest.importorskip("cv2")
    pytest.importorskip("streamlit")
    from diffai.xrdreader.webapp import extract_mp_hints_from_json

    doc = {"methods": {OTHER_FIELD: [
        dict(OM("a", "3.16", "Å", "RHEED", "RHEED a = 3.16"),
             method_class="surface_diffraction"),
        OM("d", "0.62", "nm", "HRTEM")]}}  # fmt: skip
    assert extract_mp_hints_from_json(doc)["formulas"] == []
