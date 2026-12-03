=============
Release notes
=============

.. current developments

2.0.0
=====

**Added:**

* ``--to-cif DIR``: write the results of an earlier run as CIF files (into
  ``DIR/cif/``, or ``-o DIR``). It also takes a single XRDreader JSON file,
  such as one written by ``--to-xjson``. No API calls.
* ``--to-xjson CIF ...``: read CIF files (COD, ICSD, or written by XRDreader)
  into the XRDreader JSON format, with an import log listing the CIF items
  that have no XRDreader field. No API calls.
* ``--cif``: also write the results as CIF files into ``cif/`` in the run
  folder when the run finishes (or ``WRITE_RUN_CIF=true``). Off by default:
  the results are the JSON files.
* ``examples/cif/``: converted examples in both directions (a COD entry and
  three CIFs written by XRDreader from openly licensed papers), a round trip
  of six complete COD crystal structures (CIF -> XRDreader -> CIF) for which
  ASE and pymatgen build the same structure as from the original, the script
  that builds them, and a test that checks they are current, that the round
  trip loses nothing, and that the structures match.
* A query tool for XRDreader records. ``python -m diffai.xrdreader.query_xrdreader``
  searches the validated XRD figure records of your runs, or of the published
  Zenodo deposit, by material, space group, crystal structure, radiation,
  sample form or any text. The matches are printed as a fixed-width table
  (``--width``) or one block per record (``--list``), with units and, with
  ``--evidence``, the quote behind each value; they can be saved as CSV
  (``--save-csv``) or Excel (``--save-xlsx``), and the whole database with
  ``--export-db``. The file needs only Python and pandas (and openpyxl for
  Excel), so it can also be copied next to the data and run on its own.
