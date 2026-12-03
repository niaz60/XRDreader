"""Offline tests for the record query tool (both record layouts)."""

import json

from diffai.xrdreader import query_xrdreader as query


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _v1_deposit(root):
    """A v1.0.0 deposit record: plain values, crops in xrd_figures/."""
    pub = root / "XRDreader_outputs" / "01_Oxides" / "ZnO paper_0123456789"
    _write(pub / "04_phase3_validated_FINAL.json", {
        "pdf": "ZnO paper.pdf", "doi": "10.1/zno",
        "methods": {"radiation": "Cu Kα"},
        "figures": [{
            "figure_number": 3, "page": 6, "caption": "XRD of ZnO",
            "material": "ZnO", "plot_info": {"legend_entries": ["800 °C"]},
            "xrd_metadata": {"space_group": ["P63mc"],
                             "lattice_parameters": {"a": "3.25 Å", "c": "5.21 Å"}},
        }],
    })  # fmt: skip
    crop = pub / "xrd_figures" / "page_006_fig_003_cand_01.png"
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"png")


def _current_run(root):
    """A record of this version: {value, unit, note, evidence_span} entries."""
    res = root / "2026-12-01_120000" / "results"
    _write(res / "AlInN paper__phase3_validated_FINAL.json", {
        "pdf": "AlInN paper.pdf", "doi": "10.2/alinn",
        "methods": {"diffractometer": [{
            "value": "PANalytical X'Pert Pro MRD", "unit": "", "note": "",
            "evidence_span": "using a PANalytical X'Pert Pro MRD system"}]},
        "figures": [{
            "figure_number": 1, "page": 5, "caption": "AlInN on Si",
            "material": "AlxIn1-xN", "plot_info": {},
            "xrd_metadata": {
                "synthesis_temperature": [{"value": "550", "unit": "°C", "note": "deposition",
                                           "evidence_span": "substrate temperature of 550 ºC"}],
                "sample_form": [{"value": "thin film", "unit": "", "note": "",
                                 "evidence_span": "260 nm layer"}],
                "space_group": [{"value": "Fm-3m", "unit": "", "note": "",
                                 "evidence_span": "Fm-3m"}],
                "lattice_parameters": [{"value": {"c": {"value": "5.290", "unit": "Å"}},
                                        "unit": "", "note": "", "phase": "AlInN",
                                        "evidence_span": "namely 5.290 Å"}],
            },
        }],
    })  # fmt: skip
    crop = res / "AlInN paper_xrd" / "page_005_fig_001_cand_01.png"
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"png")


def test_reads_both_layouts(tmp_path):
    _v1_deposit(tmp_path)
    _current_run(tmp_path)
    db = query.load_database(tmp_path)
    assert sorted(db["format"]) == ["current", "v1.0.0"]
    v1 = db[db["format"] == "v1.0.0"].iloc[0]
    assert v1["publication"] == "ZnO paper"
    assert v1["radiation"] == "Cu Kα"  # from methods
    assert v1["lattice_parameters"] == "a: 3.25 Å; c: 5.21 Å"
    assert v1["image"].endswith("page_006_fig_003_cand_01.png")
    cur = db[db["format"] == "current"].iloc[0]
    assert cur["dataset"] == "2026-12-01_120000"
    assert cur["synthesis_temperature"] == "550 °C"  # value + unit
    assert cur["lattice_parameters"] == "AlInN: c = 5.290 Å"
    assert cur["diffractometer"] == "PANalytical X'Pert Pro MRD"
    assert (
        cur["diffractometer_evidence"]
        == "using a PANalytical X'Pert Pro MRD system"
    )
    assert cur["image"].endswith("page_005_fig_001_cand_01.png")


