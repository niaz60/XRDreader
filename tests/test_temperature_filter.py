"""Tests for the figure-level temperature filter (real cases from the
2026-11 sample-condition test run)."""

from diffai.xrdreader.temperature_filter import filter_figure_temperatures

ANNEAL = ["473 K (annealing)", "523 K (annealing)", "573 K (annealing)",
          "623 K (annealing)"]  # fmt: skip


def test_caption_temperature_selects_the_figures_own_value():
    # Cu-Sn Fig. 4: one heat treatment per figure
    kept, dropped = filter_figure_temperatures(
        "synthesis_temperature",
        ANNEAL,
        "The specimens were heat treated at 573 K for 18 h.",
        [],
    )
    assert kept == ["573 K (annealing)"] and len(dropped) == 3


def test_room_temperature_caption():
    # Np2O5 Fig. 1: powder pattern at room temperature; 300 K belongs to the
    # single-crystal data collection
    cap = (
        "XRD pattern of Np2O5 collected using a Mo-source at room temperature"
    )
    assert filter_figure_temperatures(
        "measurement_temperature", ["room temperature", "300 K"], cap, []
    ) == (["room temperature"], ["300 K"])
    # a measurement temperature in the caption says nothing about synthesis
    assert filter_figure_temperatures(
        "synthesis_temperature", ["473 K (hydrothermal)"], cap, []
    ) == (["473 K (hydrothermal)"], [])


def test_legend_temperatures_and_celsius_kelvin():
    legend = [{"label": "T = 320 K (red)"}, {"label": "T = 100 K (blue)"}]
    assert filter_figure_temperatures(
        "measurement_temperature", ["100 K", "320 K", "10 K"], "", legend
    ) == (["100 K", "320 K"], ["10 K"])
    assert filter_figure_temperatures(
        "synthesis_temperature", ["300 °C", "400 °C"], "annealed at 573 K", []
    ) == (["300 °C"], ["400 °C"])


def test_glued_zero_c_is_not_reread():
    """'5000c' is not taken as 500 °C ('1000C' can be a real 1000 °C): the
    caption states no temperature the filter can read, so nothing is
    dropped. The PDF's small raised 0 is restored to '°' before (see
    pdf_scripts.py), and then the caption is read normally."""
    vals = ["500 °C", "600 °C", "900 °C"]
    cap = "calcination temperatures (b) 5000c (c) 6000c"
    assert filter_figure_temperatures(
        "synthesis_temperature", vals, cap, []
    ) == (
        vals,
        [],
    )
    cap = "calcination temperatures (b) 500°c (c) 600°c"
    kept, dropped = filter_figure_temperatures(
        "synthesis_temperature", vals, cap, []
    )
    assert kept == ["500 °C", "600 °C"] and dropped == ["900 °C"]


def test_no_temperature_in_caption_keeps_everything():
    vals = ["300 °C (drying)", "500 °C (annealing)"]
    assert filter_figure_temperatures(
        "synthesis_temperature", vals, "XRD pattern of ZnO and NiO", []
    ) == (vals, [])
    # legend numbers without a unit are not read as temperatures
    assert filter_figure_temperatures(
        "synthesis_temperature", ["1000 °C"], "", [{"label": "800"}]
    ) == (["1000 °C"], [])


# ---------------------------------------------------------------- review fixes
import pytest  # noqa: E402

from diffai.xrdreader.temperature_filter import (  # noqa: E402
    figure_temperatures,
)


def test_anneal_caption_keeps_room_temperature_measurement():
    # 'annealed at 500 °C' is the preparation, not the measurement
    kept, dropped = filter_figure_temperatures(
        "measurement_temperature",
        ["room temperature"],
        "XRD of films annealed at 500 °C",
        [],
    )
    assert kept == ["room temperature"] and dropped == []


def test_anneal_caption_still_selects_synthesis_temperature():
    kept, dropped = filter_figure_temperatures(
        "synthesis_temperature",
        ["500 °C", "300 °C"],
        "XRD of films annealed at 500 °C",
        [],
    )
    assert kept == ["500 °C"] and dropped == ["300 °C"]


def test_measurement_and_anneal_in_one_caption():
    kept, dropped = filter_figure_temperatures(
        "measurement_temperature",
        ["25 °C", "600 °C"],
        "XRD at 25 °C after annealing at 600 °C",
        [],
    )
    assert kept == ["25 °C"] and dropped == ["600 °C"]


@pytest.mark.parametrize(
    "caption",
    ["XRD of Ti3C2Tx MXene", "XRD of LiFePO4/C", "see Fig. 3c",
     "see Fig. 10c", "panel 2c"],
)  # fmt: skip
def test_formulas_and_panels_are_no_temperatures(caption):
    assert figure_temperatures(caption, []) == (set(), False)


@pytest.mark.parametrize("label", ["LiFePO4/C", "Ti3C2Tx", "Fe3C"])
def test_legend_formula_is_no_temperature(label):
    assert figure_temperatures("", [{"label": label}]) == (set(), False)


@pytest.mark.parametrize(
    "text, nums",
    [("at −20 °C", {-20.0}), ("at -20 °C", {-20.0}),
     ("from 25–100 °C", {100.0}), ("annealed at 5000c", set()),
     ("annealed at 8000C", {8000.0}),
     ("at 500°c", {500.0}), ("at 500 oC", {500.0}), ("at 300 K", {300.0})],
)  # fmt: skip
def test_temperatures_in_text(text, nums):
    assert figure_temperatures(text, [])[0] == nums


def test_legend_label_with_temperature_word():
    nums, _ = figure_temperatures(
        "", [{"label": "Temperature (°C): 200, 300"}, {"label": "T = 10"}]
    )
    assert nums == {200.0, 300.0, 10.0}


@pytest.mark.parametrize("label", ["S–500 °C", "ZnO-500 °C", "S-500°C"])
def test_label_dash_is_not_a_minus(label):
    # was: 'S–500 °C' read as -500 °C, so the synthesis 500 °C was dropped
    assert figure_temperatures("", [{"label": label}])[0] == {500.0}
    kept, dropped = filter_figure_temperatures(
        "synthesis_temperature", ["500 °C"], "", [{"label": label}]
    )
    assert kept == ["500 °C"] and dropped == []


@pytest.mark.parametrize("text", ["at −20 °C", "(−20 °C)", "T = -20 °C"])
def test_real_minus_signs_still_read(text):
    assert figure_temperatures(text, [])[0] == {-20.0}


@pytest.mark.parametrize(
    "caption, nums",
    [("XRD of MoS2 films annealed at 600, 700, and 800 °C", {600.0, 700.0, 800.0}),
     ("annealed at 400, 500 and 600 °C", {400.0, 500.0, 600.0}),
     ("calcined at 500 & 600 °C", {500.0, 600.0}),
     ("annealed at 500 °C", {500.0})],
)  # fmt: skip
def test_caption_list_shares_the_unit(caption, nums):
    assert figure_temperatures(caption, [], "synthesis_temperature")[0] == nums
    # all of them follow a preparation word: no measurement temperature
    assert (
        figure_temperatures(caption, [], "measurement_temperature")[0] == set()
    )


def test_caption_list_keeps_every_listed_synthesis_temperature():
    kept, dropped = filter_figure_temperatures(
        "synthesis_temperature",
        ["600 °C", "700 °C", "800 °C"],
        "XRD patterns of MoS2 thin films annealed at 600, 700, and 800 °C",
        [],
    )
    assert kept == ["600 °C", "700 °C", "800 °C"] and dropped == []
