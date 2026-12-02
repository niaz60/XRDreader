"""Phase III deterministic radiation/wavelength check.

Regression cases come from the benchmark: the old substring element lookup read
"copper" as Co and "Fe-filtered Co" as Fe, and nm values were compared as Å,
so correct radiation/wavelength pairs were deleted after the agent had kept them.
"""

import pytest

from diffai.xrdreader.phase_III_verifyJSON import (
    _check_wavelength,
    _detect_source_elements,
    _post_finalize_consistency_check,
)


@pytest.mark.parametrize(
    "radiation, wavelength",
    [
        ("K line of the copper", "1.54056 Å"),
        ("Copper-Kα", "1.54 Å"),
        ("Fe-filtered Co Kα", "1.7902"),
        ("Ni-filtered Cu Kα", "1.5418"),
        ("Cu Kα", "0.15406 nm"),
        ("CuKα X-ray radiation", "0.1541 nm"),
        ("Mo-Kα1", "0.7093"),
        ("Cu X-ray source", "1.5406"),
        ("Cu Kα radiation in a Bruker D8", "1.5406"),
    ],
)
def test_correct_pairs_are_consistent(radiation, wavelength):
    assert _check_wavelength(radiation, wavelength)["status"] == "consistent"


@pytest.mark.parametrize(
    "radiation, wavelength",
    [("Co Kα", "1.5406"), ("CuKα", "1.79"), ("Mo Kα", "1.5406 Å")],
)
def test_real_mismatches_are_still_caught(radiation, wavelength):
    assert _check_wavelength(radiation, wavelength)["status"] == "MISMATCH"


def test_two_sources_are_not_judged():
    r = _check_wavelength(
        "cobalt anode (KαCo) and copper anode (KαCu)", "1.5406"
    )
    assert r["status"] == "multiple_sources"


def test_element_detection_ignores_substrings_and_filters():
    assert _detect_source_elements("k line of the copper") == ["cu"]
    assert _detect_source_elements("fe-filtered co ka") == ["co"]
    assert _detect_source_elements("cu ka radiation in situ") == ["cu"]
    assert _detect_source_elements("synchrotron") == []


def _entry(value):
    return {
        "candidate_value": value,
        "corrected_value": "",
        "status": "supported",
        "evidence_span": "x",
    }


def test_post_check_keeps_mislabeled_line_but_removes_mismatch():
    kept = _post_finalize_consistency_check(
        {
            "radiation": _entry("MoKα radiation"),
            "radiation_wavelength": _entry("0.70784 Å"),
        },
        {},
    )
    assert kept["radiation"]["status"] == "supported"
    assert kept["radiation_wavelength"]["status"] == "supported"

    removed = _post_finalize_consistency_check(
        {
            "radiation": _entry("Co Kα"),
            "radiation_wavelength": _entry("1.5406 Å"),
        },
        {},
    )
    assert removed["radiation"]["status"] == "unsupported"
    assert removed["radiation_wavelength"]["evidence_span"].startswith(
        "POST-FINALIZE"
    )


def test_model_numbers_are_not_wavelengths():
    from diffai.xrdreader.phase_III_verifyJSON import (
        _extract_wavelength_from_radiation as x,
    )

    assert x("diffractometer DRON-3.0 with cobalt anode") == ""
    assert x("Bruker D2 2.0 Analyzer") == ""
    assert x("Cu Kα (1.5406 Å)").startswith("1.5406")
    assert x("Cu-Kα (λ = 1.5406 Å)") == "1.5406"


def test_picometres_are_converted():
    assert _check_wavelength("Mo-Kα1", "70.93 pm")["status"] == "consistent"


def test_non_system_crystal_structure_does_not_remove_space_group():
    out = _post_finalize_consistency_check(
        {
            "crystal_structure": _entry(["uniaxial chiral helimagnet"]),
            "space_group": _entry(["R32"]),
        },
        {},
    )
    assert out["space_group"]["status"] == "supported"
    bad = _post_finalize_consistency_check(
        {
            "crystal_structure": _entry(["cubic"]),
            "space_group": _entry(["P6_3/mmc"]),
        },
        {},
    )
    assert bad["space_group"]["status"] == "unsupported"


@pytest.mark.parametrize(
    "radiation, wavelength, expected",
    [
        # 'in' is the English word here, not indium
        ("synchrotron radiation in X-ray diffraction", "0.4 Å", []),
        ("measured in (transmission) mode", "0.7 Å", []),
        ("Cu Kα radiation used in X-ray diffraction", "1.5406 Å", ["cu"]),
        # indium written as an X-ray source
        ("In Kα", "0.5135 Å", ["in"]),
        ("In anode", "0.5135 Å", ["in"]),
    ],
)
def test_the_word_in_is_not_indium(radiation, wavelength, expected):
    rad = radiation.lower().replace("α", "a")
    assert _detect_source_elements(rad) == expected
    status = _check_wavelength(radiation, wavelength)["status"]
    assert status not in ("MISMATCH", "MISLABELED", "multiple_sources")
