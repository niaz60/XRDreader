"""Deterministic space_group vs space_group_number check (no LLM).

Each test is one situation; the PDF text is a short made-up sentence."""

import pytest

from diffai.xrdreader.space_group_check import (
    check_block,
    numbers_in,
    sg_number,
    stated_in_pdf,
    symbol_in_pdf,
)


def E(value, quote="", note=""):
    return {"value": value, "unit": "", "note": note, "evidence_span": quote}


def nums(block):
    return [e["value"] for e in block.get("space_group_number", [])]


# ---------------------------------------------------------------- symbol -> number
@pytest.mark.parametrize(
    "symbol, number",
    [
        ("P6_3/mmc", 194),
        ("P63/mmc", 194),
        ("P6₃/mmc", 194),
        ("P 63/m m c", 194),
        ("Fm-3m", 225),
        ("Fm3m", 225),  # bar lost in the PDF text
        ("Fm3̄m", 225),
        ("P21/c", 14),
        ("P2_1/n", 14),  # other setting of No. 14
        ("P 1 21/c 1", 14),  # full H-M symbol
        ("R-3c:H", 167),
        ("R -3 c :H", 167),
        ("P61", 169),
        ("I-42d", 122),
        ("I4̅2d", 122),
        ("Pnma", 62),
        ("Pbnm", 62),  # other setting of No. 62
        ("Amam", 63),
        ("P3121", 152),
        ("P1", 1),
        ("P-1", 2),
    ],
)
def test_symbol_to_number(symbol, number):
    assert sg_number(symbol)[0] == number


@pytest.mark.parametrize("symbol", ["P6 /mmc", "hexagonal", "P", "", "fcc"])
def test_invalid_symbol_gives_nothing(symbol):
    assert sg_number(symbol) == (None, None)


# ---------------------------------------------------------------- messy values
@pytest.mark.parametrize(
    "value, expected",
    [
        ("225", [225]),
        ("225 (from consistency check for Fm-3m)", [225]),
        ("{'Fm-3m': 225}", [225]),
        ("Pnma = 62", [62]),
        ("62 (for Pnma)", [62]),
        ("I-42d = 122; P6_3 = 173", [122, 173]),
        ("225, 229", [225, 229]),
        ("(not reported)", []),
        ("No. 194", [194]),
    ],
)
def test_numbers_in_value(value, expected):
    assert numbers_in(value) == expected


# ---------------------------------------------------------------- situations
def test_1_symbol_only_number_is_derived():
    b = {"space_group": [E("P6_3/mmc", "space group P63/mmc")]}
    check_block(b, "The phase has space group P63/mmc.")
    (e,) = b["space_group_number"]
    assert e["value"] == "194" and e["derived"] is True
    assert e["evidence_span"] == "space group P63/mmc"
    assert "derived from space group P6_3/mmc" in e["note"]


def test_2_both_stated_and_consistent():
    b = {
        "space_group": [E("Fm-3m")],
        "space_group_number": [E("225", "No. 225")],
    }
    check_block(b, "fcc structure (Fm-3m, SG No. 225)")
    (e,) = b["space_group_number"]
    assert e["value"] == "225"
    assert "derived" not in e and "space_group_check" not in e


def test_3_both_stated_but_mismatch_is_flagged_not_deleted():
    b = {"space_group": [E("P6_3/mmc")], "space_group_number": [E("225")]}
    check_block(b, "space group P63/mmc (No. 225)")
    e = b["space_group_number"][0]
    assert e["value"] == "225"
    assert e["space_group_check"].startswith("MISMATCH")
    # the symbol's own number is also added, as derived
    assert "194" in nums(b)


def test_4_number_only_stated_is_kept():
    b = {"space_group_number": [E("229", "space group No. 229")]}
    check_block(b, "bcc, space group No. 229")
    assert nums(b) == ["229"]
    assert "space_group" not in b  # a number never gives a symbol


def test_5_number_only_not_stated_is_removed():
    b = {"space_group_number": [E("14")]}
    log = check_block(b, "The sample is monoclinic.")
    assert nums(b) == []
    assert any("removed 14" in x for x in log)


