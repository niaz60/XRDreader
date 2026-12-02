"""CIF -> XRDreader document (the reverse of to_cif)."""

import pytest

from diffai.xrdreader.schema.convert_legacy import _kelvin, lookup_space_group
from diffai.xrdreader.schema.from_cif import (
    as_enriched,
    block_to_document,
    parse_cif,
)
from diffai.xrdreader.schema.to_cif import check_names, legacy_to_cif

COD_LIKE = """data_4109157
_publ_section_title
;
 Synthesis, Structure, and Magnetism of Np2O5
;
loop_
_publ_author_name
'Tori Z. Forbes'
'Peter C. Burns'
_journal_paper_doi               10.1021/ja069250r
_chemical_formula_sum            'Np2 O5'
_chemical_formula_weight         554.10
_symmetry_cell_setting           monoclinic
_symmetry_space_group_name_H-M   'P 1 2/c 1'
_space_group_IT_number           13
_cell_length_a                   8.1680(17)
_cell_length_b                   6.5842(14)
_cell_length_c                   9.3127(14)
_cell_angle_alpha                90.00
_cell_angle_beta                 116.089(13)
_cell_angle_gamma                90.00
_cell_volume                     449.81(16)
_cell_formula_units_Z            4
_diffrn_ambient_temperature      571(2)
_diffrn_measurement_device_type  'Bruker APEX CCD area-detector'
_diffrn_radiation_type           MoK\\a
_diffrn_radiation_wavelength     0.71073
_exptl_crystal_description       acicular
_refine_ls_R_factor_gt           0.0291
_cod_database_code               4109157
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Np1 0.5000 0.2046(5) 0.2500
"""

FINAL_KEYS = [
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
]


def doc_and_log():
    (block,) = parse_cif(COD_LIKE)
    return block_to_document(block, "COD_4109157.cif")


def test_same_format_as_a_pipeline_final_file():
    d, log = doc_and_log()
    assert list(d) == FINAL_KEYS  # same keys, same order
    assert set(log) == {"source_cif", "blocks", "evidence", "cif_unmapped"}


def test_cod_values_go_to_the_document_level_as_written():
    d, log = doc_and_log()
    m = d["methods"]
    assert d["figures"] == []  # a CIF has no published figure
    assert d["title"] == "Synthesis, Structure, and Magnetism of Np2O5"
    assert d["author"] == "Tori Z. Forbes; Peter C. Burns"

    def vals(f):  # format v2: lists of {value, unit, note, evidence_span}
        return [(e["value"], e["unit"]) for e in m[f]]

    assert vals("space_group") == [("P 1 2/c 1", "")]
    assert vals("crystal_structure") == [("monoclinic", "")]
    assert m["lattice_parameters"][0]["value"]["β"] == {
        "value": "116.089(13)",
        "unit": "°",
    }
    assert vals("measurement_temperature") == [("571(2)", "K")]
    assert vals("diffractometer") == [("Bruker APEX CCD area-detector", "")]
    assert vals("radiation") == [("MoKα", "")]
    assert vals("database_refs") == [("COD 4109157", "")]
    # evidence = the CIF item exactly as written
    assert (
        m["formula_weight"][0]["evidence_span"]
        == "COD_4109157.cif: _chemical_formula_weight 554.10"
    )


def test_nothing_is_guessed_and_nothing_is_lost():
    d, log = doc_and_log()
    # crystal habit is not sample form
    assert "sample_form" not in d["methods"]
    assert log["cif_unmapped"]["_exptl_crystal_description"] == "acicular"
    assert log["cif_unmapped"]["_refine_ls_R_factor_gt"] == "0.0291"
    # an atom site without a Wyckoff letter: label + coordinates, no letter
    assert [e["value"] for e in d["methods"]["wyckoff_positions"]] == [
        "Np1 (0.5000, 0.2046(5), 0.2500)"
    ]


def test_round_trip_back_to_cif():
    d, log = doc_and_log()
    cif = legacy_to_cif(d, as_enriched(log))
    assert check_names(cif) == []
    for text in (
        "_cell.length_a",
        "8.1680(17)",
        "_space_group.IT_number",
        "_diffrn.ambient_temperature",
        "571",
    ):
        assert text in cif


