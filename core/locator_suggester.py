"""
===============================================================================
File: core/locator_suggester.py
Path: selenuim_auto/core/locator_suggester.py

Purpose:
    Take the element inventory produced by core/page_parser.py and generate a
    ranked locator suggestion CSV under discovery/raw/.

Responsibilities:
    - Choose a "best" locator for each element based on:
        * id / name attributes (preferred)
        * visible text (for buttons, links, menu items)
        * class-based CSS selectors as fallback
    - Compute a stability_score (locator robustness heuristic).
    - Use usage classification ("most", "not_common", "rare") to adjust scores.
    - Write a discovery CSV with a stable column order defined in
      core/constants.DISCOVERY_FIELDNAMES.

Key public API:
    - write_locator_suggestions_csv(page_name, elements, iteration=1,
                                    default_section="ALL") -> Path

Callers:
    - POM discovery helpers (e.g., LoginPage.parse_loaded_target_page)
    - generator_script/*_discovery.py
    - Potential future CLI tools

Dependencies:
    - Internal: core.constants, utils.logger
    - External: csv, re, datetime, pathlib
===============================================================================
"""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from utils.logger import get_logger
from core.constants import DISCOVERY_FIELDNAMES, USAGE_SCORE_MAP

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DISCOVERY_DIR = PROJECT_ROOT / "discovery"
DISCOVERY_RAW_DIR = DISCOVERY_DIR / "raw"
DISCOVERY_RAW_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Internal helpers: scoring & locator heuristics
# ---------------------------------------------------------------------------

def _usage_score(usage: str) -> int:
    """
    Map usage category -> numeric score.

    Usage categories come from core/page_parser.classify_usage() and are
    expected to be one of: "most", "not_common", "rare".

    This function is a tiny wrapper over USAGE_SCORE_MAP from core/constants,
    so that if we ever change the mapping, we do it in one place.
    """
    usage_norm = (usage or "").strip().lower()
    return int(USAGE_SCORE_MAP.get(usage_norm, 0))


def _escape_xpath_text_literal(text: str) -> str:
    """
    Safely wrap a text literal for use inside an XPath expression.

    Simple approach:
        - If there is no single quote → use single quotes around the text.
        - Else if there is no double quote → use double quotes around the text.
        - Else fallback to a concat(...) expression.

    This is defensive so that visible text like "Today's Report" won't break
    the XPath string.
    """
    if "'" not in text:
        return f"'{text}'"
    if '"' not in text:
        return f'"{text}"'

    # Mixed quotes: use concat('part1', "'", 'part2', ...)
    parts = text.split("'")
    # e.g. ["Today", "s Report"] -> concat('Today', "'", 's Report')
    concat_args = []
    for i, part in enumerate(parts):
        if part:
            concat_args.append(f"'{part}'")
        if i < len(parts) - 1:
            concat_args.append('"\'"')  # literal single-quote
    return "concat(" + ", ".join(concat_args) + ")"


