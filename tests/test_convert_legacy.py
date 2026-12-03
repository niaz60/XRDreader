"""Tests for the legacy (22-field) -> CIF-aligned converter."""

import json
import re

import pytest

from diffai.xrdreader.schema.convert_legacy import (
    FigureConverter,
    cif_hm,
    convert_document,
    lookup_space_group,
)


def convert(meta, methods=None):
    fig = {"figure_number": 1, "page": 2, "caption": "XRD", "xrd_metadata":
           meta}  # fmt: skip
    return FigureConverter(fig, methods or {}).convert()


def only_phase(out):
    assert len(out["phases"]) == 1
    return out["phases"][0]


@pytest.mark.parametrize(
    "reported, expected, number",
    [
        ("Fm-3m", "F m -3 m", 225),
        ("Fm3m", "F m -3 m", 225),  # missing bar restored
        ("P6¯2m", "P -6 2 m", 189),  # bar written after the digit
        ("P63/mmc", "P 63/m m c", 194),  # screw without underscore
        ("I4_1/amd", "I 41/a m d", 141),
        ("Cmca", "C m c a", 64),  # author's setting kept
    ],
)
def test_space_group_normalisation(reported, expected, number):
    num, sym = lookup_space_group(reported)
    assert num == number
    assert cif_hm(sym) == expected


@pytest.mark.parametrize(
    "reported, expected",
    [
        ("Ni-filtered Cu Kα", "Cu K\\a"),
        ("Cu Kα1", "Cu K\\a~1~"),
        ("Cu Kα1,2", "Cu K\\a"),
        ("CuKα", "Cu K\\a"),
        ("Co K-alpha", "Co K\\a"),
        ("Mo Kβ", "Mo K\\b"),
        ("synchrotron XRD at HEMS beamline P07, PETRA III", "synchrotron"),
        ("neutron powder diffraction", "neutron"),
        ("CuK-α", "Cu K\\a"),
        ("Cu Kɑ radiation", "Cu K\\a"),
        ("KαCu", "Cu K\\a"),
    ],
)
def test_radiation_goes_to_wavelength_type(reported, expected):
    m = convert({"radiation": reported})["measurement"]
    assert list(m) == ["diffrn_radiation_wavelength_type"]
    assert m["diffrn_radiation_wavelength_type"]["value"] == expected
    assert m["diffrn_radiation_wavelength_type"]["reported"] == reported


def test_radiation_without_emission_line_is_not_guessed():
    out = convert({"radiation": "Cu radiation"})
    assert "radiation" in out["unassigned"]


@pytest.mark.parametrize(
    "reported, expected, number",
    [
        ("Oh5", "F m -3 m", 225),  # Schoenflies
        ("D_{4h}^{14}", "P 42/m n m", 136),
        ("F 41/d -3 2/m", "F d -3 m", 227),  # full H-M
        ("-P 2ybc", "P 21/c", 14),  # Hall
        ("Pnmm", "P n m m", 59),  # non-standard setting kept
        ("Fm3(cid:2)m", "F m -3 m", 225),  # PDF overbar glyph
    ],
)
def test_every_space_group_notation_goes_to_h_m_alt(reported, expected,
                                                    number):  # fmt: skip
    ph = only_phase(convert({"space_group": reported}))
    assert [k for k in ph if k.startswith("space_group")] == [
        "space_group_name_h_m_alt"]  # fmt: skip
    v = ph["space_group_name_h_m_alt"][0]
    assert (v["value"], v["it_number"]) == (expected, number)


@pytest.mark.parametrize(
    "reported, expected",
    [("cubic", "cubic"), ("rhombohedral", "trigonal"), ("fcc", "cubic"),
     ("bct", "tetragonal"), ("hcp", "hexagonal"),
     ("FCC_A1", "cubic"), ("2H-MoS2", "hexagonal"),
     ("trigonal (hexagonal axes)", "trigonal"),
     ("face-centred cubic", "cubic"), ("spinel (cubic)", "cubic")],
)  # fmt: skip
def test_crystal_structure_goes_to_crystal_system(reported, expected):
    ph = only_phase(convert({"crystal_structure": reported}))
    assert ph["space_group_crystal_system"][0]["value"] == expected


@pytest.mark.parametrize(
    "reported",
    ["perovskite", "Laves phase", "cubic and tetragonal",
     # only a system the paper states: never from a structure type or a
     # space-group symbol (hausmannite is a tetragonal spinel)
     "wurtzite", "rutile-type", "spinel", "hausmannite spinel",
     "NASICON-type", "B2", "L12", "P6_3/mmc"],
)  # fmt: skip
def test_crystal_system_not_stated_is_not_derived(reported):
    out = convert({"crystal_structure": reported})
    assert "crystal_structure" in out["unassigned"]
    (drop,) = out["unassigned"]["crystal_structure"]
    assert drop["reported"] == reported


def test_lattice_nm_converted_and_kept_per_phase():
    out = convert(
        {"lattice_parameters": {"ZnO": {"a": "0.325 nm", "c": "0.521 nm"},
                                "ZrO2": {"a": "0.504 nm"}}}  # fmt: skip
    )
    names = {p["pd_phase_name"]["value"]: p for p in out["phases"]}
    assert names["ZnO"]["cell_length_a"]["value"] == "3.25"
    assert names["ZnO"]["cell_length_a"]["reported"] == "0.325 nm"
    assert names["ZrO2"]["cell_length_a"]["value"] == "5.04"


@pytest.mark.parametrize(
    "formula, expected",
    [
        ("TiO2", "O2 Ti"),
        ("Fe₂O₃", "Fe2 O3"),
        ("TiO2 (anatase)", "O2 Ti"),
        ("Ca10(PO4)6(OH)2", "Ca10 H2 O26 P6"),
        ("[Co(NH3)6]Cl3", "Cl3 Co H18 N6"),
        ("CuSO4·5H2O", "Cu H10 O9 S"),
        ("Eu0.795(7)Pt6Al15.81(6)", "Al15.81 Eu0.795 Pt6"),
        ("(ZnO)0.5 (ZrO2)0.5", "O1.5 Zn0.5 Zr0.5"),
        ("C6H12O6", "C6 H12 O6"),  # Hill order: C, H, then alphabetical
        ("BaCu1/3Ta2/3O3", "Ba Cu0.3333 O3 Ta0.6667"),
    ],
)
def test_every_formula_form_goes_to_chemical_formula_sum(formula, expected):
    ph = only_phase(convert({"chemical_formula": formula}))
    assert ph["chemical_formula_sum"][0]["value"] == expected
    assert ph["chemical_formula_sum"][0]["reported"] == formula
    assert not [k for k in ph if k.startswith("chemical_formula_")
                and k != "chemical_formula_sum"]  # fmt: skip


@pytest.mark.parametrize(
    "text",
    ["Zn1-xMgxO", "ZnO; TiO2", "zinc chloride", "XRD",
     "NH4NO3 (example only)", "AgNO3 (precursor in synthesis)",
     "10Cr15CoMoV", "FeNiMnCr (compositionally varied alloy library)"],
)  # fmt: skip
def test_non_formulas_are_not_guessed(text):
    out = convert({"chemical_formula": text})
    assert out["unassigned"]["chemical_formula"][0]["reported"] == text


def test_alloy_percent_is_not_a_formula():
    out = convert({"chemical_formula": "Fe-7%Mn"})
    assert out["unassigned"]["chemical_formula"][0]["reported"] == "Fe-7%Mn"


@pytest.mark.parametrize(
    "context",
    [["293K", "800 °C for 24 h", "500 °C"], ["5 °C min⁻¹", "2 °C min⁻¹"],
     ["T_N = 6.5 K"], ["1,000 °C"]],
)  # fmt: skip
def test_context_temperature_is_never_written(context):
    # the catch-all list has no stated role: no measurement temperature is
    # taken from it (was: heating rates written as 278 K, T_N as 6.5 K)
    out = convert({"context_temperature": context})
    assert "diffrn_ambient_temperature" not in out.get("measurement", {})
    assert "pd_prep_temperature" not in out.get("sample", {})


def test_measurement_temperature_preferred_over_context():
    out = convert({"measurement_temperature": ["100 K", "320 K"],
                   "context_temperature": ["500 °C"]})  # fmt: skip
    meas = out["measurement"]["diffrn_ambient_temperature"]
    assert [m["value"] for m in meas] == [100, 320]
    assert "context_temperature" not in out.get("unassigned", {})


def test_measurement_temperature_range_and_room_temperature():
    out = convert(
        {"measurement_temperature": ["room temperature", "25-800 °C in situ"]}
    )
    meas = out["measurement"]["diffrn_ambient_temperature"]
    assert [m["value"] for m in meas] == [None]
    assert (
        out["unassigned"]["measurement_temperature"][0]["reported"]
        == "25-800 °C in situ"
    )


def test_paper_level_temperature_checked_against_legend():
    # NbSe2 case: Fig. 2 legend has 320 K and 100 K; the paper-level value
    # is written only where it matches the legend
    fig = {
        "figure_number": 2,
        "page": 3,
        "caption": "",
        "xrd_metadata": {},
        "plot_info": {
            "legend_entries": [
                {"label": "T = 320 K (red)"},
                {"label": "T = 100 K (blue)"},
            ]
        },
    }
    out = FigureConverter(
        fig, {"measurement_temperature": ["100 K", "320 K", "10 K"]}
    ).convert()
    meas = out["measurement"]["diffrn_ambient_temperature"]
    assert sorted(m["value"] for m in meas) == [100, 320]
    assert (
        out["unassigned"]["measurement_temperature"][0]["reported"] == "10 K"
    )