def test_values_with_standard_uncertainty_and_hexagonal_setting():
    assert _kelvin("571(2) K") == 571.0
    assert lookup_space_group("R -3 c :H")[0] == 167
    assert lookup_space_group("R -3 c :R")[0] is None  # a different setting


def test_atom_site_without_wyckoff_letter_is_written_back():
    d, log = doc_and_log()
    cif = legacy_to_cif(d, as_enriched(log))
    row = [ln for ln in cif.splitlines() if ln.strip().startswith("Np1")][0]
    assert row.split()[:6] == [
        "Np1",
        "?",
        "?",
        "0.5000",
        "0.2046(5)",
        "0.2500",
    ]


def test_every_item_of_tables_1_and_2_has_a_reader():
    """Each CIF item the export writes (field_map.json, Table 1) and each
    XRDreader item of Table 2 is read back into an XRDreader field."""
    from diffai.xrdreader.schema import load_field_map
    from diffai.xrdreader.schema.from_cif import (
        BOUND,
        CELL,
        FIGURE,
        SINGLE,
        STRUCTURE,
        _canonical,
    )

    loops = {
        "refln_index_h",
        "refln_index_k",
        "refln_index_l",
        "pd_peak_2theta_maximum",
        "pd_peak_width_2theta",
        "atom_site_label",
        "atom_site_wyckoff_symbol",
        "atom_site_site_symmetry_multiplicity",
        "atom_site_fract_x",
        "atom_site_fract_y",
        "atom_site_fract_z",
        "atom_site_type_symbol",
        "atom_site_occupancy",
        "space_group_symop_operation_xyz",
        "database_related_database_id",
        "database_related_entry_code",
        "pd_meas_2theta_range_min",
        "pd_meas_2theta_range_max",
        "xrdreader_legend_label",
        "xrdreader_legend_panel",
        "xrdreader_legend_color",
        "xrdreader_legend_linestyle",
        "xrdreader_source_evidence_data_name",
        "xrdreader_source_evidence_as_reported",
        "xrdreader_source_evidence_quote",
        "xrdreader_record_source_file",
    }
    read = (
        set(SINGLE) | set(BOUND) | set(CELL) | set(FIGURE) | STRUCTURE | loops
    )
    canon = _canonical()
    for e in load_field_map()["fields"]:
        assert canon[e["cif"].lower()] in read, e["cif"]
    for e in load_field_map()["xrdreader_extensions"]:
        if e.get("cif"):
            assert canon[e["cif"].lower()] in read, e["cif"]


# ---------------------------------------------------------------- review fixes (group 1)
@pytest.mark.parametrize(
    "line, values",
    [("'the film's RHEED' x", ["the film's RHEED", "x"]),
     ("'O'Brien' 'a' b", ["O'Brien", "a", "b"]),
     ('"a"b" 1', ['a"b', "1"]),  # '"' before white space ends it
     ("'a' 'b'", ["a", "b"])],
)  # fmt: skip
def test_quote_ends_only_before_white_space(line, values):
    from diffai.xrdreader.schema.from_cif import _tokens

    assert [v for kind, v in _tokens(line) if kind == "value"] == values


def test_other_measurements_with_apostrophe_round_trip(tmp_path):
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.from_cif import cif_to_documents
    from diffai.xrdreader.schema.to_cif import document_to_cif

    rows = [
        {"quantity": "lattice parameter a", "value": "3.16", "unit": "Å",
         "method": "RHEED", "note": "",
         "evidence_span": "the film's RHEED gives a = 3.16 Å"},
        {"quantity": "d-spacing (002)", "value": "0.62", "unit": "nm",
         "method": "HRTEM", "note": "", "evidence_span": "HRTEM: 0.62 nm"},
    ]  # fmt: skip
    final = {"pdf": "x.pdf", "title": "t",
             "methods": {"other_measurements": rows}, "figures": []}  # fmt: skip
    f = tmp_path / "x.cif"
    f.write_text(document_to_cif(convert_document(final)), encoding="utf-8")
    ((doc, _),) = cif_to_documents(f)
    got = [(e["quantity"], e["value"], e["unit"], e["method"])
           for e in doc["methods"]["other_measurements"]]  # fmt: skip
    assert got == [("lattice parameter a", "3.16", "Å", "RHEED"),
                   ("d-spacing (002)", "0.62", "nm", "HRTEM")]  # fmt: skip


