"""Small raised and lowered characters (superscripts, subscripts, degree
signs) read from the PDF's character sizes and positions.

PDF text extraction loses what a small character means:

- a degree sign printed as a raised 0 or o becomes a digit: '80⁰C' reads
  '800C', '800⁰C' reads '8000C' (80 °C and 800 °C cannot be told apart);
- an exponent becomes a normal number: '10⁻⁶' reads '10-6' (10⁻⁶, or a range
  from 10 to 6?);
- pdfplumber puts a small raised or lowered character on a line of its own:
  'P6₃/m' reads 'P6 /m', 'Cu₁₀Sn₃' reads 'Cu Sn'.

Before any text is read, this module
1. writes '°' for a degree sign printed as a raised 0 / o (_degree_at);
2. writes Unicode superscripts for raised digits and signs ('10⁻⁶', 'cm⁻¹',
   'Fe³⁺'); a raised letter is left as it is;
3. (pdfplumber) puts every small raised or lowered character on the line of
   the character it is attached to, so subscripts read 'P63/m', 'Cu10Sn3'.

A small character is attached to the nearest earlier normal-size character
when it is set right after it (no gap wider than that character's size) and
on its line. Text without small characters is not changed.
"""

_LOOKALIKES = frozenset("0oOº")
_SMALL = 0.75  # a super- or subscript is set at about 60-70 % of text size
_UNIT_AFTER = frozenset("CcKF")
_SUPER = str.maketrans("0123456789+-−–=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁻⁼⁽⁾")


def _anchor(seq, k):
    """Index of the normal-size character seq[k] is attached to, or None.
    seq: [(char, size, mid_y, x0, x1)] in reading order (y grows downward).
    Earlier small characters of the same run ('10' in 'Cu₁₀') are skipped."""
    ch, size, mid, x0, _x1 = seq[k][:5]
    if ch.isspace() or not size:
        return None
    j, right = k - 1, x0  # 'right': the left edge of the run so far
    while (
        j >= 0
        and not seq[j][0].isspace()
        and abs(seq[j][1] - size) <= 0.05 * size  # same size: the same run
    ):
        right = seq[j][3]
        j -= 1
    if j < 0 or seq[j][0].isspace():
        return None
    base = seq[j]
    if size >= _SMALL * base[1]:
        return None
    if not -0.2 * base[1] <= right - base[4] <= base[1]:
        return None  # not set right after it
    if abs(mid - base[2]) > base[1]:
        return None  # not on its line
    return j


def _degree_at(seq, k):
    """True if seq[k] is a degree sign printed as a raised 0 / o:
    - a '0', 'o', 'O' or 'º' right after a normal-size digit (a space
      between is allowed);
    - small, and raised (a superscript), not lowered ('L1₀' is a subscript);
    - followed by C, K or F, or a space, punctuation or the end; not a
      letter ('⁰G' standard state, 'ᵒbserved'), a digit or a decimal point
      before a digit ('1₀.₅', '5⁰.0');
    - not after a bare '10' (the exponent in '10⁰' on a log axis), unless C,
      K or F follows ('10⁰C'); never in a row of axis labels ('10¹10⁰')."""
    ch, size, mid = seq[k][:3]
    if ch not in _LOOKALIKES:
        return False
    j = k - 1
    spaced = j >= 0 and seq[j][0] == " "
    if spaced:
        j -= 1
    if j < 0 or not seq[j][0].isdigit():
        return False
    psize, pmid = seq[j][1], seq[j][2]
    if not psize or size >= _SMALL * psize or mid >= pmid:
        return False  # not small, or not raised (a subscript)
    nxt = seq[k + 1][0] if k + 1 < len(seq) else ""
    after = seq[k + 2][0] if k + 2 < len(seq) else ""
    if nxt and nxt not in _UNIT_AFTER:
        if nxt.isalnum() or "" <= nxt <= "":
            return False
        if nxt in ".," and after.isdigit():
            return False
    if _next_word(seq, k + 1) in _OTHER_UNITS:
        return False  # '0.325ᵒ nm': a footnote mark before another unit
    if not spaced:
        run, i = "", j  # the normal-size digits before it
        while i >= 0 and seq[i][0].isdigit() and seq[i][1] >= _SMALL * psize:
            run = seq[i][0] + run
            i -= 1
        if run == "10" and i >= 0 and seq[i][0].isdigit():
            return False  # '10¹10⁰': a row of log-axis labels
        if (
            run == "10"
            and nxt not in _UNIT_AFTER
            and _exponent_context(seq, i, k)
        ):
            return False  # 10⁰ as a power of ten or a log-axis label
    return True


