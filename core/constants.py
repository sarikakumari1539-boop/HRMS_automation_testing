"""
===============================================================================
File: core/constants.py
Path: selenuim_auto/core/constants.py

Purpose:
    Centralized constants shared across:
        - core/page_parser.py       (HTML → element inventory)
        - core/locator_suggester.py (inventory → locator CSV)
        - streamlit_app.py          (inventory review UI)
        - utils/locator_exporter.py (CSV → locators.json)

Why this file exists:
    Previously, classification rules, CSV schemas, and tag sets were duplicated
    across modules. This caused drift and confusion. This module acts as the
    single source of truth so that:
        - Tag classification is consistent.
        - CSV structure is stable and versioned.
        - UI layout (DataFrame columns) is predictable.

You should be able to read this file even after a year and immediately
understand how the inventory and locator discovery pipeline is structured.
===============================================================================
"""

from __future__ import annotations

from typing import List

# =============================================================================
# 1. Tag Classification Groups
# =============================================================================

#: High-priority interactive UI elements (most important for automation).
INTERACTIVE_TAGS = {
    "input",
    "button",
    "select",
    "option",
    "textarea",
    "a",
    "label",
    "form",
    "li",
    "ul",
    "ol",
}

#: Informational elements (messages, labels, headings, table data, etc.).
INFORMATIONAL_TAGS = {
    "span",
    "div",
    "p",
    "small",
    "nav",
    "section",
    "article",
    "aside",
    "img",
    "svg",
    "path",
    "table",
    "thead",
    "tbody",
    "tr",
    "td",
    "th",
    # headings:
    "h1", "h2", "h3", "h4", "h5", "h6",
}

#: Structural or embedded elements (low-priority for locator discovery).
STRUCTURAL_TAGS = {
    "canvas",
    "iframe",
    "video",
    "audio",
    "dl",
    "dt",
    "dd",
    "footer",
    "header",
}

#: Combined set of tags the parser will consider when building the inventory.
ALL_TARGET_TAGS = INTERACTIVE_TAGS | INFORMATIONAL_TAGS | STRUCTURAL_TAGS


# =============================================================================
# 2. Usage Classification Rules
# =============================================================================

#: Input types that strongly indicate important, business-level fields.
INPUT_HIGH_PRIORITY_TYPES = {
    "text",
    "password",
    "email",
    "number",
    "checkbox",
    "radio",
    "submit",
    "button",
    "date",
    "tel",
}

#: Tags whose inner text is almost always meaningful (button captions, nav, etc.).
TEXT_PRIORITY_TAGS = {
    "button",
    "a",
    "label",
    "option",
    "li",
    "span",
    "div",
    "p",
    "small",
    "td",
    "th",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}

#: Mapping from usage category → numeric score for ranking.
USAGE_SCORE_MAP = {
    "most": 5,
    "not_common": 2,
    "rare": 1,
}


# =============================================================================
# 3. Discovery CSV Schema (Column Order)
# =============================================================================

#: Official column order for locator discovery CSVs and UI DataFrames.
DISCOVERY_FIELDNAMES: List[str] = [
    "is_selected",
    "page_name",
    "logical_key",
    "suggested_by",
    "locator_value",
    "usage",
    "iteration",
    "section",
    "index",
    "tag",
    "type",
    "name",
    "id",
    "text",
    "placeholder",
    "class",
    "stability_score",
    "usage_score",
    "final_score",
    "remarks",
]


# =============================================================================
# 4. Default Values For Missing Columns
# =============================================================================

#: Default values to apply when normalizing inventory DataFrames.
DEFAULT_INVENTORY_VALUES = {
    "is_selected": False,
    "page_name": "",
    "logical_key": "",
    "suggested_by": "",
    "locator_value": "",
    "usage": "",
    "iteration": 1,
    "section": "ALL",
    "index": "",
    "tag": "",
    "type": "",
    "name": "",
    "id": "",
    "text": "",
    "placeholder": "",
    "class": "",
    "stability_score": 0.0,
    "usage_score": 0.0,
    "final_score": 0.0,
    "remarks": "",
}


# =============================================================================
# 5. DataFrame Helper Utilities (imported by Streamlit / locator_suggester)
# =============================================================================

def ensure_all_columns(df):
    """
    Ensure that a pandas DataFrame contains all discovery columns.

    Any missing columns are created with defaults from DEFAULT_INVENTORY_VALUES.
    Existing columns are left untouched.

    Returns:
        The same DataFrame instance (modified in-place) for convenience.
    """
    for col, default in DEFAULT_INVENTORY_VALUES.items():
        if col not in df.columns:
            df[col] = default
    return df


def ordered_columns(df):
    """
    Return a new DataFrame with columns reordered using DISCOVERY_FIELDNAMES
    as the base order, followed by any extra (unknown) columns.

    This is useful in Streamlit UI to keep the layout stable, while still
    allowing future parser enhancements to add new metadata columns.
    """
    base = [c for c in DISCOVERY_FIELDNAMES if c in df.columns]
    extras = [c for c in df.columns if c not in base]
    return df[base + extras]


# =============================================================================
# 6. Version stamp (optional debug aid)
# =============================================================================

#: Version marker for this constants module (bump when schema changes).
CONSTANTS_VERSION = "1.0.0"
