"""Unit tests for Appliance Shield core logic and integration wiring."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest

from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from custom_components.appliance_shield import (
    async_reload_entry,
    async_setup_entry,
)
from custom_components.appliance_shield.ambient import AmbientModel
from custom_components.appliance_shield.baseline import BaselineModel
from custom_components.appliance_shield.config_flow import ApplianceShieldConfigFlow
from custom_components.appliance_shield.const import (
    CONF_AMBIENT_SENSOR,
    CONF_APPLIANCE_TYPE,
    CONF_ENERGY_SENSOR,
    CONF_POWER_SENSOR,
    CONF_VOLUME_LITERS,
    CONF_WEATHER_ENTITY,
    DOMAIN,
    HEALTH_STATE_ATTENTION,
    HEALTH_STATE_CRITICAL,
    HEALTH_STATE_HEALTHY,
    HEALTH_STATE_INITIALIZING,
    MIN_RESIDUAL_SAMPLES,
)
from custom_components.appliance_shield.coordinator import ApplianceShieldCoordinator
from custom_components.appliance_shield.diagnostics import async_get_config_entry_diagnostics
from custom_components.appliance_shield.eei import compute_eei
from custom_components.appliance_shield.health import HealthEvaluator
from custom_components.appliance_shield.sensor import ApplianceShieldEnergyIndexSensor
from custom_components.appliance_shield.signal_processing import CycleDetector


class _FakeStates:
    def __init__(self, values: dict[str, tuple[str, dict | None]]) -> None:
        self._values = values

    def get(self, entity_id: str):
        if entity_id not in self._values:
            return None
        state, attrs = self._values[entity_id]
        return SimpleNamespace(state=state, attributes=attrs or {})


class _FakeHass:
    def __init__(self, states: dict[str, tuple[str, dict | None]] | None = None) -> None:
        self.data: dict = {DOMAIN: {}}
        self.states = _FakeStates(states or {})
        self.forwarded: list = []
        self._services: set[tuple[str, str]] = set()
        self.config_entries = SimpleNamespace(
            async_forward_entry_setups=self._forward,
            async_unload_platforms=self._unload,
        )
        self.services = SimpleNamespace(
            has_service=lambda d, s: (d, s) in self._services,
            async_register=lambda d, s, h, schema=None: self._services.add((d, s)),
        )

    async def _forward(self, entry, platforms) -> None:
        self.forwarded.append((entry.entry_id, list(platforms)))

    async def _unload(self, entry, platforms) -> bool:
        return True


def _make_entry(data: dict | None = None, options: dict | None = None):
    listeners: list = []
    unloads: list = []
    base_data = {
        "name": "Kitchen Fridge",
        CONF_APPLIANCE_TYPE: "fridge",
        CONF_VOLUME_LITERS: 300.0,
        CONF_POWER_SENSOR: "sensor.fridge_power",
    }
    if data:
        base_data.update(data)
    return SimpleNamespace(
        entry_id="entry_1",
        title="Kitchen Fridge",
        data=base_data,
        options=options or {},
        listeners=listeners,
        unloads=unloads,
        add_update_listener=lambda fn: (listeners.append(fn) or fn),
        async_on_unload=lambda cb: unloads.append(cb),
    )


def test_config_flow_exposes_ambient_and_removes_import() -> None:
    flow = ApplianceShieldConfigFlow()
    assert not hasattr(flow, "async_step_import")
    result = asyncio.run(flow.async_step_sources(None))
    keys = {marker.schema for marker in result["data_schema"].schema}
    assert CONF_AMBIENT_SENSOR in keys
    assert CONF_WEATHER_ENTITY in keys


def test_setup_entry_registers_reload_listener() -> None:
    hass = _FakeHass({"sensor.fridge_power": ("120", None)})
    entry = _make_entry()
    assert asyncio.run(async_setup_entry(hass, entry)) is True
    assert entry.listeners == [async_reload_entry]
    assert len(entry.unloads) == 1


def test_cycle_detector_does_not_double_count_first_sample() -> None:
    detector = CycleDetector()
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    # Seed idle baseline
    detector.update(t0, 2.0)
    # Turn on with 200 W, stay on at 100 W, then turn off at 2 W
    detector.update(t0 + timedelta(minutes=5), 200.0)
    detector.update(t0 + timedelta(minutes=10), 100.0)
    state = detector.update(t0 + timedelta(minutes=15), 2.0)
    assert state.cycle_summary is not None
    assert state.cycle_summary.avg_power_w == 150.0
    assert state.cycle_summary.peak_power_w == 200.0


def test_power_only_outage_debounces_after_initial_history(monkeypatch: pytest.MonkeyPatch) -> None:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(dt_util, "utcnow", lambda: t0)
    hass = _FakeHass({"sensor.fridge_power": ("unavailable", None)})
    coord = ApplianceShieldCoordinator(hass, _make_entry())

    # Before any history exists, unavailable power still raises UpdateFailed.
    with pytest.raises(UpdateFailed):
        asyncio.run(coord._async_update_data())

    # Once a valid reading has been seen, transient outages debounce instead of crashing.
    hass.states._values["sensor.fridge_power"] = ("100", None)
    asyncio.run(coord._async_update_data())

    hass.states._values["sensor.fridge_power"] = ("unavailable", None)
    for i in range(1, 4):
        monkeypatch.setattr(dt_util, "utcnow", lambda step=i: t0 + timedelta(minutes=5 * step))
        diag = asyncio.run(coord._async_update_data())
        if i < 3:
            assert "power_sensor_unavailable_persistent" not in diag.issues
        else:
            assert "power_sensor_unavailable_persistent" in diag.issues
            assert diag.health_state == HEALTH_STATE_ATTENTION


def test_reset_baseline_does_not_reseed_old_history(monkeypatch: pytest.MonkeyPatch) -> None:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    hass = _FakeHass({"sensor.fridge_power": ("100", None)})
    coord = ApplianceShieldCoordinator(hass, _make_entry())

    # Populate 8 hours of history at 100 W -> 2.4 kWh/day.
    for h in range(9):
        coord._power_history.append((t0 + timedelta(hours=h), 100.0))
    monkeypatch.setattr(dt_util, "utcnow", lambda: t0 + timedelta(hours=8, minutes=5))
    asyncio.run(coord._async_update_data())
    assert coord._baseline.daily_energy_ewma is not None

    # Reset baseline: old history must be cleared so refresh does not re-log it.
    monkeypatch.setattr(dt_util, "utcnow", lambda: t0 + timedelta(hours=8, minutes=10))
    asyncio.run(coord.async_reset_baseline())
    assert coord._baseline.daily_energy_ewma is None
    assert len(coord._power_history) == 1
    assert coord.data.health_state == HEALTH_STATE_INITIALIZING


def test_gap_over_one_hour_does_not_underreport_daily_energy() -> None:
    hass = _FakeHass({"sensor.fridge_power": ("100", None)})
    coord = ApplianceShieldCoordinator(hass, _make_entry())
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)

    # 4 hours at 100 W, then a 4-hour outage gap, then 4 more hours at 100 W.
    for h in range(5):
        coord._power_history.append((t0 + timedelta(hours=h), 100.0))
    for h in range(8, 13):
        coord._power_history.append((t0 + timedelta(hours=h), 100.0))

    # 8 integrated hours at 100 W = 0.8 kWh -> 2.4 kWh/day (not 1.6 kWh/day).
    assert coord._estimate_daily_energy_from_power() == 2.4


def test_residual_z_respects_min_samples_and_uses_prior_sigma(monkeypatch: pytest.MonkeyPatch) -> None:
    hass = _FakeHass({"sensor.fridge_power": ("100", None)})
    coord = ApplianceShieldCoordinator(hass, _make_entry())
    base_day = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    # Seed baseline and < MIN_RESIDUAL_SAMPLES residuals with tiny variance.
    coord._baseline.update_daily_energy("2026-01-01", 1.0)
    for val in (0.01, -0.01):
        coord._residual_stats.update(val)
    coord._last_logged_day = "2026-01-01"

    # Give 8h of 200 W (4.8 kWh/day -> huge residual), still < MIN_RESIDUAL_SAMPLES.
    for h in range(9):
        coord._power_history.append((base_day + timedelta(days=1, hours=h), 200.0))
    monkeypatch.setattr(dt_util, "utcnow", lambda: base_day + timedelta(days=1, hours=8, minutes=5))
    diag = asyncio.run(coord._async_update_data())
    assert "energy_residual_extreme" not in diag.issues

    # Now test a fridge with MIN_RESIDUAL_SAMPLES calm days (std ~ 0.01), then a Day 11 spike.
    coord._residual_stats = type(coord._residual_stats)()
    for i in range(MIN_RESIDUAL_SAMPLES):
        coord._residual_stats.update(0.01 if i % 2 == 0 else -0.01)
    coord._baseline.daily_energy_ewma = 1.0
    coord._last_logged_day = "2026-01-10"
    coord._power_history.clear()
    for h in range(9):
        coord._power_history.append((base_day + timedelta(days=11, hours=h), 200.0))
    monkeypatch.setattr(dt_util, "utcnow", lambda: base_day + timedelta(days=11, hours=8, minutes=5))
    diag = asyncio.run(coord._async_update_data())
    assert "energy_residual_extreme" in diag.issues
    assert diag.health_state == HEALTH_STATE_CRITICAL
    # Second refresh on the same day keeps the undiluted z-score.
    monkeypatch.setattr(dt_util, "utcnow", lambda: base_day + timedelta(days=11, hours=8, minutes=10))
    diag2 = asyncio.run(coord._async_update_data())
    assert "energy_residual_extreme" in diag2.issues


def test_diagnostics_redacts_nested_metadata_entities() -> None:
    entry = _make_entry(
        {
            CONF_ENERGY_SENSOR: "sensor.fridge_energy",
            CONF_AMBIENT_SENSOR: "sensor.kitchen_temp",
            CONF_WEATHER_ENTITY: "weather.home",
        }
    )
    hass = _FakeHass({"sensor.fridge_power": ("80", None)})
    coord = ApplianceShieldCoordinator(hass, entry)
    asyncio.run(coord.async_config_entry_first_refresh())
    hass.data[DOMAIN][entry.entry_id] = coord

    payload = asyncio.run(async_get_config_entry_diagnostics(hass, entry))
    for key in (CONF_POWER_SENSOR, CONF_ENERGY_SENSOR, CONF_AMBIENT_SENSOR, CONF_WEATHER_ENTITY):
        assert payload["config_entry"][key] == "**REDACTED**"
        assert payload["diagnostics"]["metadata"][key] == "**REDACTED**"


def test_health_initializing_and_sensor_native_unit() -> None:
    evaluator = HealthEvaluator()
    baseline = BaselineModel()
    assert datetime.fromisoformat(baseline.last_reset_utc).tzinfo is not None

    init_res = evaluator.evaluate(["insufficient_energy_window"], baseline, None, 0.4, None, True)
    assert init_res.state == HEALTH_STATE_INITIALIZING

    healthy_res = evaluator.evaluate([], baseline, None, 0.4, None, False)
    assert healthy_res.state == HEALTH_STATE_HEALTHY

    assert ApplianceShieldEnergyIndexSensor._attr_native_unit_of_measurement == "EEI"
    assert not hasattr(ApplianceShieldEnergyIndexSensor, "_attr_unit_of_measurement")


def test_ambient_clamping_and_eei_scoring() -> None:
    ambient = AmbientModel(reference_temp=25.0)
    for day in range(5):
        ambient.update(20.0 + day, 1.0 + 0.5 * day)
    # Fewer than 10 samples -> flat slope -> correction factor 1.0.
    assert ambient.correction_factor(35.0) == 1.0

    result = compute_eei(0.5, {CONF_APPLIANCE_TYPE: "fridge", CONF_VOLUME_LITERS: 300.0}, 1.0)
    assert result.primary_class == "B"
    assert result.extended_class == "B"
