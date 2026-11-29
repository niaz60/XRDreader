"""Generate ``nexus_fields.json`` from the NeXus base-class definitions.

Usage::

    python -m diffai.xrdreader.schema.build_nexus_fields BASE_CLASSES_DIR

``BASE_CLASSES_DIR`` is the ``base_classes`` folder of the released NeXus
definitions (https://github.com/nexusformat/definitions, tag v2026.01).
Only the generated JSON (field names, types, units, enumerations and
documentation) is shipped; the NXDL files themselves are not.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

OUT_FILE = Path(__file__).with_name("nexus_fields.json")
NS = {"nx": "http://definition.nexusformat.org/nxdl/3.1"}
SOURCE = "https://github.com/nexusformat/definitions (tag v2026.01)"
VERSION = "v2026.01"


def _doc(el):
    d = el.find("nx:doc", NS)
    return " ".join((d.text or "").split()) if d is not None else ""


def _enum(el):
    e = el.find("nx:enumeration", NS)
    if e is None:
        return None
    return [i.get("value") for i in e.findall("nx:item", NS)]


def _fields(el, prefix=""):
    """Fields (and their attributes) defined directly in el and in
    nested groups."""
    out = {}
    for f in el.findall("nx:field", NS):
        name = prefix + f.get("name")
        entry = {
            "type": f.get("type", "NX_CHAR"),
            "units": f.get("units"),
            "doc": _doc(f),
        }
        enum = _enum(f)
        if enum:
            entry["enumeration"] = enum
        dims = f.find("nx:dimensions", NS)
        if dims is not None:
            entry["rank"] = dims.get("rank")
        out[name] = {k: v for k, v in entry.items() if v not in (None, "")}
    for g in el.findall("nx:group", NS):
        gname = g.get("name") or g.get("type", "").upper()[2:]
        out.update(_fields(g, prefix + gname + "/"))
    return out


def build(base_dir):
    base_dir = Path(base_dir)
    raw = {}
    for f in sorted(base_dir.glob("*.nxdl.xml")):
        root = ET.parse(f).getroot()
        raw[root.get("name")] = {
            "extends": root.get("extends"),
            "doc": _doc(root),
            "fields": _fields(root),
            "groups": sorted(
                {g.get("type") for g in root.findall("nx:group", NS)}
            ),
        }

    def inherited(cls, seen=()):
        info = raw.get(cls)
        if not info or cls in seen:
            return {}
        parent = info["extends"]
        fields = {}
        if parent and parent != "NXobject":
            for k, v in inherited(parent, seen + (cls,)).items():
                fields[k] = {
                    **v,
                    "inherited_from": v.get("inherited_from", parent),
                }
        fields.update(info["fields"])
        return fields

    classes, index = {}, {}
    for cls, info in raw.items():
        fields = inherited(cls)
        classes[cls] = {
            "extends": info["extends"],
            "doc": info["doc"],
            "groups": info["groups"],
            "fields": fields,
        }
        for fname in fields:
            index[f"{cls}/{fname}".lower()] = f"{cls}/{fname}"
    return {
        "provenance": {
            "nexus_definitions": {
                "version": VERSION,
                "source": SOURCE,
                "license": "LGPL-3.0",
            }
        },
        "classes": classes,
        "path_index": dict(sorted(index.items())),
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    data = build(argv[0])
    OUT_FILE.write_text(
        json.dumps(data, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    n = sum(len(c["fields"]) for c in data["classes"].values())
    print(
        f"wrote {OUT_FILE.name}: {len(data['classes'])} classes, "
        f"{n} fields"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