def _best_locator_for_element(el: Dict[str, Any]) -> Tuple[str, str, float]:
    """
    Decide the "best" locator for an element.

    Locator candidates (in order of preference):

        1) ID-based:
            suggested_by = "id"
            locator_value = element id
            stability_score ≈ 0.9

        2) NAME-based:
            suggested_by = "name"
            locator_value = element name
            stability_score ≈ 0.8

        3) Text-based XPath for clickable / visible labels:
            suggested_by = "xpath_text"
            locator_value = //tag[normalize-space(.) = 'Text']
            stability_score ≈ 0.7

        4) Class-based CSS selector:
            suggested_by = "css_class"
            locator_value = f"{tag}.{first_class}"
            stability_score ≈ 0.5

        5) Fallback: tag + index-based XPath:
            suggested_by = "xpath_index"
            locator_value = f"(//tag)[index]"
            stability_score ≈ 0.3

    Args:
        el:
            Single element dictionary from page_parser.parse_page().

    Returns:
        (suggested_by, locator_value, stability_score)
    """
    tag = (el.get("tag") or "").strip().lower()
    el_id = (el.get("id") or "").strip()
    name = (el.get("name") or "").strip()
    text = (el.get("text") or "").strip()
    css_class = (el.get("class") or "").strip()
    index = el.get("index") or 0

    # 1) ID is usually the most stable & readable
    if el_id:
        return "id", el_id, 0.9

    # 2) NAME is also a strong candidate, especially for forms
    if name:
        return "name", name, 0.8

    # 3) Clickable / visible text → XPath by text
    clickable_tags = {"button", "a", "span", "div", "li", "label"}
    if text and tag in clickable_tags:
        literal = _escape_xpath_text_literal(text)
        locator_value = f"//{tag}[normalize-space(.) = {literal}]"
        return "xpath_text", locator_value, 0.7

    # 4) Class-based CSS selector (simple heuristic: use first class)
    if css_class:
        first_class = css_class.split()[0]
        # Avoid invalid CSS if class name is weird
        safe_class = re.sub(r"[^a-zA-Z0-9_-]", "_", first_class)
        locator_value = f"{tag}.{safe_class}" if safe_class else tag
        return "css_class", locator_value, 0.5

    # 5) Fallback: tag + index-based XPath
    try:
        idx_int = int(index)
    except Exception:
        idx_int = 1
    locator_value = f"(//{tag})[{idx_int}]" if tag else f"(//* )[{idx_int}]"
    return "xpath_index", locator_value, 0.3


# ---------------------------------------------------------------------------
# Public API: write_locator_suggestions_csv
# ---------------------------------------------------------------------------

def write_locator_suggestions_csv(
    page_name: str,
    elements: List[Dict[str, Any]],
    iteration: int = 1,
    default_section: str = "ALL",
) -> Path:
    """
    Build a ranked locator suggestion CSV for the given page and element list.

    Args:
        page_name:
            Logical page name (e.g., "LoginPage", "LandingPage").
        elements:
            List of element dicts from core.page_parser.parse_page().
        iteration:
            Discovery iteration number (1, 2, 3, ...).
        default_section:
            Initial section value for all rows. Typically "ALL", but can be
            customized later to group elements by screen/feature.

    Returns:
        Path to the created CSV file, under discovery/raw/.
    """
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"{page_name}_{default_section}_{timestamp}_itr{iteration:02d}.csv"
    csv_path = DISCOVERY_RAW_DIR / filename

    logger.info(
        "Creating locator suggestion CSV for page '%s': %s "
        "(elements=%d, iteration=%d)",
        page_name,
        csv_path,
        len(elements),
        iteration,
    )

    # Use global schema from core.constants so that:
    #   - Streamlit UI column order is stable.
    #   - locator_exporter and other tooling can rely on it.
    fieldnames = DISCOVERY_FIELDNAMES

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for el in elements:
            usage = (el.get("usage") or "").strip()
            text = (el.get("text") or "").strip()

            usage_score_val = _usage_score(usage)
            suggested_by, locator_value, stability_score = _best_locator_for_element(el)
            final_score = stability_score + usage_score_val

            tag = (el.get("tag") or "").strip()
            idx = str(el.get("index") or "").strip()
            name = (el.get("name") or "").strip()
            el_id = (el.get("id") or "").strip()

            # Default logical key: name > id > tag_index
            # Human can edit this later in Streamlit to LoginPage_username_input, etc.
            default_logical_key = name or el_id or f"{tag}_{idx}"

            row: Dict[str, Any] = {
                "is_selected": False,
                "page_name": page_name,
                "logical_key": default_logical_key,
                "suggested_by": suggested_by,
                "locator_value": locator_value,
                "usage": usage,
                "iteration": iteration,
                "section": default_section,
                "index": el.get("index", ""),
                "tag": tag,
                "type": (el.get("type") or "").strip(),
                "name": name,
                "id": el_id,
                "text": text,
                "placeholder": (el.get("placeholder") or "").strip(),
                "class": (el.get("class") or "").strip(),
                "stability_score": stability_score,
                "usage_score": usage_score_val,
                "final_score": final_score,
                "remarks": "",
            }

            writer.writerow(row)

    logger.info(
        "Locator suggestion CSV created for page '%s': %s",
        page_name,
        csv_path,
    )

    return csv_path
