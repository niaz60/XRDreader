"""Generate ``space_groups.json``: every ITA setting with its symbols.

Usage::

    python -m diffai.xrdreader.schema.build_space_groups

Needs ``spglib`` (only to build the table; the converter reads the JSON).
For each of the 530 Hall settings the table stores the ITA number, the
short and full Hermann-Mauguin symbols, the Schoenflies symbol and the
Hall symbol, so a space group written in any of these notations can be
converted to one CIF item (_space_group.name_H-M_alt).
"""

import json
import sys
from pathlib import Path

OUT_FILE = Path(__file__).with_name("space_groups.json")


def build():
    import spglib

    settings = []
    for hall in range(1, 531):
        t = spglib.get_spacegroup_type(hall)
        settings.append({
            "hall_number": hall,
            "number": t.number,
            "short": t.international_short,
            "full": t.international_full,
            "schoenflies": t.schoenflies,
            "hall": t.hall_symbol,
            "choice": t.choice,
        })  # fmt: skip
    return {
        "provenance": {"spglib": spglib.__version__,
                       "note": "first setting of each number is the ITA "
                               "standard setting"},  # fmt: skip
        "settings": settings,
    }


def main(argv=None):
    table = build()
    OUT_FILE.write_text(json.dumps(table, indent=0) + "\n", encoding="utf-8")
    print(f"wrote {OUT_FILE.name}: {len(table['settings'])} settings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
