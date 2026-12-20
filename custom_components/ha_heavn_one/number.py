"""Support for HEAVN One BLE number entities."""

from __future__ import annotations

import logging

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import HeavnOneEntity
from .heavn import HeavnOneData, HeavnOneDevice, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

NUMBERS: tuple[NumberEntityDescription, ...] = (
    NumberEntityDescription(
        key="utc_offset",
        name="UTC offset",
        entity_category=EntityCategory.CONFIG,
        native_min_value=-12,
        native_max_value=14,
        native_step=1,
        mode=NumberMode.BOX,
        icon="mdi:clock-plus-outline",
    ),
)

_CMD_TYPES = {
    "utc_offset": HeavnOneProtocolHandler.GET_UTC_OFFSET,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: HeavnOneDevice = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        HeavnOneNumber(device, entry, description) for description in NUMBERS
    )


class HeavnOneNumber(HeavnOneEntity, NumberEntity):
    """Representation of a HEAVN One number entity."""

    def __init__(
        self,
        device: HeavnOneDevice,
        entry: ConfigEntry,
        entity_description: NumberEntityDescription,
    ) -> None:
        """Initialize the number entity."""
        super().__init__(
            device, entry, entity_description, unique_id_suffix=entity_description.key
        )

    async def async_added_to_hass(self) -> None:
        """Register the value callback."""

        def async_callback(value: HeavnOneData | None) -> None:
            """Update the number value."""
            if value is not None:
                self._attr_native_value = value.dataValue
                self.async_write_ha_state()

        self.device.register_sensor_callback(
            _CMD_TYPES[self.entity_description.key], async_callback
        )

    async def async_set_native_value(self, value: float) -> None:
        """Set the value on the device."""
        if self.entity_description.key == "utc_offset":
            self.device.queue_send(
                self.device.handler.reqSetUtcOffset(int(value))
            )
        self._attr_native_value = value
        self.async_write_ha_state()
