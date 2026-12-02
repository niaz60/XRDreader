"""Tests for the CIF writer (XRDreader output -> .cif)."""

import re

import pytest

from diffai.xrdreader.schema.to_cif import (
    Block,
    ascii_text,
    check_names,
    document_to_split_cifs,
    fmt,
    legacy_to_cif,
    validate,
)

FINAL = {
    "title": "Test paper: ZnO films",
    "published_doi": "10.1000/test.1",
    "methods": {"radiation": "Cu Kα1", "software": ["TOPAS 6"]},
    "figures": [
        {
            "figure_number": 2,
            "page": 4,
            "caption": "XRD of ZnO at 298 K",
            "xrd_metadata": {
                "chemical_formula": "ZnO",
                "space_group": "P6_3mc",
                "lattice_parameters": {"a": "3.2498(2) Å", "c": "0.52066 nm"},
                "radiation_wavelength": "1.5406 Å",
                "measurement_temperature": ["298 K"],
                # never written: the catch-all list has no stated role
                "context_temperature": ["298 K", "annealed at 500 °C"],
                "database_refs": ["JCPDS 36-1451"],
                "miller_indices": ["(100)", "(002)"],
                "peak_positions_2theta": ["31.77°", "34.42°"],
            },
        },
        {"figure_number": 2, "xrd_metadata": {"chemical_formula": "TiO2"}},
    ],
}


@pytest.fixture(scope="module")
def cif():
    return legacy_to_cif(FINAL)


def item(cif, tag):
    m = re.search(rf"^{re.escape(tag)}\s+(.+?)(?:\s+#.*)?$", cif, re.M)
    return m.group(1).strip() if m else None


def test_only_dictionary_names_are_written(cif):
    assert check_names(cif) == []
    assert check_names(legacy_to_cif(FINAL, ddl1=True)) == []


def test_file_is_ascii_cif_1_1(cif):
    assert cif.startswith("#\\#CIF_1.1")
    cif.encode("ascii")


def test_values_are_written_in_dictionary_units(cif):
    assert item(cif, "_chemical_formula.sum") == "'O Zn'"
    assert item(cif, "_cell.length_a") == "3.2498(2)"
    assert item(cif, "_cell.length_c") == "5.2066"  # nm -> Å
    assert item(cif, "_space_group.name_H-M_alt") == "'P 63 m c'"
    assert item(cif, "_diffrn.ambient_temperature") == "298"
    assert item(cif, "_journal.paper_DOI") == "10.1000/test.1"


def test_blocks_are_linked_by_ids(cif):
    codes = re.findall(r"^data_(\S+)", cif, re.M)
    assert len(codes) == len(set(codes))  # unique, also for repeated fig 2
    diffrn = item(cif, "_diffrn.id")
    assert item(cif, "_structure.diffrn_id") == diffrn
    assert item(cif, "_pd_diffractogram.diffrn_id") == diffrn


def test_loops_written(cif):
    # a row's comment, if any, is on its own line above the row
    assert re.search(
        r"_database_related.entry_code\n(?: #.*\n)? 1  PDF  36-1451", cif
    )
    assert re.search(r"_pd_refln.phase_id\n 1  0  0  ", cif)
    assert "_pd_peak.2theta_maximum" in cif


def test_preparation_temperature_not_written(cif):
    # not the measurement temperature, and not written anywhere in the CIF
    # (values not written go to a log file next to it, not into the CIF)
    assert not re.search(r"_diffrn.ambient_temperature\s+77", cif)
    assert "_xrdreader_not_written" not in cif
    data = re.sub(r"^#.*$", "", cif, flags=re.M)
    assert "500" not in data


def test_one_pattern_block_per_measurement_temperature():
    # NbSe2-like figure: patterns at 320 K and 100 K -> two _diffrn sets
    final = {
        "title": "T test",
        "figures": [
            {
                "figure_number": 2,
                "caption": "Reciprocal-space maps",
                "plot_info": {
                    "legend_entries": [
                        {"label": "T = 320 K (red)"},
                        {"label": "T = 100 K (blue)"},
                    ]
                },
                "xrd_metadata": {
                    "measurement_temperature": ["100 K", "320 K"],
                    "chemical_formula": "NbSe2",
                },
            }
        ],
    }
    cif = legacy_to_cif(final)
    codes = re.findall(r"^data_(\S+)", cif, re.M)
    assert [c for c in codes if c.endswith(("_100K", "_320K"))] == [
        "T_test_fig2_100K",
        "T_test_fig2_320K",
    ]
    temps = re.findall(r"^_diffrn.ambient_temperature\s+(\S+)", cif, re.M)
    assert temps == ["100", "320"]
    # the figure as a whole (its phases, legend) + one block per curve
    ids = re.findall(r"^_diffrn.id\s+(\S+)", cif, re.M)
    assert ids == ["T_test_fig2_D", "T_test_fig2_100K_D", "T_test_fig2_320K_D"]
    assert check_names(cif) == []


