"""CLI flags -> environment mapping (diffai.xrdreader.app._apply_cli_flags).

These run offline: _apply_cli_flags only translates flags into os.environ; it
does not import config or make any network calls.
"""

import os

import pytest

from diffai.xrdreader.app import STEP_ENVS, _apply_cli_flags


@pytest.fixture(autouse=True)
def _restore_environ():
    """Snapshot os.environ before each test and restore it after."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


def test_full_run_turns_every_step_on():
    _apply_cli_flags(["--full-run"])
    for var in STEP_ENVS:
        assert os.environ[var] == "true"


def test_skip_screening_turns_step0_off_but_keeps_the_rest():
    _apply_cli_flags(["--full-run", "--skip-screening"])
    assert os.environ["RUN_PHASE0_FILTER"] == "false"
    assert os.environ["RUN_PHASE1"] == "true"


def test_skip_download_turns_download_off():
    _apply_cli_flags(["--full-run", "--skip-download"])
    assert os.environ["RUN_DOWNLOAD"] == "false"


def test_steps_selects_only_named_steps():
    _apply_cli_flags(["--steps", "step1"])
    assert os.environ["RUN_PHASE1"] == "true"
    assert os.environ["RUN_DOWNLOAD"] == "false"
    assert os.environ["RUN_PHASE0_FILTER"] == "false"


def test_unknown_step_errors():
    with pytest.raises(SystemExit):
        _apply_cli_flags(["--steps", "bogus"])


def test_sources_enables_only_named():
    _apply_cli_flags(["--sources", "arxiv"])
    assert os.environ["USE_ARXIV"] == "1"
    assert os.environ["USE_SPRINGER"] == "0"


def test_downloads_provider_model_map_through():
    _apply_cli_flags(
        ["-n", "3", "--provider", "claude", "--model", "some-model"]
    )
    assert os.environ["TARGET_DOWNLOADS"] == "3"
    assert os.environ["PROVIDER"] == "claude"
    assert os.environ["MODEL"] == "some-model"


def test_input_dir_implies_no_download():
    _apply_cli_flags(["-i", "some_folder"])
    assert os.environ["RUN_DOWNLOAD"] == "false"
    assert os.environ["OUTPUT_PDF_DIR"] == "some_folder"


def test_set_overrides_any_key():
    _apply_cli_flags(["--set", "PHASE1_MODEL=gpt-4o"])
    assert os.environ["PHASE1_MODEL"] == "gpt-4o"


def test_cif_turns_the_cif_write_on():
    _apply_cli_flags(["--full-run", "--cif"])
    assert os.environ["WRITE_RUN_CIF"] == "true"


def test_cif_write_is_off_by_default(monkeypatch):
    import importlib

    from diffai.xrdreader import config

    monkeypatch.delenv("WRITE_RUN_CIF", raising=False)
    assert importlib.reload(config).WRITE_RUN_CIF is False


def test_cif_flags_parse():
    args = _apply_cli_flags(["--to-xjson", "a.cif", "b.cif", "-o", "out"])
    assert args.to_xjson == ["a.cif", "b.cif"] and args.output_dir == "out"
    assert _apply_cli_flags(["--to-cif"]).to_cif == "."


def test_to_xjson_and_to_cif(tmp_path):
    """CIF -> XRDreader JSON (--to-xjson), then that JSON -> CIF (--to-cif)
    from a run-like folder: no API calls."""
    from diffai.xrdreader.app import to_cif, to_xjson

    cif = tmp_path / "x.cif"
    cif.write_text(
        "data_x\n_cell_length_a 5.1535\n_symmetry_space_group_name_H-M "
        "'C 1'\n_chemical_formula_sum 'Al2 H4 O9 Si2'\n",
        encoding="utf-8",
    )
    to_xjson([str(cif)])  # next to the CIF
    assert (tmp_path / "x.json").is_file()
    assert (tmp_path / "x__cif_import_log.json").is_file()

    results = tmp_path / "run" / "results"
    results.mkdir(parents=True)
    (tmp_path / "x.json").replace(results / "x__phase3_validated_FINAL.json")
    to_cif(str(tmp_path / "run"))
    assert (tmp_path / "run" / "cif" / "x" / "XRDreader_per_paper.cif").is_file()


def test_to_cif_takes_a_json_file_from_to_xjson(tmp_path):
    """CIF -> JSON (--to-xjson) -> CIF (--to-cif on that JSON file)."""
    from diffai.xrdreader.app import to_cif, to_xjson

    cif = tmp_path / "x.cif"
    cif.write_text(
        "data_x\n_cell_length_a 5.1535\n_symmetry_space_group_name_H-M "
        "'C 1'\n_chemical_formula_sum 'Al2 H4 O9 Si2'\n",
        encoding="utf-8",
    )
    to_xjson([str(cif)])
    to_cif(str(tmp_path / "x.json"))
    back = tmp_path / "cif" / "x" / "XRDreader_per_paper.cif"
    assert "5.1535" in back.read_text(encoding="ascii")
    to_cif(str(tmp_path / "x.json"), str(tmp_path / "out"))
    assert (tmp_path / "out" / "XRDreader_per_paper.cif").is_file()


def test_to_cif_rejects_a_file_that_is_not_json(tmp_path):
    from diffai.xrdreader.app import to_cif

    (tmp_path / "x.cif").write_text("data_x\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Not a JSON file"):
        to_cif(str(tmp_path / "x.cif"))


def test_to_xjson_checks_every_file_first(tmp_path):
    from diffai.xrdreader.app import to_xjson

    with pytest.raises(SystemExit, match="missing.cif"):
        to_xjson([str(tmp_path / "missing.cif")])
    assert not list(tmp_path.iterdir())


def test_to_cif_with_no_results_errors(tmp_path):
    from diffai.xrdreader.app import to_cif

    with pytest.raises(SystemExit, match="No final JSON"):
        to_cif(str(tmp_path))
