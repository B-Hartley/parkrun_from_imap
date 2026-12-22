from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)
from homeassistant.util import dt as dt_util

from . import DOMAIN, ParkrunDataUpdateCoordinator, ParkrunEntry
from .local_data import get_event_name
from .records import rolling_records

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ParkrunEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Parkrun5k sensors from a config entry."""
    coordinator = config_entry.runtime_data

    sensors = [
        ParkrunCategorySensor(coordinator),
        ParkrunMilestoneSensor(coordinator),
        ParkrunLatestRunSensor(coordinator),
        ParkrunTotalRunsSensor(coordinator),
        ParkrunLocationsSensor(coordinator),
        ParkrunActivityLocationsSensor(coordinator, "volunteer"),
        ParkrunActivityLocationsSensor(coordinator, "visited"),
        ParkrunVolunteerSensor(coordinator),
        ParkrunBestAgeGradeSensor(coordinator),
        ParkrunPersonalBestSensor(coordinator),
        ParkrunYearBestSensor(coordinator),
        ParkrunRollingSensor(coordinator, "time"),
        ParkrunRollingSensor(coordinator, "age_grade"),
    ]

    async_add_entities(sensors)


class ParkrunSensor(CoordinatorEntity[ParkrunDataUpdateCoordinator], SensorEntity):
    """Base class for all Parkrun sensors."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_has_entity_name = True
        self.runner_name = coordinator.runner_name
        self.entry_id = coordinator.entry_id
        self.barcode = coordinator.barcode

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information about this entity."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry_id)},
            name=f"Parkrun5k {self.runner_name}",
            manufacturer="Parkrun",
            model=f"Barcode A{self.barcode}",
            sw_version="3.1.0",
        )

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return (
            self.coordinator.last_update_success and self.coordinator.data is not None
        )


class ParkrunCategorySensor(ParkrunSensor):
    """Sensor for Parkrun age category."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "category"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_category"

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        value = self.coordinator.data.get("latest_category")
        return None if value == "Unknown" else value


class ParkrunMilestoneSensor(ParkrunSensor):
    """Sensor for Parkrun latest milestone."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "milestone"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_milestone"
        self._attr_native_unit_of_measurement = "runs"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        return self.coordinator.data.get("latest_milestone")


class ParkrunLatestRunSensor(ParkrunSensor):
    """Sensor for details of the most recent run."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = "latest_run"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_latest_run"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> str | int | float | datetime | None:

        runs = self.coordinator.data.get("runs")
        if not runs:
            return None

        date_str = runs[0].get("date")
        if not date_str:
            return None

        try:
            dt_obj = dt_util.parse_datetime(date_str)
            if dt_obj is None:
                return None
            dt_obj = dt_obj.replace(hour=9, minute=0, second=0, microsecond=0)
            if dt_obj.tzinfo is None:
                dt_obj = dt_obj.replace(tzinfo=dt_util.UTC)
            return dt_obj
        except (ValueError, TypeError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:

        runs = self.coordinator.data.get("runs")
        if not runs:
            return {}

        run = runs[0]
        attributes = {
            "time": run.get("time"),
            "location": run.get("eventName") or get_event_name(run.get("eventId")),
            "source": run.get("source", "legacy"),
            "event_number": run.get("runNumber"),
        }

        if run.get("ageGrade") is not None:
            attributes["age_grade"] = run.get("ageGrade")

        field_map = {
            "venuePB": "venue_pb",
            "yearBest": "year_best",
            "venueRuns": "venue_runs",
            "position": "position",
            "genderPosition": "gender_position",
            "ageGradePosition": "age_grade_position",
            "ageCategoryPosition": "age_category_position",
            "totalAthletes": "total_runners",
        }

        for key, attr in field_map.items():
            if run.get(key) is not None:
                attributes[attr] = run.get(key)

        return attributes


class ParkrunTotalRunsSensor(ParkrunSensor):
    """Sensor for total Parkruns."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "total_runs"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_total_runs"
        self._attr_native_unit_of_measurement = "runs"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        return self.coordinator.data.get("total_runs")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes about recent runs."""

        attributes = {
            "history_complete": self.coordinator.data.get("history_complete", False),
            "source": self.coordinator.data.get("result_source", "legacy"),
        }
        recent_runs = self.coordinator.data.get("runs", [])

        if recent_runs:
            attributes["recent_runs"] = []
            for i, run in enumerate(recent_runs[:5]):  # Get the 5 most recent runs
                event_id = run.get("eventId")
                event_name = run.get("eventName") or get_event_name(event_id)

                attributes["recent_runs"].append(
                    {
                        "date": run.get("date"),
                        "time": run.get("time"),
                        "position": run.get("position"),
                        "event_id": event_id,
                        "event_name": event_name,
                        "total_runners": run.get("totalAthletes"),
                    }
                )

        return attributes


class ParkrunLocationsSensor(ParkrunSensor):
    """Sensor for number of unique locations."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "locations"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_locations"
        self._attr_native_unit_of_measurement = "locations"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        return self.coordinator.data.get("unique_locations")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        details = data.get("location_details", [])
        return {
            "locations": [item["location"] for item in details],
            "location_details": details,
            "known_location_count": len(details),
            "history_complete": data.get("history_complete", False),
        }