def _round_trip(final, tmp_path):
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.from_cif import cif_to_documents
    from diffai.xrdreader.schema.to_cif import document_to_cif

    f = tmp_path / "x.cif"
    f.write_text(document_to_cif(convert_document(final)), encoding="utf-8")
    ((doc, log),) = cif_to_documents(f)
    return doc, log


def _v(v, q, u="", **k):
    return {"value": v, "unit": u, "note": "", "evidence_span": q, **k}


TWO_FIGS = {
    "pdf": "x.pdf", "title": "t",
    "methods": {
        "radiation_wavelength": [_v("1.5406", "λ1 = 1.5406 Å", "Å"),
                                 _v("1.5444", "λ2 = 1.5444 Å", "Å")]},
    "figures": [
        {"figure_number": 1, "page": 2, "caption": "XRD of A",
         "xrd_metadata": {
             "space_group": [_v("P-62m", "space group P-62m")],
             "space_group_number": [_v(
                 "189", "space group P-62m", derived=True,
                 note="derived from space group P-62m")],
             "measurement_temperature": [_v("300", "Fig. 1 at 300 K", "K")]}},
        {"figure_number": 2, "page": 3, "caption": "XRD of B",
         "xrd_metadata": {
             "measurement_temperature": [_v("100", "Fig. 2 at 100 K", "K")]}},
    ],
}  # fmt: skip


def test_two_wavelengths_read_back_as_two_values(tmp_path):
    doc, _ = _round_trip(TWO_FIGS, tmp_path)
    wl = doc["figures"][0]["xrd_metadata"]["radiation_wavelength"]
    assert [(e["value"], e["unit"]) for e in wl] == [
        ("1.5406", "Å"), ("1.5444", "Å")]  # fmt: skip


def test_each_figure_keeps_its_own_paper_quote(tmp_path):
    doc, _ = _round_trip(TWO_FIGS, tmp_path)
    quotes = [
        fig["xrd_metadata"]["measurement_temperature"][0]["evidence_span"]
        for fig in doc["figures"]
    ]
    assert quotes == ["Fig. 1 at 300 K", "Fig. 2 at 100 K"]


def test_derived_number_reads_back_as_derived(tmp_path):
    doc, _ = _round_trip(TWO_FIGS, tmp_path)
    (e,) = doc["figures"][0]["xrd_metadata"]["space_group_number"]
    assert e["value"] == "189" and e["derived"]


def test_preparation_steps_read_back_one_per_step(tmp_path):
    steps = {"pdf": "x.pdf", "title": "t", "figures": [
        {"figure_number": 1, "page": 1, "caption": "XRD of the film",
         "xrd_metadata": {"synthesis_temperature": [
             _v("300", "dried at 300 °C", "°C", note="drying"),
             _v("500", "annealed at 500 °C", "°C", note="annealing")]}}]}  # fmt: skip
    doc, log = _round_trip(steps, tmp_path)
    got = doc["figures"][0]["xrd_metadata"]["synthesis_temperature"]
    assert [(e["value"], e["unit"], e["note"]) for e in got] == [
        ("300", "°C", "drying"), ("500", "°C", "annealing")]  # fmt: skip
    # the specimen / sample IDs are links, not values
    assert not log["cif_unmapped"]


def test_same_figure_number_twice_stays_two_figures(tmp_path):
    twice = {"pdf": "x.pdf", "title": "t", "figures": [
        {"figure_number": 2, "page": 4, "material": "ZnO", "xrd_metadata": {}},
        {"figure_number": 2, "page": 4, "material": "NiO", "xrd_metadata": {}}]}  # fmt: skip
    doc, _ = _round_trip(twice, tmp_path)
    assert [f["material"] for f in doc["figures"]] == ["ZnO", "NiO"]


