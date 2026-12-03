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

**Changed:**

* No news

**Deprecated:**

* No news

**Removed:**

* No news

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

**Security:**

* No news
