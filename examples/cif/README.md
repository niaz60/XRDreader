# CIF examples

XRDreader writes its results as CIF (`--to-cif`), and reads CIF files back into
its JSON format (`--to-xjson`): files it wrote itself, and outside CIFs such as
COD entries. Neither direction calls an AI model or needs an API key.

## Try it

From the repository root:

```bash
# CIF -> XRDreader JSON (writes <name>.json and <name>__cif_import_log.json to out/)
diffai-xrdreader --to-xjson examples/cif/inputs/zno_zro2.cif examples/cif/inputs/cod_kaolinite.cif -o out

# XRDreader results -> CIF: every final JSON under a run folder, into <run>/cif/
diffai-xrdreader --to-cif xrdreader_output/<run>
```

A normal run writes the CIFs itself, into `<run>/cif/`, when it finishes
(`--no-cif` turns this off).

## What is here

| example | input | shows |
|---|---|---|
| `cod_kaolinite` | COD 9009234 | an outside CIF: no figures, every value at the paper level; items with no XRDreader field are listed in the import log (`cif_unmapped`) |
| `zno_zro2` | written by XRDreader | one figure with four curves (samples calcined at different temperatures): a figure block plus one block per curve |
| `cu10sn3` | written by XRDreader | four figures with up to six phases each, every phase block linked to its figure |
| `nbse2` | written by XRDreader | three figures; synchrotron and in-house measurements |

Each example folder holds:

```
1_input.cif         the CIF
2_converted.json    CIF -> XRDreader JSON
2_import_log.json   where each value came from; CIF items with no XRDreader field
3_back_to_cif.cif   JSON -> CIF again
```

`results.md` lists the checks: for each CIF written by XRDreader, no value is
lost on the way back, and a second round trip gives the same file. The test
`tests/test_cif_examples.py` repeats these checks, and also checks that the
files here are what the current code writes. After changing the converter,
rebuild them with:

```bash
python examples/cif/make_examples.py
```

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
