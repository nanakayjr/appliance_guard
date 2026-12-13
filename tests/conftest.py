"""Minimal Home Assistant stubs so unit tests run without installing HA core."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
import sys
import types
from typing import Any, Generic, TypeVar

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

T = TypeVar("T")


def _install_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    # homeassistant.const
    const = types.ModuleType("homeassistant.const")
    const.CONF_NAME = "name"
    const.STATE_UNAVAILABLE = "unavailable"
    const.STATE_UNKNOWN = "unknown"

    class Platform(StrEnum):
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"

    const.Platform = Platform
    sys.modules["homeassistant.const"] = const

    # homeassistant.core
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = object
    core.ServiceCall = object
    sys.modules["homeassistant.core"] = core

    # homeassistant.exceptions
    exc = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    exc.HomeAssistantError = HomeAssistantError
    sys.modules["homeassistant.exceptions"] = exc

    # homeassistant.util.dt
    util = types.ModuleType("homeassistant.util")
    dt_mod = types.ModuleType("homeassistant.util.dt")
    dt_mod.utcnow = lambda: datetime.now(timezone.utc)
    util.dt = dt_mod
    sys.modules["homeassistant.util"] = util
    sys.modules["homeassistant.util.dt"] = dt_mod

    # homeassistant.config_entries
    ce = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        pass

    class ConfigFlow:
        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            cls.DOMAIN = domain

        def async_show_form(self, *, step_id: str, data_schema: Any = None, **kwargs: Any) -> dict[str, Any]:
            return {"type": "form", "step_id": step_id, "data_schema": data_schema}

        def async_create_entry(self, *, title: str, data: dict[str, Any]) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            pass

    class OptionsFlow:
        def async_show_form(self, *, step_id: str, data_schema: Any = None, **kwargs: Any) -> dict[str, Any]:
            return {"type": "form", "step_id": step_id, "data_schema": data_schema}

        def async_create_entry(self, *, title: str, data: dict[str, Any]) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

    ce.ConfigEntry = ConfigEntry
    ce.ConfigFlow = ConfigFlow
    ce.OptionsFlow = OptionsFlow
    ha.config_entries = ce
    sys.modules["homeassistant.config_entries"] = ce

    # homeassistant.data_entry_flow
    def_mod = types.ModuleType("homeassistant.data_entry_flow")
    def_mod.FlowResult = dict
    sys.modules["homeassistant.data_entry_flow"] = def_mod

    # homeassistant.helpers.*
    helpers = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers

    cv = types.ModuleType("homeassistant.helpers.config_validation")
    cv.config_entry_only_config_schema = lambda domain: {"domain": domain}
    helpers.config_validation = cv
    sys.modules["homeassistant.helpers.config_validation"] = cv

    typing_mod = types.ModuleType("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict
    sys.modules["homeassistant.helpers.typing"] = typing_mod

    selector = types.ModuleType("homeassistant.helpers.selector")
    selector.selector = lambda cfg: cfg
    helpers.selector = selector
    sys.modules["homeassistant.helpers.selector"] = selector

    storage = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        def __init__(self, hass: Any, version: int, key: str) -> None:
            self.hass = hass
            self.version = version
            self.key = key
            self._data: Any = None

        async def async_load(self) -> Any:
            return self._data

        async def async_save(self, data: Any) -> None:
            self._data = data

    storage.Store = Store
    sys.modules["homeassistant.helpers.storage"] = storage

    uc = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class DataUpdateCoordinator(Generic[T]):
        def __init__(self, hass: Any, logger: Any, *, name: str, update_interval: Any = None) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None
            self.last_update_success = True

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

        async def async_request_refresh(self) -> None:
            self.data = await self._async_update_data()

    class CoordinatorEntity(Generic[T]):
        def __init__(self, coordinator: T) -> None:
            self.coordinator = coordinator

        @property
        def available(self) -> bool:
            return getattr(self.coordinator, "last_update_success", True)

    uc.DataUpdateCoordinator = DataUpdateCoordinator
    uc.CoordinatorEntity = CoordinatorEntity
    uc.UpdateFailed = UpdateFailed
    sys.modules["homeassistant.helpers.update_coordinator"] = uc

    # homeassistant.components.*
    comp = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp

    diag = types.ModuleType("homeassistant.components.diagnostics")

    def async_redact_data(data: Any, to_redact: set[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if k in to_redact else async_redact_data(v, to_redact))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(item, to_redact) for item in data]
        return data

    diag.async_redact_data = async_redact_data
    sys.modules["homeassistant.components.diagnostics"] = diag

    sensor = types.ModuleType("homeassistant.components.sensor")
    sensor.SensorDeviceClass = types.SimpleNamespace(ENUM="enum")
    sensor.SensorStateClass = types.SimpleNamespace(MEASUREMENT="measurement")
    sensor.SensorEntity = object
    sys.modules["homeassistant.components.sensor"] = sensor

    bs = types.ModuleType("homeassistant.components.binary_sensor")
    bs.BinarySensorDeviceClass = types.SimpleNamespace(RUNNING="running", DOOR="door")
    bs.BinarySensorEntity = object
    sys.modules["homeassistant.components.binary_sensor"] = bs

    # voluptuous stub
    if "voluptuous" not in sys.modules:
        vol = types.ModuleType("voluptuous")

        class _Marker:
            def __init__(self, schema: str, default: Any = None) -> None:
                self.schema = schema
                self.default = default

            def __hash__(self) -> int:
                return hash(self.schema)

            def __eq__(self, other: object) -> bool:
                return isinstance(other, _Marker) and self.schema == other.schema

        class Schema:
            def __init__(self, schema: dict[Any, Any]) -> None:
                self.schema = schema

        vol.Schema = Schema
        vol.Required = _Marker
        vol.Optional = _Marker
        vol.In = lambda vals: vals
        vol.All = lambda *args: args
        vol.Coerce = lambda t: t
        vol.Range = lambda **kw: kw
        sys.modules["voluptuous"] = vol


_install_stubs()
