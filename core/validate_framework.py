"""
===============================================================================
File: core/validate_framework.py
Path: selenuim_auto/core/validate_framework.py

Purpose:
    Provide reusable validation helpers for the automation framework:

    1) Validate discovery inventories (DataFrames) for:
        - Missing expected columns
        - Extra/unknown columns

    2) Validate locators.json against Page Object Models (POM) logical keys:
        - Detect POM keys missing in locators
        - Detect locator keys that are not referenced by any POM

This module is intentionally framework-agnostic:
    - It does NOT import POM classes directly.
    - Callers provide:
        * a locators dict (e.g. loaded from config/locators.json), and
        * a mapping of page_name -> set of expected logical keys from POMs.

This makes it easy to use from:
    - pytest tests
    - Streamlit "Health Check" panel
    - CI scripts

===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Set

import pandas as pd  # type: ignore

from utils.logger import get_logger
from core.constants import DISCOVERY_FIELDNAMES

logger = get_logger(__name__)


# =============================================================================
# 1. Inventory DataFrame Validation
# =============================================================================

@dataclass
class InventoryValidationResult:
    """
    Structured result of validating a discovery inventory DataFrame.

    Attributes:
        missing_columns:
            Set of expected columns (from DISCOVERY_FIELDNAMES) that are
            missing in the DataFrame.
        extra_columns:
            Set of columns present in the DataFrame that are not part of
            DISCOVERY_FIELDNAMES.
    """
    missing_columns: Set[str]
    extra_columns: Set[str]

    def is_ok(self) -> bool:
        """True if there are no missing columns."""
        return not self.missing_columns


def validate_inventory_dataframe(df: "pd.DataFrame") -> InventoryValidationResult:
    """
    Validate a locator discovery inventory DataFrame.

    This does NOT mutate the DataFrame; it only inspects its columns.

    Args:
        df:
            DataFrame loaded from a discovery CSV.

    Returns:
        InventoryValidationResult with missing and extra columns.

    Typical usage:
        result = validate_inventory_dataframe(df)
        if not result.is_ok():
            # warn or fail test
    """
    cols = set(df.columns)
    expected = set(DISCOVERY_FIELDNAMES)

    missing = expected - cols
    extra = cols - expected

    if missing:
        logger.warning(
            "Inventory DataFrame is missing expected columns: %s",
            sorted(missing),
        )
    if extra:
        logger.info(
            "Inventory DataFrame has extra columns (allowed, but not standard): %s",
            sorted(extra),
        )

    return InventoryValidationResult(
        missing_columns=missing,
        extra_columns=extra,
    )


# =============================================================================
# 2. Locators vs POM Logical Keys Validation
# =============================================================================

@dataclass
class LocatorPomDiff:
    """
    Differences between locators.json content and POM logical-key expectations.

    Attributes:
        missing_in_locators:
            Mapping page_name -> set of logical keys that are expected by POMs
            but NOT found in locators.json for that page.
        unused_in_poms:
            Mapping page_name -> set of locator keys present in locators.json
            but NOT referenced by any POM (potentially dead/legacy locators).
        pages_only_in_locators:
            Pages defined in locators.json that have no entry in pom_keys.
        pages_only_in_poms:
            Pages for which POM keys were provided but locators.json has
            no corresponding section.
    """
    missing_in_locators: Dict[str, Set[str]]
    unused_in_poms: Dict[str, Set[str]]
    pages_only_in_locators: Set[str]
    pages_only_in_poms: Set[str]

    def is_ok(self) -> bool:
        """True if there are no missing or unused keys."""
        return (
            not self.missing_in_locators
            and not self.unused_in_poms
            and not self.pages_only_in_locators
            and not self.pages_only_in_poms
        )


def validate_locators_vs_pom_keys(
    locators: Dict[str, Dict[str, dict]],
    pom_keys: Dict[str, Set[str]],
) -> LocatorPomDiff:
    """
    Compare locators.json structure with POM logical keys.

    Args:
        locators:
            Parsed locators configuration, typically loaded from
            config/locators.json, with structure:
                {
                    "LoginPage": {
                        "LoginPage_username_input": {"by": "id", "value": "username"},
                        ...
                    },
                    "LandingPage": { ... },
                    ...
                }

        pom_keys:
            Mapping from page_name -> set of logical keys used in POM classes.
            Example:
                {
                    "LoginPage": {
                        "LoginPage_username_input",
                        "LoginPage_password_input",
                        "LoginPage_sign_in_submit",
                        ...
                    },
                    "LandingPage": { ... },
                }

    Returns:
        LocatorPomDiff containing:
            - missing_in_locators
            - unused_in_poms
            - pages_only_in_locators
            - pages_only_in_poms

    Typical usage from tests or tools:
        diff = validate_locators_vs_pom_keys(locators_dict, pom_keys_dict)
        assert diff.is_ok(), f"Locator/POM mismatch: {diff}"
    """
    loc_pages: Set[str] = set(locators.keys())
    pom_pages: Set[str] = set(pom_keys.keys())

    pages_only_in_locators = loc_pages - pom_pages
    pages_only_in_poms = pom_pages - loc_pages

    missing_in_locators: Dict[str, Set[str]] = {}
    unused_in_poms: Dict[str, Set[str]] = {}

    for page in sorted(loc_pages & pom_pages):
        locator_keys = set(locators.get(page, {}).keys())
        expected_keys = set(pom_keys.get(page, set()))

        missing = expected_keys - locator_keys
        unused = locator_keys - expected_keys

        if missing:
            missing_in_locators[page] = missing
        if unused:
            unused_in_poms[page] = unused

    if missing_in_locators:
        logger.warning("Logical keys missing in locators.json: %s", missing_in_locators)
    if unused_in_poms:
        logger.info("Locator keys not referenced by any POM: %s", unused_in_poms)
    if pages_only_in_locators:
        logger.info(
            "Pages present only in locators.json (no POM mapping provided): %s",
            sorted(pages_only_in_locators),
        )
    if pages_only_in_poms:
        logger.warning(
            "Pages present only in POM mapping (no locators.json section): %s",
            sorted(pages_only_in_poms),
        )

    return LocatorPomDiff(
        missing_in_locators=missing_in_locators,
        unused_in_poms=unused_in_poms,
        pages_only_in_locators=pages_only_in_locators,
        pages_only_in_poms=pages_only_in_poms,
    )
