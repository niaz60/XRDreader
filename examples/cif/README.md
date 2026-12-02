# CIF examples

XRDreader writes its results as CIF (`--to-cif`), and reads CIF files back into
its JSON format (`--to-xjson`): files it wrote itself, and outside CIFs such as
COD entries. Neither direction calls an AI model or needs an API key.

## What is here

One folder per direction, and a round-trip test with complete crystal
structures:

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

4_cod_round_trip/        a complete crystal structure from the COD -> JSON -> CIF
  np2o5/  nife2o4/  ca2fe2o5/  mgfe2o4/  tio2_anatase/  kaolinite/
    1_input.cif            the COD entry
    2_xrdreader.json       CIF -> XRDreader JSON
    3_back_to_cif.cif      JSON -> CIF again (DDLm names)
    3_back_to_cif_DDL1.cif the same with DDL1 names (read by ASE and pymatgen)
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

Records extracted from publications rarely contain a complete crystal
structure, because publications rarely report all atom positions. To test
that a complete structure survives the conversion, `4_cod_round_trip/` takes
six structures from the Crystallography Open Database (the five compared in
Fig. 6 of the manuscript, and kaolinite), converts each into an XRDreader
record and back into CIF, and compares the structure that ASE and pymatgen
build from the original with the one they build from the CIF written back:

| COD structure | ASE: original | ASE: written back | pymatgen: original | pymatgen: written back |
|---|---|---|---|---|
| `np2o5` (COD 4109157) | Np8O20 (28 atoms) | Np8O20 (28 atoms) | Np2O5 (28 sites) | Np2O5 (28 sites) |
| `nife2o4` (COD 5910064) | Fe8Ni16O32 (56 atoms) | Fe8Ni16O32 (56 atoms) | Fe(NiO2)2 (56 sites) | Fe(NiO2)2 (56 sites) |
| `ca2fe2o5` (COD 9013469) | Ca8Fe8O20 (36 atoms) | Ca8Fe8O20 (36 atoms) | Ca2Fe2O5 (36 sites) | Ca2Fe2O5 (36 sites) |
| `mgfe2o4` (COD 9001446) | Fe24O32 (56 atoms) | Fe24O32 (56 atoms) | Mg(FeO2)2 (56 sites) | Mg(FeO2)2 (56 sites) |
| `tio2_anatase` (COD 1526931) | O8Ti4 (12 atoms) | O8Ti4 (12 atoms) | TiO2 (12 sites) | TiO2 (12 sites) |
| `kaolinite` (COD 9009234) | H8Al4O18Si4 (34 atoms) | H8Al4O18Si4 (34 atoms) | Al2Si2H4O9 (34 sites) | Al2Si2H4O9 (34 sites) |

Both programs build the same structure from the CIF written back as from the
original (formulas as each program reports them; for the mixed Mg/Fe and Ni/Fe
sites ASE keeps one element per site, pymatgen the occupancies). The space-group
setting, the symmetry operations, and the element and occupancy of each atom
site are carried from the COD entry through the XRDreader record into the CIF
written back.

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
AI model or API key; the structure comparison of `4_cod_round_trip/` also
needs ASE and pymatgen (`pip install ase pymatgen`). From the repository
root:

```bash
python examples/cif/make_examples.py
```

It also prints the round-trip checks and the structure table above. The test
`tests/test_cif_examples.py` checks that the files here are what the current
code writes and, when ASE and pymatgen are installed, that the structures
match, so after changing the converter, run it again.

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
| `4_cod_round_trip/np2o5` | T. Z. Forbes, P. C. Burns, S. Skanthakumar, L. Soderholm, *J. Am. Chem. Soc.* **129**, 2760–2761 (2007), doi:10.1021/ja069250r; COD 4109157 | COD data: public domain |
| `4_cod_round_trip/nife2o4` | R. W. G. Wyckoff, *Structure of Crystals*, 2nd ed., p. 292 (1931); COD 5910064 | COD data: public domain |
| `4_cod_round_trip/ca2fe2o5` | J. Berggren, *Acta Chem. Scand.* **25**, 3616–3624 (1971), doi:10.3891/acta.chem.scand.25-3616; COD 9013469 | COD data: public domain |
| `4_cod_round_trip/mgfe2o4` | H. St. C. O'Neill, H. Annersten, D. Virgo, *Am. Mineral.* **77**, 725–740 (1992); COD 9001446 | COD data: public domain |
| `4_cod_round_trip/tio2_anatase` | T. E. Weirich, M. Winterer, S. Seifried, H. Fuess, H. Hahn, *Ultramicroscopy* **81**, 263–270 (2000); COD 1526931 | COD data: public domain |
| `4_cod_round_trip/kaolinite` | as `cod_kaolinite` above; COD 9009234 | COD data: public domain |

The code in this repository is under the licence in `LICENSE.rst`.
