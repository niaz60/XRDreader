**Added:**

* ``--to-cif DIR``: write the results of an earlier run as CIF files (into
  ``DIR/cif/``, or ``-o DIR``). No API calls.
* ``--to-xjson CIF ...``: read CIF files (COD, ICSD, or written by XRDreader)
  into the XRDreader JSON format, with an import log listing the CIF items
  that have no XRDreader field. No API calls.
* Every run writes its results as CIF files into ``cif/`` in the run folder
  when it finishes; ``--no-cif`` (or ``WRITE_RUN_CIF=false``) turns this off.
* ``examples/cif/``: converted examples in both directions (a COD entry and
  three CIFs written by XRDreader from openly licensed papers), the script
  that builds them, and a test that checks they are current and that the
  round trip loses nothing.

**Changed:**

* <news item>

**Deprecated:**

* <news item>

**Removed:**

* <news item>

**Fixed:**

* <news item>

**Security:**

* <news item>