class ParkrunVolunteerSensor(ParkrunSensor):
    """Sensor for volunteer count."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "volunteers"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_volunteers"
        self._attr_native_unit_of_measurement = "times"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        return self.coordinator.data.get("volunteer_count")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes about volunteering."""

        attributes = {
            "reported_as_of": self.coordinator.data.get("volunteer_report_date"),
            "history_complete": self.coordinator.data.get(
                "volunteer_history_complete", False
            ),
        }
        volunteer_roles = self.coordinator.data.get("volunteer_roles", [])

        if volunteer_roles:
            attributes["roles"] = {}
            for role in volunteer_roles:
                attributes["roles"][role["name"]] = role["count"]

        return attributes


class ParkrunPersonalBestSensor(ParkrunSensor):
    """Sensor for personal best time."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "pb"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_pb"

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        value = self.coordinator.data.get("personal_best")
        return None if value == "Unknown" else value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes about the PB."""

        attributes = {
            "date": self.coordinator.data.get("pb_date"),
            "location": self.coordinator.data.get("pb_location"),
            "event_id": self.coordinator.data.get("pb_event_id"),
            "record_source": self.coordinator.data.get("pb_source"),
            "history_complete": self.coordinator.data.get("history_complete", False),
        }

        return attributes


class ParkrunBestAgeGradeSensor(ParkrunSensor):
    """Sensor for best age grade."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_translation_key = "best_age_grade"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_best_age_grade"
        self._attr_native_unit_of_measurement = "%"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Return the state of the sensor."""
        value = self.coordinator.data.get("best_age_grade")
        if value is not None:
            return round(float(value), 2)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details about the best age grade."""

        return {
            "date": self.coordinator.data.get("bag_date"),
            "location": self.coordinator.data.get("bag_location"),
            "event_id": self.coordinator.data.get("bag_event_id"),
            "record_source": self.coordinator.data.get("bag_source"),
            "history_complete": self.coordinator.data.get("history_complete", False),
        }


class ParkrunYearBestSensor(ParkrunSensor):
    """Best known result in the current local calendar year."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = "year_best"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_year_best"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        from homeassistant.helpers.event import async_track_time_change

        @callback
        def midnight_update(now: datetime) -> None:
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_change(
                self.hass,
                midnight_update,
                hour=0,
                minute=0,
                second=0,
            )
        )

    @property
    def native_value(self) -> str | int | float | datetime | None:
        data = self.coordinator.data or {}
        year_best: str | None = data.get("year_bests", {}).get(str(dt_util.now().year))
        return year_best

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"year": dt_util.now().year}


class ParkrunRollingSensor(ParkrunSensor):
    """Best dated performance within the preceding twelve calendar months."""

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator, kind: str) -> None:
        super().__init__(coordinator)
        self.kind = kind
        self._attr_translation_key = f"rolling_12m_{kind}"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_rolling_12m_{kind}"
        if kind == "age_grade":
            self._attr_native_unit_of_measurement = "%"
            self._attr_state_class = SensorStateClass.MEASUREMENT

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        from homeassistant.helpers.event import async_track_time_change

        @callback
        def midnight_update(now: datetime) -> None:
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_change(
                self.hass,
                midnight_update,
                hour=0,
                minute=0,
                second=0,
            )
        )

    def _records(self) -> dict[str, Any]:
        return rolling_records(
            self.coordinator.data or {}, dt_util.now().date(), get_event_name
        )

    @property
    def native_value(self) -> str | int | float | datetime | None:
        value: str | float | None = self._records()[self.kind]["value"]
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        records = self._records()
        attributes = {k: v for k, v in records[self.kind].items() if k != "value"}
        attributes.update(
            {
                k: records[k]
                for k in (
                    "window_start_exclusive",
                    "window_end",
                    "known_results_in_window",
                )
            }
        )
        attributes["history_complete"] = (self.coordinator.data or {}).get(
            "history_complete", False
        )
        return attributes


class ParkrunActivityLocationsSensor(ParkrunSensor):
    """Known volunteering venues or the union of running and volunteering venues."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: ParkrunDataUpdateCoordinator, kind: str) -> None:
        super().__init__(coordinator)
        self.kind = kind
        self._attr_translation_key = f"{kind}_locations"
        self._attr_unique_id = f"parkrun5k_{coordinator.entry_id}_{kind}_locations"
        self._attr_native_unit_of_measurement = "locations"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    def _locations(self) -> dict[str, Any]:
        return self.coordinator.data

    @property
    def native_value(self) -> str | int | float | datetime | None:
        return len(self._locations().get(f"{self.kind}_location_details", []))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self._locations()
        details = data[f"{self.kind}_location_details"]
        complete = data.get("volunteer_history_complete", False)
        if self.kind == "visited":
            complete = complete and data.get("history_complete", False)
        return {
            "locations": [item["location"] for item in details],
            "location_details": details,
            "history_complete": complete,
            "count_basis": "known venues",
        }