def test_sample_and_measurement_conditions():
    out = convert({"synthesis_temperature": ["500 °C (annealing)"],
                   "measurement_pressure": ["5.2 GPa", "ambient"],
                   "measurement_atmosphere": "vacuum",
                   "diffraction_geometry": "grazing incidence",
                   "instrument": "Bruker D8 Advance",
                   "sample_form": ["thin film"]})  # fmt: skip
    prep = out["sample"]["pd_prep_temperature"][0]
    assert prep["value"] == 773.15 and prep["reported"] == "500 °C (annealing)"
    # two pressures for one pattern: CIF holds one per block -> logged
    assert "diffrn_ambient_pressure" not in out["measurement"]
    assert len(out["unassigned"]["measurement_pressure"]) == 2
    m = out["measurement"]
    assert m["diffrn_ambient_environment"][0]["value"] == "vacuum"
    assert m["pd_instr_geometry"][0]["value"] == "grazing incidence"
    assert (
        m["diffrn_measurement_device_make"][0]["value"] == "Bruker D8 Advance"
    )
    assert out["sample"]["xrdreader_sample_form"][0]["value"] == "thin film"


def test_instrument_lab_vs_synchrotron():
    from diffai.xrdreader.schema.convert_legacy import split_instrument

    assert split_instrument("Rigaku SmartLab") == ("lab", "Rigaku SmartLab")
    assert split_instrument("BL02B1 at SPring-8") == (
        "synchrotron",
        "SPring-8",
        "BL02B1",
    )
    assert split_instrument("11-BM, Advanced Photon Source") == (
        "synchrotron",
        "Advanced Photon Source",
        "11-BM",
    )
    assert split_instrument("beamline ID22, ESRF") == (
        "synchrotron",
        "ESRF",
        "ID22",
    )
    assert split_instrument("synchrotron") == ("synchrotron", None, None)

    out = convert(
        {
            "instrument": [
                {
                    "value": "Bruker D8 Advance",
                    "note": "lab XRD",
                    "evidence": "D8",
                },
                {
                    "value": "BL02B1 at SPring-8",
                    "note": "",
                    "evidence": "BL02B1",
                },
            ]
        }
    )
    m = out["measurement"]
    assert (
        m["diffrn_measurement_device_make"][0]["value"] == "Bruker D8 Advance"
    )
    assert m["diffrn_source_facility"][0]["value"] == "SPring-8"
    assert m["diffrn_source_beamline"][0]["value"] == "BL02B1"
    # the full text it was cut from stays as reported
    assert m["diffrn_source_beamline"][0]["reported"] == "BL02B1 at SPring-8"

    out = convert({"instrument": "synchrotron"})
    assert "diffrn_source_facility" not in out["measurement"]
    assert out["unassigned"]["instrument"][0]["reported"] == "synchrotron"


def test_wavelength_from_nm_and_kev():
    m = convert({"radiation_wavelength": "0.15406 nm"})["measurement"]
    assert m["diffrn_radiation_wavelength_value"]["value"] == "1.5406"
    m = convert({"radiation_wavelength": "81.1 keV"})["measurement"]
    assert m["diffrn_radiation_wavelength_value"]["value"] == "0.1529"


def test_all_database_refs_go_to_database_related():
    out = convert({"database_refs": ["JCPDS card no. 36-1451",
                                     "CSD-2013753", "ICSD 52049",
                                     "00-004-0836", "mp-149"]})  # fmt: skip
    refs = [r["value"] for r in only_phase(out)["database_related"]]
    assert refs == [
        {"database_id": "PDF", "entry_code": "36-1451"},
        {"database_id": "CSD", "entry_code": "2013753"},
        {"database_id": "ICSD", "entry_code": "52049"},
        {"database_id": "PDF", "entry_code": "00-004-0836"},
    ]
    # Materials Project is not in the CIF list of database IDs
    assert out["unassigned"]["database_refs"][0]["reported"] == "mp-149"


def test_software_goes_to_structure_refinement_only():
    out = convert({"software": ["TOPAS 4.2", "Fit2D", "Jade9",
                                "Bruker D8 Advance"]})  # fmt: skip
    doc = out["document"]
    assert list(doc) == ["computing_structure_refinement"]
    assert doc["computing_structure_refinement"][0]["value"] == "TOPAS 4.2"
    left = [x["reported"] for x in out["unassigned"]["software"]]
    assert left == ["Fit2D", "Jade9", "Bruker D8 Advance"]


def test_density_diffrn_only_and_units():
    ph = only_phase(convert({"xray_density": "5606 kg/m3"}))
    assert ph["exptl_crystal_density_diffrn"]["value"] == "5.606"
    out = convert({"xray_density": "measured density 5.2 g/cm3"})
    assert "xray_density" in out["unassigned"]


def test_cell_volume_nm3_converted():
    ph = only_phase(convert({"cell_volume": "0.0475 nm3"}))
    assert ph["cell_volume"]["value"] == "47.5"


def test_wyckoff_goes_to_atom_site():
    ph = only_phase(convert({"wyckoff_positions": "Zn 2b (1/3, 2/3, 0)"}))
    site = ph["atom_sites"][0]
    assert (
        site["atom_site_label"],
        site["atom_site_wyckoff_symbol"],
        site["atom_site_site_symmetry_multiplicity"],
    ) == ("Zn", "b", 2)
    assert (site["atom_site_fract_x"], site["atom_site_fract_z"]) == (
        "0.3333", "0")  # fmt: skip


def test_profile_function_kept_whole():
    ph = only_phase(
        convert({"profile_function": "pseudo-Voigt + Chebyshev (background)"})
    )
    assert ph["pd_proc_ls_profile_function"]["value"] == (
        "pseudo-Voigt + Chebyshev (background)")  # fmt: skip


def test_reported_phases_name_only():
    ph = only_phase(convert({"reported_phases": "hematite (JCPDS 33-0664) "
                                                "45 wt%"}))  # fmt: skip
    assert ph["pd_phase_name"]["value"] == "hematite"
    assert set(ph) == {"pd_phase_id", "pd_phase_name"}


def test_miller_indices_hexagonal_and_phase_label():
    ph = convert({"miller_indices": ["ZnO: (002)"]})["phases"]
    refl = [r for p in ph for r in p.get("reflections", [])][0]
    assert (refl["refln_index_h"], refl["refln_index_k"],
            refl["refln_index_l"]) == (0, 0, 2)  # fmt: skip
    ph = only_phase(convert({"miller_indices": ["(10-11)"]}))
    r = ph["reflections"][0]
    assert (r["refln_index_h"], r["refln_index_k"], r["refln_index_l"]) == (
        1, 0, 1)  # fmt: skip


def test_every_value_keeps_reported_text_and_evidence():
    out = convert({"radiation": "Cu Kα", "step_size": "0.02°"})
    for v in out["measurement"].values():
        v = v[0] if isinstance(v, list) else v
        assert "reported" in v and v["evidence"]["legacy_field"]


def test_fractional_z_is_kept():
    ph = only_phase(convert({"formula_units_Z": "0.5"}))
    assert ph["cell_formula_units_z"]["value"] == "0.5"


# ---- fixes from the sheet-2 review (2026-11-18) ---------------------------


def test_two_theta_label_is_not_read_as_a_value():
    m = convert({"step_size": "∆2θ= 0.05°"})["measurement"]
    assert m["pd_meas_2theta_range_inc"]["value"] == "0.05"
    out = convert({"peak_positions_2theta": ["2θ ≈ 43.37°"]})
    peaks = out["phases"][0]["pd_peak_2theta_maximum"]
    assert [p["value"] for p in peaks] == ["43.37"]


def test_fwhm_naming_only_a_peak_position_is_not_written():
    out = convert({"fwhm": ["FWHM of the 2θ diffraction peak around 28°"]})
    assert not any("pd_peak_width_2theta" in ph for ph in out["phases"])
    assert out["unassigned"]["fwhm"][0]["reason"].startswith("names the peak")


def test_mixed_sources_pair_each_wavelength_with_its_source():
    out = convert(
        {
            "radiation": "Co Kα (Seifert) and Cu Kα (X’Pert MPD)",
            "radiation_wavelength": "Co Kα: 0.17903 nm; " "Cu Kα: 0.15418 nm",
        }
    )
    waves = out["measurement"]["diffrn_radiation_wavelength_value"]
    assert [(w["value"], w["wavelength_type"]) for w in waves] == [
        ("1.7903", r"Co K\a"),
        ("1.5418", r"Cu K\a"),
    ]
    assert "diffrn_radiation_wavelength_type" not in out["measurement"]


def test_implausible_wavelength_is_not_written():
    out = convert({"radiation_wavelength": "1.5406 nm"})
    assert "diffrn_radiation_wavelength_value" not in out["measurement"]
    assert (
        "implausible" in out["unassigned"]["radiation_wavelength"][0]["reason"]
    )


def test_rocking_curve_width_from_caption_is_not_written():
    fig = {
        "figure_number": 1,
        "caption": "XRD ω-scan rocking curves",
        "xrd_metadata": {"fwhm": ["3.7°"]},
    }
    out = FigureConverter(fig, {}).convert()
    assert not any("pd_peak_width_2theta" in ph for ph in out["phases"])
    assert "rocking" in out["unassigned"]["fwhm"][0]["reason"]


