"""
===============================================================================
File: core/scenario_manager.py
Path: selenuim_auto/core/scenario_manager.py

Purpose:
    Central helper to load "scenario" data from CSVs and, specifically,
    discovery inputs from data/discovery_inputs.csv.

    This decouples:
        - POMs (how to interact with the page)
        - Test / discovery data (what values to use)
        - Streamlit (which page/scenario/test to run)

Key ideas:
    - One CSV: data/discovery_inputs.csv
    - Columns (wide schema to support scenarios & tests):

        page_name           : Logical page name (e.g. "LoginPage").
        pom_class           : Name of the POM class (e.g. "LoginPage").
        scenario_id         : Scenario identifier (e.g. "SC01").
        scenario_description: Human-readable description of the scenario.
        test_id             : Test identifier within the scenario (e.g. "T001").
        test_description    : Human-readable test description.
        data_name           : Input key used in code (e.g. "username", "from_date").
        data_value          : Actual value for that input.
        is_active           : Flag to enable/disable row ("true"/"1"/"yes" → active).
        remarks             : Free-text notes for documentation.

Public API:
    - load_discovery_inputs(page_name, scenario_id=None, test_id=None)
        → returns dict[data_name] = data_value

    - list_scenarios_and_tests_for_page(page_name)
        → returns:
            ([(scenario_id, scenario_description), ...],
             [(test_id, test_description), ...])

This lets:
    - generator_script/*_discovery.py obtain input values based on
      page + scenario + test.
    - streamlit_app.py populate dropdowns for scenario_id and test_id
      for a given page_name.
===============================================================================
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple, List

import csv

from utils.logger import get_logger

logger = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DISCOVERY_INPUTS_CSV = DATA_DIR / "discovery_inputs.csv"


def load_discovery_inputs(
    page_name: str,
    scenario_id: Optional[str] = None,
    test_id: Optional[str] = None,
) -> Dict[str, str]:
    """
    Load discovery input values for a given page + scenario + test.

    Filter logic:
        - Always filter by page_name.
        - If scenario_id is provided, filter rows by that scenario_id.
        - If test_id is provided, further filter by that test_id.
        - Only rows where is_active is truthy are considered.

    Args:
        page_name:
            Logical page name as used in POMs (e.g. "LoginPage",
            "LandingAppTypeSelectPage").
        scenario_id:
            Scenario identifier (e.g., "SC01"). If None, all scenarios
            for the page are considered.
        test_id:
            Test identifier within the scenario (e.g., "T001"). If None,
            all tests under the scenario (or page) are considered.

    Returns:
        A dict mapping:
            data_name -> data_value

        Example:
            {
                "username": "user",
                "password": "Admin@123",
                "from_date": "01/01/2025",
                "to_date": "31/12/2025",
            }

    Notes:
        - Only rows where is_active is truthy ("true", "1", "yes", "y"
          case-insensitive) are considered.
        - If the CSV file does not exist, an empty dict is returned with a warning.
    """
    if not DISCOVERY_INPUTS_CSV.exists():
        logger.warning(
            "Discovery inputs CSV not found at %s. Returning empty dict.",
            DISCOVERY_INPUTS_CSV,
        )
        return {}

    results: Dict[str, str] = {}

    with DISCOVERY_INPUTS_CSV.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if (row.get("page_name") or "").strip() != page_name:
                continue

            # Scenario filter (if specified)
            if scenario_id:
                if (row.get("scenario_id") or "").strip() != scenario_id:
                    continue

            # Test filter (if specified)
            if test_id:
                if (row.get("test_id") or "").strip() != test_id:
                    continue

            is_active_raw = (row.get("is_active") or "").strip().lower()
            is_active = is_active_raw in {"1", "true", "yes", "y"}

            if not is_active:
                continue

            data_name = (row.get("data_name") or "").strip()
            data_value = (row.get("data_value") or "").strip()

            if not data_name:
                continue

            results[data_name] = data_value

    logger.info(
        "Loaded discovery inputs for page='%s', scenario_id='%s', test_id='%s': keys=%s",
        page_name,
        scenario_id,
        test_id,
        sorted(results.keys()),
    )
    return results


def list_scenarios_and_tests_for_page(
    page_name: str,
) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """
    List distinct scenarios and tests available for a given page.

    Args:
        page_name:
            Logical page name (e.g. "LoginPage", "LandingAppTypeSelectPage").

    Returns:
        A tuple:
            (scenario_list, test_list)

        where:
            scenario_list = [(scenario_id, scenario_description), ...]
            test_list     = [(test_id, test_description), ...]

        The lists are sorted by their IDs. If the CSV does not exist,
        both lists are empty.

    Intended usage:
        - streamlit_app.py can call this to populate dropdowns:
              scenario_id + description
              test_id + description
    """
    scenarios: Dict[str, str] = {}
    tests: Dict[str, str] = {}

    if not DISCOVERY_INPUTS_CSV.exists():
        logger.warning(
            "Discovery inputs CSV not found at %s. Returning empty scenario/test lists.",
            DISCOVERY_INPUTS_CSV,
        )
        return [], []

    with DISCOVERY_INPUTS_CSV.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if (row.get("page_name") or "").strip() != page_name:
                continue

            sid = (row.get("scenario_id") or "").strip()
            sdesc = (row.get("scenario_description") or "").strip()
            tid = (row.get("test_id") or "").strip()
            tdesc = (row.get("test_description") or "").strip()

            if sid:
                # Do not overwrite if already present; first description wins
                scenarios.setdefault(sid, sdesc)
            if tid:
                tests.setdefault(tid, tdesc)

    scenario_list: List[Tuple[str, str]] = [
        (sid, scenarios[sid]) for sid in sorted(scenarios.keys())
    ]
    test_list: List[Tuple[str, str]] = [
        (tid, tests[tid]) for tid in sorted(tests.keys())
    ]

    logger.info(
        "For page='%s', found %d scenarios and %d tests.",
        page_name,
        len(scenario_list),
        len(test_list),
    )

    return scenario_list, test_list