def test_curve_blocks_join_their_figure(tmp_path):
    curves = {"pdf": "x.pdf", "title": "t", "figures": [
        {"figure_number": 3, "page": 1,
         "caption": "XRD of films calcined at 500 and 600 °C",
         "xrd_metadata": {"synthesis_temperature": [
             _v("500", "q", "°C"), _v("600", "q", "°C")]}}]}  # fmt: skip
    doc, _ = _round_trip(curves, tmp_path)
    (fig,) = doc["figures"]
    got = fig["xrd_metadata"]["synthesis_temperature"]
    # the paper's own form comes back, not the CIF's kelvin
    assert sorted((e["value"], e["unit"]) for e in got) == [
        ("500", "°C"), ("600", "°C")]  # fmt: skip


def test_paper_wording_and_greek_letters_come_back(tmp_path):
    final = {"pdf": r"C:\some\folder\x.pdf", "title": "Stabilizing the ζ–Cu10Sn3 phase",
             "figures": [{"figure_number": 1, "page": 1, "xrd_metadata": {
                 "chemical_formula": [_v("Np2O5", "Np2O5 crystallizes")],
                 "space_group": [_v("P2/c", "space group P2/c")],
                 "measurement_temperature": [_v("30", "at 30 °C", "°C")]}}]}  # fmt: skip
    doc, _ = _round_trip(final, tmp_path)
    m = doc["figures"][0]["xrd_metadata"]
    assert m["chemical_formula"][0]["value"] == "Np2O5"
    assert m["space_group"][0]["value"] == "P2/c"
    t = m["measurement_temperature"][0]
    assert (t["value"], t["unit"], t["evidence_span"]) == (
        "30",
        "°C",
        "at 30 °C",
    )
    assert "ζ" in doc["title"]


def test_second_round_trip_gives_the_same_cif(tmp_path):
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.from_cif import cif_to_documents
    from diffai.xrdreader.schema.to_cif import document_to_cif

    def again(path):
        ((doc, _),) = cif_to_documents(path)
        text = document_to_cif(convert_document(doc))
        path.write_text(text, encoding="utf-8")
        return [x for x in text.splitlines() if "creation_date" not in x]

    f = tmp_path / "x.cif"
    f.write_text(document_to_cif(convert_document(TWO_FIGS)), encoding="utf-8")
    assert again(f) == again(f)


# --- CIF -> JSON -> CIF keeps what links a value to its phase / source ---


def _rt(final, tmp_path):
    from diffai.xrdreader.schema.from_cif import cif_to_documents

    first = legacy_to_cif(final)
    path = tmp_path / "paper.cif"
    path.write_text(first, encoding="ascii")
    doc, _log = cif_to_documents(path)[0]
    return first, doc, legacy_to_cif(doc)


def _rt_paper(**fig):
    base = {"figure_number": 1, "page": 1, "caption": "XRD patterns"}
    return {
        "pdf": "p.pdf",
        "title": "T",
        "doi": "10.1/x",
        "methods": {},
        "figures": [{**base, **fig}],
    }


def _rt_items(text, tag):
    import gemmi

    out = []
    for b in gemmi.cif.read_string(text):
        out += [gemmi.cif.as_string(v) for v in b.find_values(tag)]
    return sorted(out)


def test_space_group_bar_is_part_of_the_symbol():
    from diffai.xrdreader.schema.from_cif import _same_value

    # the PDF text lost the overbar: 'R 3c' is not the CIF's R -3 c
    assert not _same_value({"value": "R -3 c"}, "space_group", "R 3c")
    assert _same_value({"value": "P 2/c"}, "space_group", "P2/c")
    assert _same_value({"value": "P 63/m m c"}, "space_group", "P6_3/mmc")


def test_phase_values_go_back_to_their_phase(tmp_path):
    final = _rt_paper(
        xrd_metadata={
            "reported_phases": ["ZnO", "ZrO2"],
            "crystal_structure": ["ZnO hexagonal", "ZrO2 tetragonal"],
        }
    )
    first, doc, second = _rt(final, tmp_path)
    systems = doc["figures"][0]["xrd_metadata"]["crystal_structure"]
    assert {(e["value"], e["note"]) for e in systems} == {
        ("hexagonal", "ZnO"),
        ("tetragonal", "ZrO2"),
    }
    tag = "_space_group.crystal_system"
    assert (
        _rt_items(first, tag)
        == _rt_items(second, tag)
        == [
            "hexagonal",
            "tetragonal",
        ]
    )


