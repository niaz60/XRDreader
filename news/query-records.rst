**Added:**

* A query tool for XRDreader records. ``python -m diffai.xrdreader.query_xrdreader``
  searches the validated XRD figure records of your runs, or of the published
  Zenodo deposit, by material, space group, crystal structure, radiation,
  sample form or any text. The matches are printed as a fixed-width table
  (``--width``) or one block per record (``--list``), with units and, with
  ``--evidence``, the quote behind each value; they can be saved as CSV
  (``--save-csv``) or Excel (``--save-xlsx``), and the whole database with
  ``--export-db``. The file needs only Python and pandas (and openpyxl for
  Excel), so it can also be copied next to the data and run on its own.

**Changed:**

* No news

**Deprecated:**

* No news

**Removed:**

* No news

**Fixed:**

* No news

**Security:**

* No news
