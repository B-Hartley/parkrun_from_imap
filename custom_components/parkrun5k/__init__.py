"""Local records updated by explicit imports and corrections."""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import probatio as vol
else:
    import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ConfigEntryError,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .email_import import merge_email, parse_email
from .local_data import get_event_name, prepare_saved_data
from .records import (
    MANUAL_FIELDS,
    Record,
    manual_update,
    merge_results_html,
    parse_results_html,
    refresh_locations,
    structured_update,
)

DOMAIN = "parkrun5k"
CONF_ATHLETE_ID = "athlete_id"
CONF_RUNNER_NAME = "runner_name"
PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


class ParkrunDataUpdateCoordinator(DataUpdateCoordinator[Record]):
    """One local store and serialized write queue per runner."""

    def __init__(self, hass: HomeAssistant, entry: ParkrunEntry) -> None:
        super().__init__(
            hass, logging.getLogger(__name__), name=DOMAIN, config_entry=entry
        )
        self.runner_name: str = entry.data[CONF_RUNNER_NAME]
        self.barcode = str(entry.data[CONF_ATHLETE_ID]).upper().removeprefix("A")
        self.entry_id = entry.entry_id
        self.store = Store[Record](hass, 1, f"{DOMAIN}.{entry.entry_id}.results")
        self.import_lock = asyncio.Lock()

    def apply(self, action: str, changes: dict[str, Any], today: date) -> Record:
        """Parse and merge a snapshot in a worker, without mutating live state."""
        if action == "import_email":
            run = parse_email(changes["subject"], changes["body"], self.barcode)
            return merge_email(self.data, run, self.runner_name, get_event_name)
        if action == "import_html":
            runs = parse_results_html(changes["html"], self.barcode)
            return merge_results_html(self.data, runs, self.runner_name, get_event_name)
        if "updates" in changes:
            if len(changes) != 1:
                raise ValueError("Use updates or individual fields")
            return structured_update(
                self.data, changes["updates"], self.runner_name, today, get_event_name
            )
        return refresh_locations(
            manual_update(self.data, changes, self.runner_name), get_event_name
        )


ParkrunEntry = ConfigEntry[ParkrunDataUpdateCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Keep actions available independently of runner lifecycle."""

    async def handle(call: ServiceCall) -> None:
        changes = dict(call.data)
        barcode = str(changes.pop(CONF_ATHLETE_ID)).upper().removeprefix("A")
        matches: list[ParkrunEntry] = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED and e.runtime_data.barcode == barcode
        ]
        if len(matches) != 1:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="runner"
            )
        entry = matches[0]
        target = entry.runtime_data
        async with target.import_lock:
            if (
                entry.state is not ConfigEntryState.LOADED
                or entry.runtime_data is not target
            ):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="runner"
                )
            try:
                data = await hass.async_add_executor_job(
                    target.apply, call.service, changes, dt_util.now().date()
                )
            except (ValueError, TypeError, OverflowError) as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key=call.service
                ) from err
            try:
                await target.store.async_save(data)
            except (OSError, HomeAssistantError) as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="save"
                ) from err
            target.async_set_updated_data(data)

    schemas: dict[str, dict[object, object]] = {
        "import_email": {
            vol.Required("subject"): cv.string,
            vol.Required("body"): cv.string,
        },
        "import_html": {vol.Required("html"): cv.string},
        "update_data": {
            vol.Optional("updates"): dict,
            **{vol.Optional(key): object for key in MANUAL_FIELDS},
        },
    }
    for action, fields in schemas.items():
        fields[vol.Required(CONF_ATHLETE_ID)] = cv.string
        hass.services.async_register(DOMAIN, action, handle, schema=vol.Schema(fields))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ParkrunEntry) -> bool:
    """Restore cached history before exposing sensors."""
    coordinator = ParkrunDataUpdateCoordinator(hass, entry)
    cached = await coordinator.store.async_load()
    try:
        data = await hass.async_add_executor_job(
            prepare_saved_data, cached, coordinator.runner_name
        )
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"history_{entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="invalid_history",
            translation_placeholders={"entry": entry.title},
        )
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_history"
        ) from err
    if cached is not None and data != cached:
        await coordinator.store.async_save(data)
    ir.async_delete_issue(hass, DOMAIN, f"history_{entry.entry_id}")
    coordinator.async_set_updated_data(data)
    entry.runtime_data = coordinator
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            entity.platform == DOMAIN
            and entity.domain == "button"
            and entity.unique_id == f"{DOMAIN}_{entry.entry_id}_refresh"
        ):
            registry.async_remove(entity.entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ParkrunEntry) -> bool:
    """Wait for in-flight writes before unloading."""
    async with entry.runtime_data.import_lock:
        return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ParkrunEntry) -> None:
    """Dismiss a storage warning when its runner is removed."""
    ir.async_delete_issue(hass, DOMAIN, f"history_{entry.entry_id}")
