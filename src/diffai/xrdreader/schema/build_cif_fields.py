"""Generate ``cif_fields.json`` from the IUCr DDLm dictionaries.

Usage::

    python -m diffai.xrdreader.schema.build_cif_fields DICT_DIR

``DICT_DIR`` must contain the released dictionary files::

    cif_core.dic    CifCore     (COMCIFS/cif_core, tag v3.3.0)
    cif_core_multiblock.dic
                    multi-block linking items imported by CIF_PD
                    (COMCIFS/cif_core_multiblock, tag v1.1.0)
    cif_pd.dic      CIF_PD      (COMCIFS/Powder_Dictionary, tag v2.5.0)
    templ_attr.cif  attribute templates   (COMCIFS/Attribute_Templates)
    templ_enum.cif  enumeration templates (COMCIFS/Enumeration_Templates)

The dictionaries are not shipped with the package; only the generated
JSON is. Rerun this script when a new dictionary release is adopted.
"""

import json
import re
import sys
from pathlib import Path

OUT_FILE = Path(__file__).with_name("cif_fields.json")
SOURCES = {
    "cif_core.dic": "https://github.com/COMCIFS/cif_core (tag v3.3.0)",
    "cif_core_multiblock.dic": "https://github.com/COMCIFS/"
    "cif_core_multiblock (tag v1.1.0)",
    # the IUCr site serves the latest release only (2.5.1 since 2026-11-20)
    "cif_pd.dic": "https://github.com/COMCIFS/Powder_Dictionary (tag v2.5.0)",
    "templ_attr.cif": "https://github.com/COMCIFS/Attribute_Templates "
    "(tag v2.0.0)",
    "templ_enum.cif": "https://github.com/COMCIFS/Enumeration_Templates "
    "(tag v1.4.9)",
}

# --------------------------------------------------------------------------
# Minimal tokenizer for the DDLm dictionary files (CIF2 syntax subset)
# --------------------------------------------------------------------------


def _tokens(text):
    """Yield CIF tokens: semicolon fields, quoted strings, [..], {..},
    words."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "#":
            i = text.find("\n", i)
            i = n if i < 0 else i
            continue
        if c.isspace():
            if c == "\n" and i + 1 < n and text[i + 1] == ";":
                end = text.find("\n;", i + 2)
                end = n if end < 0 else end
                yield ("text", text[i + 2 : end])
                i = end + 2
                continue
            i += 1
            continue
        if c in "[{":
            close = {"[": "]", "{": "}"}[c]
            depth, j = 0, i
            while j < n:
                if text[j] in "'\"":
                    q = text[j]
                    j = text.find(q, j + 1)
                    j = n if j < 0 else j
                elif text[j] == c:
                    depth += 1
                elif text[j] == close:
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            yield ("list", text[i : j + 1])
            i = j + 1
            continue
        if text.startswith("'''", i) or text.startswith('"""', i):
            q = text[i : i + 3]
            end = text.find(q, i + 3)
            yield ("str", text[i + 3 : end])
            i = end + 3
            continue
        if c in "'\"":
            end = i + 1
            while True:
                end = text.find(c, end)
                if end < 0 or end + 1 >= n or text[end + 1].isspace():
                    break
                end += 1
            end = n if end < 0 else end
            yield ("str", text[i + 1 : end])
            i = end + 1
            continue
        j = i
        while j < n and not text[j].isspace():
            j += 1
        yield ("word", text[i:j])
        i = j


def _parse_frames(text):
    """Return {frame_name: {tag: value | [values]}} for every save frame.

    Values in loops are collected as lists, keyed by their tag.
    """
    frames, current, name = {}, None, None
    toks = list(_tokens(text))
    k = 0
    while k < len(toks):
        kind, val = toks[k]
        if kind == "word" and val.lower().startswith("save_"):
            if val.lower() == "save_":
                if name is not None:
                    frames[name] = current
                name, current = None, None
            else:
                name, current = val[5:].lower(), {}
            k += 1
            continue
        if current is None:
            k += 1
            continue
        if kind == "word" and val.lower() == "loop_":
            tags = []
            k += 1
            while (
                k < len(toks)
                and toks[k][0] == "word"
                and toks[k][1].startswith("_")
            ):
                tags.append(toks[k][1].lower())
                k += 1
            rows = []
            while k < len(toks):
                kind2, val2 = toks[k]
                if kind2 == "word" and (
                    val2.startswith("_")
                    or val2.lower() in ("loop_",)
                    or val2.lower().startswith("save_")
                ):
                    break
                rows.append(val2)
                k += 1
            for t_i, tag in enumerate(tags):
                current[tag] = rows[t_i :: len(tags)] if tags else []
            continue
        if kind == "word" and val.startswith("_"):
            if k + 1 < len(toks):
                current[val.lower()] = toks[k + 1][1]
                k += 2
                continue
        k += 1
    return frames


# --------------------------------------------------------------------------
# Schema construction
# --------------------------------------------------------------------------

