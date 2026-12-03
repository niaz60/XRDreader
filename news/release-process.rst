**Added:**

* ``news/update-changelog.py``: merges the ``news/*.rst`` entries into
  ``CHANGELOG.rst`` for a release (``python news/update-changelog.py
  X.Y.Z``), the same script the scikit-package release workflow runs.

**Changed:**

* The installed version is the release tag (e.g. ``2.0.0``) also when the
  code is installed from a zip downloaded from GitHub or Zenodo (it was the
  fallback ``0.0.1``); ``setuptools-scm`` with ``.git_archival.txt``
  replaces ``setuptools-git-versioning``.
* The ``Build Wheel and Release`` workflow runs only when started by hand;
  it no longer runs, and fails, on every tag push.

**Deprecated:**

* No news

**Removed:**

* No news

**Fixed:**

* No news

**Security:**

* No news
