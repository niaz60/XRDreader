"""Offline tests for pattern-level filing (no API): the LLM's applies_to is
followed as given; the code only reorganises."""

import json

from diffai.xrdreader.pattern_metadata import place_figure


def _fig():
    return {
        "caption": "Fig. 3 XRD of samples calcined at (a) 500 °C and (b) 800 °C",
        "plot_info": {
            "panels": [
                {
                    "id": "p1",
                    "label": "",
                    "scan_type": "xrd",
                    "curves": [
                        {
                            "id": "p1.1",
                            "kind": "observed",
                            "legend_label": "800 °C",
                        },
                        {
                            "id": "p1.2",
                            "kind": "observed",
                            "legend_label": "500 °C",
                        },
                        {
                            "id": "p1.3",
                            "kind": "calculated",
                            "pair_of": "p1.1",
                        },
                    ],
                }
            ],
            "marker_legend": [{"symbol": "*", "label": "ZnO"}],
        },
        "xrd_metadata": {
            "phase_list": [
                {
                    "name": "ZnO",
                    "other_names": ["zinc oxide"],
                    "evidence_span": "zinc oxide (ZnO)",
                }
            ],
            "synthesis_temperature": [
                {
                    "value": "800",
                    "unit": "°C",
                    "note": "",
                    "evidence_span": "(b) 800 °C",
                    "id": "s1",
                    "applies_to": ["p1.1"],
                },
                {
                    "value": "500",
                    "unit": "°C",
                    "note": "",
                    "evidence_span": "(a) 500 °C",
                    "id": "s2",
                    "applies_to": ["p1.2"],
                },
            ],
            "diffractometer": [
                {
                    "value": "Bruker D8",
                    "unit": "",
                    "note": "",
                    "evidence_span": "q",
                    "id": "s3",
                    "applies_to": ["p1.1", "p1.2"],
                }
            ],
            "reported_phases": [
                {
                    "value": "ZnO",
                    "unit": "",
                    "note": "",
                    "evidence_span": "* = ZnO",
                    "id": "s4",
                    "applies_to": ["p1.1"],
                }
            ],
            "crystal_structure": [
                {
                    "value": "hexagonal",
                    "unit": "",
                    "note": "",
                    "evidence_span": "q",
                    "id": "s5",
                    "phase": "ZnO",
                    "applies_to": ["phase:ZnO"],
                }
            ],
            "peak_positions_2theta": [
                {
                    "value": "31.7",
                    "unit": "°",
                    "note": "",
                    "evidence_span": "q",
                    "id": "s6",
                    "applies_to": [],
                }
            ],
            "space_group": [
                {
                    "value": "P63mc",
                    "unit": "",
                    "note": "",
                    "evidence_span": "q",
                    "id": "s7",
                    "applies_to": ["p1.9"],
                }
            ],
        },
    }


def _curve(pat, cid):
    return next(
        c for p in pat["panels"] for c in p["curves"] if c["id"] == cid
    )


def test_values_filed_where_applies_to_says():
    pat = place_figure(_fig())
    c1, c2 = _curve(pat, "p1.1"), _curve(pat, "p1.2")
    assert [v["value"] for v in c1["values"]["synthesis_temperature"]] == [
        "800"
    ]
    assert [v["value"] for v in c2["values"]["synthesis_temperature"]] == [
        "500"
    ]
    assert c1["values"]["diffractometer"][0]["value"] == "Bruker D8"
    assert c2["values"]["diffractometer"][0]["value"] == "Bruker D8"
    assert "reported_phases" not in c2["values"]
    # copies carry the entry (quote, id, field), not the targets
    v = c1["values"]["synthesis_temperature"][0]
    assert v["evidence_span"] == "(b) 800 °C" and v["id"] == "s1"
    assert v["field"] == "synthesis_temperature" and "applies_to" not in v


def test_phase_properties_and_phase_listing():
    pat = place_figure(_fig())
    zno = pat["phases"]["ZnO"]
    assert zno["other_names"] == ["zinc oxide"]
    assert zno["properties"]["crystal_structure"][0]["value"] == "hexagonal"
    assert zno["on_curves"] == ["p1.1"]


