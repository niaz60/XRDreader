# CIF examples

XRDreader writes its results as CIF (`--to-cif`), and reads CIF files back into
its JSON format (`--to-xjson`): files it wrote itself, and outside CIFs such as
COD entries. Neither direction calls an AI model or needs an API key.

## What is here

One folder per direction:

```
1_cif_to_xrdreader/      an outside CIF -> XRDreader JSON   (--to-xjson)
  cod_kaolinite/
    input.cif              the CIF (COD 9009234)
    xrdreader.json         the result
    import_log.json        where each value came from; CIF items with no
                           XRDreader field (cif_unmapped)

2_xrdreader_to_cif/      an XRDreader record -> CIF          (--to-cif)
  zno_zro2/  nbse2/  cu10sn3/
    input.json             the record, from the Zenodo deposit (v2.0.0)
    output.cif             the result

3_cif_xrdreader_cif/     a CIF written by XRDreader -> JSON -> CIF again
  zno_zro2/  nbse2/  cu10sn3/
    1_input.cif            the CIF: output.cif of 2_xrdreader_to_cif/
    2_xrdreader.json       CIF -> XRDreader JSON
    3_back_to_cif.cif      JSON -> CIF again
```

| example | shows |
|---|---|
| `cod_kaolinite` | an outside CIF: no figures, every value at the paper level; items with no XRDreader field are listed in the import log |
| `zno_zro2` | one figure (Fig. 3) and its phases ((ZnO)0.5 (ZrO2)0.5, ZnO, ZrO2): a figure block plus one block per phase, linked to the figure |
| `cu10sn3` | four figures (Figs. 3–6) with up to eight phase blocks each, every phase block linked to its figure |
| `nbse2` | three figures (Fig. 1, Fig. 2 and the supplementary Fig. 1) of synchrotron data |

Folders 2 and 3 show the same three records, from the Zenodo deposit: the
CIF written in `2_xrdreader_to_cif/` is the input of `3_cif_xrdreader_cif/`.
In `3_cif_xrdreader_cif/`, no value is lost on the way back, and a second
round trip gives the same file.

## Try it

From the repository root:

```bash
# CIF -> XRDreader JSON (writes <name>.json and <name>__cif_import_log.json to out/)
diffai-xrdreader --to-xjson examples/cif/1_cif_to_xrdreader/cod_kaolinite/input.cif -o out

# XRDreader results -> CIF: every final JSON under a run folder, into <run>/cif/
diffai-xrdreader --to-cif xrdreader_output/<run>
```

A normal run writes the CIFs itself, into `<run>/cif/`, when it finishes
(`--no-cif` turns this off).

## Reproducing these files

`make_examples.py` reproduces every file shown here from the inputs
(`input.cif`, `input.json`, `1_input.cif`) with the current code. It needs no
AI model or API key. From the repository root:

```bash
python examples/cif/make_examples.py
```

It also prints the round-trip checks. The test `tests/test_cif_examples.py`
checks that the files here are what the current code writes, so after
changing the converter, run it again.

## How a CIF is read

- **An outside CIF** (COD, ICSD, ...): each data block becomes one document.
  All values go to `methods`, `figures` stays empty, and each value's evidence
  is the CIF line it came from.
- **A CIF written by XRDreader** (it declares `cif_xrdreader.dic`): one document.
  - Each pattern block becomes a figure, and each phase block goes to its
    figure (`_structure.diffrn_id`).
  - The curve blocks of a split figure join their figure
    (`_xrdreader_figure.curve_of`).
  - The paper's wording, quote and note come back for each value, e.g.
    `30 °C (room temperature)` rather than the CIF's `303.15` K.

## Sources and licences

The XRDreader CIFs contain short quotes and figure captions from the papers
they were extracted from. These examples use only openly licensed sources; the
files derived from each source are under that source's licence:

| example | source | licence |
|---|---|---|
| `cod_kaolinite` | D. L. Bish, *Clays and Clay Minerals* **41**, 738–744 (1993), doi:10.1346/CCMN.1993.0410613; entry 9009234 of the Crystallography Open Database | COD data: public domain |
| `zno_zro2` | I. H. Midala, M. Buba, U. Abdul-Lateef, "X-ray diffraction (XRD) analysis of zinc oxide (ZnO)0.5 zirconia oxide (ZrO2)0.5 nanoparticles for solar cell application", *Int. J. Modeling and Applied Science Research* (2025), doi:10.70382/caijmasr.v7i9.003 | CC BY 4.0 |
| `cu10sn3` | C. Wieser, W. Hügel, S. Martin, J. Freudenberger, A. Leineweber, "Stabilization of the ζ-Cu10Sn3 phase by Ni at soldering-relevant temperatures", *J. Electron. Mater.* **49**, 3609–3623 (2020), doi:10.1007/s11664-020-08036-7 | CC BY 4.0 |
| `nbse2` | T. Ueda et al., "Emergent cooperative superstructures via order-disorder kinetics in molecule-intercalated NbSe2", arXiv:2601.07216 | CC BY-SA 4.0 |

The code in this repository is under the licence in `LICENSE.rst`.