def test_expgui_and_pdfgui_are_refinement_software():
    out = convert({"software": ["EXPGUI", "PDFgui"]})
    got = [
        v["value"] for v in out["document"]["computing_structure_refinement"]
    ]
    assert got == ["EXPGUI, PDFgui"]  # one text item naming both programs


# ---- probe from the figure caption (2026-11-18) ---------------------------


def fig_with(caption, meta, methods=None):
    fig = {"figure_number": 6, "caption": caption, "xrd_metadata": meta}
    return FigureConverter(fig, methods or {}).convert()


def test_neutron_caption_overrides_document_xray_source():
    out = fig_with(
        "Rietveld plot of the neutron powder diffraction data "
        "collected at 40 K using 1.54 Å and 2.41 Å",
        {
            "radiation_wavelength": "1.54 Å and 2.41 Å (NPD); "
            "0.71073 Å (Mo Kα, single-crystal XRD)"
        },
        {"radiation": "Mo Kα radiation"},
    )
    m = out["measurement"]
    assert m["diffrn_radiation_wavelength_type"]["value"] == "neutron"
    assert [w["value"] for w in m["diffrn_radiation_wavelength_value"]] == [
        "1.54",
        "2.41",
    ]


def test_synchrotron_caption_drops_lab_source_and_lab_wavelength():
    out = fig_with(
        "Rietveld refinement of the synchrotron XRD pattern",
        {"radiation": "Mo-Kα radiation", "radiation_wavelength": "0.71073 Å"},
    )
    m = out["measurement"]
    assert m["diffrn_radiation_wavelength_type"]["value"] == "synchrotron"
    assert "diffrn_radiation_wavelength_value" not in m


def test_mixed_caption_assigns_no_type():
    out = fig_with(
        "(a) conventional and (b) synchrotron X-ray measurements",
        {"radiation": "Co Kα"},
    )
    assert "diffrn_radiation_wavelength_type" not in out["measurement"]


def test_filter_element_is_not_the_source():
    out = convert({"radiation": "Fe-filtered Co Kα radiation"})
    assert (
        out["measurement"]["diffrn_radiation_wavelength_type"]["value"]
        == r"Co K\a"
    )


# ---- fixes from the COD comparison (2026-11-18) ---------------------------


def test_lattice_read_from_free_text():
    text = (
        "Also reported refined (Rietveld) values: a = 8.165(44) Å, "
        "b = 6.576(36) Å, c = 9.280(68) Å, β = 115.75(56)°"
    )
    ph = only_phase(convert({"lattice_parameters": text}))
    assert ph["cell_length_a"]["value"] == "8.165(44)"
    assert ph["cell_length_c"]["value"] == "9.280(68)"
    assert ph["cell_angle_beta"]["value"] == "115.75(56)"


def test_lattice_text_with_two_values_per_parameter_is_not_guessed():
    out = convert(
        {
            "lattice_parameters": "a = 4.10 Å (x = 0) and a = 4.12 Å "
            "(x = 0.1)"
        }
    )
    assert not any("cell_length_a" in ph for ph in out["phases"])


def test_unreadable_figure_lattice_falls_back_to_document():
    fig = {
        "figure_number": 1,
        "xrd_metadata": {"lattice_parameters": "see Table 2"},
    }
    out = FigureConverter(
        fig, {"lattice_parameters": {"a": "8.168(2) Å", "b": "6.584(1) Å"}}
    ).convert()
    ph = only_phase(out)
    assert ph["cell_length_a"]["value"] == "8.168(2)"
    assert (
        "document-level"
        in out["unassigned"]["lattice_parameters"][0]["reason"]
    )


def test_wavelength_taken_from_radiation_text():
    m = convert({"radiation": "Mo-source (λ = 0.71073 Å)"})["measurement"]
    assert m["diffrn_radiation_wavelength_value"]["value"] == "0.71073"


def test_document_without_figures_gets_a_record():
    from diffai.xrdreader.schema.convert_legacy import convert_figures

    figs = convert_figures(
        {
            "figures": [],
            "methods": {
                "crystal_structure": ["cubic"],
                "software": ["SHELX97"],
            },
        },
        {},
    )
    assert len(figs) == 1 and figs[0]["xrdreader"]["document_level"]
    assert (
        figs[0]["document"]["computing_structure_refinement"][0]["value"]
        == "SHELX97"
    )


def test_instrument_three_fields_map_one_to_one():
    out = convert(
        {
            "diffractometer": {
                "value": "RIGAKU SmartLab",
                "note": "lab XRD",
                "evidence": "RIGAKU SmartLab",
            },
            "facility": {
                "value": "SPring-8",
                "note": "",
                "evidence": "SPring-8",
            },
            "beamline": {"value": "BL02B1", "note": "", "evidence": "BL02B1"},
            # an old field next to the new ones is not split again
            "instrument": "BL44B2 at SPring-8",
        }
    )
    m = out["measurement"]
    assert m["diffrn_measurement_device_make"][0]["value"] == "RIGAKU SmartLab"
    assert m["diffrn_source_facility"][0]["value"] == "SPring-8"
    assert m["diffrn_source_beamline"][0]["value"] == "BL02B1"
    assert m["diffrn_source_beamline"][0]["evidence"]["text"] == "BL02B1"


def test_derived_space_group_number_is_written_with_a_note():
    # format v2: the space-group check derived 227 from the reported Fd-3m
    out = convert({
        "space_group": [{"value": "Fd-3m", "unit": "", "note": "",
                         "evidence_span": "having Fd-3 m space group"}],
        "space_group_number": [{
            "value": "227", "unit": "", "derived": True,
            "note": "derived from space group Fd-3m (not stated in the paper)",
            "evidence_span": "having Fd-3 m space group"}],
    })  # fmt: skip
    v = only_phase(out)["space_group_it_number"][0]
    assert v["value"] == 227
    assert v["note"] == "derived from the space-group symbol"


def test_stated_space_group_number_has_no_derived_note():
    out = convert({"space_group_number": [{
        "value": "225", "unit": "", "note": "",
        "evidence_span": "SG No. 225"}]})  # fmt: skip
    v = only_phase(out)["space_group_it_number"][0]
    assert v["value"] == 225 and "note" not in v


# ---------------------------------------------------------------- review fixes (group 1)
@pytest.mark.parametrize(
    "text, kelvin",
    [("-100 °C", 173.15), ("−100 °C", 173.15), ("–100 °C", 173.15),
     ("at −10.5 °C", 262.65), ("100 °C", 373.15), ("300 K", 300.0),
     ("571(2) K", 571.0),
     # a dash between two numbers is a range, not a minus sign
     ("25–100 °C", 373.15), ("25-100 °C", 373.15), ("25 - 100 °C", 373.15)],
)  # fmt: skip
def test_kelvin_minus_signs(text, kelvin):
    from diffai.xrdreader.schema.convert_legacy import _kelvin

    assert _kelvin(text) == kelvin


@pytest.mark.parametrize(
    "text, kpa",
    [("2 × 10⁻⁸ mbar", 2e-09), ("2 × 10^-8 mbar", 2e-09),
     ("2 x 10-8 mbar", 2e-09), ("2e-8 mbar", 2e-09), ("10^-8 mbar", 1e-09),
     ("1.5×10−6 Torr", 1.99983e-07), ("5×10⁻¹⁰ Torr", 6.6661e-11),
     ("1 atm", 101.325), ("5.2 GPa", 5200000.0), ("10 mbar", 1.0),
     ("100 mbar", 10.0), ("1000 Pa", 1.0), ("max 10 mbar", 1.0)],
)  # fmt: skip
def test_kilopascal_powers_of_ten(text, kpa):
    from diffai.xrdreader.schema.convert_legacy import _kilopascal

    assert _kilopascal(text) == pytest.approx(kpa)


def test_kilopascal_unreadable_power_gives_nothing():
    from diffai.xrdreader.schema.convert_legacy import _kilopascal

    # never the exponent alone (was 0.8 kPa)
    assert _kilopascal("2 × 10^ mbar") is None


@pytest.mark.parametrize(
    "text, idx",
    [("(0 0 12)", ["0", "0", "12"]), ("(10 0 0)", ["10", "0", "0"]),
     ("(0 0 0 12)", ["0", "0", "12"]), ("(002)", ["0", "0", "2"]),
     ("(1 1 -2 0)", ["1", "1", "0"]), ("(11-20)", ["1", "1", "0"]),
     ("(1 0 -1 1)", ["1", "0", "1"]), ("(1,1,0)", ["1", "1", "0"]),
     ("(1̄10)", ["-1", "1", "0"]), ("α(110)", ["1", "1", "0"]),
     ("Fe3O4 (311)", ["3", "1", "1"]),
     ("(0012)", None),  # i = 1 != -(0+0): not a valid hkil
     ("(110), (200)", [])],  # several reflections: dropped
)  # fmt: skip
def test_miller_indices(text, idx):
    from diffai.xrdreader.schema.convert_legacy import _miller_indices

    assert _miller_indices(text) == idx


def _fig_doc(meta):
    return {"pdf": "x.pdf", "title": "t", "methods": {},
            "figures": [{"figure_number": 1, "page": 1, "caption": "XRD",
                         "xrd_metadata": meta}]}  # fmt: skip


def _e(value, quote="", **extra):
    return {"value": value, "unit": "", "note": "", "evidence_span": quote,
            **extra}  # fmt: skip


def test_reflection_0_0_12_in_the_cif():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(
        convert_document(_fig_doc({"miller_indices": [_e("(0 0 12)", "x")]}))
    )
    assert re.search(r"^\s*0\s+0\s+12\s", cif, re.M)