* ``news/update-changelog.py``: merges the ``news/*.rst`` entries into
  ``CHANGELOG.rst`` for a release (``python news/update-changelog.py
  X.Y.Z``), the same script the scikit-package release workflow runs.
* Nine sample and measurement-condition fields in Step II, each written to one
  CIF item:
  - ``measurement_temperature`` (temperature at which the XRD data were
  collected) -> ``_diffrn.ambient_temperature``
  - ``synthesis_temperature`` (preparation temperature with its step, e.g.
  annealing) -> ``_pd_prep.temperature``
  - ``sample_form`` (powder, thin film, single crystal, ...) ->
  ``_xrdreader_sample.form`` (XRDreader item: no IUCr item means sample form)
  - ``measurement_pressure`` -> ``_diffrn.ambient_pressure`` (kPa)
  - ``measurement_atmosphere`` -> ``_diffrn.ambient_environment``
  - ``diffraction_geometry`` -> ``_pd_instr.geometry``
  - ``diffractometer`` (laboratory) -> ``_diffrn_measurement.device_make``
  - ``facility`` (synchrotron) -> ``_diffrn_source.facility``
  - ``beamline`` -> ``_diffrn_source.beamline``
* ``sample_form`` values are one term each: ``powder``, ``thin film``,
  ``single crystal``, ``bulk polycrystalline``, ``nanoparticles`` or ``other``
  (keyword match only; e.g. 'crystal' or 'pellet' is ``other``, never guessed).
  The paper's wording is kept in ``as_reported`` and the evidence quote.
* Field definitions live in ``condition_fields.py`` (shared by Step II, Step III
  and the CIF converter). Quotes not found in the PDF are flagged
  ``"evidence_found": false``.
* ``other_measurements``: structural values the paper reports from a technique
  other than X-ray or neutron diffraction (RHEED, LEED, SAED, TEM, STM, Raman,
  ...), as ``{"quantity", "value", "unit", "method", "note", "evidence_span"}``
  plus ``method_class`` (surface_diffraction, electron_diffraction, imaging,
  spectroscopy, other), which is set by code from ``method``. Step II writes
  them, and Step III moves such values out of the XRD fields into this list.
  Only values measured in this work are kept (no substrate, literature or DFT
  values). In the CIF they go to the loop ``_xrdreader_other_measurement``,
  never to ``_cell`` or other standard items; ``from_cif.py`` reads them back.
* Space-group check (``space_group_check.py``, after Step III): the symbol and
  the IT number are compared. A number that does not match the symbol is
  flagged, and a number the paper does not state but that follows from the
  reported symbol is marked ``"derived": true``. In the CIF a derived number
  carries the comment ``# derived from the space-group symbol``, and
  ``_xrdreader_source_evidence.derived`` is ``yes``.
* ``cif_xrdreader.dic`` 0.3.0: adds ``_xrdreader_source_evidence.derived`` and
  the ``XRDREADER_OTHER_MEASUREMENT`` category. The dictionary is now installed
  with the package.
* ``from_cif.py``: reads a CIF file (DDL1 or DDLm names) into an XRDreader
  document with the same keys as ``04_phase3_validated_FINAL.json``, the
  reverse of the CIF export; every item of the mapping tables (Table 1 and
  Table 2) goes back to its XRDreader field. A CIF written by XRDreader is read
  back into its figures (figure, legend, linked phase blocks); any other CIF
  (COD, ICSD, ...) has no figure, so its values go to the document level.
  Evidence (the CIF item each value came from) and items with no XRDreader
  field are written to ``<output>__cif_import_log.json``. Round trips
  (XRDreader document -> CIF -> document) are tested in
  ``tests/test_from_cif.py``. Usage:
  ``python -m diffai.xrdreader.schema.from_cif INPUT.cif OUTPUT.json``.

**Changed:**

* The installed version is the release tag (e.g. ``2.0.0``) also when the
  code is installed from a zip downloaded from GitHub or Zenodo (it was the
  fallback ``0.0.1``); ``setuptools-scm`` with ``.git_archival.txt``
  replaces ``setuptools-git-versioning``.
* The ``Build Wheel and Release`` workflow runs only when started by hand;
  it no longer runs, and fails, on every tag push.
* Value format v2: every metadata field (the 22 original fields and the
  sample/measurement-condition fields) is a list of
  ``{"value", "unit", "note", "evidence_span"}`` objects, one per value, written
  by the agents in Step II and kept through the cleaner and Step III (an empty
  field is ``[]``). ``evidence_span`` is the quote for that one value (the
  condition fields' ``evidence`` key is renamed); a unit left inside value is
  split off by code. Older outputs are still read.
* The CIF export writes every file in two versions with the same data: DDLm
  names (``_cell.length_a``, main) and, in ``CIF1_names/``, DDL1 names
  (``_cell_length_a``) for programs such as checkCIF that read only those. A
  ``README_CIF.md`` next to the files explains the two versions.
* The CIF holds the source evidence of each value as
  ``_xrdreader_source_evidence``; values not written are listed in
  ``XRDreader_not_written.json`` instead of the CIF.
* The Step II agent's step budget is 8 tool calls (was 6;
  ``PHASE2_AGENT_MAX_STEPS``): with 6, some figures ran out of steps before
  calling ``finalize``.
* ``context_temperature`` is kept (all temperatures mentioned) and is used for
  ``_diffrn.ambient_temperature`` only for outputs that have no
  ``measurement_temperature``.
* Figure-level temperatures must match the temperatures the figure's caption or
  legend states, if it states any (``temperature_filter.py``, used by Step II and
  the CIF converter). A paper-level list of several values is not written to a
  figure whose caption/legend does not say which one applies.
* A figure with patterns at several measurement temperatures is written as one
  CIF pattern block per temperature (``_diffrn`` is a Set category).
* Step II and Step III prompts: pressure, atmosphere, temperature, geometry and
  instrument must come from the sentence about the XRD measurement, not from
  another experiment; "prepared at room temperature" is never a measurement
  temperature.
* Temperature ranges and heating rates are not written as one temperature.

**Fixed:**

* ``--to-xjson``: a space group read back from an XRDreader CIF keeps its bar
  (``R -3 c``, not the paper's ``R 3c`` where the PDF text lost the overbar).
* ``--to-xjson`` then ``--to-cif``: values of a phase (crystal system, space
  group, cell volume, Z, density) keep their phase, and each wavelength its
  X-ray source, so they are written to the same phase / wavelength again
  instead of being left out.
* A crystal structure read from a CIF (e.g. from the COD) is written back
  complete: the space-group setting is kept (``I 41/a m d :2``, ``C 1`` were
  dropped), with the CIF's symmetry operations, and the element and
  occupancy of each atom site. ASE and pymatgen now build the same structure
  from the written CIF as from the original (before, e.g. anatase gave 32
  atoms instead of 12).
* CIF export: evidence that only points to a CIF line (as read back from a
  CIF) is not written as a paper quote, so converting a CIF again does not
  make that text grow.
* CIF export: the panel of a legend entry is written
  (``_xrdreader_legend.panel``), also when Step I gives it on the entry
  itself.
* CIF export: values with a standard uncertainty (``571(2) K``,
  ``0.7000(2) Å``) and space-group symbols with the hexagonal-axes suffix
  (``R -3 c :H``) are now written instead of being listed as not written.
* CIF export: atom sites given with coordinates but no Wyckoff letter
  (``Np1 (0.5000, 0.2046(5), 0.2500)``) are written as ``_atom_site`` label and
  coordinates, with the Wyckoff symbol ``?``; CIF numbers without a leading
  zero (``.25``) and labels such as ``O-h1`` are accepted.
* The Step II agent is told when its next call is its last, so it calls
  ``finalize`` instead of running out of steps and losing every field of that
  figure.
* Finalize retry in Steps I, II and III: if an agent replies with text instead
  of calling a tool, or runs out of steps, it gets one more call where
  ``finalize`` is the only tool it may call (``ToolCaller.call(...,
  force_tool="finalize")``). Before, Step I dropped that figure as not-XRD,
  Step II lost all its fields, and Step III marked every field ``unclear``.
* Step III restores space-group subscripts that pdfplumber drops
  (``P6 /mmc`` becomes ``P6_3/mmc``; every screw axis, e.g. ``P222`` becomes
  ``P2_12_12_1``), using the PyMuPDF text, which the space-group check also
  uses.
* Step III prompt: for an ``unsupported`` or ``unclear`` verdict, the quote must
  be the sentence about that value, not one that only shares a word with the
  field. Before, a MoS₂ lattice value from RHEED was "disproved" with the Si
  substrate sentence.
* The HTML run report shows format-v2 values (it showed ``[object Object]``).
* Web app landing page no longer says XRDreader digitizes curves (the digitizer
  is hidden).
* Space-group check: symbols with the screw axis in brackets (``P2(1)/c``) gave
  the number of the shorter symbol (``P2`` = 3), and the CIF symbol was
  ``P 2/c``; now 14 and ``P 21/c``. Only a real screw axis counts: a symbol
  followed by its own number (``P-1 (2)``, ``P2 (3)``) is the symbol and its
  number. A symbol with a lost subscript (``P2 /c``) is no longer taken as
  ``P2/c``. A number counts as stated only next to a real cue (``No. 62``,
  ``no. 62``, ``space group 62``, ``Pnma (62)``, ``62 (Pnma)``), not ``62°``,
  ``Fig. 2``, "it", "no", or a ``No.`` / ``#`` that numbers something else
  (``sample No. 2``, ``Ref. #2``, ``JCPDS No. 36``). ``origin choice 2`` is not
  a number; a figure no longer inherits the paper's space groups; ``R3c`` in
  the PDF is not ``R-3c`` (bars count); ``R-3c:H`` is found.
* CIF export: a number that does not match the reported symbol is no longer
  written beside it (listed as not written with the check's message).
* CIF export: ``−100 °C`` (Unicode minus or en dash) is 173.15 K, not
  373.15 K; pressures with a power of ten (``2 × 10⁻⁸ mbar``) are converted,
  not read as the exponent (0.8 kPa); a pressure range (``10–30 GPa``,
  ``0 to 5 GPa``) is not written as one value (listed as not written);
  reflections with a two-digit index ``(0 0 12)``, ``(10 0 0)`` are kept (were
  ``0 0 2`` / ``1 0 0``). Four indices must satisfy ``i = -(h+k)``, or
  ``abs(i) = abs(h+k)`` when the PDF text lost the bar (``(1010)`` is (10-10), written
  ``1 0 0``); ``(0012)`` and ``(1100)`` (sign not known) are dropped.
* ``from_cif.py``: a quote with an apostrophe (``'the film's ...'``) no longer
  shifts the columns of the rows after it; the CIF writer uses the delimiter a
  value does not contain.
* ``other_measurements``: labels (``2H``, ``4H-SiC``) and point groups
  (``4mm``, ``6/mmm``) are not split into number and unit; the Angstrom sign
  (U+212B) is a unit. A method that is X-ray / neutron diffraction (HRXRD,
  GIXRD, XRPD, in situ XRD, TOF neutron diffraction, ...) is kept out, but not
  one that only mentions it (``RHEED (not XRD)``, ``XRD and TEM``). Two values
  are one measurement only if they share the quote and name no different
  material (``MoS2``, ``GaN``) or reflection.
* ``other_measurements``: ``method_class`` states are ``surface_diffraction``,
  ``electron_diffraction``, ``spectroscopy``, ``imaging``, ``other`` (no
  spaces: DDLm codes); spelled-out RHEED/LEED are surface diffraction, EBSD
  and MicroED electron diffraction, TEM-EDX spectroscopy. A value filed here
  with an XRD method is logged (Step II ``dropped_xrd_method``, Step III
  ``other_measurements_dropped_xrd_method``). A per-phase CIF holds only its
  figure's rows, not the whole paper's.
* Temperature filter: a preparation temperature written right after a
  preparation word in the caption ("annealed at 500 °C") no longer removes a
  room-temperature measurement temperature (other wordings, e.g. a list
  "annealed at 600, 700 and 800 °C", are not handled yet); formulas and panel
  labels (``Ti3C2Tx``, ``LiFePO4/C``, ``Fig. 3c``) are not read as
  temperatures; ``−20 °C`` keeps its sign, while a dash inside a label
  (``S–500 °C``, ``ZnO-500 °C``) is not a minus.
* 2θ fields: FWHM in rad, steps written ``0.02°/step`` and ranges with the unit
  twice (``10° to 80°``) are kept (they were dropped without a log).
* Space-group check: two derived numbers in one figure are written, each with
  its own symbol; a stated number of a figure without its own symbol is not
  flagged against the paper's symbols (it may be a substrate); the
  ``evidence_found`` flag is kept.
* ``from_cif.py``: several wavelengths are read back as separate values (not
  one value with the unit ``Å; 1.5444 Å``); each figure keeps its own
  evidence, and an XRDreader CIF's paper quote and ``derived`` mark are read
  back.
* ``to_cif.py`` also reads the pipeline's own
  ``<paper>__phase3_validated_FINAL.json`` (one output folder per paper);
  before, a normal run folder gave 0 files.
* Web app: technique names (RHEED, HRTEM) are no longer offered as formula
  hints. ``gemmi`` is in the test requirements.
* Step III final record: an empty correction (``{}``, ``[{}]``, ...) with a
  ``supported`` / ``unclear`` verdict keeps the value (it erased the field);
  an ``unsupported`` value whose "correction" repeats it is dropped (only a
  different, quoted correction is kept). Neither case occurs in the 272-paper
  deposit (11,088 verdicts replayed, 0 changed).
* CIF export, measurement temperature: taken only from
  ``measurement_temperature``. The catch-all ``context_temperature`` (kept in
  the JSON) is never written: guessing a role from it wrote heating rates and
  transition temperatures as measurement temperatures.
* Steps II and III: in numeric fields ``value`` is one plain number
  (``1000`` for "1,000 °C", ``-100``, ``8.168(2)``); several values are
  separate entries; a range or limit stays as written and is not written to
  the CIF as one value. The paper's wording stays in ``evidence_span``.
* CIF export, numeric fields of new outputs: the whole value must be one
  plain number (a power of ten such as ``2 × 10⁻⁸`` counts; a range only for
  the scan range) and the unit one of a fixed list per quantity (K, °C,
  kelvin; GPa, kbar, mTorr, hPa, ...; Å, nm, pm; °, rad; ...). The value is
  converted to the CIF unit directly, without searching text (powers of ten
  move the decimal point, so ``543.1(2) pm`` is ``5.431(2) Å``). Anything else
  (``300 ± 5``, ``RT to 800``, ``0.7–1.2``, no unit) is not written and is
  logged; temperatures above 4000 K are not written. ``10−6`` is read as
  10⁻⁶ (a lost superscript), since a range goes upward.
* Steps II and III: a value kept although it is not this work's XRD value has
  a note starting with ``reference:``, ``calculated:`` or ``other
  technique:``; the CIF export tests only that tag (and "not measured"), not
  free text, and does not write the value. If every figure-level entry of a
  field is left out, the paper-level value is used.
* CIF export: separate entries of a text item (two diffractometers) are no
  longer joined into one value. The temperature filter reads caption lists
  ("annealed at 600, 700, and 800 °C"); for a value the agent placed in the
  figure it only flags a disagreement with the caption (CIF comment ``# not
  confirmed by the figure's caption or legend``); a paper-level value the
  figure only inherits is still left out where the caption names other
  temperatures.
* Not yet: the 22 original fields of a new output are still joined into one
  text before conversion, so e.g. two wavelengths of one figure become one
  value; single-valued CIF items (``_pd_prep.temperature``) hold one value,
  further values are comments.
* CIF export: ``_space_group.crystal_system`` is written only when the paper
  states it (the system word, or an abbreviation of it such as fcc, hcp or a
  Ramsdell 2H / 3R / 3C prefix). It is no longer derived from a structure type
  (spinel, wurtzite, NASICON-type, B2, ...) or a space-group symbol; such
  values are listed as not written. (A structure name can mislead:
  hausmannite is a tetragonal spinel.)
* CIF export, number reader: more ways of writing one number are read, all
  unambiguous: ``300 ± 5`` is ``300(5)``, ``8.3950 (1)`` is ``8.3950(1)``, a
  leading en dash or spaced minus is a minus sign (``–196``), and an
  approximation word (``about 5``, ``~300``, ``ca.``) is dropped from the
  value and kept in ``reported``. Ranges, limits, lists and digit groups
  (``1,200``) are still not written.
* CIF export, units: the spellings papers and PDF text use for degree,
  Celsius, kelvin and ångström (``◦``, ``˚``, ``º``, ``o``, ``°K``, ``˚A``,
  ``A ̊``, ``degrees Celsius``) and further units (°F, mmHg, torr, µbar,
  psi, ksi, kgf/cm², inHg, N/m², arc minutes and seconds, nm³, pm³,
  kg/m³, Da) are read. ``mPa`` stays milli; gauge units (``barg``) and digits
  glued to ``0C`` (``5000c``: 500 °C or 5000 °C?) are not read.
  ``Mbar`` is not read (also a typo for mbar: ``2e-8 Mbar``), nor a bare
  ``10−6``: it can be 10⁻⁶ with the superscript lost or a range from 10 down
  to 6 (papers write descending ranges, ``730–700 °C``); ``2 × 10⁻⁶``,
  ``10^-6`` and ``10⁻⁶`` are read.
* CIF export: a bare ``C`` after a number of 20 or less (``0.5 C``, a charge
  rate) and a temperature like ``1.200`` (the point may separate thousands)
  are not written.
* CIF export: ``reported`` (the ``# reported as`` comment and the evidence
  table) is the paper's form (``520.6(2) pm``, ``0.15406 nm``), not the value
  converted to the CIF unit; a value that is not written keeps its unit in
  the list of values not written.
* PDF text (Steps I, II, III): small raised and lowered characters are read
  from the PDF's character sizes and positions (``pdf_scripts.py``) before
  any text is extracted: a degree sign printed as a small raised ``0`` or
  ``o`` after a digit is ``°`` (``80⁰C`` is 80 °C and ``800⁰C`` 800 °C, not
  ``800C`` / ``8000C``); raised digits and signs are Unicode superscripts
  (``10⁻⁶``, ``cm⁻¹``); small characters stay on their line, so pdfplumber
  reads ``P63/m`` and ``Cu10Sn3`` instead of ``P6 /m`` and ``Cu Sn``. A
  normal-size zero, an exponent ``10⁰``, a subscript ``L1₀`` and a small
  letter starting a word are never read as a degree sign.
* Temperature filter: digits are no longer re-read (``5000c`` was taken as
  500 °C; ``1000C`` can be a real 1000 °C).
* CIF export: X-ray density tagged ``calculated:`` is written (it is
  calculated from the cell by definition); a crystal system word after
  ``pseudo-``, ``non-``, ``nearly`` or ``quasi-`` (``pseudo-hexagonal``) is
  not written.
* CIF export: a wavelength that is a tenth of the K line the radiation
  names (``0.15406 Å`` with Cu Kα: the nm number with the Å unit) is not
  written. Several wavelengths of one figure each keep their own text and
  quote in ``reported`` and the evidence table.
* CIF export: a measurement temperature or pressure reported as a limit
  (``below 7 K``, ``< 10⁻⁶ Torr``, ``up to 30 GPa``, ``above 170 K``) is
  written to ``_diffrn.ambient_temperature_lt`` / ``_gt`` and
  ``_diffrn.ambient_pressure_lt`` / ``_gt`` (in K / kPa; read back by
  ``from_cif``); a range is still not written. A wavelength derived from a
  reported X-ray energy (λ = hc/E, only when no wavelength is given; also for
  format-v2 ``keV`` entries) is marked derived (comment and evidence table).
  Wavelengths now have rows in the evidence table. Superscripts in CIF text
  are ``^...^`` (``10^-6^``; they were dropped: ``106``).
* PDF text: stacked scripts (a superscript over a subscript, ``+5.6/−5.4``),
  unknown glyphs (``(cid:0)``) and rotated text are left as they are.
* CIF export (review round 7): a figure whose own value can't be written
  (a range such as ``25–800 °C``) no longer gets the paper-level value
  instead; a figure-level temperature that the caption or legend
  contradicts (``10 K`` under "measured at 100 K and 300 K") is logged, not
  written with a comment; ``293.150 K`` is read (only ``1.200``-style values
  whose thousands reading is also a plausible temperature are refused); an
  X-ray density whose ``calculated:`` note names theory (DFT, PBE, relaxed,
  simulated) is not written; ``almost cubic``, ``cubic-like``,
  ``near-cubic``, ``not cubic`` are not written as a system; a note "not
  measured independently" no longer drops the value.
* PDF text: ``10⁰ to 80⁰`` and ``10⁰ C`` are degree signs (``10⁰`` is an
  exponent only after ``×`` or in a row of log-axis labels); a raised ``o``
  before another unit (``0.325ᵒ nm``) is a footnote mark, not a degree.
* Prompts (Steps II, III): digits glued to ``0C`` / ``0c`` are copied as
  printed, never re-read (the prompts said ``5000c`` -> ``500``).
* CIF export: a paper-level value tied to a named phase (the formula in
  the value or the agent's note, e.g. ``Cu10Sn3``, ``hexagonal [ZnO]``) is not
  given to a figure that names other phases (the ZnO figure got the formula
  Cu10Sn3); values tied to no phase are inherited as before. A generic phrase
  (``synchrotron beamline``) is not written as a beamline name. A measurement
  or preparation temperature keeps the paper's standard uncertainty in the CIF
  (``300 ± 5 K`` is ``300(5)``). The unit ``°c`` is read; a limit word the
  agent put in the note (value ``7``, note ``below``) fills the bound item.
* A wavelength that matches none of the K lines of the anode the radiation
  names (``2.0785 Å`` with ``Cu Kα``: a neutron wavelength given to an X-ray
  figure) is not written and is logged. A wavelength that names its own source
  (``0.7765 Å (S-XRPD)``) is not checked.
* One value per CIF data block, as the IUCr dictionaries define for Set
  categories (``_pd_prep``, ``_diffrn``, ``_pd_instr``, ``_cell``,
  ``_space_group``, ...). Preparation temperatures that the caption or legend
  names as separate samples get one pattern block each; the steps of one
  sample (dried at 300 °C, annealed at 500 °C) are written together in
  ``_pd_prep.conditions`` and no single ``_pd_prep.temperature`` is chosen.
  Other items with several different values for one pattern or phase (two
  diffractometers, two sample forms, several space groups in a block of
  unnamed phases) are not written and are logged. Several refinement
  programs are written as one text value. Previously the first value was
  written and the rest added as comments.
* A value not tied to a named phase that names its phase in brackets
  (``bcc (Mo)``, ``hcp (Re)``) goes to that phase's block, when the figure
  itself names that element or formula; lattice abbreviations
  (``cubic (FCC)``) and numbers (``P21/c (14)``) are not phase names.
* Pattern blocks with sample items carry the pdCIF links
  ``_pd_diffractogram.spec_id`` -> ``_pd_spec.id`` and ``_pd_spec.prep_id`` ->
  ``_pd_prep.id``.
* A figure split into curves (several measurement or preparation
  temperatures) is written as one block for the figure as a whole, with its
  phases, peaks and legend, and one block per curve with only that curve's
  values and the shared setup. Phases and peaks are no longer copied into
  every curve block: the record gives them for the figure, not per curve.
* CIF reader (``from_cif``): reads ``_pd_prep.conditions`` back as one
  preparation temperature per step, skips the specimen/sample IDs, keeps two
  records of the same figure apart, and joins curve blocks to their figure
  through the new ``_xrdreader_figure.curve_of`` item.
* CIF writer: all Greek letters are written with their CIF codes (ζ, η, χ, ψ
  were dropped before). CIF reader: the paper's wording and quote of every
  value come back, so CIF -> JSON -> CIF gives the same file again.
* Step III radiation/wavelength check: a bare number counts as a wavelength
  only when it is written with a unit, so instrument model numbers
  ("DRON-3.0", "D8 2.0") are no longer read as wavelengths.
* Step III radiation/wavelength check: the anode is matched as a whole word or
  symbol followed by a line or source word ("Cu Kα", "CuKα", "Mo anode"), not
  as a substring, so "copper" is no longer read as Co and "Fe-filtered Co" as
  Fe; the word "in" ("radiation in X-ray diffraction") counts as indium only
  when its line or an anode word follows ("In Kα", "In anode").
* Step III radiation/wavelength check: a wavelength that fits another line of
  the same anode (e.g. Kα1 instead of Kα) is kept rather than removed, since
  both values are what the publication reports.
* Step III crystal-system check: a value that is not a crystal system (e.g.
  "chiral helimagnet") no longer contradicts a correct space group.
* Step III final record: an ``unsupported`` verdict that carries a corrected
  value with its own evidence keeps that corrected value instead of dropping
  the field.


XRDreader-v1
============

**Added:**

* Full XRDreader pipeline for extracting X-ray diffraction data from the
  literature: open-access PDF download (arXiv, Springer, Elsevier, CrossRef),
  Phase 0 relevance screening, Phase I figure detection and XRD classification,
  Phase II crystallographic metadata extraction, JSON cleaning, and Phase III
  cross-validation. Includes a unified multi-provider LLM tool-calling layer
  (GPT, Gemini, Claude, Grok), a ``diffai-xrdreader`` command-line entry point,
  and a Streamlit web UI.
* A run report. Every run now writes ``report.html`` into its own output folder,
  a single page showing which documents were kept or rejected and why, the figure
  crops Step I cut out and how it classified each one, the metadata Step II
  extracted, and every tool call each step's agent made with the evidence Step III
  used. Open it by double-clicking; it needs no server and no network. Build one
  for an earlier run with ``diffai-xrdreader --report <run folder>``, add
  ``--embed-report`` for a copy that can be sent on its own, and turn the
  automatic write off with ``--no-report`` or ``WRITE_RUN_REPORT=false``.

**Removed:**

* ``tex_ingest.py``. It fetched and flattened an arXiv paper's LaTeX source as an
  alternative to reading the PDF, but nothing in the pipeline ever called it.