def test_filters(tmp_path):
    _v1_deposit(tmp_path)
    _current_run(tmp_path)
    db = query.load_database(tmp_path)
    p = query.build_parser()
    assert (
        len(query.filter_records(db, p.parse_args(["--material", "zno"]))) == 1
    )
    assert (
        len(
            query.filter_records(
                db, p.parse_args(["--space-group", "F m -3 m"])
            )
        )
        == 1
    )
    assert (
        len(query.filter_records(db, p.parse_args(["--radiation", "Cu"]))) == 1
    )
    assert (
        len(
            query.filter_records(
                db, p.parse_args(["--sample-form", "thin film"])
            )
        )
        == 1
    )
    assert (
        len(
            query.filter_records(
                db, p.parse_args(["--has", "synthesis_temperature"])
            )
        )
        == 1
    )
    # a filter that leaves nothing, followed by another one
    empty = query.filter_records(
        db, p.parse_args(["--material", "nothing", "--space-group", "P1"])
    )
    assert len(empty) == 0 and "publication" in empty.columns


def test_main_outputs(tmp_path, capsys):
    _v1_deposit(tmp_path)
    _current_run(tmp_path)
    out = tmp_path / "hits.csv"
    assert query.main(["--data", str(tmp_path), "--has", "lattice_parameters",
                       "--evidence", "--save-csv", str(out)]) == 0  # fmt: skip
    text = capsys.readouterr().out
    assert "Matches: 2 records" in text and "Database" not in text
    assert out.exists()
    assert query.main(["--data", str(tmp_path), "--show", "nope"]) == 2
    assert query.main(["--data", str(tmp_path / "empty")]) == 1


def test_element_symbol_match():
    import pandas as pd

    s = pd.Series(["Mo target", "MoKα", "MoO2", "Mo50W50", "monochromatic Cu Kα",
                   "Monoclinic", "Cubic", "CuO", "Co-Kα1"])  # fmt: skip
    mo = ["Mo target", "MoKα", "MoO2", "Mo50W50"]
    assert list(s[query.contains(s, "Mo")]) == mo
    assert list(s[query.contains(s, "Cu")]) == ["monochromatic Cu Kα", "CuO"]
    assert list(s[query.contains(s, "mono")]) == [
        "monochromatic Cu Kα",
        "Monoclinic",
    ]


def test_save_xlsx_and_one_line_cells(tmp_path):
    import openpyxl

    _v1_deposit(tmp_path)
    _current_run(tmp_path)
    db = query.load_database(tmp_path)
    has_break = db.astype(str).apply(lambda c: c.str.contains("\n"))
    assert not has_break.any().any()
    out = tmp_path / "hits.xlsx"
    assert query.main(["--data", str(tmp_path), "--show", "publication",
                       "radiation", "--save-xlsx", str(out)]) == 0  # fmt: skip
    ws = openpyxl.load_workbook(out)["records"]
    header = [c.value for c in ws[1]]
    assert header[:2] == ["publication", "radiation"]  # shown first
    assert "pressure" not in " ".join(header)  # empty columns dropped
    assert ws.freeze_panes == "A2" and ws.max_row == 3


def test_format_table_fixed_width():
    import pandas as pd

    t = pd.DataFrame({"a": ["short", "x" * 50], "b": ["1", None]})
    lines = query.format_table(t, width=10).splitlines()
    assert lines[0] == "| a          | b |"
    assert set(lines[1]) == {"|", "-"}
    assert lines[3] == "| xxxxxxxxx… |   |"
    assert len({len(line) for line in lines}) == 1


def test_format_records_one_block_per_record():
    import pandas as pd

    t = pd.DataFrame({"material": ["ZnO", "CuO"], "radiation": ["Cu Kα", ""]})
    text = query.format_records(t, line_width=60)
    blocks = text.split("\n\n")
    assert blocks[0].splitlines() == [
        "Record 1 of 2",
        "  material   ZnO",
        "  radiation  Cu Kα",
    ]
    assert "radiation" not in blocks[1]  # empty fields are left out
