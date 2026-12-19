"""The HEAVN One BLE integration."""
from __future__ import annotations

import dataclasses
from datetime import timedelta
import logging

from .heavn import HeavnOneBluetoothDeviceData, HeavnOneDevice

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from bleak_retry_connector import close_stale_connections_by_address

from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)


@dataclasses.dataclass
class HeavnOneRuntimeData:
    """Runtime data stored on the config entry."""

    coordinator: DataUpdateCoordinator[HeavnOneDevice]
    device_data: HeavnOneBluetoothDeviceData


HeavnOneConfigEntry = ConfigEntry[HeavnOneRuntimeData]


def heavn_device_info(device: HeavnOneDevice) -> DeviceInfo:
    """Return device info shared by all entities of this device."""
    name = " ".join(
        dict.fromkeys(
            part for part in (device.name, device.identifier) if part
        )
    ) or "HEAVN One"
    return DeviceInfo(
        connections={(CONNECTION_BLUETOOTH, device.address)},
        identifiers={(DOMAIN, device.address)},
        name=name,
        manufacturer="HEAVN",
        model="HEAVN One",
        serial_number=device.serial_number or None,
        hw_version=device.hw_version or None,
        sw_version=device.sw_version or None,
    )


async def async_setup_entry(hass: HomeAssistant, entry: HeavnOneConfigEntry) -> bool:
    """Set up HEAVN One BLE device from a config entry."""
    address = entry.data.get(CONF_ADDRESS, entry.unique_id)
    if not address:
        _LOGGER.error("Config entry %s has no device address", entry.entry_id)
        return False
    await close_stale_connections_by_address(address)

    device_data = HeavnOneBluetoothDeviceData(_LOGGER)

    async def _async_update_method() -> HeavnOneDevice:
        """Get data from HEAVN One BLE."""
        ble_device = bluetooth.async_ble_device_from_address(hass, address)
        if not ble_device:
            raise UpdateFailed(
                f"Could not find HEAVN One device with address {address}"
            )

        try:
            return await device_data.update_device(ble_device)
        except Exception as err:
            raise UpdateFailed(f"Unable to fetch data: {err}") from err

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=DOMAIN,
        update_method=_async_update_method,
        update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
    )

    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = HeavnOneRuntimeData(
        coordinator=coordinator, device_data=device_data
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: HeavnOneConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