def test_minus_temperature_in_the_cif():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    meta = {"measurement_temperature": [
        dict(_e("−100", "at −100 °C"), unit="°C")]}  # fmt: skip
    cif = document_to_cif(convert_document(_fig_doc(meta)))
    assert re.search(r"_diffrn\.ambient_temperature\s+173\.15", cif)


def test_mismatched_number_not_written_beside_the_symbol():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    meta = {
        "space_group": [_e("P6_3/mmc", "space group P63/mmc")],
        "space_group_number": [_e(
            "225", "No. 225",
            space_group_check="MISMATCH: P6_3/mmc is No. 194, not 225")],
    }  # fmt: skip
    d = convert_document(_fig_doc(meta))
    cif = document_to_cif(d)
    assert "_space_group.IT_number" not in cif
    assert "P 63/m m c" in cif
    (drop,) = d["figures"][0]["unassigned"]["space_group_number"]
    assert drop["reported"] == "225" and drop["reason"].startswith("MISMATCH")
    assert json  # (imported for other tests)


# ---------------------------------------------------------------- review round 3
@pytest.mark.parametrize(
    "symbol, hm",
    [("P2(1)/c", "P 21/c"), ("P6(3)/mmc", "P 63/m m c"),
     ("P-1 (2)", "P -1"), ("P2 (3)", "P 2")],
)  # fmt: skip
def test_cif_symbol_of_bracketed_screw_axis(symbol, hm):
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(convert_document(_fig_doc(
        {"space_group": [_e(symbol, f"space group {symbol}")]})))  # fmt: skip
    m = re.search(r"_space_group\.name_H-M_alt\s+'([^']+)'", cif)
    assert m and m.group(1) == hm


@pytest.mark.parametrize(
    "text, out",
    [("P2(1)/c", "P2_1/c"), ("P3(1)21", "P3_121"), ("P6(5)22", "P6_522"),
     ("P-1 (2)", "P-1 (2)"), ("P2 (3)", "P2 (3)"), ("C2(5)", "C2(5)"),
     ("P2_1(4)", "P2_1(4)"), ("Pnma (62)", "Pnma (62)")],
)  # fmt: skip
def test_screw_brackets(text, out):
    from diffai.xrdreader.schema.convert_legacy import screw_brackets

    assert screw_brackets(text) == out


# ---------------------------------------------------------------- review fixes (rest)
def _cif_lines(meta, prefix):
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(convert_document(_fig_doc(meta)))
    return [
        ln.strip() for ln in cif.splitlines() if ln.strip().startswith(prefix)
    ]


def test_two_derived_numbers_go_with_their_own_symbols():
    meta = {
        "reported_phases": [_e("ZnO"), _e("NiO")],
        "space_group": [_e("P6_3mc (ZnO)", "ZnO P63mc"),
                        _e("Fm-3m (NiO)", "NiO Fm-3m")],
        "space_group_number": [_e("186", "ZnO P63mc", derived=True),
                               _e("225", "NiO Fm-3m", derived=True)],
    }  # fmt: skip
    lines = _cif_lines(meta, ("data_", "_space_group.IT", "_space_group.name"))
    text = "\n".join(lines)
    assert re.search(r"IT_number\s+186.*\n.*'P 63 m c'", text)
    assert re.search(r"IT_number\s+225.*\n.*'F m -3 m'", text)


def test_without_phase_names_the_number_matches_the_written_symbol():
    meta = {
        "space_group": [_e("P6_3mc", "ZnO P63mc"), _e("Fm-3m", "NiO Fm-3m")],
        "space_group_number": [_e("225", "x", derived=True),
                               _e("186", "y", derived=True)],
    }  # fmt: skip
    # two space groups, no phase names: CIF holds one per phase block,
    # so neither is written (both logged)
    assert _cif_lines(meta, ("_space_group.IT", "_space_group.name")) == []


# ---------------------------------------------------------------- review round 4
@pytest.mark.parametrize(
    "text", ["10–30 GPa", "110–130 GPa", "0–30 GPa", "0 to 5 GPa", "10-30 GPa"]
)
def test_pressure_range_is_not_one_value(text):
    from diffai.xrdreader.schema.convert_legacy import (
        _kilopascal,
        pressure_range,
    )

    # was: '10–30 GPa' read as 10^-30 GPa (1e-24 kPa); '0–30 GPa' as 30 GPa
    assert _kilopascal(text) is None and pressure_range(text)


@pytest.mark.parametrize(
    "text, kpa",
    [("2 × 10⁻⁸ mbar", 2e-09), ("10⁻⁸ mbar", 1e-09), ("10 GPa", 1e7),
     ("110 GPa", 1.1e8), ("2 x 10-8 mbar", 2e-09)],
)  # fmt: skip
def test_power_of_ten_still_read(text, kpa):
    from diffai.xrdreader.schema.convert_legacy import (
        _kilopascal,
        pressure_range,
    )

    assert _kilopascal(text) == pytest.approx(kpa) and not pressure_range(text)


def test_pressure_range_logged_as_range():
    meta = {
        "measurement_pressure": [dict(_e("10–30", "10–30 GPa"), unit="GPa")]
    }
    d = convert_document(_fig_doc(meta))
    (drop,) = d["figures"][0]["unassigned"]["measurement_pressure"]
    assert drop["reason"].startswith("not one plain number")


@pytest.mark.parametrize(
    "text, idx",
    [("(1010)", ["1", "0", "0"]), ("(1120)", ["1", "1", "0"]),
     ("(1011)", ["1", "0", "1"]), ("(11¯20)", ["1", "1", "0"]),
     ("(10-10)", ["1", "0", "0"]),
     ("(0012)", None),  # i = 1, h+k = 0
     ("(1100)", None)],  # bar lost on k or i: the sign is not known
)  # fmt: skip
def test_hexagonal_indices_with_lost_bar(text, idx):
    from diffai.xrdreader.schema.convert_legacy import _miller_indices

    assert _miller_indices(text) == idx


# ---------------------------------------------------------------- one plain number
def test_plain_numbers_from_step2_are_written():
    meta = {"synthesis_temperature": [dict(_e(v, "annealed at 600, 700 and 800 °C"),
                                           unit="°C", note="annealing")
                                      for v in ("600", "700", "800")]}  # fmt: skip
    fig = dict(_fig_doc(meta)["figures"][0],
               caption="XRD of films annealed at 600, 700, and 800 °C")  # fmt: skip
    d = convert_document(
        {"pdf": "x", "title": "t", "methods": {}, "figures": [fig]}
    )
    got = [
        v["value"] for v in d["figures"][0]["sample"]["pd_prep_temperature"]
    ]
    assert got == [873.15, 973.15, 1073.15]


def test_two_instruments_are_not_glued_into_one():
    meta = {"diffractometer": [_e("Bruker D8 Discover", "q1"),
                               _e("Bruker D8 ADVANCE", "q2")]}  # fmt: skip
    d = convert_document(_fig_doc(meta))
    got = [
        v["value"]
        for v in d["figures"][0]["measurement"].get(
            "diffrn_measurement_device_make", []
        )
    ]
    # two instruments, not linked to separate patterns: one _diffrn block
    # holds one -> neither written, both logged
    assert got == []
    unassigned = d["figures"][0]["unassigned"]["diffractometer"]
    assert [r["reported"] for r in unassigned] == [
        "Bruker D8 Discover",
        "Bruker D8 ADVANCE",
    ]
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(d)
    assert "D8 Discover" not in cif.split("_xrdreader_source_evidence")[0]


# ---------------------------------------------------------------- strict number reader
def _meas(field, value, unit, note=""):
    meta = {field: [{"value": value, "unit": unit, "note": note,
                     "evidence_span": "q"}]}  # fmt: skip
    fig = convert_document(_fig_doc(meta))["figures"][0]
    out = []
    for sec in [fig.get("measurement", {}), fig.get("sample", {})] + fig.get(
        "phases", []
    ):
        for k, v in sec.items():
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, dict) and "reported" in x:
                    out.append((k, x["value"]))
    return out, fig.get("unassigned", {})


@pytest.mark.parametrize(
    "field, value, unit, item, expect",
    [("measurement_temperature", "300(5)", "K", "diffrn_ambient_temperature", 300),
     ("measurement_temperature", "300", "Kelvin", "diffrn_ambient_temperature", 300),
     ("synthesis_temperature", "100", "deg C", "pd_prep_temperature", 373.15),
     ("synthesis_temperature", "1000", "°C", "pd_prep_temperature", 1273.15),
     ("measurement_pressure", "30(1)", "GPa", "diffrn_ambient_pressure", 3e7),
     ("measurement_pressure", "50", "kbar", "diffrn_ambient_pressure", 5e6),
     ("measurement_pressure", "5", "mTorr", "diffrn_ambient_pressure", 6.6661e-4),
     ("measurement_pressure", "1013", "hPa", "diffrn_ambient_pressure", 101.3),
     ("measurement_pressure", "2e-8", "mbar", "diffrn_ambient_pressure", 2e-9),
     ("radiation_wavelength", "154.06", "pm", "diffrn_radiation_wavelength_value", "1.5406"),
     ("cell_volume", "1.531", "nm3", "cell_volume", "1531")],
)  # fmt: skip
def test_strict_reader_writes_plain_numbers(field, value, unit, item, expect):
    got, unassigned = _meas(field, value, unit)
    vals = [v for k, v in got if k == item]
    assert vals and (vals[0] == pytest.approx(expect) if not isinstance(expect, str)
                     else vals[0] == expect), (got, unassigned)  # fmt: skip


