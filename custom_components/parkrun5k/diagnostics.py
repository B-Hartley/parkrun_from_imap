"""Report storage health without names, dates, venues or identifiers."""

from homeassistant.core import HomeAssistant

from . import ParkrunEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ParkrunEntry
) -> dict[str, object]:
    data = entry.runtime_data.data
    return {
        "has_results": bool(data.get("runs")),
        "history_complete": bool(data.get("history_complete")),
        "has_volunteering": bool(data.get("volunteers")),
    }
