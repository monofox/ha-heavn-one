"""Support for HEAVN One BLE binary sensors."""

from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import HeavnOneEntity
from .heavn import HeavnOneData, HeavnOneDevice, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

BINARY_SENSORS: tuple[BinarySensorEntityDescription, ...] = (
    BinarySensorEntityDescription(
        key="motion",
        name="Motion",
        device_class=BinarySensorDeviceClass.MOTION,
    ),
)

_CMD_TYPES = {
    "motion": HeavnOneProtocolHandler.PIR,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: HeavnOneDevice = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        HeavnOneBinarySensor(device, entry, description)
        for description in BINARY_SENSORS
    )


class HeavnOneBinarySensor(HeavnOneEntity, BinarySensorEntity):
    """Representation of a HEAVN One binary sensor."""

    def __init__(
        self,
        device: HeavnOneDevice,
        entry: ConfigEntry,
        entity_description: BinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(
            device, entry, entity_description, unique_id_suffix=entity_description.key
        )

    async def async_added_to_hass(self) -> None:
        """Register the state callback."""

        def async_callback(value: HeavnOneData | None) -> None:
            """Update the binary sensor state."""
            self._attr_is_on = bool(value.dataValue) if value is not None else None
            self.async_write_ha_state()

        self.device.register_sensor_callback(
            _CMD_TYPES[self.entity_description.key], async_callback
        )
