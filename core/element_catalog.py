"""
===============================================================================
File: core/element_catalog.py
Path: selenuim_auto/core/element_catalog.py

Purpose:
    Central loader and accessor for curated element metadata defined in:
        config/elements/{PageName}_elements.csv

    These CSV files provide human-maintained, semantic definitions of:
        - Logical keys (PageName_xxx_input/click/select/assert)
        - Locator strategies (by, locator_value)
        - Element roles (identity, navigation, business input/assertions)
        - Optional assertion metadata (assert_type, assert_expected)
        - Navigation targets for multi-page workflows

    This module allows POM classes, discovery tools, and scenario engines
    to consume this metadata without overloading config/config.json or
    config/locators.json.

Responsibilities:
    - Load curated CSV files into strongly-typed ElementMeta objects.
    - Provide helper functions to access:
        • identity elements     (for page identity rules)
        • navigation elements   (for next/previous page transitions)
        • assertion elements    (for business validations)
        • raw element list      (for POM-specific use cases)

    - Abstract away CSV parsing so POMs never deal with raw file I/O.

Key Public API:
    dataclass ElementMeta:
        - page_name
        - logical_key
        - by
        - locator_value
        - tag
        - action
        - usage_flags
        - nav_target_page
        - assert_type
        - assert_expected
        - remarks
        + has_usage(flag: str) -> bool

    Functions:
        load_page_elements(page_name: str) -> List[ElementMeta]
            Load and return all metadata rows for that page.

        get_identity_elements(page_name: str) -> List[ElementMeta]
            Elements tagged with usage_flags including "identity".
            Used by POM.is_current_page() / validate_target_page_identity().

        get_navigation_elements(page_name: str) -> List[ElementMeta]
            Elements tagged with "nav_next" or "nav_prev".
            Used by future navigation orchestration.

        get_assert_elements(page_name: str) -> List[ElementMeta]
            Elements tagged with "business_assert".
            Used by scenario validators and POM assertion helpers.

Callers:
    - POMs (LoginPage, LandingPage, etc.)
        • For identity detection and richer navigation logic.
        • For structured use of assert elements.

    - Streamlit Cockpit (future):
        • To show enhanced metadata in discovery/review panel.
        • To validate curated CSVs before generating final locators.json.

    - Testing Framework (pytest + allure):
        • For data-driven assertion behavior (assert_type/assert_expected).

Dependencies:
    - Internal:
        utils.logger (for audit logging)
        config/elements/*.csv (curated metadata source)
    - External:
        csv (standard lib)
        dataclasses
        pathlib (file paths)
        typing (typing support)

Notes:
    - This module DOES NOT load locators.json and does not perform
      any Selenium interactions. It is strictly metadata loading.
    - This prevents config and locators from being overloaded with
      semantic/business information, keeping responsibilities clean.
===============================================================================
"""


from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Iterable, Optional

import csv

from utils.logger import get_logger

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ELEMENTS_DIR = PROJECT_ROOT / "config" / "elements"
logger = get_logger("element_catalog")


@dataclass
class ElementMeta:
    page_name: str
    logical_key: str
    by: str
    locator_value: str
    tag: str
    action: str
    usage_flags: str
    nav_target_page: str
    assert_type: str
    assert_expected: str
    remarks: str

    def has_usage(self, flag: str) -> bool:
        flags = [f.strip() for f in self.usage_flags.split(";") if f.strip()]
        return flag in flags


def load_page_elements(page_name: str) -> List[ElementMeta]:
    """
    Load curated element metadata for a given page from CSV.

    File: config/elements/{page_name}_elements.csv
    """
    csv_path = ELEMENTS_DIR / f"{page_name}_elements.csv"
    logger.info("Loading element definitions from %s", csv_path)

    elements: List[ElementMeta] = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            elements.append(
                ElementMeta(
                    page_name=row.get("page_name", "").strip(),
                    logical_key=row.get("logical_key", "").strip(),
                    by=row.get("by", "").strip(),
                    locator_value=row.get("locator_value", "").strip(),
                    tag=row.get("tag", "").strip(),
                    action=row.get("action", "").strip(),
                    usage_flags=row.get("usage_flags", "").strip(),
                    nav_target_page=row.get("nav_target_page", "").strip(),
                    assert_type=row.get("assert_type", "").strip(),
                    assert_expected=row.get("assert_expected", "").strip(),
                    remarks=row.get("remarks", "").strip(),
                )
            )
    return elements


def get_identity_elements(page_name: str) -> List[ElementMeta]:
    """Return all elements tagged for page identity."""
    return [e for e in load_page_elements(page_name) if e.has_usage("identity")]


def get_navigation_elements(page_name: str) -> List[ElementMeta]:
    """Return all elements used for navigation (next/prev)."""
    return [
        e
        for e in load_page_elements(page_name)
        if e.has_usage("nav_next") or e.has_usage("nav_prev")
    ]


def get_assert_elements(page_name: str) -> List[ElementMeta]:
    """Return all elements used for business assertions."""
    return [e for e in load_page_elements(page_name) if e.has_usage("business_assert")]
