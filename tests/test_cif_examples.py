"""The CIF examples in examples/cif/: the round trip loses nothing, and the
committed files are what the current code writes (rebuild them with
``python examples/cif/make_examples.py`` after a change)."""

import importlib.util
import json
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "cif"
INPUTS = sorted((EXAMPLES / "inputs").glob("*.cif"))
if not INPUTS:  # e.g. an sdist, which ships tests/ but not examples/
    pytest.skip("examples/cif is not here", allow_module_level=True)


def _load_make_examples():
    spec = importlib.util.spec_from_file_location(
        "make_examples", EXAMPLES / "make_examples.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = _load_make_examples()


def test_there_are_examples():
    assert len(INPUTS) >= 2


@pytest.mark.parametrize("src", INPUTS, ids=lambda p: p.stem)
def test_round_trip_loses_nothing(src):
    text = src.read_text(encoding="utf-8")
    if not mk.written_by_xrdreader(text):
        pytest.skip("an outside CIF is not written back in its own layout")
    lost, stable = mk.check(text)
    assert lost == []
    assert stable


@pytest.mark.parametrize("src", INPUTS, ids=lambda p: p.stem)
def test_committed_example_is_up_to_date(src, tmp_path):
    folder = EXAMPLES / src.stem
    mk.build(src, tmp_path / src.stem)
    for name in ("2_converted.json", "2_import_log.json"):
        got = json.loads((tmp_path / src.stem / name).read_text("utf-8"))
        assert got == json.loads((folder / name).read_text("utf-8")), name
    assert mk.same_text(
        (tmp_path / src.stem / "3_back_to_cif.cif").read_text("ascii"),
        (folder / "3_back_to_cif.cif").read_text("ascii"),
    )
