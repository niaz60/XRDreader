"""Deterministic check of space_group (H-M symbol) vs space_group_number.

Runs after Step III, on the final record (format v2: each field is a list of
{value, unit, note, evidence_span} objects). No LLM.

For one block (paper level or one figure):

* every space_group_number value is reduced to the number itself
  ("225 (for Fm-3m)" -> "225"; one entry per number);
* a number the PDF states is kept as reported; if it does not belong to any
  reported symbol it is kept and flagged (``space_group_check``);
* a number the PDF does not state (e.g. written by Step III from a tool
  result) is kept only if it belongs to a reported symbol, and is then marked
  ``derived`` with the symbol's quote as evidence; otherwise it is removed;
* a reported symbol with no matching number gets one derived number
  (symbol -> number only: a number never gives a symbol, because one number
  has several settings, e.g. 14 = P2_1/c, P2_1/n, P2_1/a).

A symbol that is not a valid space group (e.g. 'P6 /mmc' with a lost
subscript) is skipped: no number is derived from it and none is flagged.
"""

import re
from typing import Dict, List, Optional, Tuple

# an integer that stands alone, not part of a symbol ("-42d", "P6_3", "3m")
_NUMBER = re.compile(r"(?<![\w/.\-])(\d{1,3})(?![\w/.])")
# the end of a stated number: not part of a longer number, a decimal, an
# angle, a percentage or a range ('62°', '62.5', '62%', '62-65')
_END = r"(?!\d)(?![.,]\d)(?!\s*(?:°|%|º|deg|[-–]\s*\d))"
# words right before a number that make it a space-group number. Case
# matters: 'No.' / 'IT' are cues, 'no' / 'it' are words.
_CUE_BEFORE = (
    r"(?:space[- ]group|[Ss]pace[- ]group\s+(?:[Nn]o\.?|[Nn]umber)|"
    r"No\.?|no\.|Nr\.?|N°|#|IT\s*(?:No\.?|[Nn]umber)?|ITA|SG)"
)
# 'No.' / '#' after these words numbers something else: 'sample No. 2',
# 'Whatman No. 1', 'Ref. #2', 'JCPDS No. 36', 'Fig. 2'
_OTHER_NUMBERING = re.compile(
    r"\b(?:sample|specimen|ref|refs|reference|fig|figure|table|batch|run|"
    r"entry|card|pdf|jcpds|icdd|icsd|cod|whatman|grade|lot|cat|catalog|"
    r"eq|equation|step|test|device|film|crystal|compound)s?\.?\s*$",
    re.I,
)


def sg_number(symbol: str) -> Tuple[Optional[int], Optional[str]]:
    """H-M symbol (any setting or spelling) -> (IT number, symbol), else (None, None)."""
    from diffai.xrdreader.schema.convert_legacy import (
        lookup_other_notation,
        lookup_space_group,
        screw_brackets,
    )

    s = str(symbol or "").strip()
    if not s:
        return None, None
    # 'P2(1)/c', 'P6(3)/mmc': a screw axis in brackets is part of the
    # symbol; 'P-1 (2)', 'P2 (3)' are the symbol and its number
    s = screw_brackets(s)
    # 'Pbnm (62)', 'I-42d (I4̅2d)': the symbol, then the part in brackets
    tries = [s, s.split("(")[0].strip()] + re.findall(r"\(([^()]+)\)", s)
    for t in tries:
        if not t:
            continue
        num, std = lookup_space_group(t)
        if num:
            return num, std
        num, std, _ = lookup_other_notation(t)
        if num:
            return num, std
    return None, None


# spaces, '_', minus and bars; some PDFs write the bar as a control
# character ('Fm\x023m', 'Fm3\x05m') or as U+0D25 ('I4' U+0D25 '2d')
_SEP = r"[\s_\-−¯̄̅‾" r"\x00-\x08\x0e-\x1fഥ]*"


def symbol_in_pdf(symbol: str, text: str) -> bool:
    """True if the symbol is written in the PDF as a whole symbol: spacing,
    subscripts and bars may differ ('Fd-3m' = 'Fd-3 m', 'P63mc' = 'P6₃mc'),
    but it must not be the start of a longer symbol ('P6' in 'P6 =mmc' or
    'P6 /mmc' is not P6) or a different one ('P6_3' is not in '... P61 ...').
    """
    import unicodedata

    from diffai.xrdreader.schema.convert_legacy import screw_brackets

    s = unicodedata.normalize("NFKC", str(symbol or ""))
    s = screw_brackets(s, sep="").split("(")[0]
    # a setting suffix (':H', ':R', ':1', ':2') is not part of the match
    s = re.sub(r"\s*:\s*[A-Za-z0-9]{1,2}\s*$", "", s)
    key = re.sub(r"[^A-Za-z0-9/]", "", s)
    if not key:
        return False
    want, _ = sg_number(s)
    for m in re.finditer(_symbol_pattern(key), _pdf_symbols(text)):
        # bars count: 'R3c' (161) in the PDF is not 'R-3c' (167). A form
        # that is no space group with its bars ('Fm3m', bar lost) still counts
        got, _ = sg_number(_with_bars(m.group(0)))
        if want and got and got != want:
            continue
        return True
    return False