@pytest.mark.parametrize(
    "field, value, unit",
    [("synthesis_temperature", "RT to 800", "°C"),  # was: 1073.15 K
     ("measurement_pressure", "ambient to 30", "GPa"),  # was: 30 GPa
     ("measurement_temperature", "0.5", "C"),  # a C-rate, not 0.5 °C
     ("synthesis_temperature", "1.200", "°C"),  # 1200 or 1.2: ambiguous
     ("radiation_wavelength", "1.5406", "nm"),  # paper means Å: not 15.4 Å
     ("measurement_temperature", "5000", "◦C"),  # 5000 °C: implausible
     ("measurement_temperature", "300", "°C/min"),  # a rate
     ("measurement_pressure", "1", "mPa"),  # not MPa: case kept
     ("measurement_pressure", "1", "barg"),  # gauge pressure: refused
     ("measurement_pressure", "10−6", "Torr"),  # 10⁻⁶ or a range 10 to 6
     ("measurement_pressure", "2e-8", "Mbar"),  # megabar, or a typo for mbar
     ("radiation_wavelength", "0.7–1.2", "Å"),  # was: 1.2
     ("xray_density", "5.6–5.7", "g/cm3"),  # was: the lower bound
     ("step_size", "0.01–0.02", "°"),
     ("fwhm", "0.2–0.4", "°"),
     ("synthesis_temperature", "5000", "°C"),  # PDF glitch read as 5000
     ("synthesis_temperature", "5000", "c"),  # unit not a temperature unit
     ("fwhm", "0.3211", "")],  # no unit given: not assumed
)  # fmt: skip
def test_strict_reader_writes_nothing_else(field, value, unit):
    got, unassigned = _meas(field, value, unit)
    assert not [
        k for k, _ in got if not k.startswith(("pd_phase", "xrdreader"))
    ], got
    assert field in unassigned


def test_lattice_range_and_pm():
    from diffai.xrdreader.schema.convert_legacy import numeric_problem

    rng = {"value": {"a": {"value": "3.25–3.27", "unit": "Å"}}, "unit": ""}
    assert numeric_problem("lattice_parameters", rng).startswith(
        "lattice parameter a"
    )
    got, _ = _meas(
        "lattice_parameters", {"a": {"value": "543.1(2)", "unit": "pm"}}, ""
    )
    assert ("cell_length_a", "5.431(2)") in got  # was: 543.1 (as Å)


@pytest.mark.parametrize(
    "value, k, out",
    [("543.1(2)", -2, "5.431(2)"), ("0.5431(2)", 1, "5.431(2)"),
     ("30(1)", 6, "30000000(1000000)"), ("1013", -1, "101.3"), ("-100", 0, "-100")],
)  # fmt: skip
def test_decimal_shift_keeps_the_uncertainty(value, k, out):
    from diffai.xrdreader.schema.convert_legacy import _shift

    assert _shift(value, k) == out


# ---------------------------------------------------------------- the agent's tag
@pytest.mark.parametrize(
    "note, doubtful",
    [("reference: ICDD 36-1451", True), ("calculated: DFT-optimised cell", True),
     ("other technique: RHEED", True), ("ZnO card values (not measured)", True),
     # measured values whose note only mentions a reference: kept
     ("refined by Rietveld; in agreement with the literature value", False),
     ("experimental; DFT gives 3.19 Å", False),
     ("as-synthesized sample; agrees with the simulated pattern", False),
     ("Fig. 2a, blue curve", False)],
)  # fmt: skip
def test_doubt_is_the_agents_tag_only(note, doubtful):
    from diffai.xrdreader.schema.convert_legacy import doubtful_entry

    e = {"value": "x", "unit": "", "note": note, "evidence_span": "q"}
    assert bool(doubtful_entry("lattice_parameters", e)) is doubtful


def test_doubt_ignores_the_quote():
    # a synthesis temperature quoted with 'electron beam evaporation' is kept
    from diffai.xrdreader.schema.convert_legacy import doubtful_entry

    e = {"value": "300", "unit": "°C", "note": "",
         "evidence_span": "deposited by electron beam evaporation at 300 °C"}  # fmt: skip
    assert doubtful_entry("synthesis_temperature", e) is None


def test_card_lattice_is_logged_and_paper_value_used():
    card = {"value": {"a": {"value": "0.325", "unit": "nm"}}, "unit": "",
            "note": "reference: ICDD card 36-1451", "evidence_span": "card"}  # fmt: skip
    refined = {"value": {"a": {"value": "3.2498(2)", "unit": "Å"}}, "unit": "",
               "note": "Rietveld", "evidence_span": "a = 3.2498(2) Å"}  # fmt: skip
    d = convert_document({"pdf": "x", "title": "t",
                          "methods": {"lattice_parameters": [refined]},
                          "figures": [{"figure_number": 1, "page": 1, "caption": "XRD",
                                       "xrd_metadata": {"lattice_parameters": [card]}}]})  # fmt: skip
    fig = d["figures"][0]
    cells = [
        ph.get("cell_length_a")
        for ph in fig.get("phases", [])
        if ph.get("cell_length_a")
    ]
    assert (
        cells and cells[0]["value"] == "3.2498(2)"
    )  # the refined paper-level value
    assert fig["unassigned"]["lattice_parameters"][0]["reason"].startswith(
        "the agent's note"
    )


def test_figure_temperature_the_caption_contradicts_is_logged():
    """'600 °C' under a caption that names 900 °C: not written, logged
    (Fable round 7: a flag alone still wrote the wrong value)."""
    meta = {"synthesis_temperature": [{"value": "600", "unit": "°C", "note": "",
                                       "evidence_span": "q"}]}  # fmt: skip
    fig = dict(
        _fig_doc(meta)["figures"][0], caption="XRD of films annealed at 900 °C"
    )
    d = convert_document(
        {"pdf": "x", "title": "t", "methods": {}, "figures": [fig]}
    )
    f = d["figures"][0]
    assert "pd_prep_temperature" not in f.get("sample", {})
    assert f["unassigned"]["synthesis_temperature"]


@pytest.mark.parametrize(
    "value, unit, kpa",
    [("2 × 10−8", "mbar", 2e-9), ("1 × 10⁻⁶", "Torr", 1.33322e-7),
     ("5 × 10⁻³", "Pa", 5e-6), ("3 x 10^-3", "Pa", 3e-6), ("10^-6", "Torr", 1.33322e-7),
     ("10⁻⁶", "Torr", 1.33322e-7)],
)  # fmt: skip
def test_power_of_ten_is_one_number(value, unit, kpa):
    got, _ = _meas("measurement_pressure", value, unit)
    assert [v for k, v in got if k == "diffrn_ambient_pressure"] == [
        pytest.approx(kpa)
    ]


@pytest.mark.parametrize("value", ["10–30", "10-20", "0–30"])
def test_upward_dash_is_a_range(value):
    got, unassigned = _meas("measurement_pressure", value, "GPa")
    assert not [k for k, _ in got if k == "diffrn_ambient_pressure"]
    assert "measurement_pressure" in unassigned


def test_fwhm_in_radians_four_decimals():
    got, _ = _meas("fwhm", "0.0052", "rad")
    assert ("pd_peak_width_2theta", "0.2979") in got


# --- value forms from cif_value_forms/CATALOGUE.md (2026-11-28) -----------
@pytest.mark.parametrize(
    "value, plain",
    [("300 ± 5", "300(5)"), ("8.168 ± 0.002", "8.168(2)"),
     ("300 ± 0.5", "300.0(5)"), ("300 +/- 5", "300(5)"),
     ("8.3950 (1)", "8.3950(1)"), ("–196", "-196"), ("- 196", "-196"),
     ("about 5", "5"), ("~300", "300"), ("≈5.41", "5.41"), ("ca. 300", "300"),
     ("approximately 44", "44"), ("300 ", "300"),
     # unchanged: not one number, or ambiguous
     ("up to 5", "up to 5"), ("< 10", "< 10"), ("10–30", "10–30"),
     ("1,200", "1,200"), ("77,4", "77,4"), ("5000c", "5000c"),
     ("300 (27 °C)", "300 (27 °C)"), ("3140(+870)", "3140(+870)")],
)  # fmt: skip
def test_plain_number(value, plain):
    from diffai.xrdreader.schema.convert_legacy import plain_number

    assert plain_number(value) == plain


