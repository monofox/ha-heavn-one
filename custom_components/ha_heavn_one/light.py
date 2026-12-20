"""Support for HEAVN One BLE lights (one entity per side)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
    LightEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import HeavnOneEntity
from .heavn import HeavnOneData, HeavnOneDevice, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

# The protocol transports color temperature as an abstract 0-100 value per
# side. It is mapped to this white range; adjust if the hardware range differs.
MIN_COLOR_TEMP_KELVIN = 2700
MAX_COLOR_TEMP_KELVIN = 6500

LIGHTS: tuple[LightEntityDescription, ...] = (
    LightEntityDescription(key="up", name="Up"),
    LightEntityDescription(key="bio", name="Bio"),
    LightEntityDescription(key="down", name="Down"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: HeavnOneDevice = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        HeavnOneZoneLight(device, entry, description) for description in LIGHTS
    )


class HeavnOneZoneLight(HeavnOneEntity, LightEntity):
    """A HEAVN One side (up / bio / down) with brightness + color temperature."""

    _attr_supported_color_modes = {ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.COLOR_TEMP
    _attr_min_color_temp_kelvin = MIN_COLOR_TEMP_KELVIN
    _attr_max_color_temp_kelvin = MAX_COLOR_TEMP_KELVIN

    def __init__(
        self,
        device: HeavnOneDevice,
        entry: ConfigEntry,
        entity_description: LightEntityDescription,
    ) -> None:
        """Initialize the zone light."""
        super().__init__(
            device, entry, entity_description, unique_id_suffix=entity_description.key
        )
        self._side = entity_description.key
        self._side_index = HeavnOneProtocolHandler.SIDES.index(self._side)
        self._intensity: int | None = None
        self._temperature: int | None = None
        self._zone_on: bool | None = None

    async def async_added_to_hass(self) -> None:
        """Register for intensity, zone state and manual-mode updates."""
        handler = self.device.handler
        for cmd in (
            handler.SET_INTENSITY,
            handler.GET_TOP_MID_BOT,
            handler.COMMAND_SIDE_MANUAL_GET,
        ):
            self.device.register_sensor_callback(cmd, self._handle_data)

    @callback
    def _handle_data(self, data: HeavnOneData) -> None:
        """Update cached zone state from a notification."""
        if data.cmd == self.device.handler.SET_INTENSITY:
            self._intensity = data.dataValue.get(self._side)
        elif data.cmd == self.device.handler.GET_TOP_MID_BOT:
            self._zone_on = data.dataValue.get(self._side)
        elif data.dataValue.get("side") == self._side:
            self._intensity = data.dataValue.get("intensity")
            self._temperature = data.dataValue.get("temperature")
        self._update_state()
        self.async_write_ha_state()

    def _update_state(self) -> None:
        """Resolve HA attributes from the cached protocol values."""
        if self._zone_on is not None:
            self._attr_is_on = self._zone_on
        elif self._intensity is not None:
            self._attr_is_on = self._intensity > 0
        if self._intensity is not None:
            self._attr_brightness = round(self._intensity * 255 / 100)
        if self._temperature is not None:
            self._attr_color_temp_kelvin = MIN_COLOR_TEMP_KELVIN + round(
                self._temperature * (MAX_COLOR_TEMP_KELVIN - MIN_COLOR_TEMP_KELVIN) / 100
            )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the zone on, optionally with brightness / color temperature."""
        intensity = self._intensity if self._intensity is not None else 100
        temperature = self._temperature if self._temperature is not None else 50
        if (brightness := kwargs.get(ATTR_BRIGHTNESS)) is not None:
            intensity = round(brightness * 100 / 255)
        if (kelvin := kwargs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
            temperature = max(
                0,
                min(
                    100,
                    round(
                        (kelvin - MIN_COLOR_TEMP_KELVIN)
                        * 100
                        / (MAX_COLOR_TEMP_KELVIN - MIN_COLOR_TEMP_KELVIN)
                    ),
                ),
            )
        _LOGGER.debug(
            "(%s) Set side %s: intensity=%d temperature=%d",
            self.device.address,
            self._side,
            intensity,
            temperature,
        )
        self.device.queue_send(
            self.device.handler.reqSetSideManual(
                self._side_index, intensity, temperature
            )
        )
        self._intensity = intensity
        self._temperature = temperature
        self._zone_on = intensity > 0
        self._update_state()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the zone off (intensity 0)."""
        self.device.queue_send(
            self.device.handler.reqSetSideManual(
                self._side_index, 0, self._temperature or 50
            )
        )
        self._intensity = 0
        self._zone_on = False
        self._update_state()
        self.async_write_ha_state()
