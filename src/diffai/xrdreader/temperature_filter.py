"""Keep only the temperatures a figure's own caption/legend states.

Used by Step II (figure-level agent output) and the CIF converter. A figure
whose caption or legend gives temperatures (e.g. "heat treated at 573 K",
legend "T = 100 K") should not inherit temperatures that belong to other
figures or samples of the same paper. If the caption/legend gives none, the
values are left alone.
"""

import re

from diffai.xrdreader.condition_fields import entry_value

# a temperature unit: '°C', '° C', 'oC', '℃', 'K'; a lower-case 'c'/'k' only
# after a degree sign ('Fig. 3c' is no temperature). Digits are never
# re-read: '5000c' / '8000C' is not taken as 500 / 800 °C ('1000C' can be a
# real 1000 °C). A degree sign printed as a small raised 0 is restored from
# the PDF before the text is read (pdf_scripts.py).
_UNIT = r"\s*(?:(?:°|◦|º|˚)\s*[CcKk]|o?\s*[CK]|℃)(?![a-zA-Z])"
# a minus may be '-', '−' (U+2212) or '–' (a dash after a digit is a range:
# _FREE_NUM does not start after a digit)
_NUM = r"[-−–]?\d+(?:\.\d+)?"
# a number that is not part of a word or formula ('Ti3C2Tx', 'LiFePO4/C')
# a minus sign only after a space, bracket or the start: 'S–500 °C' and
# 'ZnO-500 °C' are labels, not -500 °C
_FREE_NUM = r"(?<![A-Za-z\d.])((?:(?<![\w.)])[-−–])?\d+(?:\.\d+)?)"
_RT = re.compile(r"room[\s-]*temp|\bRT\b|ambient temp", re.I)
# a temperature right after these words is a preparation temperature
# ('annealed at 500 °C'), not the temperature of the XRD measurement
_SYNTHESIS = re.compile(
    r"(?:anneal|calcin|sinter|grow|grown|heat|treat|prepar|synthes|deposit|"
    r"quench|fired|firing|dried|drying|aged|ageing|aging|cool)\w*\b[^.;,]*$",
    re.I,
)


def _float(text):
    return float(text.replace("−", "-").replace("–", "-"))


def _numbers_next_to_unit(text, measurement_only=False):
    """Numbers written with a temperature unit. measurement_only: leave out
    those that follow a preparation word ('annealed at 500 °C')."""
    out = set()
    for m in re.finditer(_FREE_NUM + _UNIT, text):
        # a list before it shares the unit: 'annealed at 600, 700, and
        # 800 °C' states 600, 700 and 800
        window = text[max(0, m.start() - 80) : m.start()]
        listed, before = [], window
        while True:
            lm = re.search(
                r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:°|º|˚)?\s*"
                r"(?:,\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*|\s+or\s+)$",
                before,
            )
            if not lm:
                break
            listed.append(_float(lm.group(1)))
            before = before[: lm.start()]
        # a preparation word before the list (or the number) makes all of
        # them preparation temperatures
        start = m.start() - (len(window) - len(before))
        if measurement_only and _SYNTHESIS.search(
            text[max(0, start - 50) : start]
        ):
            continue
        out.add(_float(m.group(1)))
        out.update(listed)
    return out


def _all_numbers(text):
    return {
        _float(x)
        for x in re.findall(
            r"(?<![\d.])((?:(?<![\w.)])[-−–])?\d+(?:\.\d+)?)", text
        )
    }


def figure_temperatures(caption, legend_entries, field=None):
    """(numbers, has_room_temperature) stated by the caption and legend.
    For measurement_temperature, caption temperatures of a preparation step
    ('annealed at 500 °C') are not counted: they say nothing about the
    temperature of the measurement."""
    caption = str(caption or "")
    nums = _numbers_next_to_unit(
        caption, measurement_only=field == "measurement_temperature"
    )
    rt = bool(_RT.search(caption))
    for e in legend_entries or []:
        if not isinstance(e, dict):
            e = {"label": str(e)}
        label = str(e.get("label") or "")
        temp = str(e.get("temperature") or "")
        rt = rt or bool(_RT.search(label) or _RT.search(temp))
        nums |= _all_numbers(temp)  # Step I's per-curve temperature
        if re.search(_FREE_NUM + _UNIT, label) or re.search(
            r"temperature|\bT\s*=", label, re.I
        ):
            # a legend label with a temperature: every number in it is a
            # temperature (e.g. "Temperature (°C): 200, 300"); not a label
            # that only has a 'C' in it ('LiFePO4/C')
            nums |= _all_numbers(label)
    return nums, rt


def _same(a, b):
    return any(abs(a - b - d) < 0.6 for d in (0.0, 273.15, -273.15))


def matches(value, nums, rt):
    """True if `value` names a temperature the caption/legend states.
    `value` is a {value, note, evidence} object or a plain string; only its
    value is compared (a note or quote may mention other temperatures)."""
    value = entry_value(value)
    if rt and _RT.search(value):
        return True
    return any(_same(v, n) for v in _all_numbers(value) for n in nums)


def filter_figure_temperatures(field, values, caption, legend_entries):
    """(kept, dropped) for measurement_temperature / synthesis_temperature.

    measurement_temperature: filtered when the caption/legend states any
    temperature (number or room temperature).
    synthesis_temperature: filtered only when it states a number (a caption
    saying "measured at room temperature" says nothing about annealing).
    """
    if values in (None, "", [], {}):
        values = []
    elif not isinstance(values, list):
        values = [values]
    nums, rt = figure_temperatures(caption, legend_entries, field)
    active = bool(nums) or (rt and field == "measurement_temperature")
    if not active:
        return list(values), []
    kept, dropped = [], []
    for v in values:
        (kept if matches(v, nums, rt) else dropped).append(v)
    return kept, dropped
