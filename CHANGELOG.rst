=============
Release notes
=============

.. current developments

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

