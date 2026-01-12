"""
===============================================================================
File: core/page_parser.py
Path: selenuim_auto/core/page_parser.py

Purpose:
    Extract HTML elements from Selenium's rendered DOM into a flat inventory
    suitable for locator analysis and human review.

Key ideas:
    - Use BeautifulSoup + lxml to parse the DOM snapshot.
    - Classify elements into usage categories ("most", "not_common", "rare").
    - Extract user-visible text for sidebar, menu, button, table cells, etc.
    - Add extra metadata for combos (<input list="...">, rich JS widgets),
      <select> option texts, and tabular structures.

DOM Snapshot Strategy (Option A):
    Instead of relying on driver.page_source, we prefer:
        driver.execute_script("return document.documentElement.outerHTML;")
    This often gives a more accurate picture of SPAs after JS execution.
    It will NOT magically capture elements that already disappeared before
    we call parse_page(), but it is more robust than page_source in many
    modern apps.

Public API (unchanged):
    parse_page(driver, page_name) -> List[Dict[str, Any]]

Returned element dictionary fields (base set):
    index        : incremental integer per element (1-based)
    tag          : HTML tag name (lowercase)
    name         : @name attribute (or "")
    id           : @id attribute (or "")
    type         : @type attribute (or "")
    placeholder  : @placeholder attribute (or "")
    class        : normalized class string (space-separated)
    usage        : "most" | "not_common" | "rare"
    text         : user-visible label text where applicable ("" otherwise)

Additional optional fields (non-breaking):
    list                 : @list attribute for <input list="...">
    datalist_options     : list of option texts for associated <datalist>
    select_options       : list of visible texts for <select> options
    is_combo             : bool, True if detected as JS combo/autocomplete
    combo_hint           : textual hint about combo detection
===============================================================================
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from bs4 import BeautifulSoup
from selenium.webdriver.remote.webdriver import WebDriver

from utils.logger import get_logger
from core.constants import (
    ALL_TARGET_TAGS,
    INTERACTIVE_TAGS,
    INFORMATIONAL_TAGS,
    STRUCTURAL_TAGS,
    INPUT_HIGH_PRIORITY_TYPES,
    TEXT_PRIORITY_TAGS,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Usage classification
# ---------------------------------------------------------------------------

def classify_usage(tag: str, attrs: Dict[str, Any]) -> str:
    """
    Determine usage category for an element.

    Rules:
        - <input> with high-priority type or list="..." -> "most"
        - Tag in INTERACTIVE_TAGS                       -> "most"
        - Tag in INFORMATIONAL_TAGS                    -> "not_common"
        - Tag in STRUCTURAL_TAGS or unknown            -> "rare"

    These categories feed into USAGE_SCORE_MAP inside constants.py and are
    used by locator_suggester to prioritize candidate locators.
    """
    tag = tag.lower()

    # Special handling for <input>
    if tag == "input":
        input_type = str(attrs.get("type", "")).lower()
        if input_type in INPUT_HIGH_PRIORITY_TYPES:
            return "most"

        # HTML5 combo box: <input list="...">
        if attrs.get("list"):
            return "most"

        # Aria/role-based combos, e.g. React/MUI autocomplete
        role = str(attrs.get("role", "")).lower()
        aria_haspopup = str(attrs.get("aria-haspopup", "")).lower()
        aria_autocomplete = str(attrs.get("aria-autocomplete", "")).lower()

        if role == "combobox" or aria_haspopup == "listbox" or aria_autocomplete == "list":
            return "most"

    if tag in INTERACTIVE_TAGS:
        return "most"

    if tag in INFORMATIONAL_TAGS:
        return "not_common"

    # Fallback: treat structural or unknown tags as "rare"
    return "rare"


# ---------------------------------------------------------------------------
# FormElementParser
# ---------------------------------------------------------------------------

class FormElementParser:
    """
    BeautifulSoup-based parser that extracts UI-relevant HTML elements.

    It walks the rendered DOM snapshot and collects a flat list of element
    dictionaries (see module docstring for fields).

    This class is intentionally stateful (self.elements, self._counter) so
    that debugging and logging can summarize parse coverage.
    """

    def __init__(self, html: str) -> None:
        self.elements: List[Dict[str, Any]] = []
        self._counter: int = 0

        logger.debug(
            "FormElementParser: starting parse; HTML length=%d characters",
            len(html),
        )

        # lxml parser is robust and plays nicely with BeautifulSoup
        self.soup = BeautifulSoup(html, "lxml")

        # Map datalist id -> list of option texts (for <input list="...">)
        self._datalist_map = self._build_datalist_map()

        # Perform the main parse
        self._parse()

    # --------------------------- helpers --------------------------------- #

    def _build_datalist_map(self) -> Dict[str, List[str]]:
        """
        Build a mapping of datalist id -> list of option values/texts.

        Used to enrich <input list="..."> elements (HTML5 combo behavior).
        """
        datalist_map: Dict[str, List[str]] = {}

        for dl in self.soup.find_all("datalist"):
            dl_id = dl.get("id")
            if not dl_id:
                continue

            options: List[str] = []
            for opt in dl.find_all("option"):
                val = opt.get("value")
                if not val:
                    # Fallback to visible text
                    val = opt.get_text(" ", strip=True)
                if val:
                    options.append(val)

            datalist_map[dl_id] = options

        logger.debug(
            "FormElementParser: built datalist map with %d entries",
            len(datalist_map),
        )
        return datalist_map

    def _extract_visible_text(self, tag_name: str, el) -> str:
        """
        Extract user-visible text for the element.

        Strategy:
            - For TEXT_PRIORITY_TAGS, use get_text(" ", strip=True).
            - Trim very long text to avoid massive entries in CSV.
            - For non-priority tags, we may later extend logic to inspect
              aria-label, title, or child spans, if necessary.
        """
        tag = tag_name.lower()

        if tag in TEXT_PRIORITY_TAGS:
            text = el.get_text(" ", strip=True)
            if not text:
                # Fallbacks for empty text but meaningful attributes
                text = el.get("aria-label", "") or el.get("title", "")

            if text and len(text) > 300:
                text = text[:297] + "..."
            return text

        # Fallback for some interactive elements with no text but label attributes
        if tag in INTERACTIVE_TAGS:
            text = el.get("aria-label", "") or el.get("title", "")
            if text and len(text) > 300:
                text = text[:297] + "..."
            return text

        return ""

    def _detect_combo_metadata(self, tag_name: str, attrs: Dict[str, Any]) -> Dict[str, Any]:
        """
        Detect heuristics for JS-driven combo boxes / autocomplete widgets.

        This does NOT guarantee we capture all SPA-specific combos, but we
        try to be helpful by marking inputs that look like combos.
        """
        meta: Dict[str, Any] = {}
        tag = tag_name.lower()
        if tag != "input":
            return meta

        role = str(attrs.get("role", "")).lower()
        aria_haspopup = str(attrs.get("aria-haspopup", "")).lower()
        aria_autocomplete = str(attrs.get("aria-autocomplete", "")).lower()
        css_class = " ".join(attrs.get("class", [])) if isinstance(attrs.get("class", ""), list) else attrs.get("class", "")

        hints: List[str] = []

        if role == "combobox":
            hints.append("role=combobox")
        if aria_haspopup == "listbox":
            hints.append("aria-haspopup=listbox")
        if aria_autocomplete == "list":
            hints.append("aria-autocomplete=list")
        if isinstance(css_class, str) and any(
            kw in css_class.lower()
            for kw in ("autocomplete", "select", "dropdown", "combo")
        ):
            hints.append(f"class={css_class!r}")

        if hints:
            meta["is_combo"] = True
            meta["combo_hint"] = ", ".join(hints)

        return meta

    # --------------------------- main parse ------------------------------ #

    def _parse(self) -> None:
        """
        Internal implementation: parse HTML and populate self.elements.
        """
        tag_counter: Counter[str] = Counter()

        for el in self.soup.find_all(ALL_TARGET_TAGS):
            self._counter += 1
            tag_name = el.name.lower()
            attrs = el.attrs
            tag_counter[tag_name] += 1

            # Normalize class attribute to a single space-separated string
            class_attr = attrs.get("class", "")
            if isinstance(class_attr, list):
                class_attr = " ".join(class_attr)

            usage_category = classify_usage(tag_name, attrs)
            visible_text = self._extract_visible_text(tag_name, el)

            element_info: Dict[str, Any] = {
                "index": self._counter,
                "tag": tag_name,
                "name": attrs.get("name", ""),
                "id": attrs.get("id", ""),
                "type": attrs.get("type", ""),
                "placeholder": attrs.get("placeholder", ""),
                "class": class_attr,
                "usage": usage_category,
                "text": visible_text,
            }

            # Special handling: HTML5 combo input (input[list="..."])
            if tag_name == "input":
                list_id = attrs.get("list", "")
                if list_id:
                    element_info["list"] = list_id
                    element_info["datalist_options"] = self._datalist_map.get(list_id, [])

                # Additional detection for JS combos / autocompletes
                combo_meta = self._detect_combo_metadata(tag_name, attrs)
                element_info.update(combo_meta)

            # Special handling: <select> options snapshot
            if tag_name == "select":
                option_texts: List[str] = []
                for opt in el.find_all("option"):
                    t = opt.get_text(" ", strip=True)
                    if t:
                        option_texts.append(t)
                element_info["select_options"] = option_texts

            self.elements.append(element_info)

        # Debug summary for parser coverage
        logger.debug(
            "FormElementParser: parsed %d elements. Tag distribution: %s",
            len(self.elements),
            dict(tag_counter),
        )

        # Focused debug: combo-like inputs and selects
        combo_inputs = [
            e for e in self.elements if e["tag"] == "input" and e.get("is_combo")
        ]
        selects = [e for e in self.elements if e["tag"] == "select"]

        logger.debug(
            "FormElementParser: found %d combo-like <input> and %d <select> elements.",
            len(combo_inputs),
            len(selects),
        )

    def get_results(self) -> List[Dict[str, Any]]:
        """Return the parsed element list."""
        return self.elements


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _get_dom_snapshot(driver: WebDriver) -> str:
    """
    Obtain a snapshot of the current DOM as an HTML string.

    Strategy:
        1. Try to use JavaScript to return document.documentElement.outerHTML.
        2. If JS execution fails for some reason, fall back to driver.page_source.

    This function is isolated so that any future enhancements
    (e.g., shadow DOM flattening) can be added here.
    """
    try:
        html = driver.execute_script("return document.documentElement.outerHTML;")
        if isinstance(html, str) and html.strip():
            return html
    except Exception as exc:  # pragma: no cover - extremely defensive
        logger.debug("DOM snapshot via execute_script failed: %s", exc)

    # Fallback: standard page_source
    logger.debug("Falling back to driver.page_source for DOM snapshot.")
    return driver.page_source or ""


def parse_page(driver: WebDriver, page_name: str) -> List[Dict[str, Any]]:
    """
    Parse rendered HTML from Selenium's WebDriver into an element inventory.

    Args:
        driver:
            Selenium WebDriver instance (already navigated to target page).
        page_name:
            Logical page name for logging only (e.g. "LoginPage").

    Returns:
        List of element dictionaries with keys:
            index, tag, name, id, type, placeholder, class, usage, text
        plus some optional metadata fields for combos and dropdowns:

            list, datalist_options, select_options,
            is_combo, combo_hint
    """
    logger.info("Parsing rendered HTML for page: %s", page_name)

    html = _get_dom_snapshot(driver)

    if not html:
        logger.warning(
            "Empty DOM snapshot received from driver for page '%s'.",
            page_name,
        )
        return []

    parser = FormElementParser(html)
    results = parser.get_results()

    logger.info(
        "Parsed %d elements with usage classification on page '%s'",
        len(results),
        page_name,
    )

    return results

