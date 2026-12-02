"""Merge the news/*.rst entries into CHANGELOG.rst for a release.

Usage, from anywhere in the repository, before making release X.Y.Z:

    python news/update-changelog.py 2.0.0

It writes a new "2.0.0" section under ".. current developments" in
CHANGELOG.rst and deletes the used news files (TEMPLATE.rst is kept).
It does not commit or push: check CHANGELOG.rst, then commit.

This is the script the scikit-package release workflow runs on a tag push
(scikit-package/release-scripts, .github/workflows/update-changelog.py),
kept here so the changelog can be made without that workflow. Changes:
files are read, written and printed as UTF-8 (Windows); it runs from the
repository root wherever it is started; the heading underline is as long as
the version, and wrapped lines of a news item stay indented under it (valid
reStructuredText).

Copyright (c) 2025, The Trustees of Columbia University in the City of
New York. All Rights Reserved. BSD 3-Clause License (see LICENSE.rst in
scikit-package/release-scripts).
"""

import os
import sys
from glob import glob

# print UTF-8 also when the output is piped (Windows)
sys.stdout.reconfigure(encoding="utf-8")
# run from the repository root (this file is in news/)
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The version of the release, e.g. 2.0.0
if len(sys.argv) != 2:
    sys.exit("usage: python news/update-changelog.py X.Y.Z")
tag = sys.argv[1]

# Store category data
news_items = {
    "Added": [],
    "Changed": [],
    "Deprecated": [],
    "Removed": [],
    "Fixed": [],
    "Security": [],
}


def extract_news_items(file_path):
    """Extract news bullet points under each category for each .rst
    file."""
    with open(file_path, "r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()

            # Skip lines indicating no news
            if line.lower().startswith("* no news"):
                continue

            # Check if the line is a category header
            if line.startswith("**") and line.endswith(":**"):
                current_category = line.strip("**:").strip()

            # Only add if the line is not empty and not a category header
            elif (
                current_category
                and line
                and not line.startswith("* <news item>")
            ):
                # a wrapped line of a bullet stays indented under it, as
                # reStructuredText needs (the original script stripped it)
                if not line.startswith("* "):
                    line = "  " + line
                news_items[current_category].append(line)


def write_merged_file():
    """Add the news items under the "..

    current developments" section.
    """
    CHANGELOG_PATH = "CHANGELOG.rst"
    CHANGELOG_HEADER = ".. current developments"

    # Insert news
    new_news_content = f"\n{tag}\n{'=' * len(tag)}\n\n"
    for category_name in sorted(news_items.keys()):
        items = news_items[category_name]
        if items:
            # Add category name e.g. Added, Changed, etc.
            new_news_content += f"**{category_name}:**\n\n"
            for item in items:
                # Add each item in the category
                new_news_content += f"{item}\n"
            new_news_content += "\n"

    # Read CHANGELOG.rst
    with open(CHANGELOG_PATH, "r", encoding="utf-8") as file:
        current_content = file.read()

    # Find the position to insert news after ".. current developments"
    insert_position = (
        current_content.find(CHANGELOG_HEADER) + len(CHANGELOG_HEADER) + 1
    )
    final_content = (
        current_content[:insert_position]
        + new_news_content
        + current_content[insert_position:]
    )

    # Write the updated content back to the file
    with open(CHANGELOG_PATH, "w", encoding="utf-8") as file:
        file.write(final_content)

    return new_news_content


def remove_news_rst_files(news_dir_path):
    """Remove .rst files in the news directory except TEMPLATE.rst."""
    rst_files = os.listdir(news_dir_path)
    for file_name in rst_files:
        rst_file_path = os.path.join(news_dir_path, file_name)
        if file_name.endswith(".rst") and file_name != "TEMPLATE.rst":
            os.remove(rst_file_path)


if __name__ == "__main__":
    NEWS_DIR_PATH = "news"

    # Get all news .rst files
    news_rst_files = glob(os.path.join(NEWS_DIR_PATH, "*.rst"))

    # Extract and store news items into a single dictionary
    for rst_file in news_rst_files:
        extract_news_items(rst_file)

    # Add news under ".. current developments"
    new_news_content = write_merged_file()

    # Remove all .rst files in the news directory except TEMPLATE.rst
    remove_news_rst_files(NEWS_DIR_PATH)

    # Print for debugging
    print(new_news_content)