def _with_bars(found: str) -> str:
    """A symbol as found in the PDF with its bars written as '-': control
    characters / U+0D25 next to a digit are a lost bar on that digit."""
    t = re.sub(r"(\d)[\x00-\x08\x0e-\x1fഥ]", r"-\1", found)
    return re.sub(r"[\x00-\x08\x0e-\x1fഥ](\d)", r"-\1", t)


def _pdf_symbols(text) -> str:
    """PDF text with screw axes in brackets written plainly ('P2(1)/c' ->
    'P21/c')."""
    import unicodedata

    from diffai.xrdreader.schema.convert_legacy import screw_brackets

    return screw_brackets(unicodedata.normalize("NFKC", str(text or "")), "")


def _symbol_pattern(key: str) -> str:
    """Regex for a symbol key ('P21/c') in PDF text. Spaces, bars and
    underscores may sit between its characters, but not white space between
    a digit and '/' : 'P2 /c' is 'P2₁/c' with the subscript lost, not P2/c."""
    parts = []
    for i, c in enumerate(key):
        if i:
            sep = _SEP
            if key[i - 1].isdigit() and c == "/":
                sep = r"[_\-−¯̄̅‾]*"
            parts.append(sep)
        parts.append(re.escape(c))
    body = "".join(parts)
    return rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])(?!\s*[/=])"


def numbers_in(value) -> List[int]:
    """Space-group numbers in a value: '225 (for Fm-3m)' -> [225],
    'I-42d = 122; P6_3 = 173' -> [122, 173], "{'Fm-3m': 225}" -> [225]."""
    out = []
    v = str(value or "")
    for m in _NUMBER.finditer(v):
        # 'origin choice 2', 'setting 1', 'Z = 4' are not space groups
        if re.search(
            r"(?:choice|setting|origin|cell|Z)\s*[:=]?\s*$",
            v[: m.start()],
            re.I,
        ):
            continue
        n = int(m.group(1))
        if 1 <= n <= 230 and n not in out:
            out.append(n)
    return out


def stated_in_pdf(n: int, text: str, symbols=()) -> bool:
    """True if the PDF text gives number n as a space-group number: n stands
    alone near 'space group', 'No.', '#', ... or near a reported symbol."""
    from diffai.xrdreader.schema.convert_legacy import screw_brackets

    flat = " ".join(_pdf_symbols(text).split())
    num = rf"(?<!\d)(?<!\d[.,]){n}{_END}"
    for m in re.finditer(rf"({_CUE_BEFORE})\s*[:=(]?\s*{num}", flat):
        # 'sample No. 2', 'Ref. #2' number something else
        if not re.search(
            r"group", m.group(1), re.I
        ) and _OTHER_NUMBERING.search(
            flat[max(0, m.start() - 25) : m.start()]
        ):
            continue
        return True
    # 'Pnma (No. 62)', 'Pnma (no. 62)', 'Pnma (62)', 'Pnma, No. 62',
    # 'Pnma, 62', and the number first: '62 (Pnma)'
    for sym in symbols:
        s = screw_brackets(str(sym or ""), sep="")
        key = re.sub(r"[^A-Za-z0-9/]", "", s.split("(")[0])
        if not key:
            continue
        pat = _symbol_pattern(key)
        after = r"\s*[(\[,]\s*(?:(?:No|no|Nr|N°)\.?\s*|#\s*)?"
        if re.search(pat + after + num, flat):
            return True
        if re.search(num + r"\s*[(\[]\s*" + pat + r"\s*[)\]]", flat):
            return True
    return False