def test_6_llm_derived_number_is_marked_derived():
    # Step III wrote 227 with a tool result as evidence; the paper only says Fd-3m
    b = {
        "space_group": [E("Fd-3m", "having Fd-3 m space group")],
        "space_group_number": [
            E(
                "227",
                'validate_space_group: {"status":"consistent","number":227}',
            )
        ],
    }
    check_block(b, "spinel ferrite having Fd-3 m space group")
    (e,) = b["space_group_number"]
    assert e["value"] == "227" and e["derived"] is True
    assert e["evidence_span"] == "having Fd-3 m space group"  # paper quote


def test_7_llm_number_from_misread_symbol_is_replaced():
    # CuInSe2 paper: symbols I-42d and P61; Step III wrote 122 and 173 (read P6_3)
    b = {
        "space_group": [E("I-42d"), E("P61")],
        "space_group_number": [E("I-42d = 122; P6_3 = 173")],
    }
    log = check_block(
        b, "chalcopyrite (space group: I-42d) and In2Se3 (space group: P61)"
    )
    assert sorted(nums(b)) == ["122", "169"]
    assert any("removed 173" in x for x in log)
    assert all(e.get("derived") for e in b["space_group_number"])


def test_8_messy_value_is_cleaned():
    b = {
        "space_group": [E("Fm-3m")],
        "space_group_number": [E("{'Fm-3m': 225}")],
    }
    check_block(b, "fcc (Fm-3m)")
    assert nums(b) == ["225"]


def test_9_invalid_symbol_no_derivation_but_stated_number_kept():
    b = {"space_group": [E("P6 /mmc")], "space_group_number": [E("194")]}
    log = check_block(b, "space group P6 /mmc (No. 194)")
    assert nums(b) == ["194"]
    assert "derived" not in b["space_group_number"][0]
    assert any("not a valid space group" in x for x in log)


def test_10_invalid_symbol_and_unstated_number_removed():
    b = {"space_group": [E("P6 /mmc")], "space_group_number": [E("194")]}
    check_block(b, "space group P6 /mmc")
    assert nums(b) == []


def test_11_multi_phase_missing_one_number_is_derived():
    b = {
        "space_group": [E("Fm-3m"), E("Im-3m")],
        "space_group_number": [E("225", "SG No. 225")],
    }
    check_block(b, "FCC structure (Fm-3m, SG No. 225) and Im-3m")
    assert sorted(nums(b)) == ["225", "229"]
    derived = {
        e["value"]: e.get("derived", False) for e in b["space_group_number"]
    }
    assert derived == {"225": False, "229": True}


def test_12_multi_phase_all_stated_consistent():
    b = {
        "space_group": [E("Amam"), E("I4/m m m")],
        "space_group_number": [
            E("63; 139", "Amam (No.63) ... I4/m m m (No.139)")
        ],
    }
    check_block(b, "Amam (No.63) and I4/m m m (No.139)")
    assert sorted(nums(b)) == ["139", "63"]
    assert not any("space_group_check" in e for e in b["space_group_number"])
    # both numbers are written in the PDF: stated, not derived
    assert not any(e.get("derived") for e in b["space_group_number"])


def test_13_figure_uses_paper_level_symbol():
    paper = [E("Pmmm", "orthorhombic Pmmm")]
    fig = {"space_group_number": [E("47")]}  # Step III: not stated anywhere
    check_block(fig, "orthorhombic Pmmm structure", fallback_symbols=paper)
    (e,) = fig["space_group_number"]
    assert e["value"] == "47" and e["derived"] is True


def test_14_duplicates_merged():
    b = {"space_group": [E("Fd-3m")], "space_group_number": [E("227; 227")]}
    check_block(b, "Fd-3m")
    assert nums(b) == ["227"]


def test_15_no_space_group_data_untouched():
    b = {"radiation": [E("Cu Kα")]}
    assert check_block(b, "Cu Kα") == []
    assert "space_group_number" not in b


def test_16_not_reported_text_removed():
    b = {
        "space_group": [E("Fm-3m")],
        "space_group_number": [E("(not reported)")],
    }
    check_block(b, "Fm-3m")
    assert nums(b) == ["225"]  # replaced by the derived number


