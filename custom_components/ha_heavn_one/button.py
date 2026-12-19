"""Support for HEAVN One BLE buttons."""

from __future__ import annotations

import dataclasses
import logging

from . import HeavnOneConfigEntry, heavn_device_info
from .heavn import HeavnOneBluetoothDeviceData, HeavnOneDevice

from homeassistant.components import bluetooth
from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)

_LOGGER = logging.getLogger(__name__)


@dataclasses.dataclass(frozen=True, kw_only=True)
class HeavnOneButtonEntityDescription(ButtonEntityDescription):
    """Describes a HEAVN One button entity."""

    command: str


BUTTONS: tuple[HeavnOneButtonEntityDescription, ...] = (
    HeavnOneButtonEntityDescription(
        key="power", translation_key="power", command="reqTogglePower"
    ),
    HeavnOneButtonEntityDescription(
        key="coffee", translation_key="coffee", command="reqToggleCoffee"
    ),
    HeavnOneButtonEntityDescription(
        key="relax", translation_key="relax", command="reqToggleRelax"
    ),
    HeavnOneButtonEntityDescription(
        key="left", translation_key="left", command="reqToggleLeft"
    ),
    HeavnOneButtonEntityDescription(
        key="right", translation_key="right", command="reqToggleRight"
    ),
    HeavnOneButtonEntityDescription(
        key="bio", translation_key="bio", command="reqToggleBio"
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeavnOneConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime_data = entry.runtime_data
    coordinator = runtime_data.coordinator

    async_add_entities(
        HeavnOneButton(
            coordinator, runtime_data.device_data, coordinator.data, description
        )
        for description in BUTTONS
    )


class HeavnOneButton(
    CoordinatorEntity[DataUpdateCoordinator[HeavnOneDevice]], ButtonEntity
):
    entity_description: HeavnOneButtonEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DataUpdateCoordinator,
        device_data: HeavnOneBluetoothDeviceData,
        device: HeavnOneDevice,
        entity_description: HeavnOneButtonEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = entity_description
        self._device_data = device_data
        self._address = device.address

        self._attr_unique_id = f"{device.address}_{entity_description.key}"
        self._attr_device_info = heavn_device_info(device)

    async def async_press(self) -> None:
        """Handle the button press: simulate the physical button on the lamp."""
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self._address
        )
        if ble_device is None:
            raise HomeAssistantError(
                f"HEAVN One device {self._address} not found"
            )
        command = getattr(
            self._device_data.handler, self.entity_description.command
        )()
        await self._device_data.async_send_command(ble_device, command)
        await self.coordinator.async_request_refresh()
