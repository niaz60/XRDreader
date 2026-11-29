"""Small characters read from the PDF (pdf_scripts.py): a degree sign
printed as a small raised 0 / o is read as '°'; raised digits become
superscripts ('10⁻⁶'); a subscript stays on its line ('P63/m'); a normal zero,
an exponent, a lowered digit or a letter is never read as a degree sign."""

import fitz
import pdfplumber
import pytest

from diffai.xrdreader.pdf_scripts import (
    fitz_blocks,
    fitz_text,
    fix_page_chars,
)


def _write(parts, path):
    """parts: [(text, size, rise)] on one line; rise lifts a superscript
    (a negative rise lowers a subscript)."""
    doc = fitz.open()
    page = doc.new_page()
    x = 72
    for text, size, rise in parts:
        page.insert_text((x, 200 - rise), text, fontsize=size, fontname="helv")
        x += fitz.get_text_length(text, fontname="helv", fontsize=size)
    doc.save(path)


R = ("0", 7, 4)  # a raised small zero
CASES = [  # (parts, expected text; None: no degree sign may appear)
    ([("annealed at 80", 12, 0), R, ("C for 2 h", 12, 0)], "annealed at 80°C"),
    ([("calcined at 800", 12, 0), R, ("C", 12, 0)], "calcined at 800°C"),
    ([("2θ from 20 to 80", 12, 0), R], "20 to 80°"),
    ([("at 30 ", 12, 0), ("o", 7, 4), (" C", 12, 0)], "at 30 ° C"),
    ([("annealed at 740", 12, 0), ("o", 7, 4), ("Cand 630", 12, 0)], "740°Cand"),
    ([("peaks at 20.40", 12, 0), ("o", 7, 4), (", 26.26", 12, 0)], "20.40°,"),
    ([("heating at 10", 12, 0), R, ("C/min", 12, 0)], "10°C/min"),
    ([("sintered at 800C", 12, 0)], None),  # a real zero
    ([("pressure 10", 12, 0), ("05", 7, 4), (" Pa", 12, 0)], None),  # a superscript number
    ([("ZnO", 12, 0), R], None),  # not after a digit
    # false hits found in the 273 benchmark PDFs: must stay as they are
    ([("10", 12, 0), ("1", 7, 4), ("10", 12, 0), R, ("CD204", 12, 0)], None),  # 10¹10⁰ axis
    ([("10", 12, 0), R, (" 10", 12, 0), ("1", 7, 4)], None),  # 10⁰ 10¹ axis row
    ([("2 x 10", 12, 0), R], None),  # a power of ten
    ([("lattice 0.325", 12, 0), ("o", 7, 4), (" nm", 12, 0)], None),  # footnote mark
    # Fable round 7: '10⁰ to 80⁰' and '10⁰ C' are degrees
    ([("2θ = 10", 12, 0), R, (" to 80", 12, 0), R], "10° to 80°"),
    ([("cooled to 10", 12, 0), R, (" C", 12, 0)], "10° C"),
    ([("the L1", 12, 0), ("0", 7, -2), (" ordered phase", 12, 0)], None),  # L1₀ subscript
    ([("1234.93 ", 12, 0), R, ("G liquid", 12, 0)], None),  # standard state ⁰G
    ([("Mkn 37 ", 12, 0), ("o", 7, 4), ("bserved", 12, 0)], None),  # a word
    ([("LaM1", 12, 0), ("0.5", 7, 4)], None),  # a small decimal number
]  # fmt: skip


def _check(got, expect):
    assert ("°" not in got) if expect is None else (expect in got), got


@pytest.mark.parametrize("parts, expect", CASES)
def test_pdfplumber_pages(tmp_path, parts, expect):
    path = tmp_path / "t.pdf"
    _write(parts, str(path))
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        fix_page_chars(page)
        _check(page.extract_text().replace("\n", " "), expect)


@pytest.mark.parametrize("parts, expect", CASES)
def test_pymupdf_pages(tmp_path, parts, expect):
    path = tmp_path / "t.pdf"
    _write(parts, str(path))
    with fitz.open(path) as doc:
        _check(fitz_text(doc[0]).replace("\n", " "), expect)
        _check(
            " ".join(b[4] for b in fitz_blocks(doc[0])).replace("\n", " "),
            expect,
        )


def test_pymupdf_unchanged_page_is_the_same(tmp_path):
    path = tmp_path / "t.pdf"
    _write([("sintered at 800C", 12, 0)], str(path))
    with fitz.open(path) as doc:
        assert fitz_text(doc[0]) == doc[0].get_text("text")
        assert fitz_blocks(doc[0]) == doc[0].get_text("blocks")


SCRIPTS = [  # (parts, expected text in both readers)
    ([("space group P6", 12, 0), ("3", 7, -3), ("/m and more", 12, 0)], "P63/m"),
    ([("the phase Cu", 12, 0), ("10", 7, -3), ("Sn", 12, 0), ("3", 7, -3), (" grows", 12, 0)],
     "Cu10Sn3 grows"),
    ([("pressure of 2 x 10", 12, 0), ("-6", 7, 4), (" Torr", 12, 0)], "2 x 10⁻⁶ Torr"),
    ([("pressure of 10", 12, 0), ("-6", 7, 4), (" mbar", 12, 0)], "10⁻⁶ mbar"),
    ([("Fe", 12, 0), ("3+", 7, 4), (" ions", 12, 0)], "Fe³⁺ ions"),
]  # fmt: skip


@pytest.mark.parametrize("parts, expect", SCRIPTS)
def test_scripts_both_readers(tmp_path, parts, expect):
    path = tmp_path / "t.pdf"
    _write(parts, str(path))
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        fix_page_chars(page)
        got = page.extract_text().replace(chr(10), " ")
    assert expect in got, got
    if "Cu10" in expect or "P63" in expect:
        return  # PyMuPDF keeps subscripts on the line already
    with fitz.open(path) as doc:
        got = fitz_text(doc[0]).replace(chr(10), " ")
    assert expect in got, got


def test_stacked_scripts_left_alone(tmp_path):
    """'384.9 +5.6 over −5.4' (asymmetric uncertainty): a superscript and a
    subscript at the same place are not merged into the line."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 200), "a = 384.9", fontsize=12, fontname="helv")
    x = 72 + fitz.get_text_length("a = 384.9", fontname="helv", fontsize=12)
    page.insert_text((x, 195), "+5.6", fontsize=7, fontname="helv")
    page.insert_text((x, 203), "-5.4", fontsize=7, fontname="helv")
    path = tmp_path / "t.pdf"
    doc.save(str(path))
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        assert fix_page_chars(page) == 0
    with fitz.open(path) as d:
        assert fitz_text(d[0]) == d[0].get_text("text")


def test_line_start_footnote_not_moved(tmp_path):
    """A small character at the start of a line belongs to that line, not
    to the end of the line above."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 200), "first line ends here 5", fontsize=12, fontname="helv"
    )
    page.insert_text((72, 230), "1", fontsize=7, fontname="helv")
    page.insert_text(
        (78, 234), "Department of Physics", fontsize=12, fontname="helv"
    )
    path = tmp_path / "t.pdf"
    doc.save(str(path))
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        fix_page_chars(page)
        lines = page.extract_text().splitlines()
    assert lines[0].endswith("here 5"), lines
