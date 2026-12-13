"""Shared base entity for Appliance Shield platforms."""

from __future__ import annotations

from typing import Any, Dict

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ApplianceShieldCoordinator


class ApplianceShieldBaseEntity(CoordinatorEntity[ApplianceShieldCoordinator]):
    """Common device metadata and availability for all Appliance Shield entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ApplianceShieldCoordinator, entry_id: str, base_name: str | None) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._base_name = base_name or "Appliance"

    @property
    def device_info(self) -> Dict[str, Any]:
        metadata = self.coordinator.data.metadata if self.coordinator.data else {}
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "manufacturer": "Appliance Shield",
            "name": self._base_name,
            "model": str(metadata.get("appliance_type", "unknown")).replace("_", " ").title(),
            "configuration_url": "https://github.com/nanakayjr/appliance_guard",
        }

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None
