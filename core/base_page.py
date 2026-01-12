"""
===============================================================================
File: core/base_page.py
Path: selenuim_auto/core/base_page.py

Purpose:
    Base class for all Page Objects. Centralizes framework configuration,
    locator loading, Selenium waits, demo-mode behavior, and high-level
    browser/element actions.

Responsibilities:
    - Load framework config (config/config.json).
    - Load locators (config/locators.json) and resolve logical keys.
    - Provide common browser navigation helpers (open_url, back/forward, etc.).
    - Provide common element interactions (click, type, hover, select, etc.).
    - Provide synchronization helpers (wait_visible, wait_clickable, page load).
    - Provide screenshot and JavaScript utility methods.

Key public API:
    - BasePage(driver: WebDriver, page_name: str)
    - find(key: str)
    - click(key: str) -> None
    - type(key: str, text: str) -> None
    - open_url(url: str) -> None
    - upload_file(key: str, file_path: str) -> None
    - wait_visible(key: str, timeout: int | None = None)
    - wait_clickable(key: str, timeout: int | None = None)
    - wait_for_page_load(timeout: int | None = None) -> None
    - take_screenshot(file_name: str) -> str
    - is_current_page() -> bool
    - wait_for_page_identity(timeout: int | None = None) -> None

Callers:
    - All POMs in pages/ (LoginPage, LandingPage, etc.).
    - Tests under tests/.
    - Potentially generator_script/* and other tooling modules.

Dependencies:
    - Internal: utils.logger, utils.json_utils,
                Exception.locator_not_defined,
                Exception.page_identity_timeout,
                Exception.business_exceptions
    - External: selenium, allure (optional), pathlib, time
===============================================================================
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Tuple, Optional

from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException, NoSuchElementException

try:
    import allure  # type: ignore
except ImportError:  # pragma: no cover - allure is optional
    allure = None  # type: ignore

from utils.logger import get_logger
from utils.json_utils import load_json

from exceptions import (
    LocatorNotDefinedError,
    PageIdentityTimeoutError,
    FrameworkConfigError,
)


# --------------------------------------------------------------------------- #
# Paths & shared constants
# --------------------------------------------------------------------------- #

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"
LOCATORS_PATH = CONFIG_DIR / "locators.json"
SCREENSHOT_DIR = PROJECT_ROOT / "reports" / "screenshots"


class BasePage:
    
    """
    Base class for all Page Objects (POMs).

    Handles:
    - Framework config loading (demo_mode, demo_delay, default_timeout).
    - Locator loading & resolution based on logical keys.
    - Selenium waits & interactions.
    - Common browser utilities (navigation, window, alerts).
    """

    # Class-level caches so multiple POMs do not reload files repeatedly.
    _config_cache: Dict[str, Any] = {}
    _locators_cache: Dict[str, Dict[str, Any]] = {}

    def __init__(self, driver: WebDriver, page_name: str) -> None:
        """
        Initialize the BasePage for a specific page_name.

        Args:
            driver: Selenium WebDriver instance.
            page_name: Logical page name as used in config/locators.json
                       (e.g. "LoginPage", "LandingPage").
        """
        self.driver = driver
        self.page_name = page_name
        self.logger = get_logger(f"{self.__class__.__name__}.{page_name}")

        self.logger.debug("Initializing BasePage for page '%s'", page_name)

        self._framework_config = self._load_framework_config()
        self._locators = self._load_locators()

        self.demo_mode: bool = bool(self._framework_config.get("demo_mode", False))
        self.demo_delay: float = float(self._framework_config.get("demo_delay", 0.5))
        self.default_timeout: int = int(self._framework_config.get("default_timeout", 10))
        self.login_url: str = str(self._framework_config.get("login_url", ""))
       
        self.logger.debug("Framework config loaded: %s", self._framework_config)

        self.wait = WebDriverWait(self.driver, self.default_timeout)

        self.logger.debug(
            "BasePage initialized: demo_mode=%s, demo_delay=%s, default_timeout=%s,login_url=%s",
            self.demo_mode,
            self.demo_delay,
            self.default_timeout,
            self.login_url,
        )

    # ------------------------------------------------------------------ #
    # Internal helpers: config & locators
    # ------------------------------------------------------------------ #

    @classmethod
    def _load_framework_config(cls) -> Dict[str, Any]:
        """
        Load framework configuration from config/config.json (cached).

        Raises:
            FrameworkConfigError: if the config file cannot be loaded.
        """
        if cls._config_cache:
            return cls._config_cache

        if not CONFIG_PATH.exists():
            raise FrameworkConfigError(
                f"Framework config file not found at: {CONFIG_PATH}"
            )

        config = load_json(CONFIG_PATH, default={})
        if not isinstance(config, dict):
            raise FrameworkConfigError(
                f"Framework config must be a JSON object. Got: {type(config)}"
            )

        cls._config_cache = config
        return cls._config_cache

    @classmethod
    def _load_locators(cls) -> Dict[str, Dict[str, Any]]:
        """
        Load locators from config/locators.json (cached).

        Returns:
            A mapping of page_name -> { logical_key -> {by, value, ...} }

        Raises:
            FrameworkConfigError: if the locators file is missing or invalid.
        """
        if cls._locators_cache:
            return cls._locators_cache

        if not LOCATORS_PATH.exists():
            raise FrameworkConfigError(
                f"Locators config file not found at: {LOCATORS_PATH}"
            )

        locators_data = load_json(LOCATORS_PATH, default={})
        if not isinstance(locators_data, dict):
            raise FrameworkConfigError(
                f"Locators config must be a JSON object. Got: {type(locators_data)}"
            )

        cls._locators_cache = locators_data
        return cls._locators_cache

    def _get_page_locators(self) -> Dict[str, Dict[str, Any]]:
        """
        Get the locator dictionary for the current page.

        Raises:
            LocatorNotDefinedError: if the page_name is not defined in locators.json.
        """
        if self.page_name not in self._locators:
            raise LocatorNotDefinedError(
                page_name=self.page_name,
                key="*",
                message=(
                    f"Page '{self.page_name}' not found in locators config. "
                    f"Ensure config/locators.json has a section for this page."
                ),
            )
        return self._locators[self.page_name]

    @staticmethod
    def _map_by(by_str: str) -> By:
        """
        Map string form of 'by' to Selenium's By enum.

        Args:
            by_str: string such as "id", "name", "css", "xpath", etc.

        Raises:
            FrameworkConfigError: if the 'by' is unsupported.
        """
        mapping = {
            "id": By.ID,
            "name": By.NAME,
            "css": By.CSS_SELECTOR,
            "css_selector": By.CSS_SELECTOR,
            "xpath": By.XPATH,
            "link_text": By.LINK_TEXT,
            "partial_link_text": By.PARTIAL_LINK_TEXT,
            "tag_name": By.TAG_NAME,
            "class_name": By.CLASS_NAME,
        }

        normalized = by_str.strip().lower()
        if normalized not in mapping:
            raise FrameworkConfigError(
                f"Unsupported locator 'by': '{by_str}'. "
                f"Supported values: {', '.join(sorted(mapping.keys()))}"
            )
        return mapping[normalized]

    def _get_locator(self, key: str) -> Tuple[By, str]:
        """
        Resolve a logical locator key into a (By, value) pair.

        Args:
            key: Logical locator key in config/locators.json.

        Raises:
            LocatorNotDefinedError: if the key is not defined for this page.
        """
        page_locators = self._get_page_locators()
        if key not in page_locators:
            raise LocatorNotDefinedError(page_name=self.page_name, key=key)

        locator_info = page_locators[key]
        by_str = locator_info.get("by")
        value = locator_info.get("value")

        if not by_str or not value:
            raise LocatorNotDefinedError(
                page_name=self.page_name,
                key=key,
                message=(
                    f"Locator for key '{key}' on page '{self.page_name}' is incomplete. "
                    f"Expected 'by' and 'value'. Got: {locator_info!r}"
                ),
            )

        by = self._map_by(by_str)
        return by, str(value)

    def _apply_demo_delay(self) -> None:
        """Sleep for demo_delay seconds when demo_mode is enabled."""
        if self.demo_mode and self.demo_delay > 0:
            time.sleep(self.demo_delay)

    # ------------------------------------------------------------------ #
    # Core element resolution
    # ------------------------------------------------------------------ #

    def find(self, key: str):
        """
        Find a WebElement by logical locator key.

        Args:
            key: logical locator key.

        Returns:
            Selenium WebElement.

        Raises:
            LocatorNotDefinedError: if locator key is not configured.
            NoSuchElementException: if element not found in the DOM.
        """
        by, value = self._get_locator(key)
        self.logger.debug("Finding element %s via (%s, %s)", key, by, value)
        return self.driver.find_element(by, value)

    # ------------------------------------------------------------------ #
    # Browser control
    # ------------------------------------------------------------------ #

    def open_url(self, url: str) -> None:
        """Open the given URL in the current browser window."""
        self.logger.info("Opening URL: %s", url)
        self.driver.get(url)
        self._apply_demo_delay()

    def maximize_window(self) -> None:
        """Maximize the current browser window."""
        self.logger.debug("Maximizing browser window.")
        self.driver.maximize_window()
        self._apply_demo_delay()

    def refresh_page(self) -> None:
        """Refresh the current page."""
        self.logger.info("Refreshing current page.")
        self.driver.refresh()
        self._apply_demo_delay()

    def navigate_back(self) -> None:
        """Navigate back in browser history."""
        self.logger.info("Navigating back in browser history.")
        self.driver.back()
        self._apply_demo_delay()

    def navigate_forward(self) -> None:
        """Navigate forward in browser history."""
        self.logger.info("Navigating forward in browser history.")
        self.driver.forward()
        self._apply_demo_delay()

    # ------------------------------------------------------------------ #
    # Element interaction (semantic wrappers)
    # ------------------------------------------------------------------ #

    def click(self, key: str) -> None:
        """Click element identified by locator key."""
        element = self.wait_clickable(key)
        self.logger.info("Clicking element: %s", key)
        element.click()
        self._apply_demo_delay()

    def type(self, key: str, text: str) -> None:
        """Type text into element identified by locator key."""
        element = self.wait_visible(key)
        self.logger.info("Typing into element %s: %s", key, text)
        element.clear()
        element.send_keys(text)
        self._apply_demo_delay()

    # Aliases with more business-friendly names
    def enter_text(self, key: str, text: str) -> None:
        """Alias for type(key, text)."""
        self.type(key, text)

    def clear_text(self, key: str) -> None:
        """Clear text from input field."""
        element = self.wait_visible(key)
        self.logger.info("Clearing text from element: %s", key)
        element.clear()
        self._apply_demo_delay()

    def click_element(self, key: str) -> None:
        """Alias for click(key)."""
        self.click(key)

    def double_click(self, key: str) -> None:
        """Perform a double-click on an element."""
        element = self.wait_clickable(key)
        self.logger.info("Double-clicking element: %s", key)
        ActionChains(self.driver).double_click(element).perform()
        self._apply_demo_delay()

    def right_click(self, key: str) -> None:
        """Perform a context-click (right click) on an element."""
        element = self.wait_clickable(key)
        self.logger.info("Right-clicking element: %s", key)
        ActionChains(self.driver).context_click(element).perform()
        self._apply_demo_delay()

    def hover(self, key: str) -> None:
        """Move mouse over an element."""
        element = self.wait_visible(key)
        self.logger.info("Hovering over element: %s", key)
        ActionChains(self.driver).move_to_element(element).perform()
        self._apply_demo_delay()

    def scroll_to(self, key: str) -> None:
        """Scroll until the element is in view."""
        element = self.wait_visible(key)
        self.logger.info("Scrolling to element: %s", key)
        self.driver.execute_script("arguments[0].scrollIntoView(true);", element)
        self._apply_demo_delay()

    # ------------------------------------------------------------------ #
    # Selection controls (dropdowns, checkboxes, radios, combos)
    # ------------------------------------------------------------------ #

    def _get_select(self, key: str) -> Select:
        element = self.wait_visible(key)
        return Select(element)

    def select_dropdown_by_text(self, key: str, text: str) -> None:
        """Select option in <select> dropdown by visible text."""
        self.logger.info("Selecting '%s' by visible text in dropdown: %s", text, key)
        self._get_select(key).select_by_visible_text(text)
        self._apply_demo_delay()

    def select_dropdown_by_value(self, key: str, value: str) -> None:
        """Select option in <select> dropdown by value attribute."""
        self.logger.info("Selecting '%s' by value in dropdown: %s", value, key)
        self._get_select(key).select_by_value(value)
        self._apply_demo_delay()

    def select_dropdown_by_index(self, key: str, index: int) -> None:
        """Select option in <select> dropdown by index."""
        self.logger.info("Selecting index %s in dropdown: %s", index, key)
        self._get_select(key).select_by_index(index)
        self._apply_demo_delay()

    def select_combobox(self, key: str, value: str) -> None:
        """
        Handle custom combo box (e.g. MUI Select) by typing/clicking.

        Note: This is a generic implementation; POMs can override for specific apps.
        """
        self.logger.info("Selecting value '%s' in combobox: %s", value, key)
        element = self.wait_clickable(key)
        element.click()
        element.clear()
        element.send_keys(value)
        element.send_keys(Keys.ENTER)
        self._apply_demo_delay()

    def select_checkbox(self, key: str) -> None:
        """Ensure checkbox element is selected."""
        element = self.wait_clickable(key)
        if not element.is_selected():
            self.logger.info("Selecting checkbox: %s", key)
            element.click()
            self._apply_demo_delay()

    def deselect_checkbox(self, key: str) -> None:
        """Ensure checkbox element is not selected."""
        element = self.wait_clickable(key)
        if element.is_selected():
            self.logger.info("Deselecting checkbox: %s", key)
            element.click()
            self._apply_demo_delay()

    def select_radio_button(self, key: str) -> None:
        """Select radio button element."""
        element = self.wait_clickable(key)
        if not element.is_selected():
            self.logger.info("Selecting radio button: %s", key)
            element.click()
            self._apply_demo_delay()

    def toggle_switch(self, key: str) -> None:
        """Toggle a switch-like component."""
        element = self.wait_clickable(key)
        self.logger.info("Toggling switch: %s", key)
        element.click()
        self._apply_demo_delay()

    # ------------------------------------------------------------------ #
    # Date & file handling
    # ------------------------------------------------------------------ #

    def select_date(self, key: str, date_str: str) -> None:
        """
        Select date using date picker or direct input (generic helper).

        By default:
        - Clears the field.
        - Types the given date_str.
        - Presses ENTER.
        """
        self.logger.info("Selecting date '%s' in element: %s", date_str, key)
        element = self.wait_visible(key)
        element.clear()
        element.send_keys(date_str)
        element.send_keys(Keys.ENTER)
        self._apply_demo_delay()

    def upload_file(self, key: str, file_path: str | Path) -> None:
        """
        Upload a file via <input type="file">.

        Args:
            key: logical locator of the input[type=file].
            file_path: path to the file to upload.
        """
        file_path = Path(file_path).resolve()
        self.logger.info("Uploading file '%s' via element: %s", file_path, key)
        element = self.wait_visible(key)
        element.send_keys(str(file_path))
        self._apply_demo_delay()

    def download_file(self, key: str) -> None:
        """
        Trigger file download by clicking element.

        Note: Actual verification of downloaded file should be handled
        outside this method (e.g. checking download directory).
        """
        self.logger.info("Triggering file download via element: %s", key)
        self.click(key)

    # ------------------------------------------------------------------ #
    # Waits & synchronization
    # ------------------------------------------------------------------ #

    def wait_visible(self, key: str, timeout: Optional[int] = None):
        """
        Wait until element located by key is visible.

        Returns:
            WebElement after it becomes visible.
        """
        by, value = self._get_locator(key)
        timeout = timeout or self.default_timeout
        self.logger.debug(
            "Waiting up to %s seconds for element %s to be visible (%s, %s)",
            timeout,
            key,
            by,
            value,
        )
        try:
            return WebDriverWait(self.driver, timeout).until(
                EC.visibility_of_element_located((by, value))
            )
        except TimeoutException as exc:
            self.logger.error(
                "Timeout waiting for element %s to be visible on page %s",
                key,
                self.page_name,
            )
            raise

    def wait_clickable(self, key: str, timeout: Optional[int] = None):
        """
        Wait until element located by key is clickable.

        Returns:
            WebElement after it becomes clickable.
        """
        by, value = self._get_locator(key)
        timeout = timeout or self.default_timeout
        self.logger.debug(
            "Waiting up to %s seconds for element %s to be clickable (%s, %s)",
            timeout,
            key,
            by,
            value,
        )
        try:
            return WebDriverWait(self.driver, timeout).until(
                EC.element_to_be_clickable((by, value))
            )
        except TimeoutException as exc:
            self.logger.error(
                "Timeout waiting for element %s to be clickable on page %s",
                key,
                self.page_name,
            )
            raise

    def wait_for_page_load(self, timeout: Optional[int] = None) -> None:
        """
        Generic wait for document.readyState == 'complete'.
        """
        timeout = timeout or self.default_timeout
        self.logger.debug("Waiting for page load complete (timeout=%s)", timeout)

        def _ready_state_complete(driver: WebDriver) -> bool:
            return driver.execute_script("return document.readyState") == "complete"

        try:
            WebDriverWait(self.driver, timeout).until(_ready_state_complete)
        except TimeoutException as exc:
            self.logger.error("Timeout waiting for document.readyState == 'complete'")
            raise

    def wait_for_text(self, key: str, text: str, timeout: Optional[int] = None) -> None:
        """
        Wait until element text contains the given substring.
        """
        timeout = timeout or self.default_timeout
        self.logger.debug(
            "Waiting for text '%s' to appear in element %s (timeout=%s)",
            text,
            key,
            timeout,
        )

        def _text_present(driver: WebDriver) -> bool:
            element = self.find(key)
            return text in (element.text or "")

        try:
            WebDriverWait(self.driver, timeout).until(_text_present)
        except TimeoutException as exc:
            self.logger.error(
                "Timeout waiting for text '%s' in element %s on page %s",
                text,
                key,
                self.page_name,
            )
            raise

    # ------------------------------------------------------------------ #
    # Validation & queries
    # ------------------------------------------------------------------ #

    def get_element_text(self, key: str) -> str:
        """Return the visible text of element."""
        element = self.wait_visible(key)
        text = element.text or ""
        self.logger.debug("Text of element %s: %s", key, text)
        return text

    def get_element_attribute(self, key: str, attribute: str) -> str:
        """
        Return the value of a given attribute.
        
        Raises:
            FrameworkConfigError: if the attribute value is None or empty.
        """
        element = self.wait_visible(key)
        value = element.get_attribute(attribute)
        
        if value is None:
            self.logger.error(
                "Attribute '%s' not found on element %s", attribute, key
            )
            raise FrameworkConfigError(
                f"Attribute '{attribute}' not found or is None on element '{key}' "
                f"on page '{self.page_name}'"
            )
        
        self.logger.debug(
            "Attribute '%s' of element %s: %s", attribute, key, value
        )
        return value

    def is_element_displayed(self, key: str) -> bool:
        """Check if element is displayed."""
        try:
            displayed = self.find(key).is_displayed()
            self.logger.debug("Element %s displayed: %s", key, displayed)
            return displayed
        except NoSuchElementException:
            self.logger.debug("Element %s not found for is_displayed check", key)
            return False

    def is_element_enabled(self, key: str) -> bool:
        """Check if element is enabled."""
        try:
            enabled = self.find(key).is_enabled()
            self.logger.debug("Element %s enabled: %s", key, enabled)
            return enabled
        except NoSuchElementException:
            self.logger.debug("Element %s not found for is_enabled check", key)
            return False

    def is_element_selected(self, key: str) -> bool:
        """Check if element is selected."""
        try:
            selected = self.find(key).is_selected()
            self.logger.debug("Element %s selected: %s", key, selected)
            return selected
        except NoSuchElementException:
            self.logger.debug("Element %s not found for is_selected check", key)
            return False

    # ------------------------------------------------------------------ #
    # Keyboard & mouse advanced actions
    # ------------------------------------------------------------------ #

    def press_key(self, key: str, key_code) -> None:
        """
        Send a specific key (e.g. ENTER, TAB) to element.

        Args:
            key: logical locator key of the target element.
            key_code: e.g. selenium.webdriver.common.keys.Keys.ENTER
        """
        element = self.wait_visible(key)
        self.logger.info("Pressing key %s on element: %s", key_code, key)
        element.send_keys(key_code)
        self._apply_demo_delay()

    def drag_and_drop(self, source_key: str, target_key: str) -> None:
        """Drag from source element to target element."""
        source = self.wait_visible(source_key)
        target = self.wait_visible(target_key)
        self.logger.info("Dragging element %s to element %s", source_key, target_key)
        ActionChains(self.driver).drag_and_drop(source, target).perform()
        self._apply_demo_delay()

    def resize_window(self, width: int, height: int) -> None:
        """Resize browser window."""
        self.logger.info("Resizing window to %sx%s", width, height)
        self.driver.set_window_size(width, height)
        self._apply_demo_delay()

    # ------------------------------------------------------------------ #
    # Utilities & JavaScript
    # ------------------------------------------------------------------ #

    def take_screenshot(self, file_name: str) -> str:
        """
        Save screenshot to reports/screenshots and optionally attach to Allure.

        Returns:
            The full path to the saved screenshot as a string.
        """
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        file_path = SCREENSHOT_DIR / file_name
        if not file_path.suffix:
            file_path = file_path.with_suffix(".png")

        self.logger.info("Taking screenshot: %s", file_path)
        self.driver.save_screenshot(str(file_path))

        if allure is not None:
            allure.attach.file(
                str(file_path),
                name=file_path.name,
                attachment_type=getattr(allure.attachment_type, "PNG", None),
            )

        return str(file_path)

    def attach_screenshot(self, name: str = "screenshot") -> str:
        """
        Backwards-compatible alias for take_screenshot().

        Returns:
            The full path to the saved screenshot as a string.
        """
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        filename = f"{name}_{timestamp}.png"
        return self.take_screenshot(filename)

    def highlight_element(self, key: str) -> None:
        """
        Temporarily highlight element using JavaScript (useful for demo/debug).

        Note: This does not restore the original style if it is complex;
        it simply sets a border and then waits for demo_delay.
        """
        element = self.wait_visible(key)
        self.logger.debug("Highlighting element: %s", key)
        original_style = element.get_attribute("style")
        self.driver.execute_script(
            "arguments[0].setAttribute('style', arguments[1]);",
            element,
            "border: 2px solid red; border-style: dashed;",
        )
        self._apply_demo_delay()
        self.driver.execute_script(
            "arguments[0].setAttribute('style', arguments[1]);",
            element,
            original_style,
        )

    def execute_js(self, script: str, *args: Any) -> Any:
        """Execute custom JavaScript in the browser."""
        self.logger.debug("Executing JS: %s", script)
        return self.driver.execute_script(script, *args)

    def switch_to_frame(self, key: str) -> None:
        """Switch context to iframe located by key."""
        element = self.wait_visible(key)
        self.logger.info("Switching to iframe: %s", key)
        self.driver.switch_to.frame(element)
        self._apply_demo_delay()

    def switch_to_default_content(self) -> None:
        """Switch back to main document."""
        self.logger.info("Switching to default content.")
        self.driver.switch_to.default_content()
        self._apply_demo_delay()

    def switch_to_window(self, window_name_or_handle: str) -> None:
        """Switch to another browser window or tab by handle/name."""
        self.logger.info("Switching to window: %s", window_name_or_handle)
        self.driver.switch_to.window(window_name_or_handle)
        self._apply_demo_delay()

    def accept_alert(self) -> None:
        """Accept browser alert."""
        self.logger.info("Accepting alert.")
        alert = self.driver.switch_to.alert
        alert.accept()
        self._apply_demo_delay()

    def dismiss_alert(self) -> None:
        """Dismiss browser alert."""
        self.logger.info("Dismissing alert.")
        alert = self.driver.switch_to.alert
        alert.dismiss()
        self._apply_demo_delay()

    # ------------------------------------------------------------------ #
    # Page identity hooks (meant to be overridden in POMs)
    # ------------------------------------------------------------------ #

    def is_current_page(self) -> bool:
        """
        Quick check if this POM's identity rules match current browser state.

        Default implementation returns True. Override in child classes to
        implement page-specific logic (URL + presence/absence of elements).
        """
        self.logger.debug(
            "BasePage.is_current_page() used for page '%s' (default True).",
            self.page_name,
        )
        return True

    def wait_for_page_identity(self, timeout: Optional[int] = None) -> None:
        """
        Wait until identity rules are satisfied.

        Default implementation simply delegates to is_current_page in a loop.
        Override this method in POMs if you need more advanced behavior.

        Raises:
            PageIdentityTimeoutError: if identity rules are not satisfied in time.
        """
        timeout = timeout or self.default_timeout
        self.logger.debug(
            "Waiting for page identity of '%s' (timeout=%s)", self.page_name, timeout
        )
        end_time = time.time() + timeout

        while time.time() < end_time:
            if self.is_current_page():
                self.logger.info("Page '%s' identity confirmed.", self.page_name)
                return
            time.sleep(0.5)

        self.logger.error(
            "Page identity timeout for '%s' after %s seconds.",
            self.page_name,
            timeout,
        )
        raise PageIdentityTimeoutError(page_name=self.page_name, timeout=timeout)