def test_stated_needs_a_space_group_cue():
    assert stated_in_pdf(225, "space group No. 225")
    assert stated_in_pdf(167, "belongs to the space group (167) R-3c")
    assert not stated_in_pdf(225, "annealed for 225 min")


# ---------------------------------------------------------------- found in the replay
def test_17_symbol_with_number_in_brackets():
    # 'Pbnm (62)' is one symbol, not invalid
    b = {"space_group": [E("Pbnm (62)")], "space_group_number": [E("62")]}
    check_block(b, "orthorhombic Pbnm (No. 62)")
    (e,) = b["space_group_number"]
    assert e["value"] == "62" and "space_group_check" not in e


def test_18_truncated_symbol_gives_no_number():
    # 'P6' cut from 'P6 =mmc' (lost subscript) must not give No. 168
    b = {"space_group": [E("P6")]}
    log = check_block(b, "the hexagonal phase (P6 =mmc) and ...")
    assert nums(b) == []
    assert any("not found as such in the PDF" in x for x in log)


def test_19_misread_symbol_gives_no_number():
    # paper: P61 (No. 169); Step III stored P6_3 and 173
    b = {"space_group": [E("P6_3")], "space_group_number": [E("P6_3 = 173")]}
    log = check_block(
        b, "a hexagonal In2Se3 phase (space group: P61, ICDD:00-040-1407)"
    )
    assert (
        nums(b) == []
    )  # 173 removed, nothing derived from the misread symbol
    assert any("removed 173" in x for x in log)


def test_20_missing_number_that_the_paper_states_is_not_derived():
    b = {"space_group": [E("C2/m", "space group C2/m")]}
    check_block(b, "monoclinic, space group C2/m (No. 12)")
    (e,) = b["space_group_number"]
    assert e["value"] == "12" and "derived" not in e


@pytest.mark.parametrize(
    "symbol, text, found",
    [
        ("Fd-3m", "having Fd-3 m space group", True),
        ("P63mc", "wurtzite P6₃mc", True),
        ("P6_3/mmc", "space group P63/mmc", True),
        ("I4̅2d", "chalcopyrite I-42d", True),
        ("P6", "phase (P6 =mmc)", False),
        ("P6", "phase (P6 /mmc)", False),
        ("P6_3", "space group: P61, ICDD", False),
        ("Fm-3m", "Fm3̄m", True),
    ],
)
def test_symbol_in_pdf(symbol, text, found):
    assert symbol_in_pdf(symbol, text) is found


@pytest.mark.parametrize(
    "symbol, text, found",
    [
        ("Fm-3m", "Cu Fm\x023m a = 3.61", True),  # bar as a control character
        ("Fm-3m", "space group Fm3\x05m, NaCl", True),
        ("I-42d", "space group: I4\u0d252d, ICDD", True),
        ("P2 3", "having P213 symmetry", False),  # LLM misread P2_13
        ("P2/c", "space group P21/c, is", False),  # LLM misread P2_1/c
    ],
)
def test_symbol_in_pdf_real_glyphs(symbol, text, found):
    assert symbol_in_pdf(symbol, text) is found


# ---------------------------------------------------------------- review fixes
@pytest.mark.parametrize(
    "symbol, number",
    [
        ("P2(1)/c", 14),
        ("P6(3)/mmc", 194),
        ("I4(1)/amd", 141),
        ("P4(2)/mnm", 136),
    ],
)
def test_screw_axis_in_brackets(symbol, number):
    # was: the text before the bracket ('P2' = 3, 'P6' = 168)
    assert sg_number(symbol)[0] == number
    b = {"space_group": [E(symbol, f"space group {symbol}")]}
    check_block(b, f"crystallizes in space group {symbol}.")
    assert nums(b) == [str(number)]


def test_screw_axis_in_brackets_cif_symbol():
    from diffai.xrdreader.schema.convert_legacy import lookup_space_group

    assert lookup_space_group("P2(1)/c") == (14, "P2_1/c")