def test_nothing_decided_by_code():
    """A value on a fit curve is filed there as the LLM said; empty or unknown
    targets are listed, never guessed."""
    fig = _fig()
    fig["xrd_metadata"]["fwhm"] = [
        {
            "value": "0.2",
            "unit": "°",
            "note": "",
            "evidence_span": "q",
            "applies_to": ["p1.3"],
        }
    ]
    pat = place_figure(fig)
    assert _curve(pat, "p1.3")["values"]["fwhm"][0]["value"] == "0.2"
    nf = {x["id"]: x for x in pat["not_filed"]}
    assert nf["s6"]["applies_to"] == [] and nf["s6"]["unknown_targets"] == []
    assert nf["s7"]["unknown_targets"] == ["p1.9"]
    # the figure-level entries are left exactly as they were
    assert fig["xrd_metadata"]["space_group"][0]["applies_to"] == ["p1.9"]


def test_old_json_unchanged():
    fig = {
        "caption": "x",
        "plot_info": {"legend_entries": []},
        "xrd_metadata": {"radiation": [{"value": "Cu Kα"}]},
    }
    before = json.loads(json.dumps(fig))
    assert place_figure(fig) is None
    assert fig == before


def test_entry_keeps_applies_to_and_old_entry_loads():
    from diffai.xrdreader.condition_fields import coerce

    new = coerce(
        "synthesis_temperature",
        [
            {
                "value": "600 °C",
                "note": "",
                "evidence_span": "q",
                "id": "s3",
                "source": "table",
                "phase": "",
                "applies_to": ["p1.2", " "],
            }
        ],
    )
    assert new[0]["applies_to"] == ["p1.2"] and new[0]["id"] == "s3"
    assert new[0]["unit"] == "°C"
    old = coerce(
        "synthesis_temperature",
        [{"value": "600", "unit": "°C", "note": "", "evidence_span": "q"}],
    )
    assert "applies_to" not in old[0] and old[0]["value"] == "600"


def test_step3_correction_keeps_applies_to():
    from diffai.xrdreader.phase_III_verifyJSON import build_supported_only

    cand = [
        {
            "value": "800",
            "unit": "°C",
            "note": "",
            "evidence_span": "q",
            "id": "s1",
            "applies_to": ["p1.1"],
        }
    ]
    out = build_supported_only(
        {
            "synthesis_temperature": {
                "candidate_value": cand,
                "status": "supported",
                "corrected_value": [
                    {
                        "value": "800",
                        "unit": "°C",
                        "note": "calcination",
                        "evidence_span": "q2",
                    }
                ],
                "evidence_span": "q2",
            }
        }
    )
    e = out["synthesis_temperature"][0]
    assert e["note"] == "calcination" and e["id"] == "s1"
    assert e["applies_to"] == ["p1.1"]


def test_prompts_format_and_schema():
    from diffai.xrdreader import phase_I_classify_genJSON as p1
    from diffai.xrdreader import phase_II_enrichJSON as p2

    assert (
        "TASK 4) If XRD: describe the figure STRUCTURE"
        in p1.FIG_MATCH_AND_XRD_PROMPT
    )
    assert "plot_info.panels" in p1.PHASE1_AGENT_SYSTEM_PROMPT.format(
        max_steps=3
    )
    s = p2.PHASE2_AGENT_SYSTEM_PROMPT.format(max_steps=3)
    assert "FIGURE STRUCTURE AND APPLIES_TO" in s
    assert '"level"' not in s  # the old scope rules are gone
    fin = next(t for t in p2.PHASE2_AGENT_TOOLS if t["name"] == "finalize")
    item = fin["parameters"]["properties"]["radiation"]["properties"]["value"][
        "items"
    ]
    assert (
        "applies_to" in item["properties"]
        and "scope" not in item["properties"]
    )
    assert "phase_list" in fin["parameters"]["properties"]
    st = p2.figure_structure(
        {
            "panels": [
                {
                    "id": "p1",
                    "curves": [
                        {
                            "id": "p1.1",
                            "kind": "observed",
                            "legend_label": "800 °C",
                        }
                    ],
                }
            ]
        }
    )
    assert st["panels"][0]["curves"][0]["legend_label"] == "800 °C"
