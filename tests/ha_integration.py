"""Check flows, sensors and storage through the Home Assistant runtime."""

from datetime import date
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from test_email_import import BODY, SUBJECT

from custom_components.parkrun5k import DOMAIN
from custom_components.parkrun5k.diagnostics import async_get_config_entry_diagnostics
from custom_components.parkrun5k.local_data import get_event_name
from custom_components.parkrun5k.records import merge_results_html, parse_results_html
from custom_components.parkrun5k.sensor import (
    ParkrunActivityLocationsSensor,
    ParkrunYearBestSensor,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
DATA = {"athlete_id": "1234567", "runner_name": "Runner"}
ROW = "<tr><td>Example Park</td><td>24/10/2026</td><td>207</td><td>65</td><td>24:49</td><td>59.91%</td></tr>"
HTML = (
    """<p>(A1234567) 1 parkrun total</p><table><caption>All Results</caption>
<tr><th>Event</th><th>Run Date</th><th>Run Number</th><th>Pos</th><th>Time</th><th>Age Grade</th></tr>"""
    + ROW
    + "</table>"
)


async def call(hass, action="update_data", athlete_id="A1234567", **fields):
    await hass.services.async_call(
        DOMAIN, action, {"athlete_id": athlete_id, **fields}, blocking=True
    )


@pytest.fixture
async def entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="1234567")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "button", DOMAIN, f"{DOMAIN}_{entry.entry_id}_refresh", config_entry=entry
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(old.entity_id) is None
    return entry


async def test_flows(hass):
    flow = hass.config_entries.flow
    fid = (await flow.async_init(DOMAIN, context={"source": "user"}))["flow_id"]
    for field, value in [("athlete_id", "abc"), ("runner_name", " ")]:
        assert (
            field in (await flow.async_configure(fid, {**DATA, field: value}))["errors"]
        )
    result = await flow.async_configure(
        fid, dict(DATA, athlete_id=" A1234567 ", runner_name=" Runner ")
    )
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.data == DATA
    assert (await flow.async_init(DOMAIN, context={"source": "import"}, data=DATA))[
        "reason"
    ] == "already_configured"
    fid = (
        await flow.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
    )["flow_id"]
    assert (await flow.async_configure(fid, {"runner_name": " "}))["errors"]
    assert (await flow.async_configure(fid, {"runner_name": "New name"}))[
        "reason"
    ] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.runtime_data.runner_name == "New name"
    assert entry.unique_id == "1234567"


async def test_history(hass, entry):
    assert (
        len(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)) == 13
    )
    await call(hass, "import_html", html=HTML)
    assert entry.runtime_data.data["total_runs"] == 1
    await call(hass, "import_email", subject=SUBJECT, body=BODY)
    assert entry.runtime_data.data["total_runs"] == 175
    assert len(entry.runtime_data.data["runs"]) == 1
    assert hass.states.get("sensor.parkrun5k_runner_total_runs").state == "175"
    assert await async_get_config_entry_diagnostics(hass, entry) == {
        "has_results": True,
        "history_complete": False,
        "has_volunteering": False,
    }
    await call(hass, volunteer_count=4)
    await call(hass, updates={"locations": {"volunteer": ["Park"]}})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coord = entry.runtime_data
    assert coord.data["personal_best"] == "22:30"
    assert coord.data["volunteer_count"] == 4
    for kind, count in [("visited", 2), ("volunteer", 1)]:
        sensor = ParkrunActivityLocationsSensor(coord, kind)
        assert sensor.native_value == count
        assert len(sensor.extra_state_attributes["locations"]) == count
    with patch("custom_components.parkrun5k.sensor.dt_util.now") as now:
        now.return_value.year = 2027
        assert ParkrunYearBestSensor(coord).native_value is None
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await call(hass, total_runs=10)


async def test_failures(hass, entry):
    for opts in [
        {"athlete_id": "other", "total_runs": 1},
        {"updates": {}, "total_runs": 1},
        {"total_runs": -1},
    ]:
        with pytest.raises(ServiceValidationError):
            await call(hass, **opts)
    with patch.object(entry.runtime_data.store, "async_save", side_effect=OSError):
        with pytest.raises(HomeAssistantError) as exc:
            await call(hass, "import_email", subject=SUBJECT, body=BODY)
        assert exc.value.translation_key == "save"
    assert entry.runtime_data.data["total_runs"] is None