def test_lost_subscript_is_not_the_plain_symbol():
    # pdfplumber 'P2 /c' is P2_1/c with the subscript lost, not P2/c (13)
    assert not symbol_in_pdf("P2/c", "space group P2 /c")
    b = {"space_group": [E("P2/c")]}
    check_block(b, "space group P2 /c")
    assert nums(b) == []
    assert symbol_in_pdf("P2/c", "space group P2/c")


@pytest.mark.parametrize(
    "text",
    [
        "It belongs to space group No. 62, as shown in the table.",
        "orthorhombic Pnma (No.62) structure",
        "space group 62.",
        "the Pnma (62) phase",
        "space group (62) Pnma",
    ],
)
def test_stated_number_with_punctuation(text):
    assert stated_in_pdf(62, text, ["Pnma"])


@pytest.mark.parametrize(
    "text",
    [
        "space group Pnma. The peak at 62° shifts, and it broadens.",
        "space group Pnma, 62% of the sample",
        "space group P-1 as in Fig. 62, with no impurity.",
        "it 62 no 62",
    ],
)
def test_not_stated_without_a_real_cue(text):
    assert not stated_in_pdf(62, text, ["Pnma"])


def test_derived_when_only_angle_matches():
    b = {"space_group": [E("Pnma", "space group Pnma")]}
    check_block(
        b, "space group Pnma. The peak at 62° shifts, and it broadens."
    )
    (e,) = b["space_group_number"]
    assert e["value"] == "62" and e["derived"]


def test_value_with_no_prefix_is_stated():
    b = {"space_group": [E("Pnma")], "space_group_number": [E("No.62")]}
    check_block(b, "orthorhombic Pnma (No.62) structure")
    (e,) = b["space_group_number"]
    assert e["value"] == "62" and not e.get("derived")


def test_origin_choice_is_not_a_number():
    assert numbers_in("227 (origin choice 2)") == [227]
    b = {
        "space_group": [E("Fd-3m")],
        "space_group_number": [E("227 (origin choice 2)")],
    }
    check_block(b, "Fd-3m (No. 227), origin choice 2")
    assert nums(b) == ["227"]
    assert not any("space_group_check" in e for e in b["space_group_number"])


def test_figure_without_space_group_data_inherits_nothing():
    paper = [E("P6_3mc", "ZnO P63mc"), E("Fm-3m", "NiO Fm-3m")]
    fig = {"reported_phases": [E("Al2O3")]}
    check_block(fig, "ZnO P63mc and NiO Fm-3m. Al2O3 substrate.", paper)
    assert "space_group_number" not in fig


# ---------------------------------------------------------------- review fixes (group 1)
@pytest.mark.parametrize(
    "symbol, text, found",
    [("R-3c", "space group R3c", False),  # 167 is not 161
     ("R3c", "space group R-3c", False),
     ("R-3c", "space group R3̄c", True),
     ("Fm-3m", "space group Fm3m", True),  # bar lost; Fm3m is no group
     ("R-3c:H", "space group R-3c:H", True),
     ("R-3c", "space group R-3c:H", True),
     ("R-3c:H", "space group R-3c", True)],
)  # fmt: skip
def test_bars_and_setting_suffix(symbol, text, found):
    assert symbol_in_pdf(symbol, text) is found


def test_no_number_from_a_symbol_with_the_wrong_bar():
    b = {"space_group": [E("R-3c", "space group R3c")]}
    check_block(b, "The film has space group R3c.")
    assert nums(b) == []


def test_setting_suffix_gives_a_derived_number():
    b = {"space_group": [E("R-3c:H", "space group R-3c:H")]}
    check_block(b, "space group R-3c:H")
    (e,) = b["space_group_number"]
    assert e["value"] == "167" and e["derived"]


# ---------------------------------------------------------------- review round 3
@pytest.mark.parametrize(
    "text",
    ["space group Pnma (no. 62)", "orthorhombic (no. 62)",
     "space group 62 (Pnma)", "Pnma, no. 62"],
)  # fmt: skip
def test_lowercase_no_and_number_first(text):
    assert stated_in_pdf(62, text, ["Pnma"])


def test_lowercase_no_needs_a_full_stop_and_number():
    assert not stated_in_pdf(2, "Fig. 2 shows no impurity", ["P-1"])