def test_xrdreader_items_and_audit_conform(cif):
    assert re.search(
        r"_audit_conform.dict_version\n(?:.*\n)*" r" cif_xrdreader.dic  0.3.0",
        cif,
    )
    assert "_xrdreader_figure.number" in cif
    assert "_xrdreader_source_evidence.quote" in cif
    assert not check_names(cif)


def test_per_phase_files_are_single_block():
    from diffai.xrdreader.schema.convert_legacy import convert_document

    files = document_to_split_cifs(convert_document(FINAL))
    assert files
    for code, text in files:
        assert len(re.findall(r"^data_", text, re.M)) == 1
        assert (
            f"_pd_phase.id                              {code}" in text
            or "_pd_phase.id" in text
        )
        assert not check_names(text)


def test_ddl1_names():
    cif = legacy_to_cif(FINAL, ddl1=True)
    assert item(cif, "_cell_length_a") == "3.2498(2)"
    assert item(cif, "_space_group_name_H-M_alt") == "'P 63 m c'"


@pytest.mark.parametrize(
    "value, expected",
    [("ZnO", "ZnO"), ("Cu K\\a", "'Cu K\\a'"), (None, "?"), ("", "?"),
     (2, "2"), (293.0, "293"), ("_x", "'_x'"), ("data_x", "'data_x'"),
     # 'it's here' is legal in CIF 1.1, but the delimiter the value does not
     # contain is safer for simple readers
     ("it's here", '"it\'s here"'),
     ("a' b", '"a\' b"'),
     ('say "hi"', "'say \"hi\"'"),
     ("it's \"x\"", "'it's \"x\"'")],
)  # fmt: skip
def test_value_quoting(value, expected):
    assert fmt(value) == expected


def test_greek_and_units_use_cif_markup():
    assert ascii_text("α-Fe, 1.54 Å, 25 °C") == r"\a-Fe, 1.54 \%A, 25 \%C"


def test_validate_catches_bad_values():
    b = Block("t", False)
    b.written = [("cell_length_a", "1.5406 nm"),
                 ("space_group_crystal_system", "hex"),
                 ("space_group_it_number", "12.5"),
                 ("cell_formula_units_z", "0.5"),  # Real in CifCore 3
                 ("cell_angle_beta", "190")]  # fmt: skip
    problems = validate([b])
    assert len(problems) == 4


def test_write_both_writes_ddlm_and_ddl1_versions_and_readme(tmp_path):
    import json as _json

    from diffai.xrdreader.schema.to_cif import (
        CIF1_DIR,
        NOT_WRITTEN_NAME,
        OUT_NAME,
        README_NAME,
        write_both,
    )

    src = tmp_path / "in" / "04_phase3_validated_FINAL.json"
    src.parent.mkdir()
    src.write_text(_json.dumps(FINAL), encoding="utf-8")
    out = tmp_path / "out"
    write_both(src, out)
    main = (out / OUT_NAME).read_text(encoding="ascii")
    old = (out / CIF1_DIR / OUT_NAME).read_text(encoding="ascii")
    assert "_cell.length_a" in main and "_cell_length_a" not in main
    assert "_cell_length_a" in old and "_cell.length_a" not in old
    readme = (out / README_NAME).read_text(encoding="utf-8")
    assert "DDLm" in readme and "DDL1" in readme and "checkCIF" in readme
    assert (out / NOT_WRITTEN_NAME).exists()


def test_ddl1_radiation_type_is_single_not_looped():
    import re as _re

    from diffai.xrdreader.schema.to_cif import Block, _pattern_items

    def cif_for(waves, ddl1):
        fig = {"measurement": {"diffrn_radiation_wavelength_value": waves}}
        b = Block("t", ddl1)
        _pattern_items(b, fig)
        return "\n".join(b.lines)

    one = [
        {"value": 1.5406, "reported": "1.5406 A", "wavelength_type": "Cu K\a"}
    ]
    two = one + [
        {
            "value": 0.4959,
            "reported": "0.4959 A",
            "wavelength_type": "synchrotron",
        }
    ]
    # DDLm: the type is one column of the wavelength loop
    assert "_diffrn_radiation_wavelength.type" in cif_for(one, False)
    # DDL1: one radiation type, written once outside the loop
    old = cif_for(one, True)
    assert _re.search(r"^_diffrn_radiation_type\s+'Cu K\a'", old, _re.M)
    loop = old[old.index("loop_") :]
    assert "_diffrn_radiation_type" not in loop
    # several types: the first is written, the others are kept in a comment
    old2 = cif_for(two, True)
    assert old2.count("_diffrn_radiation_type") == 1
    assert "also reported" in old2 and "synchrotron" in old2