async def test_storage_repair(hass, entry):
    await entry.runtime_data.store.async_save({"runs": [{}]})
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    registry = ir.async_get(hass)
    key = f"history_{entry.entry_id}"
    assert registry.async_get_issue(DOMAIN, key)
    await hass.config_entries.async_remove(entry.entry_id)
    assert registry.async_get_issue(DOMAIN, key) is None


async def test_actions_without_entries(hass):
    assert await async_setup_component(hass, DOMAIN, {})
    for action in ("update_data", "import_email", "import_html"):
        assert hass.services.has_service(DOMAIN, action)


def test_html_validation():
    for page in [
        None,
        HTML.replace("A1234567", "A765"),
        HTML.replace("total", ""),
        HTML.replace("All Results", "Summary"),
        HTML.replace("Pos", "invalid"),
        HTML.replace("<td>65</td>", ""),
        HTML.replace("59.91", "300"),
        HTML.replace(">65<", ">0<"),
        HTML.replace("1 parkrun", "2 parkrun"),
        HTML.replace("1 parkrun", "2 parkrun").replace(ROW, ROW * 2),
    ]:
        with pytest.raises(ValueError):
            parse_results_html(page, "1234567")
    runs = parse_results_html(HTML, "1234567")
    existing = {"runs": [dict(runs[0], reportedTotalRuns=4)]}
    assert (
        merge_results_html(existing, runs, "Runner", get_event_name)["total_runs"] == 4
    )


def test_missing_and_invalid_email_fields():
    from custom_components.parkrun5k.email_import import parse_email

    for subject, body, barcode in [
        ("unknown", BODY, "1234567"),
        (SUBJECT, BODY, "x"),
        (SUBJECT, BODY.replace("175th", "0th"), "1234567"),
        (SUBJECT, BODY.replace("00:24:49", "00:00:00"), "1234567"),
        (SUBJECT, "Barcode A1234567", "1234567"),
    ]:
        with pytest.raises(ValueError):
            parse_email(subject, body, barcode)
    result = parse_email(
        SUBJECT,
        "Your time was 00:24:49. Congratulations on completing your 1st parkrun. You finished in 1st place out of a field of 2 parkrunners. Barcode A1234567",
        "1234567",
    )
    assert "ageGrade" not in result


def test_invalid_edits():
    from custom_components.parkrun5k.records import manual_update, structured_update

    for edits in [
        {"personal_best": "bad"},
        {"personal_best": "00:00"},
        {"year_best": "20:00", "year_best_year": 2000},
        {"pb_date": 123},
        {"latest_category": ""},
    ]:
        with pytest.raises(ValueError):
            manual_update({}, edits, "Name")
    for updates in [
        {"locations": {"unknown": []}},
        {"summary": {"unknown": 0}},
        {"personal_best": {"time": "24:00", "date": "2028-01-01"}},
        {"results": {}},
        {"results": [{}]},
        {"results": [{"date": "2020-01-01", "location": ""}]},
        {"results": [{"date": "2020-01-01", "location": "Town"}]},
    ]:
        with pytest.raises(ValueError):
            structured_update({}, updates, "Name", date(2026, 1, 1), get_event_name)


async def test_legacy(hass, entry):
    from custom_components.parkrun5k.sensor import (
        ParkrunLatestRunSensor,
        ParkrunVolunteerSensor,
    )

    coord = entry.runtime_data
    await coord.store.async_save(
        {
            "runs": [
                {"date": "2025-01-04T00:00:00+00:00", "time": "24:00", "eventId": 17}
            ],
            "volunteer_roles": [{"name": "Marshal", "count": 3}],
        }
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    coord = entry.runtime_data
    assert ParkrunVolunteerSensor(coord).extra_state_attributes["roles"] == {
        "Marshal": 3
    }
    sensor = ParkrunLatestRunSensor(coord)
    assert sensor.native_value.hour == 9
    assert "age_grade" not in sensor.extra_state_attributes
    for invalid in ["", "bad date", 123]:
        coord.data["runs"][0]["date"] = invalid
        assert sensor.native_value is None