@pytest.mark.parametrize(
    "text, n",
    [("sample No. 2 was annealed", 2), ("Whatman No. 1 filter paper", 1),
     ("as in Ref. #2", 2), ("JCPDS No. 62", 62),
     ("card No. 62", 62)],
)  # fmt: skip
def test_other_numbering_is_not_a_space_group(text, n):
    assert not stated_in_pdf(n, text)


def test_space_group_no_after_other_words_still_counts():
    assert stated_in_pdf(2, "the sample has space group No. 2")
    assert stated_in_pdf(62, "which indicates No. 62")


@pytest.mark.parametrize(
    "symbol, number",
    [("P-1 (2)", 2), ("P1 (1)", 1), ("P2 (3)", 3), ("C2 (5)", 5),
     ("P2_1 (4)", 4)],
)  # fmt: skip
def test_symbol_with_its_own_number_in_brackets(symbol, number):
    # the number in brackets is not a screw axis (was: P2 (3) -> P23 = 195)
    assert sg_number(symbol)[0] == number
    b = {"space_group": [E(symbol)], "space_group_number": [E(str(number))]}
    check_block(b, f"space group {symbol}")
    (e,) = b["space_group_number"]
    assert e["value"] == str(number) and not e.get("derived")
    assert "space_group_check" not in e


@pytest.mark.parametrize(
    "plain, pymupdf, restored, number",
    [("P222", "P212121", "P2_12_12_1", 19), ("C222", "C2221", "C222_1", 20),
     ("P422", "P41212", "P4_12_12", 92), ("P6/mmc", "P63/mmc", "P6_3/mmc", 194),
     ("P2/c", "P21/c", "P2_1/c", 14)],
)  # fmt: skip
def test_restore_every_lost_subscript(plain, pymupdf, restored, number):
    from diffai.xrdreader.condition_fields import (
        restore_space_group_subscripts,
    )

    b = {"space_group": [E(plain)]}
    restore_space_group_subscripts(b["space_group"], f"space group {pymupdf}")
    assert b["space_group"][0]["value"] == restored
    check_block(b, f"space group {pymupdf}")
    assert nums(b) == [str(number)]


@pytest.mark.parametrize(
    "plain, text",
    [("P6/mmc", "P6/mmc and P63/mmc"),  # plain form is in the PDF
     ("I-42d", "I-42d"), ("Fm-3m", "Fm-3m"),
     ("P222", "P212121 and P2221")],  # two different restorations
)  # fmt: skip
def test_restore_leaves_unclear_cases(plain, text):
    from diffai.xrdreader.condition_fields import (
        restore_space_group_subscripts,
    )

    b = [E(plain)]
    restore_space_group_subscripts(b, text)
    assert b[0]["value"] == plain


@pytest.mark.parametrize("symbol, number", [("P2(1)", 4), ("P3(1)21", 152)])
def test_bracketed_screw_axis_without_number_is_derived(symbol, number):
    assert sg_number(symbol)[0] == number
    b = {"space_group": [E(symbol, f"space group {symbol}")]}
    check_block(b, f"space group {symbol}")
    (e,) = b["space_group_number"]
    assert e["value"] == str(number) and e["derived"]


# ---------------------------------------------------------------- review fixes (rest)
def test_stated_number_of_another_material_is_no_mismatch():
    # a sapphire figure states 167; the paper's symbols are ZnO / NiO
    fig = {"space_group_number": [E("167", "sapphire (No. 167)")]}
    check_block(fig, "sapphire substrate (space group No. 167)",
                [E("P6_3mc"), E("Fm-3m")])  # fmt: skip
    (e,) = fig["space_group_number"]
    assert e["value"] == "167" and "space_group_check" not in e


def test_evidence_found_is_kept():
    b = {"space_group": [E("Fm-3m", "Fm-3m (No. 225)")],
         "space_group_number": [dict(E("225", "No. 225"),
                                     evidence_found=True)]}  # fmt: skip
    check_block(b, "Fm-3m (No. 225)")
    (e,) = b["space_group_number"]
    assert e["evidence_found"] is True