def test_several_cell_volumes_one_per_phase(tmp_path):
    doc = _rt_paper(
        xrd_metadata={
            "reported_phases": [
                {"value": p, "unit": "", "note": "", "evidence_span": ""}
                for p in ("anatase", "rutile")
            ],
            "cell_volume": [
                {"value": v, "unit": "Å³", "note": p, "evidence_span": ""}
                for v, p in (("136.3", "anatase"), ("62.4", "rutile"))
            ],
        }
    )
    assert _rt_items(legacy_to_cif(doc), "_cell.volume") == ["136.3", "62.4"]


def test_wavelength_keeps_its_source_and_legend_its_panel(tmp_path):
    final = _rt_paper(
        xrd_metadata={
            "radiation": "Co Kα and Cu Kα",
            "radiation_wavelength": "Co Kα: 1.7903 Å; Cu Kα: 1.5418 Å",
        },
        plot_info={"legend_entries": [{"label": "1 h", "panel": "(e)"}]},
    )
    first, _doc, second = _rt(final, tmp_path)
    tag = "_diffrn_radiation_wavelength.type"
    assert (
        _rt_items(first, tag)
        == _rt_items(second, tag)
        == [r"Co K\a", r"Cu K\a"]
    )
    for text in (first, second):
        assert _rt_items(text, "_xrdreader_legend.panel") == ["(e)"]


# --- a structure read from a CIF keeps its setting, elements, occupancies ---

ANATASE = """data_anatase
_cell_length_a 3.771
_cell_length_b 3.771
_cell_length_c 9.43
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_symmetry_space_group_name_H-M 'I 41/a m d :2'
_space_group_IT_number 141
loop_
_symmetry_equiv_pos_as_xyz
{ops}
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_occupancy
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Ti1 Ti 1.0 0 0.25 0.375
O1 O 1.0 0 0.25 0.1656
"""


def _anatase(tmp_path):
    import gemmi

    ops = gemmi.find_spacegroup_by_name("I 41/a m d :2").operations()
    path = tmp_path / "anatase.cif"
    path.write_text(
        ANATASE.format(ops="\n".join(f"'{o.triplet()}'" for o in ops)),
        encoding="ascii",
    )
    return path


def _phase_cif(path, ddl1=True):
    from diffai.xrdreader.schema.from_cif import cif_to_documents
    from diffai.xrdreader.schema.to_cif import (
        convert_document,
        document_to_split_cifs,
    )

    doc, _log = cif_to_documents(path)[0]
    return [
        t
        for _code, t in document_to_split_cifs(convert_document(doc), ddl1)
        if "atom_site" in t
    ][0]


def test_setting_symmetry_operations_and_sites_are_written(tmp_path):
    text = _phase_cif(_anatase(tmp_path), ddl1=False)
    assert "'I 41/a m d :2'" in text  # the setting is kept, not dropped
    assert text.count("_space_group_symop.operation_xyz") == 1
    assert len(_rt_items(text, "_space_group_symop.operation_xyz")) == 32
    assert _rt_items(text, "_atom_site.type_symbol") == ["O", "Ti"]
    assert _rt_items(text, "_atom_site.occupancy") == ["1.0", "1.0"]


def test_ase_and_pymatgen_build_the_same_structure(tmp_path):
    ase_io = pytest.importorskip("ase.io")
    cif = pytest.importorskip("pymatgen.io.cif")
    src = _anatase(tmp_path)
    ours = tmp_path / "ours.cif"
    ours.write_text(_phase_cif(src), encoding="ascii")
    for path in (src, ours):
        atoms = ase_io.read(str(path))
        assert len(atoms) == 12 and atoms.get_chemical_formula() == "O8Ti4"
        s = cif.CifParser(str(path)).parse_structures(primitive=False)[0]
        assert len(s) == 12 and s.composition.reduced_formula == "TiO2"