# a unit after a raised 0 / o that is not a temperature or angle unit: the
# small character is a footnote mark, not a degree sign ('0.325ᵒ nm')
_OTHER_UNITS = frozenset(
    "nm Å A pm µm μm um mm cm m eV keV meV MeV GPa MPa kPa Pa mbar bar "
    "Torr g mg kg mol s ms min h wt at V kV mA Hz T".split()
)


def _next_word(seq, k):
    """The letters starting at seq[k] (one space before them allowed)."""
    if k < len(seq) and seq[k][0] == " ":
        k += 1
    word = ""
    while k < len(seq) and (seq[k][0].isalpha() or seq[k][0] in "Åµμ"):
        word += seq[k][0]
        k += 1
    return word


def _exponent_context(seq, i, k):
    """True if the raised character seq[k] after '10' is an exponent: a
    power of ten ('× 10⁰'), or a row of log-axis labels ('10¹10⁰', '10⁰ 10¹':
    a small digit before the '10', or another '10' with a raised character
    within the next few characters). i: the index before the '10'."""
    if i >= 0 and seq[i][0].isdigit():
        return True  # a small digit before: '10¹10⁰'
    b = i - 1 if i >= 0 and seq[i][0] == " " else i
    if b >= 0 and seq[b][0] in "×xX·*":
        return True  # '× 10⁰'
    size = seq[k - 1][1]
    for m in range(k + 1, min(len(seq) - 2, k + 12)):
        if (
            seq[m][0] == "1"
            and seq[m + 1][0] == "0"
            and seq[m + 2][1] < _SMALL * size
            and seq[m + 2][2] < seq[m + 1][2]
        ):
            return True  # '10⁰ 10¹': a row of axis labels
    return False


def _stacked(seq):
    """Indexes of small characters set above or below another small
    character at the same place ('x₃⁺', '+5.6 over −5.4'): moving both onto
    the line would interleave them, so they are left as they are."""
    out = set()
    small = [
        k for k in range(len(seq))
        if seq[k][0].strip() and k > 0 and seq[k][1] < _SMALL * max(
            (s[1] for s in seq[max(0, k - 12):k]), default=0
        )
    ]  # fmt: skip
    for a in small:
        for b in small:
            if b <= a or b - a > 24:
                continue
            (_, sa, ma, xa0, xa1), (_, _, mb, xb0, xb1) = (
                seq[a][:5],
                seq[b][:5],
            )
            overlap = min(xa1, xb1) - max(xa0, xb0)
            if (
                overlap > 0.3 * min(xa1 - xa0, xb1 - xb0)
                and abs(ma - mb) > 0.4 * sa
            ):
                out.update((a, b))
    return out


def _plan(seq, stacked=None):
    """{index: (new text, anchor index or None)} for the small characters of
    one sequence that are attached to a normal-size character. Left alone:
    a character that is not upright (rotated axis labels), a placeholder of
    several characters ('(cid:0)', an unknown glyph), stacked scripts
    (`stacked`: their indexes, found here when not given)."""
    out = {}
    stacked = _stacked(seq) if stacked is None else stacked
    for k in range(len(seq)):
        if len(seq[k]) > 5 and not seq[k][5]:
            continue  # not upright
        if len(seq[k][0]) != 1 or k in stacked:
            continue
        if _degree_at(seq, k):
            j = k - 1 if seq[k - 1][0] != " " else k - 2
            out[k] = ("°", j)
            continue
        j = _anchor(seq, k)
        if j is None:
            continue
        raised = seq[k][2] < seq[j][2]
        text = seq[k][0].translate(_SUPER) if raised else seq[k][0]
        out[k] = (text, j)
    return out