def _entries(raw) -> List[Dict]:
    if isinstance(raw, list):
        return [e for e in raw if isinstance(e, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def check_block(
    block: Dict, pdf_text: str, fallback_symbols: Optional[List[Dict]] = None
) -> List[str]:
    """Check and fix one block in place. Returns a log of what was done.

    fallback_symbols: the paper-level space_group entries, used when the block
    has a number but no symbol of its own.
    """
    log: List[str] = []
    sym_entries = _entries(block.get("space_group"))
    # the paper's symbols stand in only for a block that has a number but no
    # symbol, and only to check that number: no new number is added from them
    # (the figure may show another material)
    inherited = False
    if (
        not sym_entries
        and fallback_symbols
        and _entries(block.get("space_group_number"))
    ):
        sym_entries = _entries(fallback_symbols)
        inherited = True
    symbols = []  # (number, symbol as reported, its quote)
    for e in sym_entries:
        num, _ = sg_number(e.get("value"))
        if num:
            symbols.append(
                (num, str(e.get("value")), e.get("evidence_span", ""))
            )
        elif str(e.get("value") or "").strip():
            log.append(
                f"symbol {e.get('value')!r} not a valid space group: skipped"
            )
    by_num = {}  # every valid symbol: used to flag a mismatch
    for num, sym, quote in symbols:
        by_num.setdefault(num, (sym, quote))
    raw_syms = [sym for _, sym, _ in symbols]
    # only a symbol written as such in the PDF may give a derived number
    # (not one the LLM misread, e.g. 'P6_3' for the paper's 'P61', or one
    # cut short, e.g. 'P6' from 'P6 =mmc')
    derivable = {}
    for num, sym, quote in symbols:
        if symbol_in_pdf(sym, pdf_text):
            derivable.setdefault(num, (sym, quote))
        else:
            log.append(
                f"symbol {sym!r} not found as such in the PDF: no number derived from it"
            )

    new_entries: List[Dict] = []
    for e in _entries(block.get("space_group_number")):
        nums = numbers_in(e.get("value"))
        if not nums:
            log.append(f"removed {e.get('value')!r}: no space-group number")
            continue
        for n in nums:
            ent = {
                k: e.get(k, "")
                for k in ("value", "unit", "note", "evidence_span")
            }
            if "evidence_found" in e:  # set by the evidence check before
                ent["evidence_found"] = e["evidence_found"]
            ent["value"] = str(n)
            ent["unit"] = ""
            stated = stated_in_pdf(n, pdf_text, raw_syms)
            if stated:
                if inherited and n not in by_num:
                    # the paper-level symbols may be of another material
                    # (e.g. a substrate figure): not a mismatch
                    log.append(
                        f"{n}: stated in the PDF; the figure has no symbol "
                        "of its own (not checked against the paper's)"
                    )
                elif by_num and n not in by_num:
                    expect = "; ".join(
                        f"{s} is No. {k}" for k, (s, _) in by_num.items()
                    )
                    ent["space_group_check"] = f"MISMATCH: {expect}, not {n}"
                    log.append(
                        f"{n}: stated in the PDF but no reported symbol has it ({expect})"
                    )
                else:
                    log.append(
                        f"{n}: stated in the PDF"
                        + (" and matches the symbol" if by_num else "")
                    )
                new_entries.append(ent)
            elif n in derivable:
                sym, quote = derivable[n]
                ent["note"] = (
                    f"derived from space group {sym} (not stated in the paper)"
                )
                ent["evidence_span"] = quote
                ent["derived"] = True
                log.append(f"{n}: not stated in the PDF; derived from {sym}")
                new_entries.append(ent)
            else:
                why = (
                    "does not belong to " + ", ".join(raw_syms)
                    if by_num and n not in by_num
                    else "no symbol in the PDF to derive it from"
                )
                log.append(f"removed {n}: not stated in the PDF and {why}")
    # deduplicate (same number twice)
    seen, deduped = set(), []
    for ent in new_entries:
        if ent["value"] in seen:
            continue
        seen.add(ent["value"])
        deduped.append(ent)
    new_entries = deduped

    # a reported symbol without its number: derive it
    have = {int(e["value"]) for e in new_entries}
    for num, (sym, quote) in () if inherited else derivable.items():
        if num in have:
            continue
        if stated_in_pdf(num, pdf_text, raw_syms):
            # the paper does give it; Step III only left it out
            new_entries.append(
                {
                    "value": str(num),
                    "unit": "",
                    "note": "",
                    "evidence_span": quote,
                }
            )
            log.append(f"{num}: added, stated in the PDF next to {sym}")
            continue
        new_entries.append(
            {
                "value": str(num),
                "unit": "",
                "note": f"derived from space group {sym} (not stated in the paper)",
                "evidence_span": quote,
                "derived": True,
            }
        )
        log.append(f"{num}: added, derived from {sym}")

    if new_entries or block.get("space_group_number"):
        block["space_group_number"] = new_entries
    return log