ATTRS = {
    "_description.text": "description",
    "_name.category_id": "category",
    "_name.object_id": "object",
    "_type.purpose": "purpose",
    "_type.source": "source",
    "_type.container": "container",
    "_type.contents": "contents",
    "_type.dimension": "dimension",
    "_units.code": "units",
    "_enumeration.range": "range",
    "_enumeration.default": "default",
}


def _imports(frame):
    """Return [(file, save)] from an _import.get value."""
    raw = frame.get("_import.get", "")
    if not isinstance(raw, str):
        return []
    files = re.findall(r"'file'\s*:\s*'?([^\s']+)'?", raw)
    saves = re.findall(r"'save'\s*:\s*'?([\w.-]+)'?", raw)
    # released dictionaries cite the templates by DOI, e.g.
    # https://doi.org/10.1107/cifdic_attr_2.0.0 -> templ_attr.cif
    files = [
        (
            "templ_attr.cif"
            if "attr" in f
            else "templ_enum.cif" if "enum" in f else f
        )
        for f in files
    ]
    return list(zip(files, saves))


def _resolve(frame, templates):
    """Merge template attributes into a frame (local attributes win)."""
    merged = {}
    for fname, save in _imports(frame):
        tframe = templates.get(fname, {}).get(save.lower(), {})
        merged.update(_resolve(tframe, templates))
    merged.update({k: v for k, v in frame.items() if k != "_import.get"})
    return merged


def field_name(cif_name):
    """CIF data name -> schema field name."""
    return re.sub(r"[^0-9a-z]+", "_", cif_name.lower()).strip("_")


def _clean(text):
    if not isinstance(text, str):
        return text
    return " ".join(text.split())


def _version(text):
    v = re.search(r"_dictionary\.version\s+(\S+)", text)
    d = re.search(r"_dictionary\.date\s+(\S+)", text)
    t = re.search(r"_dictionary\.title\s+(\S+)", text)
    return {
        "title": t.group(1) if t else None,
        "version": v.group(1) if v else None,
        "date": d.group(1) if d else None,
    }


def build(dict_dir):
    dict_dir = Path(dict_dir)
    texts = {f: (dict_dir / f).read_text(encoding="utf-8") for f in SOURCES}
    templates = {
        "templ_attr.cif": _parse_frames(texts["templ_attr.cif"]),
        "templ_enum.cif": _parse_frames(texts["templ_enum.cif"]),
    }
    fields, categories, index = {}, {}, {}
    for dic in ("cif_core.dic", "cif_core_multiblock.dic", "cif_pd.dic"):
        frames = _parse_frames(texts[dic])
        for frame in frames.values():
            frame = _resolve(frame, templates)
            def_id = frame.get("_definition.id")
            if not isinstance(def_id, str):
                continue
            scope = str(frame.get("_definition.scope", "")).lower()
            if scope == "category" or "." not in def_id:
                categories[def_id.lower()] = {
                    "class": frame.get("_definition.class"),
                    "description": _clean(frame.get("_description.text")),
                    "dictionary": dic,
                }
                continue
            name = field_name(def_id)
            aliases = frame.get("_alias.definition_id", [])
            aliases = [aliases] if isinstance(aliases, str) else aliases
            dep = frame.get("_alias.deprecation_date", [])
            dep = [dep] if isinstance(dep, str) else dep
            entry = {
                "cif_name": def_id,
                "aliases": aliases,
                "deprecated_aliases": [
                    a for a, d in zip(aliases, dep) if d not in (".", "?")
                ],
                "dictionary": dic,
            }
            for tag, key in ATTRS.items():
                if tag in frame:
                    entry[key] = _clean(frame[tag])
            states = frame.get("_enumeration_set.state")
            if states:
                entry["enumeration"] = (
                    [states] if isinstance(states, str) else states
                )
            if name in fields:
                old = fields[name]
                if old["cif_name"].lower() != def_id.lower():
                    raise ValueError(
                        f"field name collision: {name} "
                        f"({old['cif_name']} vs {def_id})"
                    )
                # same item defined in both dictionaries: keep the later
                # (pdCIF) definition, record both sources and all aliases
                entry["dictionary"] = f"{old['dictionary']}, {dic}"
                entry["aliases"] = sorted(
                    set(old["aliases"]) | set(entry["aliases"])
                )
            fields[name] = entry
            for n in [def_id, *aliases]:
                index[n.lower()] = name
    for f in fields.values():
        cat = categories.get(str(f.get("category", "")).lower(), {})
        f["category_class"] = cat.get("class")
    return {
        "provenance": {
            f: {**_version(texts[f]), "source": src}
            for f, src in SOURCES.items()
        },
        "naming_rule": "field = CIF data name, lower case, leading "
        "underscore removed, non-alphanumerics replaced by '_'",
        "fields": dict(sorted(fields.items())),
        "categories": dict(sorted(categories.items())),
        "name_index": dict(sorted(index.items())),
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    schema = build(argv[0])
    OUT_FILE.write_text(
        json.dumps(schema, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"wrote {OUT_FILE.name}: {len(schema['fields'])} fields, "
        f"{len(schema['categories'])} categories"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