@pytest.mark.parametrize(
    "field, value, unit, item, expect",
    [("measurement_temperature", "300", "°K", "diffrn_ambient_temperature", 300),
     ("measurement_temperature", "300 ± 5", "K", "diffrn_ambient_temperature", 300),
     ("measurement_temperature", "~300", "K", "diffrn_ambient_temperature", 300),
     ("synthesis_temperature", "600", "◦C", "pd_prep_temperature", 873.15),
     ("synthesis_temperature", "500", "˚C", "pd_prep_temperature", 773.15),
     ("synthesis_temperature", "500", "degrees Celsius", "pd_prep_temperature", 773.15),
     ("synthesis_temperature", "932", "°F", "pd_prep_temperature", 773.15),
     ("measurement_temperature", "–196", "°C", "diffrn_ambient_temperature", 77.15),
     ("measurement_temperature", "500", "C", "diffrn_ambient_temperature", 773.15),
     ("measurement_pressure", "about 5", "GPa", "diffrn_ambient_pressure", 5e6),
     ("measurement_pressure", "760", "mmHg", "diffrn_ambient_pressure", 101.325),
     ("measurement_pressure", "14.7", "psi", "diffrn_ambient_pressure", 101.353),
     ("measurement_pressure", "30", "Gpa", "diffrn_ambient_pressure", 3e7),
     ("measurement_pressure", "1", "µbar", "diffrn_ambient_pressure", 1e-4),
     ("measurement_pressure", "2 × 10⁻¹⁰", "mbar", "diffrn_ambient_pressure", 2e-11),
     ("measurement_pressure", "10⁻¹⁰", "mbar", "diffrn_ambient_pressure", 1e-11),
     ("radiation_wavelength", "0.71073", "˚A", "diffrn_radiation_wavelength_value", "0.71073"),
     ("radiation_wavelength", "1.54", "Aº", "diffrn_radiation_wavelength_value", "1.54"),
     ("radiation_wavelength", "0.15406", "nm", "diffrn_radiation_wavelength_value", "1.5406"),
     ("cell_volume", "47.343", "Å³", "cell_volume", "47.343"),
     ("cell_volume", "47343000", "pm3", "cell_volume", "47.343000"),
     ("xray_density", "7450", "kg/m3", "exptl_crystal_density_diffrn", "7.450")],  # digits kept
)  # fmt: skip
def test_catalogue_forms_written(field, value, unit, item, expect):
    got, unassigned = _meas(field, value, unit)
    vals = [v for k, v in got if k == item]
    assert vals and (vals[0] == pytest.approx(expect, rel=1e-4) if not isinstance(expect, str)
                     else vals[0] == expect), (got, unassigned)  # fmt: skip


def test_every_accepted_unit_has_a_cif_unit():
    from diffai.xrdreader.schema.convert_legacy import (
        UNITS,
        _TO_CIF_UNIT,
        _unit_key,
    )

    for kind, units in UNITS.items():
        if kind in ("mass", "count"):
            continue
        table = {_unit_key(u) for u in _TO_CIF_UNIT[kind]}
        assert {_unit_key(u) for u in units} <= table, kind


@pytest.mark.parametrize(
    "value, unit, expect",
    [("31.75", "o", "31.75"), ("43.310", "◦", "43.31"), ("39.0", "º", "39"),
     ("5", "″", "0.00138889"), ("0.0052", "rad", "0.2979")],
)  # fmt: skip
def test_degree_lookalikes_for_angles(value, unit, expect):
    from diffai.xrdreader.schema.convert_legacy import (
        numeric_problem,
        to_cif_units,
    )

    e = {"value": value, "unit": unit, "note": None, "evidence_span": ""}
    assert numeric_problem("peak_positions_2theta", e) is None
    got = to_cif_units("peak_positions_2theta", e)
    assert float(got["value"]) == pytest.approx(float(expect), rel=1e-4)
    assert got["unit"] == "°"


def test_reported_is_the_papers_form():
    """'reported as' shows what the paper wrote, not the converted value;
    a logged value keeps its unit."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, u, note=None):
        return {
            "value": v,
            "unit": u,
            "note": note,
            "evidence_span": "q",
        }

    raw = {"figure_number": 1, "page": 1, "caption": "XRD at 300 K.",
           "xrd_metadata": {
               "radiation_wavelength": [E("0.15406", "nm")],
               "lattice_parameters": [{"value": {"a": {"value": "3.249(1)", "unit": "Å"},
                                                 "c": {"value": "520.6(2)", "unit": "pm"}},
                                       "unit": None, "note": None, "evidence_span": "q"}],
               "measurement_temperature": [E("300", "K"), E("1000", "K", "reference: ref. 5")],
               "measurement_pressure": [E("about 5", "GPa")]}}  # fmt: skip
    fig = FigureConverter(raw, {}).convert()
    reported = {}

    def walk(sec):
        for k, v in (sec or {}).items():
            for x in v if isinstance(v, list) else [v]:
                if isinstance(x, dict) and "reported" in x:
                    reported.setdefault(k, []).append(x["reported"])

    walk(fig.get("measurement"))
    for ph in fig.get("phases") or []:
        walk(ph)
    assert reported["diffrn_radiation_wavelength_value"] == ["0.15406 nm"]
    assert reported["cell_length_c"] == ["520.6(2) pm"]
    assert reported["cell_length_a"] == ["3.249(1) Å"]
    assert reported["diffrn_ambient_pressure"] == ["about 5 GPa"]
    logged = [
        r["reported"] for r in fig["unassigned"]["measurement_temperature"]
    ]
    assert logged == ["1000 K (reference: ref. 5)"]


def test_xray_density_calculated_tag_keeps_the_value():
    """The X-ray density is calculated by definition: the 'calculated:' tag
    does not drop it (a 'reference:' tag still does)."""
    got, _ = _meas("xray_density", "4.136", "g/cm3")
    assert ("exptl_crystal_density_diffrn", "4.136") in got
    from diffai.xrdreader.schema.convert_legacy import doubtful_entry

    e = {
        "value": "4.136",
        "unit": "g/cm3",
        "note": "calculated: from the cell",
    }
    assert doubtful_entry("xray_density", e) is None
    e["note"] = "reference: bulk value"
    assert doubtful_entry("xray_density", e)


@pytest.mark.parametrize(
    "text", ["pseudo-hexagonal", "pseudo-cubic", "non-cubic", "nearly cubic",
             "quasi-tetragonal", "pseudo hexagonal subcell"],
)  # fmt: skip
def test_qualified_crystal_system_not_written(text):
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    raw = {"figure_number": 1, "page": 1, "caption": "",
           "xrd_metadata": {"crystal_structure": [
               {"value": text, "unit": "", "note": None, "evidence_span": "q"}]}}  # fmt: skip
    fig = FigureConverter(raw, {}).convert()
    written = [k for ph in fig.get("phases") or [] for k in ph
               if k == "space_group_crystal_system"]  # fmt: skip
    assert not written
    assert fig["unassigned"]["crystal_structure"]


@pytest.mark.parametrize(
    "radiation, value, written",
    [("Cu Kα", "0.15406", False),  # the nm number with the Å unit
     ("Cu-Kα radiation", "0.15418", False), ("CuKα1", "0.15406", False),
     ("Mo Kα", "0.07107", False),  # below the range anyway
     ("Cu Kα", "1.5406", True),
     ("synchrotron radiation", "0.15406", True),  # a real hard X-ray value
     ("", "0.15406", True)],  # no line named: not judged
)  # fmt: skip
def test_tenth_of_the_named_k_line(radiation, value, written):
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, u=""):
        return {
            "value": v,
            "unit": u,
            "note": None,
            "evidence_span": "q",
        }

    meta = {"radiation_wavelength": [E(value, "Å")]}
    if radiation:
        meta["radiation"] = [E(radiation)]
    fig = FigureConverter({"figure_number": 1, "page": 1, "caption": "",
                           "xrd_metadata": meta}, {}).convert()  # fmt: skip
    got = "diffrn_radiation_wavelength_value" in (fig.get("measurement") or {})
    assert got is written, fig.get("unassigned")


def test_joined_entries_keep_their_own_text_and_quote():
    """Two wavelengths of one figure: each written value carries its own
    paper text and quote, not the joined '1.5418 Å; 0.035288 nm'."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, u, q):
        return {
            "value": v,
            "unit": u,
            "note": None,
            "evidence_span": q,
        }

    raw = {"figure_number": 1, "page": 1, "caption": "", "xrd_metadata": {
        "radiation_wavelength": [E("1.5418", "Å", "Cu Kα (1.5418 Å)"),
                                 E("0.035288", "nm", "synchrotron 0.035288 nm")]}}  # fmt: skip
    rows = FigureConverter(raw, {}).convert()["measurement"][
        "diffrn_radiation_wavelength_value"
    ]
    got = [(r["value"], r["reported"], r["evidence"]["text"]) for r in rows]
    assert got == [
        ("1.5418", "1.5418 Å", "Cu Kα (1.5418 Å)"),
        ("0.35288", "0.035288 nm", "synchrotron 0.035288 nm"),
    ]


@pytest.mark.parametrize(
    "field, value, unit, item, expect",
    [("measurement_temperature", "below 7", "K", "diffrn_ambient_temperature_lt", 7),
     ("measurement_temperature", "< 10", "K", "diffrn_ambient_temperature_lt", 10),
     ("measurement_temperature", "≤ 4", "K", "diffrn_ambient_temperature_lt", 4),
     ("measurement_temperature", "up to 1200", "°C", "diffrn_ambient_temperature_lt", 1473.15),
     ("measurement_temperature", "above 170", "K", "diffrn_ambient_temperature_gt", 170),
     ("measurement_temperature", "down to 2", "K", "diffrn_ambient_temperature_gt", 2),
     ("measurement_pressure", "< 10⁻⁶", "Torr", "diffrn_ambient_pressure_lt", 1.33322e-7),
     ("measurement_pressure", "up to 30", "GPa", "diffrn_ambient_pressure_lt", 3e7),
     ("measurement_pressure", "at least 5", "GPa", "diffrn_ambient_pressure_gt", 5e6)],
)  # fmt: skip
def test_limits_written_to_bound_items(field, value, unit, item, expect):
    got, unassigned = _meas(field, value, unit)
    vals = [v for k, v in got if k == item]
    assert vals and vals[0] == pytest.approx(expect, rel=1e-4), (
        got,
        unassigned,
    )
    assert not [
        k
        for k, _ in got
        if k in ("diffrn_ambient_temperature", "diffrn_ambient_pressure")
    ]


