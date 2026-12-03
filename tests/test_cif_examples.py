"""The CIF examples in examples/cif/: each round trip loses nothing, and every
committed file is what the current code writes (rebuild them with
``python examples/cif/make_examples.py`` after a change)."""

import importlib.util
import json
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "cif"
if not (EXAMPLES / "make_examples.py").exists():
    # e.g. an sdist, which ships tests/ but not examples/
    pytest.skip("examples/cif is not here", allow_module_level=True)


def _load_make_examples():
    spec = importlib.util.spec_from_file_location(
        "make_examples", EXAMPLES / "make_examples.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = _load_make_examples()
CIF_TO_X = mk.examples(mk.CIF_TO_X)
X_TO_CIF = mk.examples(mk.X_TO_CIF)
ROUND = mk.examples(mk.ROUND)
COD_ROUND = mk.examples(mk.COD_ROUND)


def _name(p):
    return p.name


def _copy(folder, tmp_path, keep):
    """A copy of an example folder with only its input, to rebuild."""
    out = tmp_path / folder.name
    out.mkdir()
    (out / keep).write_bytes((folder / keep).read_bytes())
    return out


def _same_json(a, b):
    return json.loads(a.read_text("utf-8")) == json.loads(b.read_text("utf-8"))


def _same_cif(a, b):
    return mk.same_text(a.read_text("ascii"), b.read_text("ascii"))


def test_there_are_examples_in_each_folder():
    assert CIF_TO_X and X_TO_CIF and ROUND and COD_ROUND


@pytest.mark.parametrize("folder", ROUND, ids=_name)
def test_round_trip_loses_nothing(folder):
    lost, stable = mk.check((folder / "1_input.cif").read_text("utf-8"))
    assert lost == []
    assert stable


@pytest.mark.parametrize("folder", CIF_TO_X, ids=_name)
def test_cif_to_xrdreader_is_up_to_date(folder, tmp_path):
    new = _copy(folder, tmp_path, "input.cif")
    mk.build_cif_to_xrdreader(new)
    for name in ("xrdreader.json", "import_log.json"):
        assert _same_json(new / name, folder / name), name


@pytest.mark.parametrize("folder", X_TO_CIF, ids=_name)
def test_xrdreader_to_cif_is_up_to_date(folder, tmp_path):
    new = _copy(folder, tmp_path, "input.json")
    mk.build_xrdreader_to_cif(new)
    assert _same_cif(new / "output.cif", folder / "output.cif")


@pytest.mark.parametrize("folder", ROUND, ids=_name)
def test_round_trip_files_are_up_to_date(folder, tmp_path):
    new = _copy(folder, tmp_path, "1_input.cif")
    mk.build_round_trip(new)
    assert _same_json(new / "2_xrdreader.json", folder / "2_xrdreader.json")
    assert _same_cif(new / "3_back_to_cif.cif", folder / "3_back_to_cif.cif")


@pytest.mark.parametrize("folder", ROUND, ids=_name)
def test_round_trip_starts_from_the_cif_of_folder_2(folder):
    # both folders show the same record (one run, the Zenodo deposit)
    src = mk.X_TO_CIF / folder.name / "output.cif"
    assert (folder / "1_input.cif").read_bytes() == src.read_bytes()


@pytest.mark.parametrize("folder", COD_ROUND, ids=_name)
def test_cod_round_trip_files_are_up_to_date(folder, tmp_path):
    new = _copy(folder, tmp_path, "1_input.cif")
    mk.build_cod_round_trip(new)
    assert _same_json(new / "2_xrdreader.json", folder / "2_xrdreader.json")
    for name in ("3_back_to_cif.cif", "3_back_to_cif_DDL1.cif"):
        assert _same_cif(new / name, folder / name), name


@pytest.mark.parametrize("folder", COD_ROUND, ids=_name)
def test_cod_structure_is_the_same_after_the_round_trip(folder):
    # ASE and pymatgen build the same crystal structure from the CIF
    # written back as from the original COD entry
    pytest.importorskip("ase")
    pytest.importorskip("pymatgen")
    original = mk.structure(folder / "1_input.cif")
    written_back = mk.structure(folder / "3_back_to_cif_DDL1.cif")
    assert "fails" not in " ".join(written_back)
    assert written_back == original