def _seq_pdfplumber(chars):
    return [
        (
            str(c.get("text", "")),
            c.get("size") or 0,
            ((c.get("top") or 0) + (c.get("bottom") or 0)) / 2,
            c.get("x0") or 0,
            c.get("x1") or 0,
            c.get("upright", True) is not False,
        )
        for c in chars
    ]


def fix_page_chars(page) -> int:
    """pdfplumber page, in place, before any text is read (pdfplumber caches
    the text): degree signs, superscripts, and small characters put back on
    their line. Returns the number of characters changed."""
    chars = page.chars
    plan = _plan(_seq_pdfplumber(chars))
    for k, (text, j) in plan.items():
        c = chars[k]
        c["text"] = text
        for key in ("top", "bottom", "doctop", "y0", "y1"):
            if key in chars[j]:
                c[key] = chars[j][key]
    return len(plan)


def _fitz_plan(page):
    """{(block, line, span, char): new text} for a PyMuPDF page (its text
    keeps small characters on their line; only their text changes)."""
    found = {}
    raw = page.get_text("rawdict")
    lines = []
    for bi, b in enumerate(raw.get("blocks", [])):
        for li, line in enumerate(b.get("lines", [])):
            upright = tuple(round(d, 3) for d in line.get("dir", (1, 0))) == (
                1,
                0,
            )
            pos, seq = [], []
            for si, s in enumerate(line.get("spans", [])):
                for ci, ch in enumerate(s.get("chars", [])):
                    x0, y0, x1, y1 = ch["bbox"]
                    pos.append((bi, li, si, ci))
                    seq.append(
                        (ch["c"], s["size"], (y0 + y1) / 2, x0, x1, upright)
                    )
            lines.append((pos, seq))
    # stacked scripts across the page: PyMuPDF puts the lower one of a
    # stacked pair on a line or block of its own
    flat_pos = [p for pos, _ in lines for p in pos]
    flat = [t for _, seq in lines for t in seq]
    stacked = {flat_pos[k] for k in _stacked(flat)}
    for pos, seq in lines:
        skip = {k for k, p in enumerate(pos) if p in stacked}
        for k, (text, _j) in _plan(seq, skip).items():
            if text != seq[k][0]:
                found[pos[k]] = text
    return found, raw


def fitz_blocks(page):
    """page.get_text('blocks') with degree signs and superscripts restored;
    the page's own result when nothing changes."""
    found, raw = _fitz_plan(page)
    blocks = page.get_text("blocks")
    if not found:
        return blocks
    out = []
    for b in blocks:
        bi = next(
            (
                i
                for i, rb in enumerate(raw["blocks"])
                if rb.get("type") == 0 and rb.get("number") == b[5]
            ),
            None,
        )
        if b[6] != 0 or bi is None or not any(p[0] == bi for p in found):
            out.append(b)
            continue
        lines = [
            "".join(
                found.get((bi, li, si, ci), ch["c"])
                for si, s in enumerate(line["spans"])
                for ci, ch in enumerate(s["chars"])
            )
            for li, line in enumerate(raw["blocks"][bi]["lines"])
        ]
        out.append((*b[:4], "\n".join(lines) + "\n", *b[5:]))
    return out


def fitz_text(page):
    """page.get_text('text') with degree signs and superscripts restored;
    the page's own result when nothing changes."""
    found, _ = _fitz_plan(page)
    if not found:
        return page.get_text("text")
    return "".join(b[4] for b in fitz_blocks(page) if b[6] == 0)