@pytest.mark.parametrize(
    "field, value, unit",
    [("measurement_temperature", "300–10", "K"),  # a range: not a limit
     ("measurement_temperature", "below about", "K"),  # no number
     ("synthesis_temperature", "below 500", "°C"),  # no bound item in pdCIF
     ("measurement_temperature", "below 7", "kV")],  # unit still checked
)  # fmt: skip
def test_not_a_limit(field, value, unit):
    got, _ = _meas(field, value, unit)
    assert not [k for k, _ in got if k.endswith(("_lt", "_gt"))], got


def test_limit_at_figure_level_stops_the_paper_level_fallback():
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, u):
        return {
            "value": v,
            "unit": u,
            "note": None,
            "evidence_span": "q",
        }

    raw = {
        "figure_number": 1,
        "page": 1,
        "caption": "",
        "xrd_metadata": {"measurement_temperature": [E("below 7", "K")]},
    }
    meas = FigureConverter(
        raw, {"measurement_temperature": [E("300", "K")]}
    ).convert()["measurement"]
    assert "diffrn_ambient_temperature" not in meas
    assert meas["diffrn_ambient_temperature_lt"][0]["value"] == 7


def test_wavelength_from_kev_is_derived():
    from diffai.xrdreader.schema.to_cif import legacy_to_cif

    E = {
        "value": "17.5",
        "unit": "keV",
        "note": None,
        "evidence_span": "E = 17.5 keV",
    }
    cif = legacy_to_cif({"title": "T", "figures": [{"figure_number": 1, "page": 1,
                         "caption": "", "xrd_metadata": {"radiation_wavelength": [E]}}]})  # fmt: skip
    assert " 0.7085 " in cif and "derived from 17.5 keV" in cif
    row = [ln for ln in cif.splitlines() if "'17.5 keV'" in ln]
    assert row and row[0].rstrip().endswith("yes")


def test_cif_text_keeps_superscripts():
    from diffai.xrdreader.schema.to_cif import ascii_text

    assert ascii_text("< 10⁻⁶ Torr") == "< 10^-6^ Torr"
    assert ascii_text("cm⁻¹, Fe³⁺") == "cm^-1^, Fe^3+^"
    assert ascii_text("P6₃/m") == "P63/m"


# --- Fable round 7 (2026-11-28) ---------------------------------------------
def test_own_range_stops_the_paper_level_fallback():
    """A figure's own '25-800 °C' is not written, and the paper's '300 K' is
    not written for that figure either."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, u):
        return {
            "value": v,
            "unit": u,
            "note": None,
            "evidence_span": "q",
        }

    raw = {
        "figure_number": 1,
        "page": 1,
        "caption": "",
        "xrd_metadata": {"measurement_temperature": [E("25–800", "°C")]},
    }
    f = FigureConverter(
        raw, {"measurement_temperature": [E("300", "K")]}
    ).convert()
    assert "diffrn_ambient_temperature" not in f.get("measurement", {})
    # a value only tagged as not this work's still falls back
    raw["xrd_metadata"]["measurement_temperature"] = [
        {
            "value": "1000",
            "unit": "K",
            "note": "reference: ref. 5",
            "evidence_span": "q",
        }
    ]
    f = FigureConverter(
        raw, {"measurement_temperature": [E("300", "K")]}
    ).convert()
    assert f["measurement"]["diffrn_ambient_temperature"][0]["value"] == 300


@pytest.mark.parametrize(
    "value, unit, written",
    [("293.150", "K", 293.15), ("77.350", "K", 77.35), ("1.200", "°C", None),
     ("2.500", "K", None)],  # 2500 K is a plausible thousands reading
)  # fmt: skip
def test_thousands_point_only_when_both_readings_are_plausible(
    value, unit, written
):
    got, _ = _meas("measurement_temperature", value, unit)
    vals = [v for k, v in got if k == "diffrn_ambient_temperature"]
    assert vals == ([] if written is None else [pytest.approx(written)])


@pytest.mark.parametrize(
    "text", ["almost cubic", "cubic-like", "near-cubic", "not cubic",
             "approximately tetragonal"],
)  # fmt: skip
def test_more_qualified_crystal_systems(text):
    test_qualified_crystal_system_not_written(text)


def test_xray_density_from_theory_is_dropped():
    from diffai.xrdreader.schema.convert_legacy import doubtful_entry

    e = {
        "value": "4.1",
        "unit": "g/cm3",
        "note": "calculated: DFT (PBE) relaxed cell",
    }
    assert doubtful_entry("xray_density", e)
    e["note"] = "calculated: from the refined cell"
    assert doubtful_entry("xray_density", e) is None


@pytest.mark.parametrize(
    "note, doubtful",
    [("furnace temperature not measured independently", False),
     ("ZnO card values (not measured)", True), ("not measured", True)],
)  # fmt: skip
def test_not_measured_ends_a_phrase(note, doubtful):
    from diffai.xrdreader.schema.convert_legacy import doubtful_entry

    e = {"value": "500", "unit": "°C", "note": note}
    assert bool(doubtful_entry("synthesis_temperature", e)) is doubtful


@pytest.mark.parametrize("text", ["pseudo­hexagonal", "pseudo‐cubic"])
def test_qualifier_with_a_soft_hyphen(text):
    """PDF text often joins 'pseudo-hexagonal' with a soft hyphen (U+00AD)."""
    test_qualified_crystal_system_not_written(text)


# --- real LLM run 2026-11-28 (llm_check_round7) -----------------------------
def test_degree_sign_with_lower_case_c():
    """The PDF's '500⁰c' is restored to '500°c': the unit is accepted."""
    got, _ = _meas("synthesis_temperature", "500", "°c")
    assert ("pd_prep_temperature", 773.15) in got


@pytest.mark.parametrize(
    "note, item",
    [("below (Fig. 2 synchrotron XRD)", "diffrn_ambient_temperature_lt"),
     ("above the transition", "diffrn_ambient_temperature_gt"),
     ("XRD measurement temperature", "diffrn_ambient_temperature")],
)  # fmt: skip
def test_limit_word_in_the_note(note, item):
    """The agent wrote value '7' and put 'below' in the note: a limit."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    e = {"value": "7", "unit": "K", "note": note, "evidence_span": "q"}
    raw = {
        "figure_number": 1,
        "page": 1,
        "caption": "",
        "xrd_metadata": {"measurement_temperature": [e]},
    }
    meas = FigureConverter(raw, {}).convert()["measurement"]
    assert list(k for k in meas if k.startswith("diffrn_ambient_temp")) == [
        item
    ]


@pytest.mark.parametrize(
    "value, unit, cif",
    [("300 ± 5", "K", "300(5)"), ("571(2)", "K", "571(2)"), ("27(2)", "°C", "300(2)"),
     ("300", "K", "300")],
)  # fmt: skip
def test_temperature_keeps_its_uncertainty_in_the_cif(value, unit, cif):
    from diffai.xrdreader.schema.to_cif import legacy_to_cif

    e = {"value": value, "unit": unit, "note": None, "evidence_span": "q"}
    text = legacy_to_cif({"title": "T", "figures": [{"figure_number": 1, "page": 1,
                          "caption": "", "xrd_metadata": {"measurement_temperature": [e]}}]})  # fmt: skip
    line = next(
        ln
        for ln in text.splitlines()
        if ln.startswith("_diffrn.ambient_temperature ")
    )
    assert line.split()[1] == cif, line


def test_generic_beamline_phrase_is_not_a_name():
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v):
        return {
            "value": v,
            "unit": "",
            "note": None,
            "evidence_span": "q",
        }

    for text, written in (
        ("synchrotron beamline", False),
        ("the X-ray beamline", False),
        ("BL02B1", True),
        ("11-BM", True),
        ("HRPD", True),
    ):
        raw = {
            "figure_number": 1,
            "page": 1,
            "caption": "",
            "xrd_metadata": {"beamline": [E(text)]},
        }
        meas = FigureConverter(raw, {}).convert().get("measurement") or {}
        assert ("diffrn_source_beamline" in meas) is written, text


def test_paper_level_value_of_another_phase_is_not_inherited():
    """Fig. 1 shows ZnO: the paper-level formula Cu10Sn3 and a 'hexagonal
    (ZnO)' system for a Cu10Sn3 figure are not given to the wrong figure;
    a value tied to no phase is still inherited."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v, note=None):
        return {
            "value": v,
            "unit": "",
            "note": note,
            "evidence_span": "q",
        }

    methods = {
        "chemical_formula": [E("Cu10Sn3")],
        "crystal_structure": [E("hexagonal", "ZnO wurtzite")],
        "space_group": [E("P63/mmc")],
    }
    zno = {
        "figure_number": 1,
        "page": 1,
        "caption": "XRD of ZnO films",
        "xrd_metadata": {},
    }
    f = FigureConverter(zno, methods).convert()
    written = {k for ph in f.get("phases") or [] for k in ph}
    assert "chemical_formula_sum" not in written
    assert "space_group_crystal_system" in written  # ZnO: its own phase
    assert "space_group_name_h_m_alt" in written  # tied to no phase
    cusn = dict(zno, caption="XRD of Cu₁₀Sn₃")
    f = FigureConverter(cusn, methods).convert()
    written = {k for ph in f.get("phases") or [] for k in ph}
    assert (
        "chemical_formula_sum" in written
        and "space_group_crystal_system" not in written
    )


