"""Phase III final record: an 'unsupported' verdict with an evidenced correction
keeps the corrected value; plain or post-check removals stay removed."""

from diffai.xrdreader.phase_III_verifyJSON import build_supported_only


def _e(status, candidate, corrected, evidence):
    return {
        "status": status,
        "candidate_value": candidate,
        "corrected_value": corrected,
        "evidence_span": evidence,
    }


def test_unsupported_with_evidenced_correction_is_kept():
    out = build_supported_only(
        {
            "radiation": _e(
                "unsupported",
                "Co Kα",
                "Cu Kα1",
                "Philips X-ray diffractometer with CuKα1 (λ = 1.5406 Å)",
            )
        }
    )
    # format v2: a list of objects; the corrected value carries the quote
    assert out["radiation"] == [
        {
            "value": "Cu Kα1",
            "unit": "",
            "note": "",
            "evidence_span": "Philips X-ray diffractometer with CuKα1 (λ = 1.5406 Å)",
        }
    ]


def test_unsupported_without_correction_is_dropped():
    out = build_supported_only(
        {"database_refs": _e("unsupported", ["ICDD PDF 00-046-1212"], [], "")}
    )
    assert "database_refs" not in out


def test_correction_without_evidence_is_dropped():
    out = build_supported_only(
        {"space_group": _e("unsupported", ["Im-3m"], ["Fm-3m"], "")}
    )
    assert "space_group" not in out


def test_post_check_removal_stays_removed():
    out = build_supported_only(
        {
            "radiation_wavelength": _e(
                "unsupported",
                "1.5406",
                "1.7890",
                "POST-FINALIZE: wavelength MISMATCH with Co Kα",
            )
        }
    )
    assert "radiation_wavelength" not in out


def test_supported_and_unclear_unchanged():
    out = build_supported_only(
        {
            "software": _e("supported", ["TOPAS"], [], "TOPAS"),
            "step_size": _e("unclear", "0.02°", "", ""),
            "space_group": _e(
                "supported", ["Fm3m"], ["Fm-3m"], "space group Fm-3m"
            ),
        }
    )
    # format v2: same values, as lists of objects
    assert {
        k: [(e["value"], e["unit"]) for e in v] for k, v in out.items()
    } == {
        "software": [("TOPAS", "")],
        "step_size": [("0.02", "°")],
        "space_group": [("Fm-3m", "")],
    }


# ---------------------------------------------------------------- 2026-11-28
import pytest  # noqa: E402

V2 = [{"value": "Mo Kα", "unit": "", "note": "", "evidence_span": "q"}]


@pytest.mark.parametrize(
    "empty", ["", [], {}, None, [{}], [""], [{"value": ""}]]
)
@pytest.mark.parametrize("status", ["supported", "unclear"])
def test_empty_correction_keeps_the_confirmed_value(status, empty):
    # was: {} (and [{}], ...) counted as a correction and erased the field
    out = build_supported_only(
        {"radiation": _e(status, "Cu Kα", empty, "CuKα radiation")}
    )
    assert [e["value"] for e in out["radiation"]] == ["Cu Kα"]


def test_empty_correction_keeps_a_confirmed_lattice():
    out = build_supported_only(
        {
            "lattice_parameters": _e(
                "unclear", {"a": "5.43 Å"}, {}, "a = 5.43 Å"
            )
        }
    )
    (e,) = out["lattice_parameters"]
    assert e["value"] == {"a": {"value": "5.43", "unit": "Å"}}


@pytest.mark.parametrize(
    "candidate, corrected",
    [("Mo Kα", "Mo Kα"), ("Mo Kα", " mo  kα "), ("Mo Kα", ["Mo Kα"]),
     (V2, [dict(V2[0], note="other note", evidence_span="q2")])],
)  # fmt: skip
def test_unsupported_value_repeated_as_correction_is_dropped(
    candidate, corrected
):
    # the agent rejected the value and 'corrected' it to itself: dropped
    out = build_supported_only(
        {
            "radiation": _e(
                "unsupported", candidate, corrected, "the paper says"
            )
        }
    )
    assert "radiation" not in out


def test_unsupported_with_a_different_correction_is_still_kept():
    out = build_supported_only(
        {"radiation_wavelength": _e("unsupported", "1.54", "1.5406 Å",
                                    "λ = 1.5406 Å")}  # fmt: skip
    )
    (e,) = out["radiation_wavelength"]
    assert (e["value"], e["unit"]) == ("1.5406", "Å")