# ---------------------------------------------------------------- review fixes (rest)
def test_exporter_reads_the_pipelines_file_name(tmp_path):
    import json

    from diffai.xrdreader.schema.to_cif import convert_tree

    final = {"pdf": "a.pdf", "title": "A", "methods": {}, "figures": [
        {"figure_number": 1, "page": 1, "caption": "XRD",
         "xrd_metadata": {"space_group": [{"value": "Fm-3m", "unit": "",
                                           "note": "", "evidence_span": "x"}]}}]}  # fmt: skip
    res = tmp_path / "in" / "results"
    res.mkdir(parents=True)
    for paper in ("paperA", "paperB"):
        (res / f"{paper}__phase3_validated_FINAL.json").write_text(
            json.dumps(final), encoding="utf-8"
        )
    assert convert_tree(tmp_path / "in", tmp_path / "out") == 2
    for paper in ("paperA", "paperB"):
        assert (
            tmp_path / "out" / "results" / paper / "XRDreader_per_paper.cif"
        ).exists()


def test_per_phase_file_has_only_its_figures_other_measurements():
    from diffai.xrdreader.schema.convert_legacy import convert_document
    from diffai.xrdreader.schema.to_cif import document_to_split_cifs

    def om(q, v, n=""):
        return {"quantity": q, "value": v, "unit": "nm", "method": "HRTEM",
                "note": n, "evidence_span": q}  # fmt: skip

    final = {"pdf": "x", "title": "t",
             "methods": {"other_measurements": [om("paper d", "0.30")]},
             "figures": [
                 {"figure_number": 1, "page": 1, "caption": "XRD",
                  "xrd_metadata": {"other_measurements": [om("fig1 d", "0.25")]}},
                 {"figure_number": 12, "page": 2, "caption": "XRD",
                  "xrd_metadata": {"other_measurements": [om("fig12 d", "0.62")]}}]}  # fmt: skip
    files = dict(document_to_split_cifs(convert_document(final)))
    assert "fig1 d" in files["fig1"] and "fig12 d" not in files["fig1"]
    assert "paper d" not in files["fig1"]
    assert "fig12 d" in files["fig12"] and "fig1 d'" not in files["fig12"]


def test_pipeline_run_uses_its_step2_file_for_evidence(tmp_path):
    """A run folder of the published version: the quotes are in
    <paper>__phase2_enriched.json, next to the FINAL file."""
    import json

    from diffai.xrdreader.schema.to_cif import convert_tree

    final = {"pdf": "a.pdf", "title": "A", "methods": {"software": ["GSAS-II"]},
             "figures": []}  # fmt: skip
    enriched = {"global_xrd_text": {"verified": {
        "software": {"value": ["GSAS-II"],
                     "evidence_span": "refined with GSAS-II"}}}}  # fmt: skip
    res = tmp_path / "in" / "results"
    res.mkdir(parents=True)
    (res / "p__phase3_validated_FINAL.json").write_text(
        json.dumps(final), encoding="utf-8"
    )
    (res / "p__phase2_enriched.json").write_text(
        json.dumps(enriched), encoding="utf-8"
    )
    convert_tree(tmp_path / "in", tmp_path / "out")
    cif = (
        tmp_path / "out" / "results" / "p" / "XRDreader_per_paper.cif"
    ).read_text(encoding="utf-8")
    assert "refined with GSAS-II" in cif


def test_paper_code_is_short_and_unique():
    from diffai.xrdreader.schema.to_cif import _paper_code

    long = {
        "xrdreader": {
            "title": "International Journal of Modelling & Applied Science",
            "doi": "10.1/x",
        }
    }
    other = {
        "xrdreader": {
            "title": "International Journal of Modelling & Applied Science",
            "doi": "10.1/y",
        }
    }
    code = _paper_code(long)
    assert re.fullmatch(r"International_[0-9a-f]{6}", code), code
    assert code != _paper_code(other)  # same title, other paper
    assert (
        _paper_code({"xrdreader": {"title": "T test"}}) == "T_test"
    )  # short: unchanged


def test_a_pointer_to_a_cif_line_is_not_written_as_a_paper_quote():
    from diffai.xrdreader.schema.to_cif import _paper_quote

    # evidence from_cif gives a value read from a CIF: not a paper quote, so
    # converting the CIF again does not add to it
    assert _paper_quote("paper.cif: _pd_phase.name Cu ... a.cif: _x 1") == ""
    assert (
        _paper_quote("ZnO is hexagonal ... paper.cif: _pd_phase.name ZnO")
        == "ZnO is hexagonal"
    )
    assert _paper_quote("lattice a = 3.25 Å") == "lattice a = 3.25 Å"