@pytest.mark.parametrize(
    "radiation, wavelength, written",
    [("Cu K-α radiation", "2.0785 Å", False),  # neutron λ given to the X-ray figure
     ("Cu Kα", "1.5406 Å", True), ("Cu Kα", "1.54 Å", True),
     ("Cu Kβ", "1.3922 Å", True), ("Mo Kα", "1.5406 Å", False),
     ("Cu Kα and Mo Kα", "0.7107 Å", True), ("synchrotron", "0.7749 Å", True)],
)  # fmt: skip
def test_wavelength_must_match_the_named_anode(radiation, wavelength, written):
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    raw = {
        "figure_number": 1,
        "page": 1,
        "caption": "",
        "xrd_metadata": {
            "radiation": radiation,
            "radiation_wavelength": wavelength,
        },
    }
    meas = FigureConverter(raw, {}).convert().get("measurement") or {}
    assert ("diffrn_radiation_wavelength_value" in meas) is written


# --- IUCr: one value per data block (Set categories), 2026-11-29 ----------
def _prep_doc(values, caption=""):
    from diffai.xrdreader.schema.convert_legacy import convert_document

    ents = [{"value": v, "unit": "°C", "note": n, "evidence_span": f"q{i}"}
            for i, (v, n) in enumerate(values)]  # fmt: skip
    return convert_document({"title": "T", "figures": [{
        "figure_number": 2, "page": 1, "caption": caption,
        "xrd_metadata": {"synthesis_temperature": ents}}]})  # fmt: skip


def test_steps_of_one_sample_go_to_prep_conditions():
    """Stirred 70 °C, dried 300 °C, annealed 500 °C: one sample, three
    steps -> _pd_prep.conditions, no _pd_prep.temperature (which one would
    be a guess)."""
    from diffai.xrdreader.schema.to_cif import document_to_cif

    d = _prep_doc([("70", "stirred"), ("300", "dried"), ("500", "annealed")],
                  caption="XRD patterns of the ZnO film")  # fmt: skip
    cif = document_to_cif(d)
    assert "_pd_prep.temperature" not in cif
    cond = re.search(
        r"_pd_prep\.conditions\s+(.*?)(?:\n_|\n#|\nloop_)", cif, re.S
    ).group(1)
    assert "70" in cond and "300" in cond and "500" in cond


def test_samples_named_in_the_caption_get_one_block_each():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    d = _prep_doc([("500", "annealed"), ("600", "annealed"), ("700", "annealed")],
                  caption="XRD patterns of films annealed at 500, 600 and 700 °C")  # fmt: skip
    cif = document_to_cif(d)
    temps = re.findall(r"^_pd_prep\.temperature\s+(\S+)", cif, re.M)
    assert temps == ["773.15", "873.15", "973.15"]
    assert len(re.findall(r"^data_\S+_fig2_prep\d+_15K$", cif, re.M)) == 3
    assert "_pd_prep.conditions" not in cif


def test_one_prep_temperature_and_repeats_are_written_once():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(
        _prep_doc([("500", "annealed"), ("500", "annealed 2 h")])
    )
    assert re.findall(r"^_pd_prep\.temperature\s+(\S+)", cif, re.M) == [
        "773.15"
    ]
    assert "also reported" not in cif


def test_two_sample_forms_for_one_pattern_are_logged_not_written():
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v):
        return {
            "value": v,
            "unit": "",
            "note": None,
            "evidence_span": "q",
        }

    raw = {"figure_number": 1, "page": 1, "caption": "",
           "xrd_metadata": {"sample_form": [E("powder"), E("single crystal")]}}  # fmt: skip
    out = FigureConverter(raw, {}).convert()
    assert "xrdreader_sample_form" not in out["sample"]
    reasons = [r["reason"] for r in out["unassigned"]["sample_form"]]
    assert len(reasons) == 2 and "holds one" in reasons[0]


def test_values_naming_their_phase_in_brackets_go_to_that_phase():
    """'bcc (Mo)', 'hcp (Re)' not tied to a named phase: each to its own
    phase block; 'P21/c (14)' keeps its bracket as a number, not a phase."""
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v):
        return {
            "value": v,
            "unit": "",
            "note": None,
            "evidence_span": "q",
        }

    raw = {"figure_number": 3, "page": 1, "caption": "XRD of the Mo-8Re alloy: Mo and Re peaks",
           "xrd_metadata": {"crystal_structure": [E("bcc (Mo)"), E("hcp (Re)")],
                            "space_group": [E("P21/c (14)"), E("Fm-3m (225)")]}}  # fmt: skip
    out = FigureConverter(raw, {}).convert()
    by_name = {
        p["pd_phase_name"]["value"]: p
        for p in out["phases"]
        if "pd_phase_name" in p
    }
    sys_of = {n: p["space_group_crystal_system"][0]["value"] for n, p in by_name.items()
              if "space_group_crystal_system" in p}  # fmt: skip
    assert sys_of == {"Mo": "cubic", "Re": "hexagonal"}
    assert len(out["unassigned"]["space_group"]) == 2  # no phase named


def test_pattern_block_links_specimen_and_sample():
    from diffai.xrdreader.schema.to_cif import document_to_cif

    cif = document_to_cif(_prep_doc([("500", "annealed")]))
    code = re.search(r"^_pd_diffractogram\.id\s+(\S+)", cif, re.M).group(1)
    for item, val in (("_pd_diffractogram.spec_id", code + "_spec"), ("_pd_spec.id", code + "_spec"),
                      ("_pd_spec.prep_id", code + "_prep"), ("_pd_prep.id", code + "_prep")):  # fmt: skip
        assert re.search(rf"^{re.escape(item)}\s+{val}$", cif, re.M), item


def test_lattice_abbreviation_or_unnamed_bracket_is_not_a_phase():
    from diffai.xrdreader.schema.convert_legacy import FigureConverter

    def E(v):
        return {
            "value": v,
            "unit": "",
            "note": None,
            "evidence_span": "q",
        }

    for caption, values in (("XRD of NiO films", ["cubic (FCC)", "hexagonal wurtzite"]),
                            ("XRD of the alloy", ["bcc (Mo)", "hcp (Re)"])):  # fmt: skip
        raw = {"figure_number": 1, "page": 1, "caption": caption,
               "xrd_metadata": {"crystal_structure": [E(v) for v in values]}}  # fmt: skip
        out = FigureConverter(raw, {}).convert()
        assert len(out["unassigned"]["crystal_structure"]) == 2, caption


def test_two_paper_level_instruments_get_their_own_measurement_blocks():
    """Cu10Sn3: a D8 ADVANCE and a D8 Discover, not tied to figures: one
    unlinked measurement block each, not logged; a figure's own two
    instruments are still logged."""
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.to_cif import document_to_cif

    def E(v):
        return {
            "value": v,
            "unit": "",
            "note": None,
            "evidence_span": "q " + v,
        }

    two = [E("Bruker D8 ADVANCE"), E("Bruker D8 Discover")]
    final = {"title": "Cu Sn", "methods": {"diffractometer": two},
             "figures": [{"figure_number": 1, "page": 1, "caption": "", "xrd_metadata": {}},
                         {"figure_number": 2, "page": 1, "caption": "", "xrd_metadata": {}}]}  # fmt: skip
    d = convert_document(final)
    assert [e["value"]["value"] for e in d["unlinked_measurements"]] == [
        "Bruker D8 ADVANCE", "Bruker D8 Discover"]  # fmt: skip
    assert all(
        "diffractometer" not in (f.get("unassigned") or {})
        for f in d["figures"]
    )
    cif = document_to_cif(d)
    blocks = re.findall(r"^data_(\S+_doc_D\d)$", cif, re.M)
    assert len(blocks) == 2
    assert re.search(
        r"^_diffrn_measurement\.device_make\s+'Bruker D8 Discover'", cif, re.M
    )
    assert not re.search(r"_pd_diffractogram\.diffrn_id\s+\S+_doc_D\d", cif)


def test_split_figure_keeps_phases_in_one_figure_block():
    """Samples at 500 and 600 °C in one figure with phases ZnO and ZrO2:
    the phases belong to the figure, not to each curve."""
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.to_cif import document_to_cif

    def E(v, unit="", note=None):
        return {"value": v, "unit": unit, "note": note, "evidence_span": "q"}

    final = {"title": "T", "figures": [{
        "figure_number": 3, "page": 1,
        "caption": "XRD of films calcined at 500 and 600 °C",
        "xrd_metadata": {"synthesis_temperature": [E("500", "°C"), E("600", "°C")],
                         "reported_phases": [E("ZnO"), E("ZrO2")]}}]}  # fmt: skip
    cif = document_to_cif(convert_document(final))
    blocks = re.findall(r"^data_(\S+)$", cif, re.M)
    assert blocks == ["T", "T_fig3", "T_fig3_P1", "T_fig3_P2",
                      "T_fig3_prep773_15K", "T_fig3_prep873_15K"]  # fmt: skip
    # the phases point to the figure block's measurement
    assert set(re.findall(r"^_structure\.diffrn_id\s+(\S+)", cif, re.M)) == {"T_fig3_D"}
    # each curve block has its own temperature and no phase
    curves = cif.split("data_T_fig3_prep")[1:]
    assert [re.search(r"_pd_prep\.temperature\s+(\S+)", c).group(1) for c in curves] == [
        "773.15", "873.15"]  # fmt: skip
    assert "_pd_prep.temperature" not in cif.split("data_T_fig3_P1")[0].split("data_T_fig3\n")[1]
