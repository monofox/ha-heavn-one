"""Support for HEAVN One BLE switches."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging

from homeassistant import config_entries
from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import DOMAIN
from .entity import HeavnOneSwitchEntity
from .heavn import HeavnOneDevice, HeavnOneProtocolHandler

_LOGGER = logging.getLogger(__name__)

PRESENCE_DEFAULT_TIMEOUT = 300


@dataclass(frozen=True, kw_only=True)
class HeavnOneSwitchEntityDescription[_T](SwitchEntityDescription):
    """Entity description of a switch entity with initial_value attribute."""

    initial_value: str | None = None
    command_type: str
    register_callback_func: Callable[
        [HeavnOneDevice], Callable[[Callable[[_T | None], None]], None]
    ]
    value_func: Callable[[_T | None], StateType]
    set_command_func: Callable[[HeavnOneDevice, bool], bytes]
    is_supported: Callable[[HeavnOneDevice], bool] = lambda device: True


SWITCHES: tuple[HeavnOneSwitchEntityDescription, ...] = (
    HeavnOneSwitchEntityDescription[bool](
        key="manual_mode",
        command_type=HeavnOneProtocolHandler.GET_MANUAL_MODE_ENABLED,
        device_class=None,
        value_func=lambda value: bool(value.dataValue),
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetManualMode(on),
        name="Manual mode",
    ),
    HeavnOneSwitchEntityDescription[bool](
        key="air_quality_led",
        command_type=HeavnOneProtocolHandler.GET_AIR_QUALITY_LED_ENABLED,
        device_class=None,
        entity_category=EntityCategory.CONFIG,
        value_func=lambda value: bool(value.dataValue),
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetAirQualityLED(on),
        name="Air quality LED",
    ),
    HeavnOneSwitchEntityDescription[bool](
        key="gesture_sensors",
        command_type=HeavnOneProtocolHandler.GET_GESTURE_SENSORS_ENABLED,
        device_class=None,
        entity_category=EntityCategory.CONFIG,
        value_func=lambda value: bool(value.dataValue),
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetGestureSensors(on),
        name="Gesture sensors",
    ),
    HeavnOneSwitchEntityDescription[bool](
        key="ble_auto_off",
        command_type=HeavnOneProtocolHandler.GET_BLUETOOTH_AUTO_OFF_ENABLED,
        device_class=None,
        entity_category=EntityCategory.CONFIG,
        value_func=lambda value: bool(value.dataValue),
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetBluetoothAutoOff(on),
        name="Bluetooth auto-off",
    ),
    HeavnOneSwitchEntityDescription[bool](
        key="coworking",
        command_type=HeavnOneProtocolHandler.GET_COWORKING_MODE_ENABLE,
        device_class=None,
        entity_category=EntityCategory.CONFIG,
        value_func=lambda value: bool(value.dataValue),
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetCoworkingMode(on),
        name="Coworking mode",
    ),
    HeavnOneSwitchEntityDescription[dict](
        key="presence_detection",
        command_type=HeavnOneProtocolHandler.GET_PRESENCE,
        device_class=None,
        entity_category=EntityCategory.CONFIG,
        value_func=lambda value: value.dataValue["enabled"],
        register_callback_func=lambda device: device.register_sensor_callback,
        set_command_func=lambda device, on: device.handler.reqSetPresence(
            on, PRESENCE_DEFAULT_TIMEOUT
        ),
        name="Presence detection",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: config_entries.ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:

    device: HeavnOneDevice = hass.data[DOMAIN][entry.entry_id]
    _LOGGER.info("Setup switch entities for device %s", device.address)
    async_add_entities(
        HeavnOneSwitchEntity(device, entry, description)
        for description in SWITCHES
        if description.is_supported(device)
    )
