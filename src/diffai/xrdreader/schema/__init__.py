"""CIF-aligned schema for XRDreader records.

The schema has one field per CIF/pdCIF data item. Field names are the CIF
data names without the leading underscore, with every non-alphanumeric
character replaced by an underscore (``_cell.length_a`` -> ``cell_length_a``).
Definitions, types, units and enumerations are taken unchanged from the IUCr
dictionaries (see ``cif_fields.json`` for the exact versions).
"""

import json
from functools import lru_cache
from pathlib import Path

CIF_FIELDS_FILE = Path(__file__).with_name("cif_fields.json")
NEXUS_FIELDS_FILE = Path(__file__).with_name("nexus_fields.json")
FIELD_MAP_FILE = Path(__file__).with_name("field_map.json")


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def load_cif_fields():
    """Return the generated schema: {"provenance": ..., "fields": {...}}."""
    return _load(CIF_FIELDS_FILE)


@lru_cache(maxsize=1)
def load_nexus_fields():
    """Return the generated NeXus base-class fields."""
    return _load(NEXUS_FIELDS_FILE)


@lru_cache(maxsize=1)
def load_field_map():
    """Return the mapping of extracted fields to CIF and NeXus."""
    return _load(FIELD_MAP_FILE)


def nexus_path_exists(path):
    """True if a mapped NeXus path (e.g. 'NXsample/unit_cell_abc[0]' or
    'NXsample_component') exists in the NeXus definitions."""
    base = path.split("[")[0]
    data = load_nexus_fields()
    if "/" not in base:
        return base in data["classes"]
    return base.lower() in data["path_index"]


def field_for_cif_name(cif_name):
    """Return the schema field name for a CIF data name (or alias)."""
    index = load_cif_fields()["name_index"]
    return index.get(cif_name.lower())
